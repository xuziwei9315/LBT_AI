"""YouTube 影片連結：解析影片代碼、檢查能不能在系統內播放（嵌入）。

學習教材的影片只接受 YouTube 連結（2026-11-22 決議，見 09 的「決議摘要」）。
資料庫照 ER：material_type＝「影片」，material_file_url 存標準網址 https://www.youtube.com/watch?v=代碼。

伺服器端用 YouTube 的 oEmbed 檢查（不需要金鑰）：
- 200：可以嵌入播放，順便取得影片標題
- 401／403：影片擁有者不允許嵌入 → 系統內無法播放
- 400／404：影片不存在、已刪除或設為私人
- 連不上 YouTube（伺服器沒有對外網路等）：不擋，交給老師瀏覽器的播放器檢查
影片長度 oEmbed 拿不到，由老師瀏覽器的播放器讀取後送上來。
"""
import logging
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
          "youtube-nocookie.com", "www.youtube-nocookie.com"}
_PATH_PREFIXES = ("/embed/", "/shorts/", "/live/", "/v/", "/e/")

FORMAT_HINT = "請貼上 YouTube 影片網址，例如 https://www.youtube.com/watch?v=xxxxxxxxxxx 或 https://youtu.be/xxxxxxxxxxx"


def parse_video_id(text: str) -> str | None:
    """各種 YouTube 網址 → 11 碼影片代碼；不是 YouTube 影片網址時回傳 None。

    支援 watch?v=、youtu.be/、shorts/、embed/、live/，也接受直接貼上 11 碼代碼。
    播放清單網址（只有 list=、沒有 v=）不接受。
    """
    text = (text or "").strip()
    if _ID.match(text):
        return text
    if not re.match(r"^https?://", text, re.I):
        text = "https://" + text
    try:
        u = urlparse(text)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    candidate = None
    if host in ("youtu.be", "www.youtu.be"):
        candidate = u.path.strip("/").split("/")[0]
    elif host in _HOSTS:
        if u.path in ("/watch", "/watch/"):
            candidate = (parse_qs(u.query).get("v") or [""])[0]
        else:
            for prefix in _PATH_PREFIXES:
                if u.path.startswith(prefix):
                    candidate = u.path[len(prefix):].split("/")[0]
                    break
    return candidate if candidate and _ID.match(candidate) else None


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def video_id_of(stored_url: str) -> str | None:
    """資料庫裡的 material_file_url → 影片代碼（舊資料是檔案路徑時回傳 None）。"""
    return parse_video_id(stored_url) if stored_url.startswith("http") else None


@dataclass(frozen=True)
class CheckResult:
    status: str              # ok／not_embeddable／not_found／unchecked
    title: str | None = None

    @property
    def message(self) -> str | None:
        return {
            "not_embeddable": "影片擁有者不允許在其他網站播放，系統內無法播放。請到 YouTube 影片設定開啟「允許嵌入」，或換一部影片",
            "not_found": "找不到這部影片：可能已刪除、設為私人，或網址不完整。若是自己的影片，請設為「公開」或「不公開」（不要用「私人」）",
        }.get(self.status)


def check(video_id: str) -> CheckResult:
    """用 oEmbed 檢查影片能不能嵌入。關閉（YOUTUBE_CHECK=false）或連不上時回傳 unchecked。"""
    settings = get_settings()
    if not settings.youtube_check:
        return CheckResult("unchecked")
    try:
        r = httpx.get("https://www.youtube.com/oembed",
                      params={"url": watch_url(video_id), "format": "json"}, timeout=8.0)
    except httpx.HTTPError:
        log.warning("連不上 YouTube oEmbed，略過伺服器端檢查（影片 %s）", video_id)
        return CheckResult("unchecked")
    if r.status_code == 200:
        try:
            return CheckResult("ok", (r.json().get("title") or "").strip()[:100] or None)
        except ValueError:
            return CheckResult("ok")
    if r.status_code in (401, 403):
        return CheckResult("not_embeddable")
    if r.status_code in (400, 404):
        return CheckResult("not_found")
    log.warning("YouTube oEmbed 回傳 %s，略過伺服器端檢查（影片 %s）", r.status_code, video_id)
    return CheckResult("unchecked")
