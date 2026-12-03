"""教學教材（學生自製）：上傳新版本、擷取文字、讀取評分 AI 的結果。

重新上傳不覆蓋舊檔：每次新增一筆、版本號 +1，舊版本與它的評分都保留（09 的 13-22）。
"""
from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import container
from app.config import get_settings
from app.db import utcnow
from app.domain import BLOOM_LEVELS, HANDOUT_EXTS
from app.errors import ApiError, not_found
from app.fileutil import extract_text, find_soffice, safe_filename, title_from_filename
from app.models import Handout, HandoutEvalItem, HandoutEvaluation, Task
from app.modules import recovery
from app.schemas import iso

PREVIEW_CHARS = 20000


def latest(db: Session, user_id: int, task_id: int) -> Handout | None:
    return db.scalar(select(Handout).where(Handout.user_id == user_id, Handout.task_id == task_id)
                     .order_by(Handout.version.desc()).limit(1))


def evaluation(db: Session, handout_id: int) -> dict | None:
    """評分 AI 的結果；尚未評完回傳 None。"""
    ev = db.get(HandoutEvaluation, handout_id)
    if ev is None:
        return None
    items = db.scalars(select(HandoutEvalItem).where(HandoutEvalItem.handout_id == handout_id)
                       .order_by(HandoutEvalItem.level_id)).all()
    return {
        "evaluated_at": iso(ev.handout_evaluated_at),
        "items": [{"level_id": i.level_id, "level_name": BLOOM_LEVELS[i.level_id],
                   "score": i.handout_score, "comment": i.handout_comment} for i in items],
        "total": sum(i.handout_score for i in items),
        "max_total": 2 * len(items),
    }


def to_dict(db: Session, h: Handout, with_eval: bool) -> dict:
    d = {
        "handout_id": h.handout_id,
        "title": h.handout_title,
        "type": h.handout_type,
        "version": h.version,
        "filename": h.handout_file_url.rsplit("/", 1)[-1],
        "uploaded_at": iso(h.handout_uploaded_at),
        "text_extracted": bool(h.extracted_text),
    }
    if with_eval:
        d["evaluation"] = evaluation(db, h.handout_id)
        d["evaluation_overdue"] = d["evaluation"] is None and recovery.is_overdue(h.handout_uploaded_at)
    return d


def list_versions(db: Session, user_id: int, task_id: int, with_eval: bool) -> list[dict]:
    rows = db.scalars(select(Handout).where(Handout.user_id == user_id, Handout.task_id == task_id)
                      .order_by(Handout.version.desc()))
    return [to_dict(db, h, with_eval) for h in rows]


def upload(db: Session, user_id: int, task: Task, file: UploadFile, title: str | None) -> Handout:
    name = file.filename or ""
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    htype = HANDOUT_EXTS.get(ext)
    if htype is None:
        raise ApiError(400, "BAD_FORMAT", "只接受 PDF、PPT／PPTX、Word（DOC／DOCX）")
    settings = get_settings()
    version = (db.scalar(select(func.max(Handout.version)).where(
        Handout.user_id == user_id, Handout.task_id == task.task_id)) or 0) + 1
    key = f"handouts/{user_id}/{task.task_id}/v{version}_{safe_filename(name, 'handout' + ext)}"
    storage = container.storage()
    try:
        size = storage.save_stream(key, file.file, settings.max_document_mb * 1024 * 1024)
    except ValueError:
        raise ApiError(413, "TOO_LARGE", f"檔案超過 {settings.max_document_mb} MB")
    if size == 0:
        storage.delete(key)
        raise ApiError(400, "EMPTY_FILE", "檔案是空的，請重新選擇檔案")

    h = Handout(user_id=user_id, task_id=task.task_id, version=version, handout_type=htype,
                handout_title=(title or "").strip()[:100] or title_from_filename(name),
                handout_file_url=key, handout_uploaded_at=utcnow(),
                extracted_text=extract_text(storage.local_path(key), find_soffice(settings.soffice_path)))
    db.add(h)
    db.commit()
    return h


def get_for_student(db: Session, user_id: int, handout_id: int) -> Handout:
    h = db.get(Handout, handout_id)
    if h is None or h.user_id != user_id:
        raise not_found("教學教材")
    return h


def get_for_teacher(db: Session, teacher_id: int, handout_id: int) -> Handout:
    h = db.get(Handout, handout_id)
    if h is None:
        raise not_found("教學教材")
    task = db.get(Task, h.task_id)
    if task is None or task.user_id != teacher_id:
        raise not_found("教學教材")
    return h


def text_preview(h: Handout) -> str | None:
    if not h.extracted_text:
        return None
    t = h.extracted_text
    return t if len(t) <= PREVIEW_CHARS else t[:PREVIEW_CHARS] + "\n……（以下省略）"
