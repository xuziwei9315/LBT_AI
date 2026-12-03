"""本機登入：帳號密碼比對 users.password_hash（bcrypt），登入後發一個簽章過的 cookie。

- cookie 內容：`使用者編號.到期時間.簽章`，用 SECRET_KEY 做 HMAC，改了內容就會失效
- 每次請求都會重新讀 users，帳號停用後立刻失效
- 帳號由管理者模組建立；密碼雜湊一律用 bcrypt（`$2b$` 開頭），兩邊才能互通
"""
import base64
import hashlib
import hmac
import time

import bcrypt
from fastapi import Request
from fastapi.responses import Response

from app.config import get_settings
from app.db import SessionLocal
from app.domain import UserStatus
from app.models import User
from app.ports.auth import CurrentUser

COOKIE = "s2l_session"
SESSION_SEC = 12 * 3600
_DUMMY = bcrypt.hashpw(b"timing", bcrypt.gensalt(rounds=10))   # 帳號不存在時也比對一次，避免從回應時間猜帳號


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def check_password(password: str, hashed: str | None) -> bool:
    if not hashed or not hashed.startswith("$2"):
        bcrypt.checkpw(password.encode(), _DUMMY)
        return False
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def _sign(payload: str) -> str:
    key = get_settings().secret_key.encode()
    return base64.urlsafe_b64encode(hmac.new(key, payload.encode(), hashlib.sha256).digest()).decode().rstrip("=")


def set_session(resp: Response, user_id: int) -> None:
    payload = f"{user_id}.{int(time.time()) + SESSION_SEC}"
    resp.set_cookie(COOKIE, f"{payload}.{_sign(payload)}", max_age=SESSION_SEC, httponly=True, samesite="lax",
                    secure=get_settings().is_production)


def clear_session(resp: Response) -> None:
    resp.delete_cookie(COOKIE)


class LocalAuth:
    def current_user(self, request: Request) -> CurrentUser | None:
        parts = request.cookies.get(COOKIE, "").split(".")
        if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
            return None
        if not hmac.compare_digest(parts[2], _sign(f"{parts[0]}.{parts[1]}")) or int(parts[1]) < time.time():
            return None
        with SessionLocal() as db:
            u = db.get(User, int(parts[0]))
        if u is None or u.user_status != UserStatus.ACTIVE:
            return None
        return CurrentUser(id=u.user_id, role=u.role, name=u.name, account=u.account)
