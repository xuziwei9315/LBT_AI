from fastapi import Request

from app.db import SessionLocal
from app.domain import UserStatus
from app.models import User
from app.ports.auth import CurrentUser

COOKIE = "mock_user"


class MockAuth:
    """假登入：cookie `mock_user` 存 users.user_id，在登入頁選擇身分。

    正式登入完成後，換成讀取組員提供的 session／token 的 adapter。
    APP_ENV=production 時 app/container.py 會拒絕使用這個 adapter。
    """

    def current_user(self, request: Request) -> CurrentUser | None:
        raw = request.cookies.get(COOKIE, "")
        if not raw.isdigit():
            return None
        with SessionLocal() as db:
            u = db.get(User, int(raw))
        if u is None or u.user_status != UserStatus.ACTIVE:
            return None
        return CurrentUser(id=u.user_id, role=u.role, name=u.name, account=u.account)
