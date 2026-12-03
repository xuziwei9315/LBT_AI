"""登入、登出、目前使用者。

- /auth/*：登入頁使用，一律用帳號密碼登入
- 測試身分（TEST_LOGIN 開啟時）：登入頁列出測試帳號，點一下由前端自動填入帳號與測試密碼再送出，
  和一般登入走同一條路（沒有後門，也能測密碼錯誤）
- /mock/*：自動測試與 tools/ 使用（AUTH_MODE=mock）
"""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters import local_auth
from app.adapters.mock_auth import COOKIE
from app.config import get_settings
from app.container import current_user
from app.db import get_db
from app.domain import Role, UserStatus
from app.errors import ApiError
from app.models import User
from app.seed import TEST_NAMES, test_label, test_password
from app.ports import CurrentUser

router = APIRouter(prefix="/api/v1", tags=["帳號"])


@router.get("/me", summary="目前使用者")
def me(user: CurrentUser = Depends(current_user)):
    return {"user_id": user.id, "account": user.account, "name": user.name, "role": user.role}


# ---------- 登入頁 ----------

class LoginIn(BaseModel):
    account: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


def _test_users(db: Session, with_password: bool = False) -> list[dict]:
    # 只列測試帳號（T001、S001…）：就算正式資料庫忘了關測試身分，也不會列出真正的使用者
    rows = db.scalars(select(User).where(User.user_status == UserStatus.ACTIVE, User.account.in_(list(TEST_NAMES)),
                                         User.role.in_([Role.ADMIN, Role.TEACHER, Role.STUDENT]))
                      .order_by(User.role.desc(), User.account))
    return [{"user_id": u.user_id, "account": u.account, "name": u.name, "role": u.role,
             "label": test_label(u.account, u.role),
             **({"password": test_password(u.account)} if with_password else {})} for u in rows]


def _signed_in(u: User) -> JSONResponse:
    resp = JSONResponse({"user_id": u.user_id, "role": u.role, "name": u.name})
    if get_settings().auth_mode == "mock":
        resp.set_cookie(COOKIE, str(u.user_id), httponly=True, samesite="lax")
    else:
        local_auth.set_session(resp, u.user_id)
    return resp


@router.get("/auth/options", summary="登入頁要顯示什麼（帳號密碼、測試身分）")
def auth_options(db: Session = Depends(get_db)):
    s = get_settings()
    test = s.test_login_enabled
    return {"password_login": s.auth_mode in ("local", "mock"),
            "signup": s.allow_signup and s.auth_mode in ("local", "mock"),
            "test_users": _test_users(db, with_password=True) if test else []}


class SignupIn(BaseModel):
    account: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)


@router.post("/auth/signup", status_code=201, summary="自己建立學生帳號（不用驗證；ALLOW_SIGNUP=false 時關閉）")
def auth_signup(body: SignupIn, db: Session = Depends(get_db)):
    """受試者由研究者控制，所以不做電子郵件驗證（2026-11-29 決定）。只能建立學生帳號：
    教師、管理者帳號仍由管理者在 /admin 建立。帳號規則與密碼長度同管理者建立帳號。建立後直接登入。"""
    s = get_settings()
    if not s.allow_signup or s.auth_mode not in ("local", "mock"):
        raise ApiError(404, "NOT_FOUND", "目前不開放自行建立帳號，請聯絡管理者")
    from app.modules.admin import service as admin
    created = admin.create_user(db, body.account, body.name, Role.STUDENT, body.password)
    resp = _signed_in(db.get(User, created["user_id"]))
    resp.status_code = 201
    return resp


@router.post("/auth/login", summary="帳號密碼登入（AUTH_MODE=local；mock 也可用）")
def auth_login(body: LoginIn, db: Session = Depends(get_db)):
    if get_settings().auth_mode not in ("local", "mock"):
        raise ApiError(404, "NOT_FOUND", "找不到")
    # 帳號不分大小寫（T001 和 t001 都可以）；密碼要分
    u = db.scalar(select(User).where(func.lower(User.account) == body.account.strip().lower()))
    ok = local_auth.check_password(body.password, u.password_hash if u else None)
    if not u or not ok or u.user_status != UserStatus.ACTIVE:
        raise ApiError(400, "LOGIN_FAILED", "帳號或密碼不正確")   # 不用 401：前端遇到 401 會自動導回登入頁
    return _signed_in(u)


@router.post("/auth/logout", summary="登出")
def auth_logout():
    resp = JSONResponse({"ok": True})
    local_auth.clear_session(resp)
    resp.delete_cookie(COOKIE)
    return resp


# ---------- 自動測試用（AUTH_MODE=mock） ----------

def _mock_enabled() -> None:
    if get_settings().auth_mode != "mock":
        raise ApiError(404, "NOT_FOUND", "找不到")


class MockLoginIn(BaseModel):
    user_id: int


@router.get("/mock/users", summary="（開發用）可切換的身分", dependencies=[Depends(_mock_enabled)])
def mock_users(db: Session = Depends(get_db)):
    return _test_users(db)


@router.post("/mock/login", summary="（開發用）切換身分", dependencies=[Depends(_mock_enabled)])
def mock_login(body: MockLoginIn, db: Session = Depends(get_db)):
    u = db.get(User, body.user_id)
    if u is None or u.user_status != UserStatus.ACTIVE:
        raise ApiError(404, "NOT_FOUND", "找不到使用者")
    resp = JSONResponse({"user_id": u.user_id, "role": u.role})
    resp.set_cookie(COOKIE, str(u.user_id), httponly=True, samesite="lax")
    return resp


@router.post("/mock/logout", summary="（開發用）登出", dependencies=[Depends(_mock_enabled)])
def mock_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp
