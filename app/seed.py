"""開發用測試帳號。正式帳號由管理者模組建立（users 表）；整合後不再需要。

執行：.\\.venv\\Scripts\\python.exe -m app.seed
（啟動伺服器時若 users 表是空的，也會自動建立）

測試帳號：管理者 A001、教師 T001…、學生 S001…；密碼是帳號的小寫（T001 → t001）。登入頁點「測試身分」會自動填入並登入。
"""
from functools import lru_cache

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import Base, SessionLocal, engine
from app.domain import Role, UserStatus
from app.models import User


# 測試帳號的名字（登入後畫面上顯示的）。登入頁的測試身分按鈕顯示「教師1」「學生1」，由帳號算出（test_label）
TEST_NAMES = {
    "A001": "系統管理者",
    "T001": "王老師",
    "S001": "劉同學", "S002": "徐同學", "S003": "廖同學",
    "S004": "花同學", "S005": "林同學", "S006": "同同學",
}
DEMO_USERS = [
    ("T001", TEST_NAMES["T001"], Role.TEACHER),
    ("S001", TEST_NAMES["S001"], Role.STUDENT),
    ("S002", TEST_NAMES["S002"], Role.STUDENT),
    ("S003", TEST_NAMES["S003"], Role.STUDENT),
    ("A001", TEST_NAMES["A001"], Role.ADMIN),   # 放最後：原有測試帳號的編號不變
]
# 以前版本用過的測試名字：啟動時改成 TEST_NAMES（只改這些，不動其他帳號）
_OLD_NAMES = {"王老師", "林小明", "陳小華", "張小美", "王大明", "李小芸", "黃小婷"} | {f"教師{i}" for i in range(1, 10)} | {
    f"學生{i}" for i in range(1, 10)}


def test_label(account: str, role: str) -> str:
    """t001 → 教師1、s003 → 學生3（登入頁測試身分按鈕用）。"""
    num = account[1:]
    kind = {Role.ADMIN: "管理者", Role.TEACHER: "教師"}.get(role, "學生")
    return f"{kind}{int(num)}" if num.isdigit() else account


def test_password(account: str) -> str:
    """測試帳號的密碼＝帳號小寫（T001 → t001）。"""
    return account.lower()


@lru_cache
def test_password_hash(account: str) -> str:
    """同一次執行重複使用（bcrypt 刻意算得慢；測試帳號用較少的回合數）。"""
    import bcrypt
    return bcrypt.hashpw(test_password(account).encode(), bcrypt.gensalt(rounds=10)).decode()


def is_test_account(account: str) -> bool:
    return len(account) == 4 and account[0] in "AaTtSs" and account[1:].isdigit()


def add_user(db: Session, account: str, name: str, role: str) -> User:
    u = User(account=account, name=name, role=role, user_status=UserStatus.ACTIVE,
             password_hash=test_password_hash(account))
    db.add(u)
    return u


OLD_MARK = "!mock-no-password"     # 2026-11-18 以前的版本建立測試帳號時寫的密碼欄


def upgrade_old_test_users(db: Session) -> int:
    """舊版建立的測試帳號：帳號改大寫、密碼改成帳號小寫；用舊名字的（林小明、學生1…）改成 TEST_NAMES。"""
    changed = 0
    # 舊格式：帳號小寫（t001），密碼是空的或統一的 test1234 → 改成 T001／t001
    for u in db.scalars(select(User)).all():
        if is_test_account(u.account) and (u.account != u.account.upper() or u.password_hash == OLD_MARK):
            u.account = u.account.upper()
            u.password_hash = test_password_hash(u.account)
            changed += 1
    db.flush()
    for u in db.scalars(select(User).where(User.account.in_(list(TEST_NAMES)))).all():
        if u.name in _OLD_NAMES and u.name != TEST_NAMES[u.account]:
            u.name = TEST_NAMES[u.account]
            changed += 1
    db.commit()
    return changed


def seed_users(db: Session) -> int:
    upgrade_old_test_users(db)
    if db.scalar(select(func.count()).select_from(User)):
        # 2026-11-26 新增管理者：已經有測試帳號（T001）的開發資料庫補上 A001，正式帳號的資料庫不動
        if db.scalar(select(User).where(User.account == "T001")) and not db.scalar(select(User).where(User.account == "A001")):
            add_user(db, "A001", TEST_NAMES["A001"], Role.ADMIN)
            db.commit()
            return 1
        return 0
    for account, name, role in DEMO_USERS:
        add_user(db, account, name, role)
    db.commit()
    return len(DEMO_USERS)


if __name__ == "__main__":
    import app.models  # noqa: F401
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        print(f"建立 {seed_users(db)} 個測試帳號（密碼＝帳號小寫，例如 T001／t001）")
