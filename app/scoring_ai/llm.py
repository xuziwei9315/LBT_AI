"""呼叫 Gemini 並取得結構化（Pydantic）輸出。

邏輯取自評分 AI 同學 scoring_ai/app/llm.py：結構化 JSON 輸出、溫度 0、思考深度、截斷／拒答／格式錯誤的判斷與中文訊息。
差別：同學用 google-genai 套件，這裡改用 httpx 直接呼叫 Gemini 的 REST API（本系統已有，不用多裝套件）；
金鑰與模型從本系統設定讀（app/config.py 的 SCORING_*）。

輸入可以是純文字，也可以是「文字、影片連結、PDF」混合的區塊清單：
  {"kind": "text",  "text": "..."}
  {"kind": "video", "uri": "https://www.youtube.com/watch?v=..."}   # Gemini 直接讀影片內容
  {"kind": "video", "uri": "...", "start": 900, "end": 1800}        # 只讀其中一段（秒）
  {"kind": "pdf",   "data": b"..."}                                   # Gemini 直接讀 PDF

暫時性問題（逾時、連不上、429、5xx）丟 EvaluatorTemporaryError：本系統會隔一段時間自動再送（app/modules/recovery.py）。
"""
import base64
import logging
import time
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.ports.evaluator import EvaluatorTemporaryError

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_sleep = time.sleep          # 測試時換掉，不用真的等


class LLMError(Exception):
    """AI 沒有產出可用結果。retryable：只有「輸出格式或層級不對」這種重試有機會成功的錯誤才為 True。"""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _to_parts(user: "str | list[dict]") -> list[dict]:
    if isinstance(user, str):
        return [{"text": user}]
    parts = []
    for b in user:
        if b["kind"] == "text":
            parts.append({"text": b["text"]})
        elif b["kind"] == "video":
            part = {"fileData": {"fileUri": b["uri"]}}
            if b.get("end") is not None:           # 只看影片的一段（長影片切段讀，2026-11-26）
                part["videoMetadata"] = {"startOffset": f"{int(b.get('start') or 0)}s", "endOffset": f"{int(b['end'])}s"}
            parts.append(part)
        elif b["kind"] == "pdf":
            parts.append({"inlineData": {"mimeType": "application/pdf", "data": base64.b64encode(b["data"]).decode()}})
        else:
            raise ValueError(f"未知的內容區塊：{b['kind']}")
    return parts


def _error_message(res: httpx.Response) -> str:
    try:
        body = res.json()
        if isinstance(body, list) and body:
            body = body[0]
        return body["error"]["message"][:300]
    except (ValueError, KeyError, TypeError, IndexError):
        return res.text[:300]


def structured_call(system: str, user: "str | list[dict]", output_model: type[T], thinking: str | None = None,
                    client: httpx.Client | None = None) -> T:
    s = get_settings()
    if not s.scoring_gemini_api_key:
        raise LLMError("尚未設定評分 AI 的金鑰（.env 的 SCORING_GEMINI_API_KEY）")
    config = {
        "responseMimeType": "application/json",
        "responseJsonSchema": output_model.model_json_schema(),
        "maxOutputTokens": s.scoring_max_tokens,
        "temperature": s.scoring_temperature,
    }
    media = (s.scoring_media_resolution or "").lower()
    if media in ("low", "medium", "high") and not isinstance(user, str) and any(b["kind"] == "video" for b in user):
        config["mediaResolution"] = f"MEDIA_RESOLUTION_{media.upper()}"   # 影片太長時預設解析度會一直 503（config.py 的說明）
    level = (thinking or s.scoring_thinking or "").lower()
    if level in ("minimal", "low", "medium", "high"):
        config["thinkingConfig"] = {"thinkingLevel": level}
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": _to_parts(user)}],
            "generationConfig": config}

    started = time.monotonic()
    http = client or httpx.Client(timeout=s.scoring_timeout_sec)
    try:
        # 同學的設定：Google 端暫時過載（503）或限流（429）時，等 2、4…秒（最多 10 秒）再試，總共 SCORING_HTTP_ATTEMPTS 次
        attempts = max(1, s.scoring_http_attempts)
        for n in range(attempts):
            try:
                res = http.post(API.format(model=s.scoring_model), json=body,
                                headers={"x-goog-api-key": s.scoring_gemini_api_key})
            except httpx.TimeoutException as e:
                raise EvaluatorTemporaryError(f"Gemini 超過 {s.scoring_timeout_sec:.0f} 秒沒有回應（影片或教材太長時可能發生）") from e
            except httpx.HTTPError as e:
                raise EvaluatorTemporaryError(f"連不上 Gemini：{type(e).__name__}") from e
            if res.status_code not in (429, 503) or n == attempts - 1:
                break
            log.info("Gemini 回 %s，%s 秒後再試（第 %s 次）", res.status_code, min(2 * 2 ** n, 10), n + 2)
            _sleep(min(2 * 2 ** n, 10))
    finally:
        if client is None:
            http.close()

    if res.status_code == 429:
        raise EvaluatorTemporaryError("Gemini 額度用完或請求太頻繁（免費額度有每日與每分鐘上限），稍後自動再試")
    if res.status_code >= 500:
        raise EvaluatorTemporaryError(f"Gemini 目前太忙或暫時無法使用（{res.status_code}），系統會稍後自動再送：{_error_message(res)}")
    if res.status_code in (401, 403):
        raise LLMError("Gemini 金鑰無效或沒有權限，請檢查 .env 的 SCORING_GEMINI_API_KEY")
    if res.status_code >= 400:
        raise LLMError(f"Gemini 拒絕了這次請求（{res.status_code}）：{_error_message(res)}")

    data = res.json()
    cand = (data.get("candidates") or [{}])[0]
    finish = cand.get("finishReason")
    usage = data.get("usageMetadata") or {}
    log.info("評分 AI 呼叫 Gemini %.1f 秒 model=%s finish=%s in=%s out=%s thoughts=%s", time.monotonic() - started,
             s.scoring_model, finish, usage.get("promptTokenCount"), usage.get("candidatesTokenCount"),
             usage.get("thoughtsTokenCount"))
    block = (data.get("promptFeedback") or {}).get("blockReason")
    if block:
        raise LLMError(f"AI 拒絕處理此內容（{block}）")
    if finish == "MAX_TOKENS":
        raise LLMError("AI 輸出超過長度上限被截斷，請調高 SCORING_MAX_TOKENS、降低 SCORING_THINKING 或縮短輸入內容")
    if finish not in (None, "STOP"):
        raise LLMError(f"AI 沒有正常完成（{finish}），內容可能被安全機制擋下")

    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought")).strip()
    if not text:
        raise LLMError("AI 沒有回傳內容", retryable=True)
    try:
        return output_model.model_validate_json(text)
    except ValidationError as e:
        raise LLMError(f"AI 輸出格式不符：{e.error_count()} 個欄位錯誤", retryable=True) from e
