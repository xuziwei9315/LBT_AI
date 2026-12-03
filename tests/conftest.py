import os
import tempfile
from pathlib import Path

# 必須在 import app 之前設定：測試用獨立的資料庫與儲存資料夾
_tmp = Path(tempfile.mkdtemp(prefix="s2l-test-"))
# 設定 TEST_DATABASE_URL 可改用其他資料庫測試（例如 PostgreSQL，見 tools/run_pg_tests.py）
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{(_tmp / 'test.db').as_posix()}"
os.environ["STORAGE_DIR"] = str(_tmp / "storage")
os.environ["SOFFICE_PATH"] = str(_tmp / "no-soffice")   # 測試不依賴 LibreOffice
os.environ["MOCK_AI_DELAY_SEC"] = "0"
os.environ["LOG_DIR"] = str(_tmp / "logs")
os.environ["APP_ENV"] = "development"
os.environ["AUTH_MODE"] = "mock"
os.environ["S2L_ENV_FILE"] = ""          # 不讀 .env：測試一律是模擬環境（本機暫存資料庫、mock AI、沒有金鑰）
os.environ["YOUTUBE_CHECK"] = "false"            # 測試不連 YouTube（oEmbed 另外用假的回應測）

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pypdf import PdfWriter  # noqa: E402


def make_pdf(pages: int = 2) -> bytes:
    import io
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


@pytest.fixture(scope="session")
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def users(client) -> dict[str, int]:
    return {u["account"].lower(): u["user_id"] for u in client.get("/api/v1/mock/users").json()}   # key 用小寫：users["t001"]


@pytest.fixture
def as_user(client, users):
    """as_user("t001") 切換身分。"""
    def switch(account: str):
        client.cookies.set("mock_user", str(users[account]))
        return client
    yield switch
    client.cookies.clear()
