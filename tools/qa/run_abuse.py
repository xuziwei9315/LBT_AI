"""第 2 類：異常操作（錯誤檔案、表單亂填、越權、重複操作、期限、偽造進度）。"""
import concurrent.futures as cf
import io
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

HERE = Path(__file__).parent
ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
WORK = ROOT / "qa_runs" / "abuse"
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
BASE = "http://127.0.0.1:8910"
DB = WORK / "qa.db"
env = {**os.environ, "DATABASE_URL": f"sqlite:///{DB.as_posix()}", "STORAGE_DIR": str(WORK / "storage"),
       "LOG_DIR": str(WORK / "logs"), "APP_ENV": "development", "MOCK_AI_DELAY_SEC": "0",
       "S2L_ENV_FILE": "", "AUTH_MODE": "mock", "STT_MODE": "mock", "LISTENER_MODE": "mock", "EVALUATOR_MODE": "mock"}
server = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--port", "8910"], cwd=ROOT, env=env,
                          stdout=open(WORK / "s2l.log", "w"), stderr=subprocess.STDOUT)
rows = []


def rec(group, name, r, expect):
    """expect：預期的狀態碼集合；500 一律算失敗。"""
    code = r.status_code if hasattr(r, "status_code") else r
    ok = code in expect
    detail = ""
    if hasattr(r, "text"):
        try:
            d = r.json().get("detail")
            detail = d.get("message") if isinstance(d, dict) else str(d)[:80]
        except Exception:
            detail = r.text[:80]
    rows.append((group, name, code, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'} [{group}] {name} → {code} {detail or ''}")


def pdf():
    from pypdf import PdfWriter
    w = PdfWriter(); w.add_blank_page(width=200, height=200); b = io.BytesIO(); w.write(b); return b.getvalue()


try:
    for _ in range(100):
        try:
            httpx.get(f"{BASE}/login"); break
        except Exception:
            time.sleep(0.2)
    con = sqlite3.connect(DB)
    con.execute("insert into users(account,password_hash,name,role,user_status,created_at) "
                "values('t002','!','李老師','teacher','啟用',datetime('now'))")
    con.commit()
    t002 = con.execute("select user_id from users where account='t002'").fetchone()[0]
    con.close()
    users = {u["account"].lower(): u["user_id"] for u in httpx.get(f"{BASE}/api/v1/mock/users").json()}
    users["t002"] = t002            # 測試身分清單只列內建帳號，另外加的老師要自己查

    def C(acc=None, uid=None):
        cookies = {"mock_user": str(uid if uid is not None else users[acc])} if (acc or uid is not None) else {}
        return httpx.Client(base_url=BASE, cookies=cookies, timeout=30)

    T, T2, S1, S2 = C("t001"), C("t002"), C("s001"), C("s002")
    now = datetime.now(timezone.utc)
    iso = lambda d: d.isoformat()

    # ---------- A. 上傳 ----------
    up = lambda c, name, data, mime="application/octet-stream": c.post("/api/v1/teacher/materials", files={"file": (name, data, mime)})
    rec("上傳", "老師上傳 .exe", up(T, "virus.exe", b"MZ"), {400})
    rec("上傳", "老師上傳 .txt", up(T, "notes.txt", b"hi"), {400})
    rec("上傳", "MP4 檔（影片要改用 YouTube 連結）", up(T, "影片.mp4", b"\x00" * 64, "video/mp4"), {400})
    rec("上傳", "PPTX 檔（學習教材只收 PDF）", up(T, "簡報.pptx", b"PK\x03\x04", "application/octet-stream"), {400})
    rec("上傳", "副檔名是 .pdf 但內容不是 PDF", up(T, "假的.pdf", b"hello", "application/pdf"), {400})
    yt = lambda c, body: c.post("/api/v1/teacher/materials/youtube", json=body)
    rec("YouTube", "不是 YouTube 的網址", yt(T, {"url": "https://evil.example.com/watch?v=dQw4w9WgXcQ", "duration_sec": 60}), {400})
    rec("YouTube", "javascript: 網址", yt(T, {"url": "javascript:alert(1)", "duration_sec": 60}), {400})
    rec("YouTube", "播放清單網址（沒有影片代碼）", yt(T, {"url": "https://www.youtube.com/playlist?list=PL1", "duration_sec": 60}), {400})
    rec("YouTube", "沒有影片長度", yt(T, {"url": "https://youtu.be/dQw4w9WgXcQ"}), {400})
    rec("YouTube", "長度是負數", yt(T, {"url": "https://youtu.be/dQw4w9WgXcQ", "duration_sec": -5}), {422})
    rec("YouTube", "長度超過 12 小時", yt(T, {"url": "https://youtu.be/dQw4w9WgXcQ", "duration_sec": 99999}), {400})
    rec("YouTube", "學生不能新增教材", yt(S1, {"url": "https://youtu.be/dQw4w9WgXcQ", "duration_sec": 60}), {403})
    rec("上傳", "空的 PDF（0 bytes）", up(T, "empty.pdf", b"", "application/pdf"), {400})
    r = up(T, "壞掉.pdf", b"%PDF-garbage", "application/pdf")
    rec("上傳", "損壞的 PDF（可上傳，但不應當機）", r, {201, 400})
    r = up(T, "../../../evil.pdf", pdf(), "application/pdf")
    rec("上傳", "檔名含 ../ 路徑", r, {201, 400})
    if r.status_code == 201:
        bad = [p for p in (WORK).rglob("evil.pdf") if "storage" not in str(p.relative_to(WORK)).split(os.sep)[0:1] or ".." in str(p)]
        escaped = (WORK / "evil.pdf").exists() or (ROOT / "evil.pdf").exists()
        rec("上傳", "  → 檔案沒有寫到 storage 外面", 200 if not escaped else 999, {200})
    rec("上傳", "檔名 300 字", up(T, "長" * 300 + ".pdf", pdf(), "application/pdf"), {201, 400})
    vid = yt(T, {"url": "https://youtu.be/dQw4w9WgXcQ", "title": "影片", "duration_sec": 100}).json()["material_id"]
    rec("YouTube", "別的老師不能更換我的影片連結",
        T2.put(f"/api/v1/teacher/materials/{vid}/youtube", json={"url": "https://youtu.be/AAAAAAAAAAA", "duration_sec": 10}), {404})
    doc = up(T, "講義.pdf", pdf(), "application/pdf").json()["material_id"]
    other_doc = up(T2, "李老師講義.pdf", pdf(), "application/pdf").json()["material_id"]

    # ---------- B. 任務表單 ----------
    base = {"title": "測試", "description": "", "start_at": iso(now - timedelta(hours=1)), "end_at": iso(now + timedelta(days=1)),
            "shallow_count": 1, "medium_count": 1, "deep_count": 0, "material_ids": [vid, doc], "student_ids": [users["s001"]]}
    mk = lambda **kw: T.post("/api/v1/teacher/tasks", json={**base, **kw})
    rec("任務", "截止早於開始", mk(end_at=iso(now - timedelta(days=2))), {400, 422})
    rec("任務", "題數為負數", mk(shallow_count=-1), {422})
    rec("任務", "標題空白", mk(title=""), {422})
    rec("任務", "標題只有空白字元", mk(title="   "), {400, 422})
    rec("任務", "標題 101 字", mk(title="字" * 101), {422})
    rec("任務", "用別的老師的教材", mk(material_ids=[other_doc]), {400, 404, 422})
    rec("任務", "指派不存在的學生", mk(student_ids=[99999]), {400, 404, 422})
    rec("任務", "把老師當學生指派", mk(student_ids=[users["t002"]]), {400, 404, 422})
    rec("任務", "指派同一個學生兩次", mk(student_ids=[users["s001"], users["s001"]]), {201, 400, 422})
    zero = mk(title="零題", shallow_count=0, medium_count=0, deep_count=0).json()["task_id"]
    rec("任務", "發布 0 題的任務（聽眾 AI 不會提問）", T.post(f"/api/v1/teacher/tasks/{zero}/publish"), {400, 422})
    nomat = mk(title="沒教材", material_ids=[]).json()["task_id"]
    rec("任務", "發布沒有教材的任務", T.post(f"/api/v1/teacher/tasks/{nomat}/publish"), {400, 422})
    past = mk(title="已過期", start_at=iso(now - timedelta(days=3)), end_at=iso(now - timedelta(days=1))).json()
    rec("任務", "發布截止時間已過的任務", T.post(f"/api/v1/teacher/tasks/{past['task_id']}/publish") if "task_id" in past else 422, {400, 422})
    tid = mk(student_ids=[users["s001"]]).json()["task_id"]
    rec("任務", "發布正常任務", T.post(f"/api/v1/teacher/tasks/{tid}/publish"), {200})
    rec("任務", "重複發布", T.post(f"/api/v1/teacher/tasks/{tid}/publish"), {400, 409})
    S1.post(f"/api/v1/student/tasks/{tid}/materials/{vid}/video", json={"intervals": [[0, 5]], "position": 5})
    rec("任務", "學生開始後改題數", T.put(f"/api/v1/teacher/tasks/{tid}", json={**base, "deep_count": 3}), {400, 409})
    # 2026-11-29 起老師可以刪任何任務（09 的 13-28 改），連同學生在這個任務的紀錄；畫面上要輸入任務名稱確認。
    # 用另一個任務測，原本的 tid 留給後面的測試
    gone = mk(title="要刪的任務", student_ids=[users["s001"]]).json()["task_id"]
    T.post(f"/api/v1/teacher/tasks/{gone}/publish")
    S1.post(f"/api/v1/student/tasks/{gone}/materials/{vid}/video", json={"intervals": [[0, 5]], "position": 5})
    rec("任務", "學生開始後刪除任務（可以刪）", T.delete(f"/api/v1/teacher/tasks/{gone}"), {204})
    rec("任務", "刪除後學生看不到這個任務", S1.get(f"/api/v1/student/tasks/{gone}"), {404})
    rec("任務", "刪除已發布任務使用中的教材", T.delete(f"/api/v1/teacher/materials/{doc}"), {400, 409})

    # ---------- C. 越權 ----------
    rec("越權", "沒登入呼叫 API", C().get("/api/v1/student/tasks"), {401})
    rec("越權", "cookie 填不存在的使用者", C(uid=99999).get("/api/v1/student/tasks"), {401})
    rec("越權", "cookie 填亂碼", httpx.get(f"{BASE}/api/v1/student/tasks", cookies={"mock_user": "abc"}), {401})
    rec("越權", "學生呼叫老師 API", S1.get("/api/v1/teacher/tasks"), {403})
    rec("越權", "老師呼叫學生 API", T.get("/api/v1/student/tasks"), {403})
    rec("越權", "未被指派的學生看任務", S2.get(f"/api/v1/student/tasks/{tid}"), {403, 404})
    rec("越權", "未被指派的學生看教材檔", S2.get(f"/api/v1/materials/{doc}/file", params={"task_id": tid}), {403, 404})
    rec("越權", "別的老師看任務", T2.get(f"/api/v1/teacher/tasks/{tid}"), {403, 404})
    rec("越權", "別的老師看教材檔", T2.get(f"/api/v1/materials/{doc}/file"), {403, 404})

    # ---------- D. 學生流程與偽造 ----------
    rp = lambda body: S1.post(f"/api/v1/student/tasks/{tid}/materials/{vid}/video", json=body)
    r = rp({"intervals": [[0, 100]], "position": 100})
    rec("偽造", "一開始就回報看完 100 秒", r, {200})
    rec("偽造", "  → 不會直接完成", 200 if not r.json()["completed"] else 999, {200})
    rec("偽造", "回報負數區段", rp({"intervals": [[-50, -10]], "position": 0}), {200, 400, 422})
    rec("偽造", "回報超過影片長度", rp({"intervals": [[0, 99999]], "position": 99999}), {200, 400, 422})
    rec("偽造", "回報反向區段（結束<開始）", rp({"intervals": [[80, 20]], "position": 20}), {200, 400, 422})
    r = S1.post(f"/api/v1/student/tasks/{tid}/materials/{vid}/video", content=b'{"intervals":[[0,NaN]],"position":0}',
                headers={"content-type": "application/json"})
    rec("偽造", "回報 NaN", r, {200, 400, 422})
    rec("偽造", "回報 501 個區段", rp({"intervals": [[i, i + 0.1] for i in range(501)], "position": 0}), {422})
    rec("流程", "沒看完就上傳教學教材", S1.post(f"/api/v1/student/tasks/{tid}/handouts",
        files={"file": ("稿.pdf", pdf(), "application/pdf")}), {403, 409})
    rec("流程", "沒上傳就開始教學", S1.post(f"/api/v1/student/tasks/{tid}/sessions"), {403, 409})

    # 用直接改資料庫的方式完成影片，繼續測後面
    con = sqlite3.connect(DB)
    con.execute("insert or replace into material_progress(user_id,task_id,material_id,watched_segments,last_position_sec,completed_at) "
                "values(?,?,?,'[[0,100]]',100,datetime('now'))", (users["s001"], tid, vid))
    con.commit(); con.close()
    S1.get(f"/api/v1/materials/{doc}/preview", params={"task_id": tid})
    rec("上傳", "學生上傳 .mp3 當教學教材", S1.post(f"/api/v1/student/tasks/{tid}/handouts",
        files={"file": ("稿.mp3", b"ID3", "audio/mpeg")}), {400})
    rec("上傳", "學生上傳 0 bytes 教學教材", S1.post(f"/api/v1/student/tasks/{tid}/handouts",
        files={"file": ("稿.pdf", b"", "application/pdf")}), {400})
    rec("流程", "上傳正常教學教材", S1.post(f"/api/v1/student/tasks/{tid}/handouts",
        files={"file": ("稿.pdf", pdf(), "application/pdf")}), {201})
    a = S1.post(f"/api/v1/student/tasks/{tid}/sessions").json()["session_id"]
    b = S1.post(f"/api/v1/student/tasks/{tid}/sessions").json()["session_id"]
    rec("重複", "連按兩次開始教學 → 同一場", 200 if a == b else 999, {200})
    with cf.ThreadPoolExecutor(5) as ex:
        ids = list(ex.map(lambda _: C("s001").post(f"/api/v1/student/tasks/{tid}/sessions").json().get("session_id"), range(5)))
    rec("重複", "同時 5 個開始教學請求 → 只建一場", 200 if len(set(ids)) == 1 else 999, {200})
    sid = a
    rec("輸入", "送出空白講解", S1.post(f"/api/v1/student/sessions/{sid}/segments", data={"text": "   "}), {400})
    rec("輸入", "送出 3 萬字講解（會截斷）", S1.post(f"/api/v1/student/sessions/{sid}/segments", data={"text": "字" * 30000}), {200})
    rec("越權", "別的學生讀這場教學", S2.get(f"/api/v1/student/sessions/{sid}"), {403, 404})
    rec("越權", "別的學生在這場加講解", S2.post(f"/api/v1/student/sessions/{sid}/segments", data={"text": "x"}), {403, 404})
    rec("流程", "講解階段就送回答", S1.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": "x"}), {409})
    S1.post(f"/api/v1/student/sessions/{sid}/qa/start")
    rec("流程", "問答中再補講解", S1.post(f"/api/v1/student/sessions/{sid}/segments", data={"text": "x"}), {409})
    with cf.ThreadPoolExecutor(3) as ex:
        codes = list(ex.map(lambda i: C("s001").post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": f"同時{i}"}).status_code, range(3)))
    st = S1.get(f"/api/v1/student/sessions/{sid}").json()
    rec("重複", f"同時送 3 個回答 {codes} → 每題只記一個回答",
        200 if st["answered"] <= 2 and len(st["qa"]) == st["answered"] else 999, {200})
    while S1.get(f"/api/v1/student/sessions/{sid}").json()["phase"] == "qa":
        S1.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": "補答"})
    time.sleep(1)
    rec("重複", "評分後再送回答", S1.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": "x"}), {409})
    rv = {"items": [{"level_id": i, "score": 1} for i in range(1, 7)]}
    rec("越權", "別的老師評這場", T2.post(f"/api/v1/teacher/sessions/{sid}/review", json=rv), {403, 404})
    rec("評分", "人工評分只給 5 項", T.post(f"/api/v1/teacher/sessions/{sid}/review", json={"items": rv["items"][:5]}), {422})
    rec("評分", "人工評分層次重複", T.post(f"/api/v1/teacher/sessions/{sid}/review",
        json={"items": [{"level_id": 1, "score": 1}] * 6}), {400, 422})
    rec("評分", "人工評分分數 3", T.post(f"/api/v1/teacher/sessions/{sid}/review",
        json={"items": [{"level_id": i, "score": 3} for i in range(1, 7)]}), {422})
    with cf.ThreadPoolExecutor(2) as ex:
        codes = sorted(ex.map(lambda _: C("t001").post(f"/api/v1/teacher/sessions/{sid}/review", json=rv).status_code, range(2)))
    rec("重複", f"同時送出兩次人工評分 {codes} → 只成功一次", 200 if codes.count(200) == 1 else 999, {200})

    # ---------- E. 期限 ----------
    con = sqlite3.connect(DB)
    con.execute("update tasks set end_at = datetime('now','-1 minute') where task_id=?", (tid,))
    con.commit(); con.close()
    rec("期限", "結束後上傳教學教材", S1.post(f"/api/v1/student/tasks/{tid}/handouts",
        files={"file": ("稿.pdf", pdf(), "application/pdf")}), {403, 409})
    rec("期限", "結束後開始教學", S1.post(f"/api/v1/student/tasks/{tid}/sessions"), {403, 409})
    rec("期限", "結束後回報影片", rp({"intervals": [[0, 5]], "position": 5}), {403, 409})
    rec("期限", "結束後仍可看結果", S1.get(f"/api/v1/student/tasks/{tid}/results"), {200})

    # ---------- F. 伺服器錯誤紀錄 ----------
    log = (WORK / "logs" / "app.log").read_text(encoding="utf-8") if (WORK / "logs" / "app.log").exists() else ""
    rec("紀錄", "整個過程沒有未預期錯誤（500）", 200 if "未預期的錯誤" not in log else 999, {200})
finally:
    server.terminate()

fails = [r for r in rows if not r[3]]
print(f"\n{len(rows) - len(fails)}/{len(rows)} 通過")
for g, n, c, _, d in fails:
    print(f"  FAIL [{g}] {n} → {c} {d}")
