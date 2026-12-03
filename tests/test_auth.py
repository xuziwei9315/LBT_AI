"""本機登入（AUTH_MODE=local）：帳號密碼、測試身分、登出、cookie 防竄改。"""
import pytest

from app import container
from app.config import get_settings


@pytest.fixture
def local(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "auth_mode", "local")
    container.auth.cache_clear()
    client.cookies.clear()
    yield s
    client.cookies.clear()
    container.auth.cache_clear()


def test_password_login(client, local):
    assert client.get("/api/v1/me").status_code == 401
    r = client.post("/api/v1/auth/login", json={"account": "T001", "password": "T001"})          # 密碼分大小寫
    assert r.status_code == 400 and r.json()["detail"]["code"] == "LOGIN_FAILED"
    r = client.post("/api/v1/auth/login", json={"account": "nobody", "password": "nobody"})
    assert r.status_code == 400                      # 帳號不存在與密碼錯誤回同樣的訊息
    r = client.post("/api/v1/auth/login", json={"account": " t001 ", "password": "t001"})       # 帳號不分大小寫
    assert r.status_code == 200 and r.json()["role"] == "teacher"
    me = client.get("/api/v1/me").json()
    assert me["account"] == "T001" and me["name"] == "王老師"

    client.get("/logout", follow_redirects=False)
    assert client.get("/api/v1/me").status_code == 401


def test_session_cookie_cannot_be_forged(client, users, local):
    client.post("/api/v1/auth/login", json={"account": "S001", "password": "s001"})
    uid, exp, sig = client.cookies.get("s2l_session").split(".")
    client.cookies.set("s2l_session", f"{users['t001']}.{exp}.{sig}")      # 改成老師的編號
    assert client.get("/api/v1/me").status_code == 401
    client.cookies.set("mock_user", str(users["t001"]))                   # local 模式不接受假登入 cookie
    assert client.get("/api/v1/me").status_code == 401


def test_test_identities_only_when_enabled(client, local, monkeypatch):
    """測試身分只是列出帳號與測試密碼，由登入頁自動填入；沒有後門 API。"""
    opt = client.get("/api/v1/auth/options").json()
    assert opt["password_login"]
    assert [(u["label"], u["name"], u["account"], u["password"]) for u in opt["test_users"]][:2] == [
        ("教師1", "王老師", "T001", "t001"), ("學生1", "劉同學", "S001", "s001")]
    for u in opt["test_users"]:                                            # 每個測試身分都真的能登入
        assert client.post("/api/v1/auth/login", json={"account": u["account"], "password": u["password"]}).status_code == 200
    assert client.post("/api/v1/auth/test-login", json={"user_id": 1}).status_code in (404, 405)

    from app.db import SessionLocal                                          # 真正的使用者不會出現在測試身分
    from app.models import User
    with SessionLocal() as db:
        if not db.query(User).filter_by(account="411200001").first():
            db.add(User(account="411200001", name="真的學生", role="student", user_status="啟用", password_hash="x"))
            db.commit()
    assert "411200001" not in [u["account"] for u in client.get("/api/v1/auth/options").json()["test_users"]]

    monkeypatch.setattr(local, "app_env", "production")                   # 正式環境預設關閉
    opt = client.get("/api/v1/auth/options").json()
    assert opt["test_users"] == []
    monkeypatch.setattr(local, "test_login", True)                         # 明確開啟才有
    assert client.get("/api/v1/auth/options").json()["test_users"]


def test_production_requires_secret_key(local, monkeypatch):
    monkeypatch.setattr(local, "app_env", "production")
    container.auth.cache_clear()
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        container.auth()
    monkeypatch.setattr(local, "secret_key", "x" * 40)
    container.auth.cache_clear()
    assert container.auth() is not None


def test_signup_creates_student_and_logs_in(client, local, monkeypatch):
    """登入頁自己建立學生帳號（2026-11-29）：不用驗證、建立後直接登入；只能建學生；可以用 ALLOW_SIGNUP 關掉。"""
    assert client.get("/api/v1/auth/options").json()["signup"] is True
    r = client.post("/api/v1/auth/signup", json={"account": "Sub01", "name": "受試者一", "password": "abc123",
                                                  "role": "admin"})                      # 送 role 也沒用
    assert r.status_code == 201 and r.json()["role"] == "student"
    me = client.get("/api/v1/me").json()
    assert me["account"] == "Sub01" and me["name"] == "受試者一" and me["role"] == "student"
    client.post("/api/v1/auth/logout")
    assert client.post("/api/v1/auth/login", json={"account": "sub01", "password": "abc123"}).status_code == 200
    client.post("/api/v1/auth/logout")

    bad = {"account": "SUB01", "name": "重複", "password": "abc123"}                    # 帳號不分大小寫，算重複
    assert client.post("/api/v1/auth/signup", json=bad).json()["detail"]["code"] == "ACCOUNT_EXISTS"
    assert client.post("/api/v1/auth/signup", json={**bad, "account": "sub 02"}).json()["detail"]["code"] == "INVALID_ACCOUNT"
    assert client.post("/api/v1/auth/signup", json={**bad, "account": "sub02", "password": "12345"}).json()["detail"]["code"] == "PASSWORD_TOO_SHORT"
    assert client.post("/api/v1/auth/signup", json={**bad, "account": "sub02", "name": "   "}).json()["detail"]["code"] == "INVALID_NAME"

    monkeypatch.setattr(local, "allow_signup", False)
    assert client.get("/api/v1/auth/options").json()["signup"] is False
    assert client.post("/api/v1/auth/signup", json={**bad, "account": "sub03"}).status_code == 404
