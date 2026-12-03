"""評分 AI 的失敗處理（不論接哪一個評分 AI 都適用）：暫時失敗自動再送、老師看得到評分依據的狀態並可重新產生。"""
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import make_pdf


class NoEvaluator:
    """讓發布任務時不自動產生評分依據，由測試控制。"""
    def build_task_criteria(self, _): pass
    def evaluate_handout(self, _): pass
    def evaluate_session(self, _): pass


@pytest.fixture
def no_auto_eval(monkeypatch):
    from app import container
    monkeypatch.setattr(container, "evaluator", lambda: NoEvaluator())


def _task(as_user, users):
    c = as_user("t001")
    doc = c.post("/api/v1/teacher/materials", files={"file": ("講義.pdf", make_pdf(), "application/pdf")}).json()
    now = datetime.now(timezone.utc)
    tid = c.post("/api/v1/teacher/tasks", json={
        "title": "評分依據測試", "start_at": (now - timedelta(hours=1)).isoformat(),
        "end_at": (now + timedelta(days=3)).isoformat(), "shallow_count": 1, "medium_count": 0, "deep_count": 0,
        "material_ids": [doc["material_id"]], "student_ids": [users["s001"]]}).json()["task_id"]
    assert c.post(f"/api/v1/teacher/tasks/{tid}/publish").status_code == 200
    return tid


def test_retry_and_teacher_status(as_user, users, no_auto_eval, monkeypatch):
    """暫時失敗會自動再送；永久失敗老師看得到原因並可重新產生；產生好之後不能重做。"""
    from app.config import get_settings
    from app.db import SessionLocal
    from app.modules import recovery
    from app.modules.integration import service as integration
    from app.ports import EvaluatorTemporaryError
    monkeypatch.setattr(get_settings(), "ai_retry_delays", "0,0")
    tid = _task(as_user, users)
    t = as_user("t001")
    assert t.get(f"/api/v1/teacher/tasks/{tid}/criteria").json()["status"] == "pending"

    calls = []
    done = threading.Event()

    def flaky(task_id):
        calls.append(task_id)
        if len(calls) < 2:
            raise EvaluatorTemporaryError("太頻繁（429）")
        done.set()
    recovery.safe("task_criteria", flaky)(tid)
    assert done.wait(5) and len(calls) == 2
    time.sleep(0.1)
    assert recovery.last_error("task_criteria", tid) is None     # 成功後清除

    def broken(_):
        raise RuntimeError("影片讀不到")
    recovery.safe("task_criteria", broken)(tid)
    st = t.get(f"/api/v1/teacher/tasks/{tid}/criteria").json()
    assert st["status"] == "failed" and "影片讀不到" in st["error"]["message"]
    r = t.post(f"/api/v1/teacher/tasks/{tid}/criteria/retry")
    assert r.status_code == 200 and r.json()["status"] == "pending"

    with SessionLocal() as db:
        integration.save_criteria(db, tid, [{"level_id": i, "content": f"依據{i}"} for i in range(1, 7)])
    st = t.get(f"/api/v1/teacher/tasks/{tid}/criteria").json()
    assert st["status"] == "ready" and st["items"][0]["content"] == "依據1"
    assert t.post(f"/api/v1/teacher/tasks/{tid}/criteria/retry").status_code == 409   # 已完成不能重做


def test_retry_gives_up(as_user, users, no_auto_eval, monkeypatch):
    """重試次數用完仍失敗：狀態變成失敗，不再自動重送。"""
    from app.config import get_settings
    from app.modules import recovery
    from app.ports import EvaluatorTemporaryError
    monkeypatch.setattr(get_settings(), "ai_retry_delays", "0")
    tid = _task(as_user, users)
    calls = []

    def always(_):
        calls.append(1)
        raise EvaluatorTemporaryError("服務忙（503）")
    recovery.safe("task_criteria", always)(tid)
    for _ in range(50):
        if len(calls) >= 2 and not (recovery.last_error("task_criteria", tid) or {}).get("retrying", True):
            break
        time.sleep(0.05)
    assert len(calls) == 2
    st = as_user("t001").get(f"/api/v1/teacher/tasks/{tid}/criteria").json()
    assert st["status"] == "failed" and "503" in st["error"]["message"]


def test_material_pdf_limit(as_user, monkeypatch):
    """學習教材 PDF 上限（預設 50 MB）。"""
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "max_material_pdf_mb", 1)
    big = make_pdf() + b"%" + b"0" * (1024 * 1024 + 10)
    r = as_user("t001").post("/api/v1/teacher/materials", files={"file": ("大.pdf", big, "application/pdf")})
    assert r.status_code == 413 and "1 MB" in r.json()["detail"]["message"]
