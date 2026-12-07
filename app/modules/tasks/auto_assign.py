"""新建立的學生帳號自動加入老師勾選的任務（2026-11-30）。

受試者在登入頁自己建帳號（或管理者在 /admin 建學生帳號）時，系統把他加進老師在任務頁勾了
「新建立的學生帳號自動加入」的任務，老師不用一個一個指派。

勾了哪些任務存在儲存空間 settings/auto_assign_tasks.json（不進資料庫：ER 沒有這個欄位，Supabase 的結構不改）。
指派本身照常寫進 task_assignments。已結束的任務不派；刪除任務時一起移除設定。
"""
import json
import logging
import threading

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.domain import TaskStatus
from app.models import Task, TaskAssignment

log = logging.getLogger(__name__)
_KEY = "settings/auto_assign_tasks.json"
_lock = threading.Lock()


def _path():
    from app import container          # 放在函式內，避免載入順序的循環
    return container.storage().local_path(_KEY)


def task_ids() -> set[int]:
    path = _path()
    if not path.is_file():
        return set()
    try:
        return {int(x) for x in json.loads(path.read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        log.warning("讀不到自動加入任務的設定（%s），當作沒有設定", path)
        return set()


def _save(ids: set[int]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(ids)), encoding="utf-8")
    from app import container
    container.storage().sync(_KEY)


def is_on(task_id: int) -> bool:
    return task_id in task_ids()


def set_on(task_id: int, on: bool) -> None:
    with _lock:
        ids = task_ids()
        (ids.add if on else ids.discard)(task_id)
        _save(ids)


def assign_new_student(db: Session, user_id: int) -> list[int]:
    """把剛建立的學生加進勾選的任務（已結束、不存在的跳過；已經在名單裡的不重複加）。回傳加入的任務編號。"""
    added = []
    ids = task_ids()
    if not ids:
        return added
    have = set(db.scalars(select(TaskAssignment.task_id).where(TaskAssignment.user_id == user_id)))
    now = utcnow()
    for tid in sorted(ids):
        t = db.get(Task, tid)
        if t is None or tid in have or t.task_status == TaskStatus.ENDED or (
                t.task_status == TaskStatus.PUBLISHED and now >= t.end_at):
            continue
        db.add(TaskAssignment(task_id=tid, user_id=user_id, assigned_at=now))
        added.append(tid)
    if added:
        db.commit()
        log.info("新學生 %s 自動加入任務 %s", user_id, added)
    return added
