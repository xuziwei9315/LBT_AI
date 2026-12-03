"""從老師上傳教材到老師評分、匯出的完整流程（AI、STT 使用 mock）。"""
from datetime import datetime, timedelta, timezone

from tests.conftest import make_pdf


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _setup_task(as_user, users, students=("s001",), video_sec=100):
    c = as_user("t001")
    video = c.post("/api/v1/teacher/materials/youtube",
                   json={"url": "https://youtu.be/dQw4w9WgXcQ?t=5", "title": "課程影片", "duration_sec": video_sec})
    assert video.status_code == 201, video.text
    assert video.json()["duration_sec"] == video_sec and video.json()["youtube_id"] == "dQw4w9WgXcQ"
    assert video.json()["youtube_url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    doc = c.post("/api/v1/teacher/materials", files={"file": ("講義.pdf", make_pdf(), "application/pdf")})
    assert doc.status_code == 201 and doc.json()["preview_available"]
    now = datetime.now(timezone.utc)
    body = {"title": "光合作用", "description": "看完影片與講義後教給 AI",
            "start_at": _iso(now - timedelta(hours=1)), "end_at": _iso(now + timedelta(days=7)),
            "shallow_count": 1, "medium_count": 1, "deep_count": 0,
            "material_ids": [video.json()["material_id"], doc.json()["material_id"]],
            "student_ids": [users[s] for s in students]}
    task = c.post("/api/v1/teacher/tasks", json=body)
    assert task.status_code == 201, task.text
    tid = task.json()["task_id"]
    r = c.post(f"/api/v1/teacher/tasks/{tid}/publish")
    assert r.status_code == 200 and r.json()["status"] == "已發布"
    return tid, video.json()["material_id"], doc.json()["material_id"]


def test_full_flow(as_user, users):
    tid, vid, did = _setup_task(as_user, users)

    # ---- 學生：看教材 → 解鎖 ----
    c = as_user("s001")
    t = c.get(f"/api/v1/student/tasks/{tid}").json()
    assert t["phase"] == "open" and not t["unlocked"] and t["materials_total"] == 2
    assert c.post(f"/api/v1/student/tasks/{tid}/handouts",
                  files={"file": ("稿.pdf", make_pdf(), "application/pdf")}).status_code == 403   # 尚未解鎖

    url = f"/api/v1/student/tasks/{tid}/materials/{vid}/video"
    r = c.post(url, json={"intervals": [[0, 30]], "position": 30}).json()
    assert r["ratio"] == 0.3 and not r["completed"]
    # 第一次之後，回報秒數不能超過實際經過時間 × 2 倍速：一次跳到 100 秒會被截斷
    r = c.post(url, json={"intervals": [[30, 100]], "position": 100}).json()
    assert r["watched_sec"] < 50 and not r["completed"]

    from app.modules.progress import service as progress
    progress._last_report.clear()          # 模擬時間經過
    r = c.post(url, json={"intervals": [[30, 70]], "position": 70}).json()
    progress._last_report.clear()
    r = c.post(url, json={"intervals": [[70, 85]], "position": 85}).json()
    assert r["completed"] and r["ratio"] >= 0.8

    assert c.get(f"/api/v1/materials/{did}/preview", params={"task_id": tid}).status_code == 200
    t = c.get(f"/api/v1/student/tasks/{tid}").json()
    assert t["unlocked"] and t["materials_done"] == 2

    # ---- 教學教材：兩個版本都保留 ----
    assert c.post(f"/api/v1/student/tasks/{tid}/sessions").status_code == 403         # 還沒上傳教學教材
    for _ in range(2):
        r = c.post(f"/api/v1/student/tasks/{tid}/handouts", files={"file": ("我的講稿.pdf", make_pdf(), "application/pdf")})
        assert r.status_code == 201, r.text
    versions = c.get(f"/api/v1/student/tasks/{tid}/handouts").json()
    assert [v["version"] for v in versions] == [2, 1]
    assert all(v["evaluation"] and len(v["evaluation"]["items"]) == 3 for v in versions)

    # ---- 講給 AI 聽 → 問答 → 評分 ----
    s = c.post(f"/api/v1/student/tasks/{tid}/sessions").json()
    sid = s["session_id"]
    assert s["phase"] == "teaching" and s["handout"]["version"] == 2
    assert s["task_description"] == "看完影片與講義後教給 AI"          # 老師寫的重點，講解時看得到（15-3，2026-11-27）
    assert c.post(f"/api/v1/student/sessions/{sid}/qa/start").status_code == 400      # 還沒講解
    r = c.post(f"/api/v1/student/sessions/{sid}/segments",
               files={"audio": ("seg.webm", b"\x1a\x45\xdf\xa3" * 200, "audio/webm")}, data={"duration_sec": "12"})
    assert r.status_code == 200, r.text
    c.post(f"/api/v1/student/sessions/{sid}/segments", data={"text": "用文字補充一段說明"})
    assert len(c.get(f"/api/v1/student/sessions/{sid}").json()["segments"]) == 2
    assert c.post(f"/api/v1/student/tasks/{tid}/sessions").json()["session_id"] == sid    # 接續同一場

    s = c.post(f"/api/v1/student/sessions/{sid}/qa/start").json()
    assert s["phase"] == "qa" and s["pending_question"]["difficulty"] == 0
    s = c.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": "第一題的回答"}).json()
    assert s["pending_question"]["difficulty"] == 1
    s = c.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": "第二題的回答"}).json()
    assert s["pending_question"] is None and s["answered"] == 2

    res = c.get(f"/api/v1/student/tasks/{tid}/results").json()     # mock 評分在背景完成
    assert res["session_id"] == sid and len(res["result"]["teaching"]["items"]) == 6
    assert res["result"]["handout"]["version"] == 2 and res["result"]["teacher"] is None
    # 個人學習紀錄：看得到自己的逐字稿與問答（圖三的註記）
    assert len(res["result"]["segments"]) == 2 and res["result"]["segments"][1]["text"] == "用文字補充一段說明"
    assert [q["answer"] for q in res["result"]["qa"]] == ["第一題的回答", "第二題的回答"]
    assert as_user("s002").get(f"/api/v1/student/tasks/{tid}/results?session_id={sid}").status_code in (403, 404)
    c = as_user("s001")

    # ---- 老師：評分前看不到 AI 分數 ----
    c = as_user("t001")
    rows = c.get(f"/api/v1/teacher/tasks/{tid}/students").json()["students"]
    assert rows[0]["materials_done"] == 2 and rows[0]["pending_reviews"] == 1
    view = c.get(f"/api/v1/teacher/sessions/{sid}").json()
    assert view["evaluated"] and len(view["summaries"]) == 6 and view["comparison"] is None
    assert "ai_score" not in str(view) and "evaluation" not in view["handout"]
    assert c.get(f"/api/v1/teacher/tasks/{tid}/export.csv").content.decode("utf-8-sig").count("\n") == 1  # 只有標題

    bad = c.post(f"/api/v1/teacher/sessions/{sid}/review", json={"items": [{"level_id": 1, "score": 2}] * 6})
    assert bad.status_code == 400
    items = [{"level_id": i, "score": i % 3, "comment": "很好" if i == 1 else None} for i in range(1, 7)]
    view = c.post(f"/api/v1/teacher/sessions/{sid}/review", json={"items": items}).json()
    cmp = view["comparison"]
    assert cmp and cmp["teacher_total"] == sum(i % 3 for i in range(1, 7)) and len(cmp["levels"]) == 6
    assert c.post(f"/api/v1/teacher/sessions/{sid}/review", json={"items": items}).status_code == 409
    csv = c.get(f"/api/v1/teacher/tasks/{tid}/export.csv").content.decode("utf-8-sig")
    assert csv.count("\n") == 7 and "劉同學" in csv

    # ---- 學生看得到老師評分 ----
    res = as_user("s001").get(f"/api/v1/student/tasks/{tid}/results").json()
    assert res["result"]["teacher"]["total"] == cmp["teacher_total"]

    # ---- 每個任務只能教一次（2026-12-02 Meeting） ----
    c = as_user("s001")
    assert c.get(f"/api/v1/student/tasks/{tid}").json()["can_teach_again"] is False
    r = c.post(f"/api/v1/student/tasks/{tid}/sessions")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ALREADY_TAUGHT"

    # ---- 老師刪除已有學生教過的任務：學生的紀錄與評分一起刪（2026-11-29） ----
    from app import models as m
    from app.db import SessionLocal
    from sqlalchemy import func, select
    c = as_user("t001")
    assert c.delete(f"/api/v1/teacher/tasks/{tid}").status_code == 204
    with SessionLocal() as db:     # 測試共用資料庫，只看這個任務的資料
        for model in (m.Task, m.TaskAssignment, m.TaskMaterial, m.TaskCriteria, m.MaterialProgress, m.Handout):
            assert db.scalar(select(func.count()).select_from(model).where(model.task_id == tid)) == 0, model.__tablename__
        for model in (m.TeachingSession, m.Transcript, m.SessionQA, m.TeachingEvaluation):
            assert db.scalar(select(func.count()).select_from(model).where(model.session_id == sid)) == 0, model.__tablename__
        assert db.scalar(select(func.count()).select_from(m.TeacherReviewItem)) == 0      # 只有這個測試有老師評分
    assert as_user("s001").get(f"/api/v1/student/tasks/{tid}").status_code == 404
    assert as_user("t001").delete(f"/api/v1/teacher/materials/{vid}").status_code == 204   # 教材不再被任務使用


def test_seek_skipped_part_not_counted(as_user, users):
    """可以拖曳跳轉，但完成度只算實際播放過的片段（2026-11-18 改）。"""
    from app.modules.progress import service as progress
    tid, vid, _ = _setup_task(as_user, users)
    c = as_user("s001")
    url = f"/api/v1/student/tasks/{tid}/materials/{vid}/video"
    c.post(url, json={"intervals": [[0, 10]], "position": 10})
    progress._last_report.clear()
    r = c.post(url, json={"intervals": [[60, 70]], "position": 70}).json()    # 跳到 60 秒再看 10 秒
    assert r["watched_sec"] == 20 and r["segments"] == [[0, 10], [60, 70]] and not r["completed"]
    assert r["last_position_sec"] == 70


def test_access_rules(as_user, users):
    tid, vid, did = _setup_task(as_user, users, students=("s001",))
    # 沒被指派的學生看不到
    c = as_user("s002")
    assert c.get(f"/api/v1/student/tasks/{tid}").status_code == 404
    assert c.get(f"/api/v1/materials/{did}/preview", params={"task_id": tid}).status_code == 404
    # 學生不能用老師 API
    assert c.get("/api/v1/teacher/tasks").status_code == 403
    # 老師不能刪除用在任務中的教材
    as_user("s001").post(f"/api/v1/student/tasks/{tid}/materials/{vid}/video", json={"intervals": [[0, 5]], "position": 5})
    c = as_user("t001")
    assert c.delete(f"/api/v1/teacher/materials/{vid}").status_code == 409


def test_task_end_blocks_students(as_user, users):
    tid, vid, did = _setup_task(as_user, users)
    from app.db import SessionLocal, utcnow
    from app.models import Task
    with SessionLocal() as db:
        t = db.get(Task, tid)
        t.end_at = utcnow() - timedelta(minutes=1)
        db.commit()
    c = as_user("s001")
    t = c.get(f"/api/v1/student/tasks/{tid}").json()
    assert t["status"] == "已結束" and t["phase"] == "ended"
    assert c.get(f"/api/v1/materials/{did}/preview", params={"task_id": tid}).status_code == 403
    assert c.post(f"/api/v1/student/tasks/{tid}/sessions").status_code == 403


def test_extend_deadline(as_user, users):
    """發布後可以延長期限（09 的 15-4）：只能往後延；已結束的任務延長後重新開放。"""
    tid, vid, did = _setup_task(as_user, users)
    from app.db import SessionLocal, utcnow
    from app.models import Task
    t = as_user("t001")
    end = t.get(f"/api/v1/teacher/tasks/{tid}").json()["end_at"]
    url = f"/api/v1/teacher/tasks/{tid}/extend"
    assert t.post(url, json={"end_at": end}).json()["detail"]["code"] == "NOT_LATER"            # 沒有往後

    with SessionLocal() as db:                                                                     # 讓任務結束
        db.get(Task, tid).end_at = utcnow() - timedelta(minutes=10)
        db.commit()
    s = as_user("s001")
    assert s.get(f"/api/v1/student/tasks/{tid}").json()["phase"] == "ended"
    t = as_user("t001")
    assert t.post(url, json={"end_at": _iso(datetime.now(timezone.utc) - timedelta(minutes=5))}).json()["detail"]["code"] == "IN_PAST"
    new_end = datetime.now(timezone.utc) + timedelta(days=3)
    r = t.post(url, json={"end_at": _iso(new_end)})
    assert r.status_code == 200 and r.json()["status"] == "已發布"
    s = as_user("s001")
    assert s.get(f"/api/v1/student/tasks/{tid}").json()["phase"] == "open"                         # 學生可以繼續
    assert s.post(f"/api/v1/student/tasks/{tid}/sessions").status_code in (201, 403)               # 403＝教材還沒看完，不是已結束
    assert as_user("s002").post(url, json={"end_at": _iso(new_end)}).status_code == 403            # 學生不能延長


def _task_body(t, tid, **kw):
    d = t.get(f"/api/v1/teacher/tasks/{tid}").json()
    body = {"title": d["title"], "description": d["description"], "start_at": d["start_at"], "end_at": d["end_at"],
            "shallow_count": d["shallow_count"], "medium_count": d["medium_count"], "deep_count": d["deep_count"],
            "material_ids": [m["material_id"] for m in d["materials"]], "student_ids": [s["user_id"] for s in d["students"]]}
    return {**body, **kw}


def test_edit_published_task(as_user, users):
    """發布後編輯（09 的 13-28，2026-11-25 改）：名稱／說明／期限／學生隨時可改；教材與題數只在還沒有學生開始前可改。"""
    from app.db import SessionLocal
    from app.models import TaskCriteria
    tid, vid, did = _setup_task(as_user, users)
    t = as_user("t001")
    url = f"/api/v1/teacher/tasks/{tid}"
    # 還沒有學生開始：教材、題數都能改；教材換了 → 評分依據重新產生
    r = t.put(url, json=_task_body(t, tid, title="新名稱", material_ids=[vid], deep_count=2))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["title"] == "新名稱" and d["deep_count"] == 2 and [m["material_id"] for m in d["materials"]] == [vid]
    assert d["status"] == "已發布" and not d["started"]
    with SessionLocal() as db:
        assert db.query(TaskCriteria).filter(TaskCriteria.task_id == tid).count() == 6     # mock 評分 AI 已重新產生
    assert t.put(url, json=_task_body(t, tid, material_ids=[])).json()["detail"]["code"] == "NO_MATERIAL"
    assert t.put(url, json=_task_body(t, tid, student_ids=[])).json()["detail"]["code"] == "NO_STUDENT"
    past = _iso(datetime.now(timezone.utc) - timedelta(minutes=1))
    assert t.put(url, json=_task_body(t, tid, end_at=past)).json()["detail"]["code"] == "IN_PAST"

    # 學生開始看影片後：教材、題數不能改；名稱、期限、加學生可以；開始的學生不能取消指派
    as_user("s001").post(f"/api/v1/student/tasks/{tid}/materials/{vid}/video", json={"intervals": [[0, 5]], "position": 5})
    t = as_user("t001")
    assert t.get(url).json()["started"]
    assert t.put(url, json=_task_body(t, tid, material_ids=[vid, did])).json()["detail"]["code"] == "STARTED"
    assert t.put(url, json=_task_body(t, tid, shallow_count=3)).json()["detail"]["code"] == "STARTED"
    assert t.put(url, json=_task_body(t, tid, student_ids=[users["s002"]])).json()["detail"]["code"] == "STUDENT_STARTED"
    new_end = _iso(datetime.now(timezone.utc) + timedelta(days=30))
    r = t.put(url, json=_task_body(t, tid, title="改名", description="新說明", end_at=new_end,
                                   student_ids=[users["s001"], users["s002"]]))
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "改名" and len(r.json()["students"]) == 2
    assert as_user("s002").get(f"/api/v1/student/tasks/{tid}").status_code == 200               # 新加的學生看得到
    body = _task_body(as_user("t001"), tid)
    assert as_user("s002").put(url, json=body).status_code == 403                               # 學生不能改
    assert as_user("t001").delete(url).status_code == 204       # 已開始也能刪（2026-11-29；畫面要輸入任務名稱）


def test_delete_published_task_without_activity(as_user, users):
    tid, vid, did = _setup_task(as_user, users)
    t = as_user("t001")
    assert t.delete(f"/api/v1/teacher/tasks/{tid}").status_code == 204
    assert as_user("s001").get(f"/api/v1/student/tasks/{tid}").status_code == 404
    assert as_user("t001").delete(f"/api/v1/teacher/materials/{vid}").status_code == 204       # 教材不再被使用


def test_publish_requires_complete_task(as_user, users):
    c = as_user("t001")
    now = datetime.now(timezone.utc)
    body = {"title": "草稿", "start_at": _iso(now), "end_at": _iso(now + timedelta(days=1)),
            "shallow_count": 0, "medium_count": 0, "deep_count": 0, "material_ids": [], "student_ids": []}
    tid = c.post("/api/v1/teacher/tasks", json=body).json()["task_id"]
    r = c.post(f"/api/v1/teacher/tasks/{tid}/publish")
    assert r.status_code == 400 and "至少選一份學習教材" in r.json()["detail"]["message"]
    assert as_user("s001").get(f"/api/v1/student/tasks/{tid}").status_code == 404   # 草稿學生看不到
    c = as_user("t001")
    assert c.delete(f"/api/v1/teacher/tasks/{tid}").status_code == 204


def test_upload_rejects_bad_format(as_user):
    """學習教材只接受 PDF 檔與 YouTube 連結（2026-11-22）。"""
    c = as_user("t001")
    r = c.post("/api/v1/teacher/materials", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 400
    r = c.post("/api/v1/teacher/materials", files={"file": ("影片.mp4", b"\x00" * 64, "video/mp4")})
    assert r.status_code == 400 and "YouTube" in r.json()["detail"]["message"]
    r = c.post("/api/v1/teacher/materials", files={"file": ("簡報.pptx", b"PK\x03\x04", "application/octet-stream")})
    assert r.status_code == 400 and "另存成 PDF" in r.json()["detail"]["message"]
    r = c.post("/api/v1/teacher/materials", files={"file": ("假的.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "BAD_PDF"


def test_youtube_bad_links(as_user):
    c = as_user("t001")
    for url in ["https://www.google.com", "https://www.youtube.com/playlist?list=PL123", "abc", "https://youtu.be/short"]:
        r = c.post("/api/v1/teacher/materials/youtube", json={"url": url, "duration_sec": 60})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "BAD_YOUTUBE_URL", url
        assert c.post("/api/v1/teacher/materials/youtube/check", json={"url": url}).status_code == 400
    r = c.post("/api/v1/teacher/materials/youtube", json={"url": "https://youtu.be/dQw4w9WgXcQ"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "NO_DURATION"
    r = c.post("/api/v1/teacher/materials/youtube/check", json={"url": "youtube.com/shorts/dQw4w9WgXcQ"})
    assert r.status_code == 200 and r.json()["youtube_id"] == "dQw4w9WgXcQ" and not r.json()["checked"]


def test_youtube_oembed_check(as_user, monkeypatch):
    """伺服器端用 oEmbed 擋掉不能嵌入、不存在的影片；連不上 YouTube 時不擋。"""
    import httpx

    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "youtube_check", True)
    answers = {"AAAAAAAAAAA": 200, "BBBBBBBBBBB": 401, "CCCCCCCCCCC": 404}

    def fake_get(url, params=None, timeout=None):
        vid = params["url"].rsplit("=", 1)[-1]
        if vid not in answers:
            raise httpx.ConnectError("offline")
        return httpx.Response(answers[vid], json={"title": "YouTube 上的標題"} if answers[vid] == 200 else None)

    monkeypatch.setattr("app.modules.materials.youtube.httpx.get", fake_get)
    c = as_user("t001")
    r = c.post("/api/v1/teacher/materials/youtube", json={"url": "https://youtu.be/AAAAAAAAAAA", "duration_sec": 60})
    assert r.status_code == 201 and r.json()["title"] == "YouTube 上的標題"      # 沒填名稱時用 YouTube 標題
    r = c.post("/api/v1/teacher/materials/youtube", json={"url": "https://youtu.be/BBBBBBBBBBB", "duration_sec": 60})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "YOUTUBE_NOT_EMBEDDABLE"
    r = c.post("/api/v1/teacher/materials/youtube/check", json={"url": "https://youtu.be/CCCCCCCCCCC"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "YOUTUBE_NOT_FOUND"
    r = c.post("/api/v1/teacher/materials/youtube/check", json={"url": "https://youtu.be/DDDDDDDDDDD"})
    assert r.status_code == 200 and not r.json()["checked"]                     # 連不上：不擋


def test_youtube_problem_and_replace(as_user, users):
    """學生回報無法播放 → 老師看到提醒 → 更換連結後提醒消失，學生進度保留。"""
    from app.modules.progress import service as progress
    tid, vid, did = _setup_task(as_user, users)
    c = as_user("s001")
    url = f"/api/v1/student/tasks/{tid}/materials/{vid}/video"
    c.post(url, json={"intervals": [[0, 20]], "position": 20})
    r = c.post(f"/api/v1/student/tasks/{tid}/materials/{vid}/problem", json={"reason": "找不到這部影片"})
    assert r.status_code == 204
    assert c.post(f"/api/v1/student/tasks/{tid}/materials/{did}/problem", json={"reason": "x"}).status_code == 400
    assert c.get(f"/api/v1/materials/{vid}/file", params={"task_id": tid}).status_code == 400   # YouTube 沒有檔案

    c = as_user("t001")
    row = next(m for m in c.get("/api/v1/teacher/materials").json() if m["material_id"] == vid)
    assert row["problem"]["reason"] == "找不到這部影片"
    r = c.put(f"/api/v1/teacher/materials/{vid}/youtube",
              json={"url": "https://www.youtube.com/watch?v=AAAAAAAAAAA", "duration_sec": 90})
    assert r.status_code == 200 and r.json()["youtube_id"] == "AAAAAAAAAAA" and r.json()["duration_sec"] == 90
    r = c.put(f"/api/v1/teacher/materials/{did}/youtube", json={"url": "https://youtu.be/AAAAAAAAAAA", "duration_sec": 9})
    assert r.status_code == 400
    row = next(m for m in c.get("/api/v1/teacher/materials").json() if m["material_id"] == vid)
    assert row["problem"] is None

    c = as_user("s001")
    progress._last_report.clear()
    r = c.post(url, json={"intervals": [[20, 25]], "position": 25}).json()
    assert r["watched_sec"] == 25                                                # 換連結前看的 20 秒保留


def test_new_student_auto_joins_ticked_tasks(client, as_user, users):
    """新建立的學生帳號自動加入老師勾選的任務（2026-11-30）：自己建帳號、管理者建都算；沒勾的、已結束的不加。"""
    from app.db import SessionLocal
    from app.models import Task
    from app.modules.tasks import auto_assign
    ticked, _, _ = _setup_task(as_user, users)
    other, _, _ = _setup_task(as_user, users)
    t = as_user("t001")
    assert t.get(f"/api/v1/teacher/tasks/{ticked}").json()["auto_assign"] is False
    r = t.put(f"/api/v1/teacher/tasks/{ticked}/auto-assign", json={"enabled": True})
    assert r.status_code == 200 and t.get(f"/api/v1/teacher/tasks/{ticked}").json()["auto_assign"] is True
    assert as_user("s001").put(f"/api/v1/teacher/tasks/{ticked}/auto-assign", json={"enabled": True}).status_code == 403

    # 受試者自己建帳號 → 只加進勾選的任務
    client.cookies.clear()
    r = client.post("/api/v1/auth/signup", json={"account": "AUTO01", "name": "自動加入", "password": "pass1234"})
    assert r.status_code == 201, r.text
    mine = {x["task_id"] for x in client.get("/api/v1/student/tasks").json()}
    assert ticked in mine and other not in mine

    # 管理者建學生帳號也會加入；建老師帳號不會
    a = as_user("a001")
    sid = a.post("/api/v1/admin/users", json={"account": "AUTO02", "name": "管理者建的", "role": "student", "password": "pass1234"}).json()["user_id"]
    names = [s["user_id"] for s in as_user("t001").get(f"/api/v1/teacher/tasks/{ticked}").json()["students"]]
    assert sid in names

    # 已結束的任務不加
    with SessionLocal() as db:
        db.get(Task, ticked).task_status = "已結束"
        db.commit()
    client.cookies.clear()
    client.post("/api/v1/auth/signup", json={"account": "AUTO03", "name": "結束後才建", "password": "pass1234"})
    assert ticked not in {x["task_id"] for x in client.get("/api/v1/student/tasks").json()}

    # 刪除任務時設定一起移除
    client.cookies.clear()
    assert as_user("t001").delete(f"/api/v1/teacher/tasks/{ticked}").status_code == 204
    assert ticked not in auto_assign.task_ids()


def test_edit_task_keeps_unchanged_rows(as_user, users):
    """編輯任務時，沒變的指派與教材不能「刪掉再加回去」（2026-11-30）：同學的 Supabase 設了串聯刪除，
    刪 task_assignments／task_materials 會連帶刪掉學生的教學教材與觀看進度（或被外鍵擋下、編輯存不了）。"""
    from app.db import SessionLocal
    from app.models import Handout, MaterialProgress, TaskAssignment, TaskMaterial
    tid, vid, did = _setup_task(as_user, users, students=("s001",))
    s = as_user("s001")
    from app.modules.progress import service as progress
    for a, b in ((0, 30), (30, 60), (60, 90)):                 # 分段回報（一次報完會被截斷，見 test_full_flow）
        progress._last_report.clear()
        s.post(f"/api/v1/student/tasks/{tid}/materials/{vid}/video", json={"intervals": [[a, b]], "position": b})
    s.get(f"/api/v1/materials/{did}/file", params={"task_id": tid, "download": 1})
    assert s.post(f"/api/v1/student/tasks/{tid}/handouts", files={"file": ("講稿.pdf", make_pdf(), "application/pdf")}).status_code == 201
    with SessionLocal() as db:
        before_a = {(a.user_id, a.assigned_at) for a in db.query(TaskAssignment).filter_by(task_id=tid)}
        before_m = {m.material_id for m in db.query(TaskMaterial).filter_by(task_id=tid)}
    t = as_user("t001")
    d = t.get(f"/api/v1/teacher/tasks/{tid}").json()
    body = {"title": "改了名稱", "description": d["description"], "start_at": d["start_at"], "end_at": d["end_at"],
            "shallow_count": d["shallow_count"], "medium_count": d["medium_count"], "deep_count": d["deep_count"],
            "material_ids": [m["material_id"] for m in d["materials"]],
            "student_ids": [x["user_id"] for x in d["students"]] + [users["s002"]]}      # 加一位新學生
    assert t.put(f"/api/v1/teacher/tasks/{tid}", json=body).status_code == 200
    with SessionLocal() as db:
        after = {(a.user_id, a.assigned_at) for a in db.query(TaskAssignment).filter_by(task_id=tid)}
        assert before_a <= after and {u for u, _ in after} == {users["s001"], users["s002"]}   # 原本那列沒被重寫
        assert {m.material_id for m in db.query(TaskMaterial).filter_by(task_id=tid)} == before_m
        assert db.query(MaterialProgress).filter_by(task_id=tid, user_id=users["s001"]).count() == 2   # 影片＋PDF 的進度都還在
        assert db.query(Handout).filter_by(task_id=tid, user_id=users["s001"]).count() == 1



def test_missing_file_explains_instead_of_500(as_user, users):
    """資料庫有紀錄、檔案卻在別台電腦（docs/10 的 A15）：回 404 說明原因，不是 500；學生也不會被記成「已開啟」（2026-11-30）。"""
    from app import container
    tid, vid, did = _setup_task(as_user, users, students=("s001",))
    from app.db import SessionLocal
    from app.models import Material, MaterialProgress
    with SessionLocal() as db:
        container.storage().local_path(db.get(Material, did).material_file_url).unlink()
    s = as_user("s001")
    for url in (f"/api/v1/materials/{did}/preview", f"/api/v1/materials/{did}/file"):
        r = s.get(url, params={"task_id": tid})
        assert r.status_code == 404 and r.json()["detail"]["code"] == "FILE_MISSING" and "另一台電腦" in r.json()["detail"]["message"]
    with SessionLocal() as db:
        assert db.query(MaterialProgress).filter_by(task_id=tid, material_id=did).count() == 0
