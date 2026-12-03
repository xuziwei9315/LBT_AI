"""管理者 API：帳號與權限、AI 服務監控、系統錯誤紀錄、AI 治理政策（2026-11-26）。"""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.container import admin_only
from app.db import get_db
from app.modules.admin import service as admin
from app.ports import CurrentUser

router = APIRouter(prefix="/api/v1/admin", tags=["管理者"])


class UserIn(BaseModel):
    account: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=50)
    role: str
    password: str = Field(min_length=1, max_length=200)


class UserPatch(BaseModel):
    name: str | None = Field(None, max_length=50)
    role: str | None = None
    user_status: str | None = None
    password: str | None = Field(None, max_length=200, description="有填才重設密碼")


@router.get("/users", summary="所有帳號")
def users(db: Session = Depends(get_db), _: CurrentUser = Depends(admin_only)):
    return admin.list_users(db)


@router.post("/users", status_code=201, summary="新增帳號（密碼用 bcrypt）")
def create_user(body: UserIn, db: Session = Depends(get_db), _: CurrentUser = Depends(admin_only)):
    return admin.create_user(db, body.account, body.name, body.role, body.password)


@router.patch("/users/{user_id}", summary="修改姓名、角色、啟用／停用、重設密碼")
def update_user(user_id: int, body: UserPatch, db: Session = Depends(get_db), me: CurrentUser = Depends(admin_only)):
    return admin.update_user(db, me.id, user_id, body.name, body.role, body.user_status, body.password)


@router.get("/monitor", summary="平台設定、AI 服務狀態、資料統計（不含金鑰）")
def monitor(db: Session = Depends(get_db), _: CurrentUser = Depends(admin_only)):
    return admin.monitor(db)


@router.post("/monitor/test/{key}", summary="實際連一次 AI 服務（stt／listener／clean／scoring）")
def test_service(key: str, _: CurrentUser = Depends(admin_only)):
    return admin.test_service(key)


@router.get("/errors", summary="系統錯誤紀錄（logs/app.log 的警告與錯誤，新的在前）")
def errors(errors_only: bool = Query(False), limit: int = Query(200, ge=1, le=1000), _: CurrentUser = Depends(admin_only)):
    return admin.error_log(limit, errors_only)


@router.get("/policy", summary="AI 治理政策與 Bloom 規準（唯讀）")
def policy(_: CurrentUser = Depends(admin_only)):
    return admin.policy()
