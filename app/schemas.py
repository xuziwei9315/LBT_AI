"""共用的輸出工具。API 一律回傳 dict，時間用 iso() 轉成帶 Z 的 UTC 字串。"""
from datetime import datetime, timezone

from app.domain import MAX_SCORE


def iso(dt: datetime | None) -> str | None:
    """資料庫存不帶時區的 UTC；輸出時補上 Z，前端用 new Date() 轉成當地時間。"""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def display_score(raw: int | None) -> float | None:
    """資料庫 0/1/2 → 畫面 0/0.5/1（API 回傳原始值，畫面與匯出才換算）。"""
    return None if raw is None else raw / MAX_SCORE
