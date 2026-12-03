"""AI 評分沒完成時的恢復機制。

評分 AI 在背景執行；如果失敗或伺服器重啟，資料會停在「評分中」。
- 伺服器啟動時：把還沒評完的項目重新送給評分 AI。
- 等候超過 AI_TIMEOUT_MIN：畫面提示，老師可以按「重新送出評分」。
- 暫時性失敗（EvaluatorTemporaryError：太頻繁、服務忙、連不上）：依 AI_RETRY_DELAYS 自動再送。
- 最近一次失敗的原因記在記憶體（last_error），老師的任務頁用來顯示「評分依據產生失敗」等狀態；成功後清除。
"""
import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import container
from app.config import get_settings
from app.db import SessionLocal, utcnow
from app.domain import SessionStatus, TaskStatus
from app.models import Handout, HandoutEvaluation, Task, TaskCriteria, TeachingEvaluation, TeachingSession
from app.ports.evaluator import EvaluatorTemporaryError

log = logging.getLogger(__name__)


def is_overdue(since: datetime | None) -> bool:
    return since is not None and utcnow() - since > timedelta(minutes=get_settings().ai_timeout_min)


def pending(db: Session) -> dict[str, list[int]]:
    """還沒有評分結果的項目。"""
    sessions = db.scalars(
        select(TeachingSession.session_id)
        .outerjoin(TeachingEvaluation, TeachingEvaluation.session_id == TeachingSession.session_id)
        .where(TeachingSession.session_status == SessionStatus.QA_DONE, TeachingEvaluation.eval_id.is_(None))).all()
    hs = db.scalars(
        select(Handout.handout_id)
        .outerjoin(HandoutEvaluation, HandoutEvaluation.handout_id == Handout.handout_id)
        .where(HandoutEvaluation.handout_id.is_(None))).all()
    tasks = db.scalars(
        select(Task.task_id).outerjoin(TaskCriteria, TaskCriteria.task_id == Task.task_id)
        .where(Task.task_status != TaskStatus.DRAFT, TaskCriteria.task_id.is_(None))).all()
    return {"sessions": list(sessions), "handouts": list(hs), "tasks": list(tasks)}


# (種類, 編號) → (時間, 原因, 還會不會自動重試)
_errors: dict[tuple[str, int], tuple[datetime, str, bool]] = {}


def last_error(kind: str, item_id: int) -> dict | None:
    e = _errors.get((kind, item_id))
    if not e:
        return None
    from app.schemas import iso
    return {"at": iso(e[0]), "message": e[1], "retrying": e[2]}


def clear_error(kind: str, item_id: int) -> None:
    _errors.pop((kind, item_id), None)


def _delays() -> list[float]:
    raw = get_settings().ai_retry_delays
    return [float(x) for x in raw.split(",") if x.strip()]


def _run(kind: str, fn, item_id: int, attempt: int = 0) -> None:
    try:
        fn(item_id)
    except EvaluatorTemporaryError as e:
        delays = _delays()
        if attempt < len(delays):
            wait = delays[attempt]
            _errors[(kind, item_id)] = (utcnow(), str(e)[:300], True)
            log.warning("評分 AI 暫時失敗：%s %s（%s）；%.0f 秒後第 %d 次重送", kind, item_id, e, wait, attempt + 1)
            t = threading.Timer(wait, _run, (kind, fn, item_id, attempt + 1))
            t.daemon = True
            t.start()
        else:
            _errors[(kind, item_id)] = (utcnow(), str(e)[:300], False)
            log.error("評分 AI 重送 %d 次仍失敗：%s %s（%s）", attempt, kind, item_id, e)
    except Exception as e:
        _errors[(kind, item_id)] = (utcnow(), str(e)[:300], False)
        log.exception("評分 AI 處理失敗：%s %s", kind, item_id)
    else:
        _errors.pop((kind, item_id), None)


def resubmit_all() -> dict[str, list[int]]:
    """伺服器啟動時呼叫：在背景重新送出所有未完成的評分。"""
    with SessionLocal() as db:
        todo = pending(db)
    if not any(todo.values()):
        return todo
    log.warning("重新送出未完成的評分：%s", todo)
    ev = container.evaluator()

    def work():
        for tid in todo["tasks"]:
            _run("task_criteria", ev.build_task_criteria, tid)
        for hid in todo["handouts"]:
            _run("handout", ev.evaluate_handout, hid)
        for sid in todo["sessions"]:
            _run("session", ev.evaluate_session, sid)

    threading.Thread(target=work, name="ai-resubmit", daemon=True).start()
    return todo


def criteria_state(db: Session, task: Task) -> dict:
    """老師任務頁：評分依據的狀態（只看，不能修改）。
    draft 草稿｜pending 產生中｜retrying 暫時失敗、稍後自動再試｜failed 失敗｜overdue 太久沒結果｜ready 已完成"""
    from app.domain import BLOOM_LEVELS
    rows = db.scalars(select(TaskCriteria).where(TaskCriteria.task_id == task.task_id)
                      .order_by(TaskCriteria.level_id)).all()
    items = [{"level_id": c.level_id, "level_name": BLOOM_LEVELS.get(c.level_id, ""), "content": c.criteria_content}
             for c in rows]
    err = last_error("task_criteria", task.task_id)
    if task.task_status == TaskStatus.DRAFT:
        status = "draft"
    elif items:
        status = "ready"
    elif err:
        status = "retrying" if err["retrying"] else "failed"
    elif is_overdue(task.published_at):
        status = "overdue"
    else:
        status = "pending"
    return {"status": status, "items": items, "error": err}


def safe(kind: str, fn):
    """包裝給 BackgroundTasks 用：失敗時寫入錯誤紀錄，而不是默默消失。"""
    def runner(item_id: int):
        _run(kind, fn, item_id)
    return runner
