"""管理者：帳號與權限、AI 服務監控、錯誤紀錄、AI 治理政策（2026-11-26）。"""
import logging

from app.config import get_settings


def test_only_admin_can_use_admin_api(client, as_user):
    for account in ("t001", "s001"):
        c = as_user(account)
        assert c.get("/api/v1/admin/users").status_code == 403
        assert c.post("/api/v1/admin/users", json={"account": "X1", "name": "x", "role": "student", "password": "abcdef"}).status_code == 403
    client.cookies.clear()
    assert client.get("/api/v1/admin/users").status_code == 401


def test_admin_pages_redirect_other_roles(client, as_user):
    assert as_user("a001").get("/admin", follow_redirects=False).status_code == 200
    r = as_user("t001").get("/admin/monitor", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/teacher"


def test_create_user_then_login_with_password(client, as_user):
    c = as_user("a001")
    r = c.post("/api/v1/admin/users", json={"account": "S901", "name": "新同學", "role": "student", "password": "pass1234"})
    assert r.status_code == 201, r.text
    uid = r.json()["user_id"]
    assert any(u["account"] == "S901" for u in c.get("/api/v1/admin/users").json())

    # 帳號不分大小寫，重複就擋
    dup = c.post("/api/v1/admin/users", json={"account": "s901", "name": "重複", "role": "student", "password": "pass1234"})
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "ACCOUNT_EXISTS"
    short = c.post("/api/v1/admin/users", json={"account": "S902", "name": "x", "role": "student", "password": "123"})
    assert short.json()["detail"]["code"] == "PASSWORD_TOO_SHORT"
    bad_role = c.post("/api/v1/admin/users", json={"account": "S903", "name": "x", "role": "boss", "password": "pass1234"})
    assert bad_role.json()["detail"]["code"] == "INVALID_ROLE"

    # 建立的帳號可以用帳號密碼登入（bcrypt，和登入同一套）
    client.cookies.clear()
    assert client.post("/api/v1/auth/login", json={"account": "S901", "password": "pass1234"}).status_code == 200
    client.cookies.clear()

    # 重設密碼後舊密碼失效；停用後不能登入
    c = as_user("a001")
    assert c.patch(f"/api/v1/admin/users/{uid}", json={"password": "newpass99"}).status_code == 200
    client.cookies.clear()
    assert client.post("/api/v1/auth/login", json={"account": "S901", "password": "pass1234"}).status_code == 400
    assert client.post("/api/v1/auth/login", json={"account": "S901", "password": "newpass99"}).status_code == 200
    c = as_user("a001")
    assert c.patch(f"/api/v1/admin/users/{uid}", json={"user_status": "停用"}).json()["user_status"] == "停用"
    client.cookies.clear()
    assert client.post("/api/v1/auth/login", json={"account": "S901", "password": "newpass99"}).status_code == 400


def test_admin_cannot_lock_themselves_out(client, as_user, users):
    c = as_user("a001")
    me = users["a001"]
    r = c.patch(f"/api/v1/admin/users/{me}", json={"user_status": "停用"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "SELF_LOCKOUT"
    r = c.patch(f"/api/v1/admin/users/{me}", json={"role": "teacher"})
    assert r.json()["detail"]["code"] == "SELF_LOCKOUT"
    # 改自己的姓名可以
    assert c.patch(f"/api/v1/admin/users/{me}", json={"name": "系統管理者"}).status_code == 200


def test_last_active_admin_is_protected(client, users):
    """只剩一位啟用中的管理者時，別人（例如另一位剛被停用的管理者）不能把他停用或降級。"""
    import pytest
    from app.db import SessionLocal
    from app.errors import ApiError
    from app.modules.admin import service as admin
    with SessionLocal() as db:
        assert admin._active_admins(db) == 1
        with pytest.raises(ApiError) as e:
            admin.update_user(db, users["t001"], users["a001"], user_status="停用")
        assert e.value.detail["code"] == "LAST_ADMIN"
        with pytest.raises(ApiError) as e:
            admin.update_user(db, users["t001"], users["a001"], role="teacher")
        assert e.value.detail["code"] == "LAST_ADMIN"


def test_monitor_never_returns_keys(client, as_user, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "scoring_gemini_api_key", "SECRET-KEY-123")
    monkeypatch.setattr(s, "evaluator_mode", "scoring_ai")
    r = as_user("a001").get("/api/v1/admin/monitor")
    assert r.status_code == 200
    assert "SECRET-KEY-123" not in r.text
    scoring = next(x for x in r.json()["services"] if x["key"] == "scoring")
    assert scoring["status"] == "ready" and scoring["configured"] is True
    stt = next(x for x in r.json()["services"] if x["key"] == "stt")
    assert stt["status"] == "mock"
    # mock 的服務不能測連線（不會呼叫外部服務）
    t = as_user("a001").post("/api/v1/admin/monitor/test/stt")
    assert t.status_code == 400 and t.json()["detail"]["code"] == "NOT_REAL"


def test_error_log_lists_warnings_and_errors(client, as_user):
    log = logging.getLogger("app.test_admin")
    log.warning("測試用的警告")
    try:
        raise ValueError("測試用的例外")
    except ValueError:
        log.exception("測試用的錯誤")
    for h in logging.getLogger().handlers:
        h.flush()
    r = as_user("a001").get("/api/v1/admin/errors").json()
    msgs = [e["message"] for e in r["entries"]]
    assert "測試用的錯誤" in msgs and "測試用的警告" in msgs
    err = next(e for e in r["entries"] if e["message"] == "測試用的錯誤")
    assert "ValueError" in err["detail"]          # Traceback 接在同一筆
    only = as_user("a001").get("/api/v1/admin/errors?errors_only=true").json()
    assert all(e["level"] != "WARNING" for e in only["entries"])


def test_policy_has_six_bloom_levels(client, as_user):
    p = as_user("a001").get("/api/v1/admin/policy").json()
    assert [lv["level_id"] for lv in p["levels"]] == [1, 2, 3, 4, 5, 6]
    assert p["rules"] and all(lv["subcategories"] for lv in p["levels"])
