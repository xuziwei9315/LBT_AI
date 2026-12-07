"""檔案存在 Supabase Storage（STORAGE_MODE=supabase，2026-12-08）。

為什麼：Render 免費方案沒有永久硬碟，閒置休眠或重新部署後本機檔案會清空（學生的教學教材、
settings/auto_assign_tasks.json、影片 AI 筆記）。改成存在 Supabase Storage，伺服器重啟也不會不見。

用資料庫負責人已建好的私有 bucket（2026-12-08 確認，都是空的）：
- handouts/…  → bucket「handouts」（學生的教學教材），物件路徑去掉開頭的 handouts/
- materials/… → bucket「materials」（老師的學習教材 PDF、影片 AI 筆記）
- 其他（settings/auto_assign_tasks.json）→ bucket「materials」的 _system/ 底下
bucket 名稱可用 SUPABASE_BUCKETS 改（逗號分隔），其他檔案放哪個 bucket 用 SUPABASE_BUCKET 改。

做法：本機資料夾（STORAGE_DIR）當快取，程式其他地方照樣用 local_path() 拿到本機路徑。
- save_stream：先寫本機，再上傳。
- local_path：本機沒有就從 Supabase 下載回來。
- 直接用 local_path() 寫檔的地方（自動加入設定、AI 筆記），寫完呼叫 sync(key) 上傳。
- 只用 Storage，不動資料庫的資料表。

Supabase 的物件名稱不能有中文等字元，所以每一段路徑用 URL 編碼、再把 % 換成 !（例如
「光合作用.pptx」→「!E5!85!89...pptx」）。英數字的路徑維持原樣。
"""
import logging
import shutil
import threading
import time
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

import httpx

from app.adapters.local_storage import LocalStorage

log = logging.getLogger(__name__)
_MISS_TTL = 30.0          # 確認雲端沒有的檔案，30 秒內不再問一次（自動加入設定每次建帳號都會讀）


def remote_name(key: str) -> str:
    return "/".join(quote(seg, safe="").replace("%", "!") for seg in key.strip("/").split("/"))


class SupabaseStorage:
    def __init__(self, cache_root: Path, url: str, service_key: str, bucket: str,
                 client: httpx.Client | None = None, timeout: float = 120.0,
                 buckets: tuple[str, ...] = ("handouts", "materials")):
        if not url or not service_key or not bucket:
            raise RuntimeError("STORAGE_MODE=supabase 需要 SUPABASE_URL、SUPABASE_SERVICE_KEY、SUPABASE_BUCKET")
        if not service_key.isascii() or any(c.isspace() for c in service_key):
            # 2026-12-08 實際遇到：從 Supabase 畫面複製到被遮住的金鑰（後半是 •），送出時整個伺服器啟動失敗
            raise RuntimeError("SUPABASE_SERVICE_KEY 格式不對（含非英數字或空白，可能複製到畫面上遮住的版本），"
                               "請用 Supabase 金鑰旁的複製按鈕重新複製")
        self.local = LocalStorage(cache_root)
        self.base = url.rstrip("/") + "/storage/v1"
        self.bucket = bucket                  # 不屬於 buckets 的檔案放這裡（_system/ 底下）
        self.buckets = set(buckets)
        self.http = client or httpx.Client(timeout=timeout)
        # 新版金鑰（sb_secret_…）只放 apikey 標頭；舊版 service_role 是 JWT（eyJ…），兩個標頭都放
        self.headers = {"apikey": service_key}
        if service_key.startswith("eyJ"):
            self.headers["Authorization"] = f"Bearer {service_key}"
        self._miss: dict[str, float] = {}
        self._lock = threading.Lock()

    # ---- 雲端 ----
    def _locate(self, key: str) -> tuple[str, str]:
        """key → (bucket, bucket 裡的路徑)。"""
        head, _, rest = key.strip("/").partition("/")
        if head in self.buckets:
            return head, rest
        return self.bucket, f"_system/{key.strip('/')}"

    def _obj_url(self, key: str, authenticated: bool = False) -> str:
        bucket, path = self._locate(key)
        mid = "object/authenticated" if authenticated else "object"
        return f"{self.base}/{mid}/{bucket}/{quote(remote_name(path), safe='/')}"

    def _upload(self, key: str, path: Path) -> None:
        with open(path, "rb") as f:
            r = self.http.post(self._obj_url(key), content=f.read(),
                               headers={**self.headers, "x-upsert": "true",
                                        "Content-Type": "application/octet-stream"})
        if r.status_code >= 300:
            raise RuntimeError(f"上傳到 Supabase Storage 失敗（{r.status_code}）：{r.text[:200]}")
        self._miss.pop(key, None)

    def _download(self, key: str, path: Path) -> bool:
        if time.monotonic() - self._miss.get(key, -_MISS_TTL) < _MISS_TTL:
            return False
        try:
            with self.http.stream("GET", self._obj_url(key, authenticated=True), headers=self.headers) as r:
                if r.status_code != 200:
                    if r.status_code not in (400, 404):
                        log.warning("從 Supabase Storage 下載 %s 失敗（%s）", key, r.status_code)
                    self._miss[key] = time.monotonic()
                    return False
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + ".download")
                with open(tmp, "wb") as out:
                    for chunk in r.iter_bytes():
                        out.write(chunk)
                tmp.replace(path)
                return True
        except Exception as e:            # 連不上或設定有誤：當作沒有，不讓頁面出錯
            log.warning("從 Supabase Storage 讀 %s 失敗，先當作沒有：%s", key, e)
            return False

    def _list(self, bucket: str, prefix: str) -> list[str]:
        """bucket 裡 prefix 底下所有物件（遞迴），回傳雲端名稱。"""
        names, folders = [], [remote_name(prefix)]
        while folders:
            folder = folders.pop()
            r = self.http.post(f"{self.base}/object/list/{bucket}", headers=self.headers,
                               json={"prefix": folder, "limit": 1000, "offset": 0})
            if r.status_code != 200:
                break
            for item in r.json():
                full = f"{folder}/{item['name']}"
                (names if item.get("id") else folders).append(full)
        return names

    def check(self) -> bool:
        """啟動時呼叫：每個 bucket 試著列出內容，結果寫進紀錄（Render 的 Logs 看得到）。失敗不擋啟動。"""
        ok = True
        for b in sorted(self.buckets | {self.bucket}):
            try:
                r = self.http.post(f"{self.base}/object/list/{b}", headers=self.headers,
                                   json={"prefix": "", "limit": 1, "offset": 0})
                if r.status_code == 200:
                    log.info("Supabase Storage 檢查：bucket %s 可以存取", b)
                    continue
                log.error("Supabase Storage 檢查：bucket %s 存取失敗（%s）：%s", b, r.status_code, r.text[:200])
            except Exception as e:            # 不論什麼錯誤都不擋啟動
                log.error("Supabase Storage 檢查：bucket %s 連不上或設定有誤（%s）", b, e)
            ok = False
        return ok

    # ---- FileStorage 介面 ----
    def local_path(self, key: str) -> Path:
        path = self.local.local_path(key)
        if not path.exists():
            with self._lock:
                if not path.exists():
                    self._download(key, path)
        return path

    def save_stream(self, key: str, src: BinaryIO, max_bytes: int) -> int:
        size = self.local.save_stream(key, src, max_bytes)
        try:
            self._upload(key, self.local.local_path(key))
        except BaseException:
            self.local.delete(key)
            raise
        return size

    def sync(self, key: str) -> None:
        """直接寫了 local_path(key) 之後呼叫，把檔案上傳。"""
        self._upload(key, self.local.local_path(key))

    def exists(self, key: str) -> bool:
        return self.local_path(key).is_file()

    def delete(self, key: str) -> None:
        path = self.local.local_path(key)
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
        try:
            bucket, path = self._locate(key)
            if not path:                      # 不刪整個 bucket
                return
            names = [remote_name(path)] + self._list(bucket, path)
            r = self.http.request("DELETE", f"{self.base}/object/{bucket}", headers=self.headers,
                                  json={"prefixes": names})
            if r.status_code >= 300:
                log.warning("刪除 Supabase Storage 的 %s 失敗（%s）", key, r.status_code)
        except Exception as e:
            log.warning("刪除 Supabase Storage 的 %s 時出錯：%s", key, e)
        self._miss[key] = time.monotonic()
