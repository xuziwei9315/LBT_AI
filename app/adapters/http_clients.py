"""用 HTTP 呼叫其他組的服務（*_MODE=http）。請求與回應格式見 docs/11。

每個請求都帶 `X-API-Key: INTEGRATION_API_KEY`（有設定時），對方可以用來確認是本系統呼叫。
`client` 參數給測試注入假的 httpx.Client。
"""
import logging
import mimetypes
import threading
import time
from pathlib import Path

import httpx
from fastapi import Request

from app.config import get_settings
from app.ports.auth import CurrentUser
from app.ports.listener import ListenerContext, Question

log = logging.getLogger(__name__)


def _client(client: httpx.Client | None) -> httpx.Client:
    if client is not None:
        return client
    s = get_settings()
    headers = {"X-API-Key": s.integration_api_key} if s.integration_api_key else {}
    return httpx.Client(timeout=s.http_timeout_sec, headers=headers)


def _require(url: str, name: str) -> str:
    if not url:
        raise RuntimeError(f"{name}_MODE=http 但沒有設定 {name}_URL")
    return url


class HttpSpeechToText:
    """POST {STT_URL}，multipart：audio（音檔）、language → {"text": "辨識結果"}"""

    def __init__(self, url: str | None = None, client: httpx.Client | None = None):
        self.url = _require(url if url is not None else get_settings().stt_url, "STT")
        self.client = _client(client)

    def transcribe(self, audio_path: Path, language: str = "zh-TW") -> str:
        mime = mimetypes.guess_type(audio_path.name)[0] or "application/octet-stream"
        with audio_path.open("rb") as f:
            r = self.client.post(self.url, files={"audio": (audio_path.name, f, mime)}, data={"language": language})
        r.raise_for_status()
        text = r.json().get("text")
        if not isinstance(text, str):
            raise ValueError("STT 回應缺少 text")
        return text


class HttpListener:
    """POST {LISTENER_URL}，JSON 為 ListenerContext → {"question": {"difficulty": 0|1|2, "text": "…"}} 或 {"question": null}"""

    def __init__(self, url: str | None = None, client: httpx.Client | None = None):
        self.url = _require(url if url is not None else get_settings().listener_url, "LISTENER")
        self.client = _client(client)

    def next_question(self, ctx: ListenerContext) -> Question | None:
        body = {
            "session_id": ctx.session_id,
            "question_counts": {"shallow": ctx.shallow_count, "medium": ctx.medium_count, "deep": ctx.deep_count},
            "transcript": ctx.transcript,
            "qa": [{"difficulty": q.difficulty, "question": q.question, "answer": q.answer} for q in ctx.qa],
        }
        r = self.client.post(self.url, json=body)
        r.raise_for_status()
        q = r.json().get("question")
        if q is None:
            return None
        if q.get("difficulty") not in (0, 1, 2) or not str(q.get("text", "")).strip():
            raise ValueError(f"聽眾 AI 回傳的題目格式不正確：{q}")
        return Question(difficulty=q["difficulty"], text=q["text"].strip())


class HttpEvaluator:
    """通知評分 AI 開始處理；對方回 2xx 後在背景評分，再用 /api/v1/integration 寫回結果（或直接寫資料庫）。

    POST {EVALUATOR_URL}/task-criteria        {"task_id", "context_url", "result_url"}
    POST {EVALUATOR_URL}/handout-evaluations  {"handout_id", "context_url", "result_url"}
    POST {EVALUATOR_URL}/session-evaluations  {"session_id", "context_url", "result_url", "summary_url"}
    """

    def __init__(self, url: str | None = None, client: httpx.Client | None = None):
        self.url = _require(url if url is not None else get_settings().evaluator_url, "EVALUATOR").rstrip("/")
        self.client = _client(client)
        self.api = get_settings().public_base_url.rstrip("/") + "/api/v1/integration"

    def _notify(self, path: str, body: dict) -> None:
        r = self.client.post(f"{self.url}/{path}", json=body)
        r.raise_for_status()

    def build_task_criteria(self, task_id: int) -> None:
        self._notify("task-criteria", {"task_id": task_id, "context_url": f"{self.api}/tasks/{task_id}",
                                       "result_url": f"{self.api}/tasks/{task_id}/criteria"})

    def evaluate_handout(self, handout_id: int) -> None:
        self._notify("handout-evaluations", {"handout_id": handout_id,
                                             "context_url": f"{self.api}/handouts/{handout_id}",
                                             "result_url": f"{self.api}/handouts/{handout_id}/evaluation"})

    def evaluate_session(self, session_id: int) -> None:
        self._notify("session-evaluations", {"session_id": session_id,
                                             "context_url": f"{self.api}/sessions/{session_id}",
                                             "result_url": f"{self.api}/sessions/{session_id}/evaluation",
                                             "summary_url": f"{self.api}/sessions/{session_id}/summaries"})


class HttpAuth:
    """GET {AUTH_VERIFY_URL}，轉送瀏覽器的 Cookie 與 Authorization 標頭。

    已登入 → 200 {"user_id": users.user_id, "role": "teacher"|"student"|"admin", "name", "account"}
    未登入 → 401。結果快取 30 秒，避免每個請求都去問登入服務。
    """
    CACHE_SEC = 30

    def __init__(self, url: str | None = None, client: httpx.Client | None = None):
        self.url = _require(url if url is not None else get_settings().auth_verify_url, "AUTH_VERIFY")
        self.client = _client(client)
        self._cache: dict[tuple, tuple[float, CurrentUser | None]] = {}
        self._lock = threading.Lock()

    def current_user(self, request: Request) -> CurrentUser | None:
        headers = {k: v for k in ("cookie", "authorization") if (v := request.headers.get(k))}
        if not headers:
            return None
        key = tuple(sorted(headers.items()))
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < self.CACHE_SEC:
                return hit[1]
        user = self._ask(headers)
        with self._lock:
            if len(self._cache) > 1000:
                self._cache.clear()
            self._cache[key] = (now, user)
        return user

    def _ask(self, headers: dict) -> CurrentUser | None:
        r = self.client.get(self.url, headers=headers)
        if r.status_code in (401, 403):
            return None
        r.raise_for_status()
        d = r.json()
        if d.get("role") not in ("teacher", "student", "admin") or not isinstance(d.get("user_id"), int):
            log.error("登入服務回傳格式不正確：%s", d)
            return None
        return CurrentUser(id=d["user_id"], role=d["role"], name=d.get("name", ""), account=d.get("account", ""))
