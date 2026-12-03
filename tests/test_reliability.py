"""卡住時的恢復、全班評分、教材改名、錯誤紀錄。"""
from datetime import timedelta

from tests.test_flow import _setup_task


def _finish_teaching(as_user, tid, vid, did, answers=3):
    from app.modules.progress import service as progress
    c = as_user("s001")
    for a, b in [(0, 40), (40, 80), (80, 100)]:
        progress._last_report.clear()
        c.post(f"/api/v1/student/tasks/{tid}/materials/{vid}/video", json={"intervals": [[a, b]], "position": b})
    c.get(f"/api/v1/materials/{did}/preview", params={"task_id": tid})
    c.post(f"/api/v1/student/tasks/{tid}/handouts", files={"file": ("稿.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
    sid = c.post(f"/api/v1/student/tasks/{tid}/sessions").json()["session_id"]
    c.post(f"/api/v1/student/sessions/{sid}/segments", data={"text": "講解內容"})
    c.post(f"/api/v1/student/sessions/{sid}/qa/start")
    for i in range(answers):
        c.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": f"回答{i}"})
    return sid


def test_stuck_evaluation_is_detected_and_retried(as_user, users, monkeypatch):
    from app import container
    from app.db import SessionLocal, utcnow
    from app.models import TeachingSession
    from app.modules import recovery

    tid, vid, did = _setup_task(as_user, users)
    # 評分 AI 故障：問答結束後評分失敗
    broken = container.evaluator()
    monkeypatch.setattr(type(broken), "evaluate_session", lambda self, sid: (_ for _ in ()).throw(RuntimeError("AI down")))
    sid = _finish_teaching(as_user, tid, vid, did, answers=2)
    s = as_user("s001").get(f"/api/v1/student/sessions/{sid}").json()
    assert s["phase"] == "evaluating" and not s["evaluation_overdue"]

    with SessionLocal() as db:
        assert sid in recovery.pending(db)["sessions"]
        db.get(TeachingSession, sid).ended_at = utcnow() - timedelta(minutes=30)
        db.commit()
    assert as_user("s001").get(f"/api/v1/student/sessions/{sid}").json()["evaluation_overdue"]
    rows = as_user("t001").get(f"/api/v1/teacher/tasks/{tid}/students").json()["students"]
    assert next(r for r in rows if r["account"].lower() == "s001")["latest_overdue"]
    assert as_user("t001").get(f"/api/v1/teacher/sessions/{sid}").json()["evaluation_overdue"]

    # 評分 AI 修好後，老師重新送出
    monkeypatch.undo()
    r = as_user("t001").post(f"/api/v1/teacher/sessions/{sid}/retry-evaluation")
    assert r.status_code == 200
    assert as_user("s001").get(f"/api/v1/student/sessions/{sid}").json()["phase"] == "done"
    assert as_user("t001").post(f"/api/v1/teacher/sessions/{sid}/retry-evaluation").status_code == 409


def test_resubmit_on_startup(as_user, users):
    from app.db import SessionLocal
    from app.models import TaskCriteria
    from app.modules import recovery

    tid, *_ = _setup_task(as_user, users)
    with SessionLocal() as db:
        db.query(TaskCriteria).filter(TaskCriteria.task_id == tid).delete()
        db.commit()
        assert tid in recovery.pending(db)["tasks"]
    todo = recovery.resubmit_all()
    assert tid in todo["tasks"]
    import time
    for _ in range(50):
        with SessionLocal() as db:
            if tid not in recovery.pending(db)["tasks"]:
                break
        time.sleep(0.05)
    else:
        raise AssertionError("沒有重新建立評分依據")


def test_idle_session_flag(as_user, users):
    import json

    from app.db import SessionLocal
    from app.models import Transcript

    tid, vid, did = _setup_task(as_user, users)
    sid = _finish_teaching(as_user, tid, vid, did, answers=0)       # 停在問答中
    with SessionLocal() as db:
        tr = db.query(Transcript).filter(Transcript.session_id == sid).one()
        segs = json.loads(tr.segments)
        segs[-1]["created_at"] = "2020-01-01T00:00:00Z"
        tr.segments = json.dumps(segs)
        db.commit()
    hist = as_user("t001").get(f"/api/v1/teacher/tasks/{tid}/students/{users['s001']}").json()["sessions"]
    assert hist[0]["phase"] == "qa" and hist[0]["idle"]


def test_class_scores_hide_unreviewed_ai(as_user, users):
    tid, vid, did = _setup_task(as_user, users, students=("s001", "s002"))
    sid = _finish_teaching(as_user, tid, vid, did)
    c = as_user("t001")
    data = c.get(f"/api/v1/teacher/tasks/{tid}/scores").json()
    assert data["reviewed_count"] == 0 and all(r["session_id"] is None for r in data["students"])
    c.post(f"/api/v1/teacher/sessions/{sid}/review", json={"items": [{"level_id": i, "score": 2} for i in range(1, 7)]})
    data = c.get(f"/api/v1/teacher/tasks/{tid}/scores").json()
    row = next(r for r in data["students"] if r["account"].lower() == "s001")
    assert row["teacher_total"] == 12 and len(row["levels"]) == 6 and row["ai_total"] is not None
    assert data["average"]["teacher_total"] == 12
    assert next(r for r in data["students"] if r["account"].lower() == "s002")["session_id"] is None


def test_rename_material(as_user, users):
    _, vid, _ = _setup_task(as_user, users)
    c = as_user("t001")
    assert c.patch(f"/api/v1/teacher/materials/{vid}", json={"title": "新名稱"}).json()["title"] == "新名稱"
    assert c.patch(f"/api/v1/teacher/materials/{vid}", json={"title": ""}).status_code == 422
    assert as_user("t001").patch("/api/v1/teacher/materials/99999", json={"title": "x"}).status_code == 404


def test_unexpected_error_is_logged(client, as_user, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import app
    from app.modules.tasks import service as tasks

    monkeypatch.setattr(tasks, "list_for_teacher", lambda db, tid: 1 / 0)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.cookies.set("mock_user", "1")
        r = c.get("/api/v1/teacher/tasks")
    assert r.status_code == 500 and r.json()["detail"]["code"] == "SERVER_ERROR"
    import logging
    for h in logging.getLogger().handlers:
        h.flush()
    log = (get_settings().log_dir / "app.log").read_text(encoding="utf-8")
    assert "ZeroDivisionError" in log and "/api/v1/teacher/tasks" in log


def test_listener_failure_can_be_retried(as_user, users, monkeypatch):
    """聽眾 AI 出題失敗：回 502（不是 500），回答已保存，學生可以按「重新出題」接續。"""
    from app import container
    from tests.test_flow import _setup_task

    tid, vid, did = _setup_task(as_user, users)
    sid = _finish_teaching(as_user, tid, vid, did, answers=0)   # 已開始問答，第 1 題已出
    c = as_user("s001")
    real = container.listener()

    class Down:
        def next_question(self, ctx):
            raise RuntimeError("listener down")

    monkeypatch.setattr(container, "listener", lambda: Down())
    r = c.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": "我的回答"})
    assert r.status_code == 502 and r.json()["detail"]["code"] == "LISTENER_FAILED"
    s = c.get(f"/api/v1/student/sessions/{sid}").json()
    assert s["phase"] == "qa" and s["answered"] == 1 and s["pending_question"] is None
    assert c.post(f"/api/v1/student/sessions/{sid}/qa/next").status_code == 502   # 還沒恢復

    monkeypatch.setattr(container, "listener", lambda: real)
    s = c.post(f"/api/v1/student/sessions/{sid}/qa/next").json()
    assert s["pending_question"] is not None and s["answered"] == 1
    assert c.post(f"/api/v1/student/sessions/{sid}/qa/next").json()["detail"]["code"] == "HAS_QUESTION"


def test_integrity_error_returns_409(client):
    """同時寫入衝突（資料庫唯一限制）回 409，不是 500。"""
    from fastapi import APIRouter
    from sqlalchemy.exc import IntegrityError

    from app.main import app
    r = APIRouter()

    @r.get("/__test_conflict")
    def boom():
        raise IntegrityError("insert", {}, Exception("UNIQUE constraint failed"))

    app.include_router(r)
    res = client.get("/__test_conflict")
    assert res.status_code == 409 and res.json()["detail"]["code"] == "CONFLICT"
