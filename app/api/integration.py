"""給其他模組的 API（主要是評分 AI）：讀取評分需要的資料、寫回評分結果。

評分 AI 如果不直接連資料庫，就用這組 API。驗證方式：標頭 `X-API-Key` 等於 `.env` 的 `INTEGRATION_API_KEY`。
開發時沒設定金鑰就不檢查；正式環境（APP_ENV=production）沒設定金鑰時一律拒絕。
"""
import hmac

from fastapi import APIRouter, Depends, Header
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import container
from app.config import get_settings
from app.db import get_db
from app.domain import MaterialType
from app.errors import ApiError, not_found
from app.models import Handout, Material
from app.modules.integration import service

router = APIRouter(prefix="/api/v1/integration", tags=["串接（其他模組用）"])


def require_key(x_api_key: str | None = Header(default=None, description="INTEGRATION_API_KEY")) -> None:
    settings = get_settings()
    expected = settings.integration_api_key
    if not expected:
        if settings.is_production:
            raise ApiError(403, "INTEGRATION_DISABLED", "伺服器沒有設定 INTEGRATION_API_KEY")
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise ApiError(401, "INVALID_API_KEY", "X-API-Key 不正確")


_auth = [Depends(require_key)]


# ---------- 請求格式 ----------

class CriteriaItem(BaseModel):
    level_id: int = Field(description="Bloom 層次 1～6")
    content: str = Field(min_length=1, description="這個層次在本任務的評分依據")


class ScoreItem(BaseModel):
    level_id: int
    score: int = Field(description="0、1、2（畫面顯示 0／0.5／1）")
    comment: str = Field(default="", description="評語／修改建議（學生看得到）")


class SummaryItem(BaseModel):
    level_id: int
    text: str = Field(min_length=1, description="重點摘要；老師評分前會看到，不要寫分數或程度判斷")


class CriteriaIn(BaseModel):
    items: list[CriteriaItem]


class ScoresIn(BaseModel):
    items: list[ScoreItem]


class SummariesIn(BaseModel):
    items: list[SummaryItem]


def _dump(items) -> list[dict]:
    return [i.model_dump() for i in items]


# ---------- 讀取 ----------

@router.get("/pending", summary="等待評分 AI 處理的項目", dependencies=_auth)
def pending(db: Session = Depends(get_db)):
    return service.pending(db)


@router.get("/tasks/{task_id}", summary="任務與學習教材（建立評分依據用）", dependencies=_auth)
def task(task_id: int, db: Session = Depends(get_db)):
    return service.task_context(db, task_id)


@router.get("/handouts/{handout_id}", summary="教學教材與評分依據（評量教學教材用）", dependencies=_auth)
def handout(handout_id: int, db: Session = Depends(get_db)):
    return service.handout_context(db, handout_id)


@router.get("/sessions/{session_id}", summary="逐字稿、問答與評分依據（評量教學用）", dependencies=_auth)
def session(session_id: int, db: Session = Depends(get_db)):
    return service.session_context(db, session_id)


def _file(key: str, name: str) -> FileResponse:
    store = container.storage()
    if not store.exists(key):
        raise ApiError(404, "FILE_MISSING", "檔案不存在")
    return FileResponse(store.local_path(key), filename=name)


@router.get("/materials/{material_id}/file", summary="下載學習教材檔案（PDF；YouTube 影片沒有檔案）", dependencies=_auth)
def material_file(material_id: int, db: Session = Depends(get_db)):
    m = db.get(Material, material_id)
    if m is None:
        raise not_found("學習教材")
    if m.material_type == MaterialType.VIDEO:
        raise ApiError(400, "IS_YOUTUBE", "這是 YouTube 影片，沒有檔案可下載；網址在 youtube_url")
    return _file(m.material_file_url, m.material_file_url.rsplit("/", 1)[-1])


@router.get("/handouts/{handout_id}/file", summary="下載教學教材檔案", dependencies=_auth)
def handout_file(handout_id: int, db: Session = Depends(get_db)):
    h = db.get(Handout, handout_id)
    if h is None:
        raise not_found("教學教材")
    return _file(h.handout_file_url, h.handout_file_url.rsplit("/", 1)[-1])


# ---------- 寫入 ----------

@router.put("/tasks/{task_id}/criteria", summary="寫入任務評分依據（6 筆，可覆蓋）", dependencies=_auth)
def put_criteria(task_id: int, body: CriteriaIn, db: Session = Depends(get_db)):
    service.save_criteria(db, task_id, _dump(body.items))
    return {"ok": True}


@router.post("/handouts/{handout_id}/evaluation", summary="寫入教學教材評量（level 1、2、4）",
             status_code=201, dependencies=_auth)
def post_handout_evaluation(handout_id: int, body: ScoresIn, db: Session = Depends(get_db)):
    service.save_handout_evaluation(db, handout_id, _dump(body.items))
    return {"ok": True}


@router.post("/sessions/{session_id}/evaluation", summary="寫入教學評量（6 筆）→ 已評分",
             status_code=201, dependencies=_auth)
def post_session_evaluation(session_id: int, body: ScoresIn, db: Session = Depends(get_db)):
    return {"eval_id": service.save_session_evaluation(db, session_id, _dump(body.items))}


@router.post("/sessions/{session_id}/summaries", summary="寫入 Bloom 重點摘要（6 筆）→ 已摘要",
             status_code=201, dependencies=_auth)
def post_session_summaries(session_id: int, body: SummariesIn, db: Session = Depends(get_db)):
    service.save_session_summaries(db, session_id, _dump(body.items))
    return {"ok": True}
