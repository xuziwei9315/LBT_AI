"""學習教材檔案（老師與學生共用）：PDF 的閱讀與下載。學生開啟或下載時，記錄為已完成。

YouTube 影片沒有檔案，在學生頁用 YouTube 播放器播放（見 app/static/js/youtube.js）。
"""
from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app import container
from app.container import current_user
from app.db import get_db
from app.domain import Role
from app.errors import ApiError, file_or_404, not_found
from app.models import Material
from app.modules.materials import service as materials
from app.modules.progress import service as progress
from app.modules.tasks import service as tasks
from app.ports import CurrentUser

router = APIRouter(prefix="/api/v1/materials", tags=["學習教材檔案"])



def _authorize(db: Session, me: CurrentUser, material_id: int, task_id: int | None) -> Material:
    m = db.get(Material, material_id)
    if m is None:
        raise not_found("學習教材")
    if me.role == Role.TEACHER:
        if m.user_id != me.id:
            raise not_found("學習教材")
        return m
    if me.role != Role.STUDENT or task_id is None:
        raise not_found("學習教材")
    t = tasks.get_for_student(db, me.id, task_id)
    tasks.ensure_open(t)
    if material_id not in tasks.material_ids(db, task_id):
        raise not_found("學習教材")
    return m


@router.get("/{material_id}/file", summary="PDF 原始檔（閱讀或下載）")
def get_file(material_id: int, task_id: int | None = Query(None), download: bool = Query(False),
             db: Session = Depends(get_db), me: CurrentUser = Depends(current_user)):
    m = _authorize(db, me, material_id, task_id)
    if materials.is_video(m):
        raise ApiError(400, "IS_YOUTUBE", "這是 YouTube 影片，請在系統內播放")
    path = file_or_404(container.storage().local_path(m.material_file_url), "學習教材")
    if me.role == Role.STUDENT:
        progress.mark_opened(db, me.id, task_id, m)
    if download:
        return FileResponse(path, filename=f"{m.material_title}{path.suffix}")
    return FileResponse(path, media_type="application/pdf" if path.suffix.lower() == ".pdf" else None)


@router.get("/{material_id}/preview", summary="在瀏覽器內顯示的 PDF")
def get_preview(material_id: int, task_id: int | None = Query(None), db: Session = Depends(get_db),
                me: CurrentUser = Depends(current_user)):
    m = _authorize(db, me, material_id, task_id)
    key = materials.preview_key(m)
    if key is None:
        raise ApiError(404, "NO_PREVIEW", "這份教材無法在系統內預覽，請下載後開啟")
    path = file_or_404(container.storage().local_path(key), "學習教材")     # 檔案不在就不算「已開啟」
    if me.role == Role.STUDENT:
        progress.mark_opened(db, me.id, task_id, m)
    return FileResponse(path, media_type="application/pdf",
                        headers={"Content-Disposition": "inline"})
