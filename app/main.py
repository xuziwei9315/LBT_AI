import logging
import time
import os
import secrets
import httpx

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Header, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError

from app import container
from app import models as _models  # noqa: F401  讓 create_all 知道有哪些表
from app.api import account, admin, files, integration, student, teacher
from app.config import get_settings
from app.db import Base, SessionLocal, engine
from app.logging_setup import setup_logging
from app.modules import recovery
from app.pages import router as pages_router
from app.seed import seed_users

setup_logging()
log = logging.getLogger("app")
timing_log = logging.getLogger("app.timing")


def _check_tables() -> None:
    from sqlalchemy import inspect as sa_inspect
    have = {t.lower() for t in sa_inspect(engine).get_table_names()}
    missing = [t.name for t in Base.metadata.sorted_tables if t.name.lower() not in have]
    if missing:
        raise RuntimeError(f"資料庫缺少資料表：{', '.join(missing)}。本系統不會自己建表（DB_CREATE_TABLES 沒有開），"
                           "請資料庫負責人建立，或先用 tools/pg_readonly_check.py 比對")


@asynccontextmanager
async def lifespan(_: FastAPI):
    container.auth()          # 正式環境誤用假登入時，在這裡就停止啟動
    settings = get_settings()
    if settings.create_tables:
        Base.metadata.create_all(engine)    # 開發（SQLite）時自動建表
    else:
        _check_tables()                     # 別人的資料庫：不建表、不改架構，只檢查缺哪些表
    if settings.journal_path:
        log.info("寫入紀錄：%s（還原用 tools/db_undo.py）", settings.journal_path)
    if get_settings().test_login_enabled:     # 測試帳號（密碼公開，正式環境預設不建立；users 表是空的才建立）
        with SessionLocal() as db:
            seed_users(db)
    check = getattr(container.storage(), "check", None)
    if check:
        check()               # Supabase Storage：啟動時確認金鑰與 bucket 能用，結果寫進紀錄（失敗不擋啟動）
    recovery.resubmit_all()   # 上次沒評完的項目重新送出
    log.info("伺服器啟動")
    yield


app = FastAPI(title="Speak2Learn — 教師與學生資料流", version="0.3.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.middleware("http")
async def revalidate_static(request: Request, call_next):
    """CSS／JS 每次都向伺服器確認是否有新版（沒變時只回 304，很快），更新後使用者不會卡在舊版畫面。"""
    t0 = time.perf_counter()
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    elif request.method == "GET" and request.url.path.startswith("/api/v1/") and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"     # 資料一律向伺服器拿最新的（按上一頁回來也是）
    elif (request.method != "GET" and request.url.path.startswith("/api/v1/")
          and not request.url.path.endswith("/video")):    # 影片進度每幾秒回報一次，不記
        # 耗時紀錄：tools/timing_report.py 從這裡算出每一步花多久（出題、語音辨識、上傳等）
        timing_log.info("%s %s %s %.2f", request.method, request.url.path, response.status_code,
                        time.perf_counter() - t0)
    return response


@app.exception_handler(IntegrityError)
async def conflict(request: Request, exc: IntegrityError):
    """兩個請求同時寫入同一筆資料（例如連按兩次送出）：資料庫的限制擋下第二個，回 409 而不是系統錯誤。"""
    log.warning("同時寫入衝突：%s %s：%s", request.method, request.url.path, exc.orig)
    return JSONResponse(status_code=409, content={"detail": {"code": "CONFLICT",
                                                             "message": "資料已經被更新，請重新整理頁面後再試"}})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """未預期的錯誤：完整寫入 logs/app.log，畫面只顯示簡短訊息。"""
    user = None
    try:
        user = container.optional_user(request)
    except Exception:  # noqa: BLE001  記錄錯誤時不能再出錯
        pass
    log.exception("未預期的錯誤：%s %s（使用者=%s）", request.method, request.url.path,
                  f"{user.account}#{user.id}" if user else "-")
    return JSONResponse(status_code=500, content={"detail": {"code": "SERVER_ERROR",
                                                             "message": "系統發生錯誤，請稍後再試；若持續發生請通知老師"}})


app.include_router(account.router)
app.include_router(teacher.router)
app.include_router(student.router)
app.include_router(integration.router)
app.include_router(files.router)
app.include_router(admin.router)
app.include_router(pages_router)


@app.get("/debug/network")
async def debug_network(
    x_diagnostic_token: str | None = Header(default=None)
):
    """暫時診斷 Render 對外連線 IP，不接觸既有業務資料。"""

    expected_token = os.getenv("DIAGNOSTIC_TOKEN")

    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Diagnostic endpoint is not configured"
        )

    if not x_diagnostic_token or not secrets.compare_digest(
        x_diagnostic_token, expected_token
    ):
        raise HTTPException(
            status_code=403,
            detail="Forbidden"
        )

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                "https://ipinfo.io/json"
            )
            response.raise_for_status()
            data = response.json()

        result = {
            "status": "success",
            "outbound_ip": data.get("ip"),
            "country": data.get("country"),
            "region": data.get("region"),
            "city": data.get("city"),
            "org": data.get("org"),
        }

        log.info("NETWORK_DIAGNOSTIC: %s", result)

        return result

    except Exception as exc:
        log.exception("Network diagnostic failed")

        raise HTTPException(
            status_code=502,
            detail=f"Network diagnostic failed: {type(exc).__name__}"
        )

