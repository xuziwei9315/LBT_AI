"""學習教材完成度與解鎖判斷。是否完成一律由後端判斷，前端只負責回報。

規則（09 的 13-7、4-7）：
- 影片：實際播放過的秒數 ≥ 影片長度 × 80%。可以拖曳，但跳過的部分不算；最快 2 倍速。
- 文件：學生在系統內開啟或下載過，就算完成。
- 任務內所有學習教材都完成，才解鎖 AI 教學。
"""
import json
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import utcnow
from app.errors import ApiError
from app.models import Material, MaterialProgress, Task
from app.modules.materials import service as materials
from app.modules.tasks import service as tasks
from app.schemas import iso

GAP_TOLERANCE_SEC = 1.0
SLACK_SEC = 10.0              # 網路延遲、回報時間誤差的寬容
FIRST_REPORT_BUDGET_SEC = 40.0

# (學生, 任務, 教材) → 上次回報時間。用來檢查「回報的觀看秒數」不可能多於實際經過的時間。
# 放在記憶體即可：伺服器重啟後第一次回報改用固定額度。
_last_report: dict[tuple[int, int, int], float] = {}


# ---------- 純計算 ----------

def merge_intervals(intervals: list[list[float]], tolerance: float = GAP_TOLERANCE_SEC) -> list[list[float]]:
    """[[0,100],[99.5,200],[300,350]] → [[0,200],[300,350]]"""
    out: list[list[float]] = []
    for s, e in sorted([float(a), float(b)] for a, b in intervals):
        if out and s <= out[-1][1] + tolerance:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def covered(merged: list[list[float]]) -> float:
    return sum(e - s for s, e in merged)


def watched_until(merged: list[list[float]]) -> float:
    """從 0 秒開始連續看到哪裡。"""
    if merged and merged[0][0] <= GAP_TOLERANCE_SEC:
        return merged[0][1]
    return 0.0


def trim_to_budget(old: list[list[float]], new: list[list[float]], budget: float) -> list[list[float]]:
    """依序加入新區段，新增的觀看秒數超過 budget 時截斷。"""
    merged = [list(x) for x in old]
    base = covered(merged)
    for s, e in new:
        candidate = merge_intervals(merged + [[s, e]])
        gain = covered(candidate) - base
        if gain <= budget:
            merged = candidate
            continue
        # 只接受前段，讓新增秒數剛好等於 budget
        lo, hi = s, e
        for _ in range(30):
            mid = (lo + hi) / 2
            if covered(merge_intervals(merged + [[s, mid]])) - base <= budget:
                lo = mid
            else:
                hi = mid
        if lo > s:
            merged = merge_intervals(merged + [[s, lo]])
        break
    return merged


# ---------- 資料庫 ----------

def _get(db: Session, user_id: int, task_id: int, material_id: int) -> MaterialProgress | None:
    return db.get(MaterialProgress, (user_id, task_id, material_id))


def _segments(p: MaterialProgress | None) -> list[list[float]]:
    return json.loads(p.watched_segments) if p and p.watched_segments else []


def state(p: MaterialProgress | None, m: Material) -> dict:
    if materials.is_video(m):
        segs = _segments(p)
        ratio = min(covered(segs) / m.duration_sec, 1.0) if m.duration_sec else 0.0
        return {
            "material_id": m.material_id,
            "ratio": round(ratio, 4),
            "watched_sec": round(covered(segs), 1),
            "watched_until": round(watched_until(segs), 1),
            "segments": [[round(a, 1), round(b, 1)] for a, b in segs],   # 畫在進度條上
            "last_position_sec": (p.last_position_sec if p else 0) or 0,
            "completed": bool(p and p.completed_at),
            "completed_at": iso(p.completed_at) if p else None,
        }
    return {
        "material_id": m.material_id,
        "ratio": 1.0 if p and p.completed_at else 0.0,
        "completed": bool(p and p.completed_at),
        "completed_at": iso(p.completed_at) if p else None,
    }


def record_video(db: Session, user_id: int, task: Task, m: Material,
                 intervals: list[list[float]], position: float) -> dict:
    if not materials.is_video(m) or not m.duration_sec:
        raise ApiError(400, "NOT_VIDEO", "這份教材不是影片")
    settings = get_settings()
    duration = float(m.duration_sec)
    clean = []
    for s, e in intervals:
        s, e = max(0.0, float(s)), min(duration, float(e))
        if e > s:
            clean.append([s, e])

    key = (user_id, task.task_id, m.material_id)
    now = time.monotonic()
    last = _last_report.get(key)
    budget = FIRST_REPORT_BUDGET_SEC if last is None else (now - last) * settings.max_playback_rate + SLACK_SEC
    _last_report[key] = now

    p = _get(db, user_id, task.task_id, m.material_id)
    if p is None:
        p = MaterialProgress(user_id=user_id, task_id=task.task_id, material_id=m.material_id)
        db.add(p)
    segs = trim_to_budget(merge_intervals(_segments(p)), merge_intervals(clean), budget)
    p.watched_segments = json.dumps([[round(s, 2), round(e, 2)] for s, e in segs])
    p.last_position_sec = int(max(0.0, min(float(position), duration)))
    if p.completed_at is None and covered(segs) >= duration * settings.video_complete_ratio:
        p.completed_at = utcnow()
    db.commit()
    return state(p, m)


def mark_opened(db: Session, user_id: int, task_id: int, m: Material) -> None:
    """文件：開啟或下載即完成。"""
    if materials.is_video(m):
        return
    p = _get(db, user_id, task_id, m.material_id)
    if p is None:
        p = MaterialProgress(user_id=user_id, task_id=task_id, material_id=m.material_id)
        db.add(p)
    if p.completed_at is None:
        p.completed_at = utcnow()
    db.commit()


def material_states(db: Session, user_id: int, task_id: int) -> list[dict]:
    progress = {p.material_id: p for p in db.scalars(select(MaterialProgress).where(
        MaterialProgress.user_id == user_id, MaterialProgress.task_id == task_id))}
    out = []
    for m in tasks.task_materials(db, task_id):
        d = materials.to_dict(m)
        d["progress"] = state(progress.get(m.material_id), m)
        out.append(d)
    return out


def is_unlocked(db: Session, user_id: int, task_id: int) -> bool:
    ids = tasks.material_ids(db, task_id)
    if not ids:
        return False
    done = db.scalars(select(MaterialProgress.material_id).where(
        MaterialProgress.user_id == user_id, MaterialProgress.task_id == task_id,
        MaterialProgress.completed_at.is_not(None))).all()
    return set(ids) <= set(done)


def ensure_unlocked(db: Session, user_id: int, task_id: int) -> None:
    if not is_unlocked(db, user_id, task_id):
        raise ApiError(403, "LOCKED", "請先完成所有學習教材")
