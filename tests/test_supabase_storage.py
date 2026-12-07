"""STORAGE_MODE=supabase：用假的 Supabase Storage（記憶體）測上傳、重啟後下載回來、刪除、中文檔名。"""
import io
import json
from urllib.parse import unquote

import httpx
import pytest

from app.adapters.supabase_storage import SupabaseStorage, remote_name

BUCKETS = ("handouts", "materials")


class FakeSupabase:
    """objects 的 key 是「bucket/物件名稱」。"""
    def __init__(self, key="sb_secret_test"):
        self.key = key
        self.objects: dict[str, bytes] = {}
        self.calls: list[str] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["apikey"] == self.key
        assert req.headers.get("Authorization") == (f"Bearer {self.key}" if self.key.startswith("eyJ") else None)
        path = unquote(req.url.path)
        self.calls.append(f"{req.method} {path}")
        name = None
        for b in BUCKETS:
            for p in (f"/storage/v1/object/authenticated/{b}/", f"/storage/v1/object/{b}/"):
                if path.startswith(p):
                    name = f"{b}/{path[len(p):]}"
        if req.method == "POST" and path.startswith("/storage/v1/object/list/"):
            b = path.rsplit("/", 1)[1]
            assert b in BUCKETS
            prefix = f"{b}/" + json.loads(req.content)["prefix"].rstrip("/") + "/"
            out, seen = [], set()
            for n in self.objects:
                if n.startswith(prefix):
                    rest = n[len(prefix):]
                    head = rest.split("/")[0]
                    if head in seen:
                        continue
                    seen.add(head)
                    out.append({"name": head, "id": "x" if "/" not in rest else None})
            return httpx.Response(200, json=out)
        if req.method == "DELETE" and path.rsplit("/", 1)[1] in BUCKETS and path.count("/") == 4:
            b = path.rsplit("/", 1)[1]
            for n in json.loads(req.content)["prefixes"]:
                self.objects.pop(f"{b}/{n}", None)
            return httpx.Response(200, json=[])
        if req.method == "POST" and name is not None:
            assert req.headers.get("x-upsert") == "true"
            assert all(ord(c) < 128 for c in name), "物件名稱不能有中文"
            self.objects[name] = req.content
            return httpx.Response(200, json={"Key": name})
        if req.method == "GET" and name is not None:
            if name in self.objects:
                return httpx.Response(200, content=self.objects[name])
            return httpx.Response(400, json={"statusCode": "404", "error": "not_found"})
        return httpx.Response(500)


@pytest.fixture()
def fake():
    return FakeSupabase()


def make(fake, tmp_path, sub="a"):
    client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    return SupabaseStorage(tmp_path / sub, "https://proj.supabase.co", fake.key, "materials", client=client)


def test_upload_then_restart_downloads(fake, tmp_path):
    s = make(fake, tmp_path, "first")
    key = "handouts/2/1/v1_光合作用講稿.pptx"
    assert s.save_stream(key, io.BytesIO(b"hello"), 100) == 5
    assert "handouts/" + remote_name("2/1/v1_光合作用講稿.pptx") in fake.objects    # 存進 handouts bucket

    # 模擬重啟：本機快取是空的，要從雲端下載回來
    s2 = make(fake, tmp_path, "second")
    p = s2.local_path(key)
    assert p.read_bytes() == b"hello"
    assert s2.exists(key)


def test_too_large_not_uploaded(fake, tmp_path):
    s = make(fake, tmp_path)
    with pytest.raises(ValueError):
        s.save_stream("materials/1/a.pdf", io.BytesIO(b"x" * 10), 5)
    assert fake.objects == {}
    assert not s.local.local_path("materials/1/a.pdf").exists()


def test_sync_after_direct_write(fake, tmp_path):
    s = make(fake, tmp_path)
    key = "settings/auto_assign_tasks.json"
    assert not s.local_path(key).exists()
    p = s.local_path(key)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("[11]", encoding="utf-8")
    s.sync(key)
    assert fake.objects["materials/_system/settings/auto_assign_tasks.json"] == b"[11]"
    assert make(fake, tmp_path, "other").local_path(key).read_text(encoding="utf-8") == "[11]"


def test_missing_is_cached_briefly(fake, tmp_path):
    s = make(fake, tmp_path)
    assert not s.exists("settings/none.json")
    n = len(fake.calls)
    assert not s.exists("settings/none.json")
    assert len(fake.calls) == n          # 30 秒內不再問一次


def test_delete_folder(fake, tmp_path):
    s = make(fake, tmp_path)
    s.save_stream("materials/7/講義.pdf", io.BytesIO(b"pdf"), 100)
    p = s.local_path("materials/7/ai_notes.json")
    p.write_text("{}", encoding="utf-8")
    s.sync("materials/7/ai_notes.json")
    s.save_stream("materials/8/keep.pdf", io.BytesIO(b"keep"), 100)
    s.delete("materials/7")
    assert set(fake.objects) == {"materials/8/keep.pdf"}      # bucket materials 裡的 8/keep.pdf
    assert not s.local.local_path("materials/7").exists()


def test_remote_name_ascii_unchanged():
    assert remote_name("materials/12/lecture.pdf") == "materials/12/lecture.pdf"
    assert remote_name("handouts/1/2/v1_講稿.pptx").isascii()


def test_masked_key_rejected(tmp_path):
    with pytest.raises(RuntimeError):
        SupabaseStorage(tmp_path, "https://proj.supabase.co", "sb_secret_abc••••", "materials")


def test_container_falls_back_to_local(monkeypatch):
    from app import container
    from app.adapters.local_storage import LocalStorage
    from app.config import get_settings
    monkeypatch.setenv("STORAGE_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "sb_secret_abc••")
    get_settings.cache_clear()
    container.storage.cache_clear()
    try:
        assert isinstance(container.storage(), LocalStorage)
    finally:
        for k in ("STORAGE_MODE", "SUPABASE_URL", "SUPABASE_SERVICE_KEY"):
            monkeypatch.delenv(k)
        get_settings.cache_clear()
        container.storage.cache_clear()



def test_bucket_mapping(fake, tmp_path):
    s = make(fake, tmp_path)
    assert s._locate("handouts/2/1/a.pdf") == ("handouts", "2/1/a.pdf")
    assert s._locate("materials/9/ai_notes.json") == ("materials", "9/ai_notes.json")
    assert s._locate("settings/auto_assign_tasks.json") == ("materials", "_system/settings/auto_assign_tasks.json")
    s.delete("handouts")                  # 不會刪整個 bucket
    assert not any(c.startswith("DELETE") for c in fake.calls)


def test_legacy_jwt_key_sends_authorization(tmp_path):
    fake = FakeSupabase(key="eyJhbGciOiJIUzI1NiJ9.test.sig")
    s = make(fake, tmp_path)
    s.save_stream("materials/1/a.pdf", io.BytesIO(b"x"), 10)
    assert "materials/1/a.pdf" in fake.objects


def test_check(fake, tmp_path, caplog):
    import logging
    caplog.set_level(logging.INFO)
    assert make(fake, tmp_path).check()
    assert "bucket handouts 可以存取" in caplog.text

    bad = FakeSupabase()
    s = SupabaseStorage(tmp_path / "x", "https://proj.supabase.co", "sb_secret_wrong", "materials",
                        client=httpx.Client(transport=httpx.MockTransport(
                            lambda req: httpx.Response(403, json={"message": "Invalid key"}))))
    assert not s.check()
    assert "存取失敗（403）" in caplog.text
