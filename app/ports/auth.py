from dataclasses import dataclass
from typing import Literal, Protocol

from fastapi import Request

Role = Literal["student", "teacher", "admin"]


@dataclass(frozen=True)
class CurrentUser:
    id: int            # users.user_id
    role: Role
    name: str
    account: str


class AuthProvider(Protocol):
    """登入由另一位組員負責。我只需要知道「現在是誰」；未登入回傳 None。"""

    def current_user(self, request: Request) -> CurrentUser | None: ...
