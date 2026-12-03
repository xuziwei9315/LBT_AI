"""學習教材（老師提供）：YouTube 影片連結、PDF 檔案。

2026-11-22 決議：學習教材只有 YouTube 連結與 PDF（取代原本的 MP4／PPT／Word 上傳）。
原因：影片檔多時伺服器的儲存與頻寬扛不住；改成連結後影片由 YouTube 直接傳給學生的瀏覽器，不經過本系統。
資料庫照 ER 不變：
- YouTube：material_type＝「影片」，material_file_url＝https://www.youtube.com/watch?v=代碼，duration_sec＝影片長度
- PDF：material_type＝「pdf」，material_file_url＝儲存空間的相對路徑
"""
import logging
from datetime import datetime, timedelta

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import container
from app.config import get_settings
from app.db import utcnow
from app.domain import MATERIAL_EXTS, MaterialType
from app.errors import ApiError, not_found
from app.fileutil import safe_filename, title_from_filename
from app.models import Material, TaskMaterial
from app.modules.materials import ai_notes, youtube
from app.schemas import iso

log = logging.getLogger(__name__)

MAX_VIDEO_SEC = 12 * 3600      # 防呆：超過 12 小時大概是直播或讀錯


def is_video(m: Material) -> bool:
    return m.material_type == MaterialType.VIDEO


def youtube_id(m: Material) -> str | None:
    return youtube.video_id_of(m.material_file_url) if is_video(m) else None


def preview_key(m: Material) -> str | None:
    """可在瀏覽器內顯示的 PDF。"""
    return m.material_file_url if m.material_type == MaterialType.PDF else None


# ---------- 學生回報「影片無法播放」 ----------
# 放在記憶體：只是提醒老師去檢查，不需要永久保存（伺服器重啟就清掉；不動資料庫）。
_problems: dict[int, tuple[datetime, str]] = {}
PROBLEM_KEEP = timedelta(days=7)


def report_problem(m: Material, reason: str) -> None:
    _problems[m.material_id] = (utcnow(), reason[:200])
    log.warning("學生回報影片無法播放：教材 %s（%s）原因：%s", m.material_id, m.material_file_url, reason)


def _problem(m: Material) -> dict | None:
    p = _problems.get(m.material_id)
    if not p or utcnow() - p[0] > PROBLEM_KEEP:
        return None
    return {"reason": p[1], "reported_at": iso(p[0])}


def to_dict(m: Material, used_in: int | None = None) -> dict:
    vid = youtube_id(m)
    d = {
        "material_id": m.material_id,
        "title": m.material_title,
        "type": m.material_type,
        "is_video": is_video(m),
        "youtube_id": vid,
        "youtube_url": youtube.watch_url(vid) if vid else None,
        "duration_sec": m.duration_sec,
        "preview_available": preview_key(m) is not None,
        "filename": youtube.watch_url(vid) if vid else m.material_file_url.rsplit("/", 1)[-1],
        "uploaded_at": iso(m.material_uploaded_at),
    }
    if used_in is not None:
        d["used_in_tasks"] = used_in
        d["problem"] = _problem(m) if is_video(m) else None
        d["ai_read"] = ai_notes.status(m)          # 評分 AI 讀影片的狀態（None＝不需要，例如 mock）
    return d


def list_for_teacher(db: Session, teacher_id: int) -> list[dict]:
    usage = dict(db.execute(
        select(TaskMaterial.material_id, func.count()).group_by(TaskMaterial.material_id)).all())
    rows = db.scalars(select(Material).where(Material.user_id == teacher_id)
                      .order_by(Material.material_uploaded_at.desc()))
    return [to_dict(m, usage.get(m.material_id, 0)) for m in rows]


def get_owned(db: Session, teacher_id: int, material_id: int) -> Material:
    m = db.get(Material, material_id)
    if m is None or m.user_id != teacher_id:
        raise not_found("學習教材")
    return m


# ---------- PDF ----------

def upload(db: Session, teacher_id: int, file: UploadFile, title: str | None) -> Material:
    settings = get_settings()
    name = file.filename or ""
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if MATERIAL_EXTS.get(ext) != MaterialType.PDF:
        msg = "影片請改用「YouTube 連結」新增" if ext in (".mp4", ".mov", ".avi", ".mkv", ".webm") else \
            "只接受 PDF。PPT／Word 請先另存成 PDF 再上傳"
        raise ApiError(400, "BAD_FORMAT", msg)
    limit_mb = settings.max_material_pdf_mb

    m = Material(user_id=teacher_id, material_title=(title or "").strip()[:100] or title_from_filename(name),
                 material_type=MaterialType.PDF, material_file_url="", material_uploaded_at=utcnow())
    db.add(m)
    db.flush()                                   # 取得 material_id 作為資料夾名稱
    key = f"materials/{m.material_id}/{safe_filename(name, 'material.pdf')}"
    storage = container.storage()
    try:
        size = storage.save_stream(key, file.file, limit_mb * 1024 * 1024)
    except ValueError:
        db.rollback()
        raise ApiError(413, "TOO_LARGE", f"檔案超過 {limit_mb} MB")
    if size == 0:
        storage.delete(key)
        db.rollback()
        raise ApiError(400, "EMPTY_FILE", "檔案是空的，請重新選擇檔案")
    with open(storage.local_path(key), "rb") as f:
        if not f.read(1024).lstrip().startswith(b"%PDF"):
            storage.delete(f"materials/{m.material_id}")
            db.rollback()
            raise ApiError(400, "BAD_PDF", "這不是有效的 PDF 檔，請確認檔案能正常開啟")
    m.material_file_url = key
    db.commit()
    log.info("老師 %s 上傳學習教材 %s（pdf）", teacher_id, m.material_id)
    return m


# ---------- YouTube ----------

def _resolve_youtube(url: str, duration_sec: int | None) -> tuple[str, youtube.CheckResult, int]:
    vid = youtube.parse_video_id(url)
    if vid is None:
        raise ApiError(400, "BAD_YOUTUBE_URL", "看不懂這個連結。" + youtube.FORMAT_HINT)
    result = youtube.check(vid)
    if result.message:
        raise ApiError(400, f"YOUTUBE_{result.status.upper()}", result.message)
    if not duration_sec or duration_sec <= 0:
        raise ApiError(400, "NO_DURATION", "沒有影片長度：請等播放器讀到長度，或手動輸入影片長度")
    if duration_sec > MAX_VIDEO_SEC:
        raise ApiError(400, "TOO_LONG", "影片長度超過 12 小時，請確認不是直播或長度輸入錯誤")
    return vid, result, duration_sec


def check_youtube(url: str) -> dict:
    """老師按「檢查」：解析網址並檢查能否嵌入。不寫資料庫。"""
    vid = youtube.parse_video_id(url)
    if vid is None:
        raise ApiError(400, "BAD_YOUTUBE_URL", "看不懂這個連結。" + youtube.FORMAT_HINT)
    result = youtube.check(vid)
    if result.message:
        raise ApiError(400, f"YOUTUBE_{result.status.upper()}", result.message)
    return {"youtube_id": vid, "youtube_url": youtube.watch_url(vid), "title": result.title,
            "checked": result.status == "ok"}


def add_youtube(db: Session, teacher_id: int, url: str, title: str | None, duration_sec: int | None) -> Material:
    vid, result, duration = _resolve_youtube(url, duration_sec)
    name = (title or "").strip()[:100] or result.title or f"YouTube 影片 {vid}"
    m = Material(user_id=teacher_id, material_title=name, material_type=MaterialType.VIDEO,
                 material_file_url=youtube.watch_url(vid), duration_sec=duration, material_uploaded_at=utcnow())
    db.add(m)
    db.commit()
    log.info("老師 %s 新增 YouTube 學習教材 %s（%s，%s 秒）", teacher_id, m.material_id, vid, duration)
    return m


def replace_youtube(db: Session, teacher_id: int, material_id: int, url: str, duration_sec: int | None) -> Material:
    """影片失效時更換連結。已用在任務中也可以換；學生已看過的片段保留（超過新長度的部分不算）。"""
    m = get_owned(db, teacher_id, material_id)
    if not is_video(m):
        raise ApiError(400, "NOT_VIDEO", "這份教材不是影片")
    vid, _, duration = _resolve_youtube(url, duration_sec)
    m.material_file_url = youtube.watch_url(vid)
    m.duration_sec = duration
    db.commit()
    _problems.pop(m.material_id, None)
    log.info("老師 %s 更換教材 %s 的 YouTube 連結為 %s（%s 秒）", teacher_id, material_id, vid, duration)
    return m


# ---------- 共用 ----------

def rename(db: Session, teacher_id: int, material_id: int, title: str) -> Material:
    m = get_owned(db, teacher_id, material_id)
    title = title.strip()
    if not title:
        raise ApiError(400, "EMPTY", "名稱不能空白")
    m.material_title = title[:100]
    db.commit()
    return m


def delete(db: Session, teacher_id: int, material_id: int) -> None:
    m = get_owned(db, teacher_id, material_id)
    if db.scalar(select(func.count()).select_from(TaskMaterial).where(TaskMaterial.material_id == material_id)):
        raise ApiError(409, "IN_USE", "這份教材已用在任務中，不能刪除")
    db.delete(m)
    db.commit()
    _problems.pop(material_id, None)
    container.storage().delete(f"materials/{material_id}")
