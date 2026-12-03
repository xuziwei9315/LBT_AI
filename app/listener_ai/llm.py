"""呼叫 Groq／Gemini（OpenAI 相容的 chat/completions）。

邏輯取自 audience_ai/services/llm.py：503 自動重試一次、429／413 等錯誤給中文訊息、去掉 <think> 區塊、
從輸出找 JSON。差別：改用 httpx（本系統已有），金鑰與模型從本系統設定讀（app/config.py）。
"""
import json
import re
import time
from dataclasses import dataclass

import httpx

from app.config import get_settings

PROVIDERS = {
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "llama-3.3-70b-versatile"),
    # 聽眾 AI 同學的註解：gemini-2.5 系列不開放新帳號；3.5／3.6／3.8-flash 免費方案常回 503，lite 版穩定且快
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-3.5-flash-lite"),
}
MAX_TOKENS = 2048


class LLMError(Exception):
    """LLM 呼叫失敗（連線、額度、格式）。"""


@dataclass(frozen=True)
class Profile:
    provider: str
    url: str
    key: str
    model: str
    temperature: float


def profile(temperature: float) -> Profile:
    """依設定選服務：LISTENER_LLM_PROVIDER 指定的優先，沒有金鑰就換另一個。"""
    s = get_settings()
    keys = {"groq": s.groq_api_key, "gemini": s.listener_gemini_api_key}
    wanted = (s.listener_llm_provider or "").lower()
    for name in ([wanted] if wanted in PROVIDERS else []) + ["gemini", "groq"]:
        if keys.get(name):
            url, default_model = PROVIDERS[name]
            return Profile(name, url, keys[name], s.listener_model or default_model, temperature)
    raise LLMError("尚未設定聽眾 AI 的金鑰（.env 的 LISTENER_GEMINI_API_KEY 或 GROQ_API_KEY）")


def chat(p: Profile, messages: list[dict], json_mode: bool = True, max_tokens: int | None = None,
         client: httpx.Client | None = None) -> str:
    payload = {"model": p.model, "messages": messages, "temperature": p.temperature,
               "max_tokens": max_tokens or MAX_TOKENS}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    http = client or httpx.Client(timeout=get_settings().listener_timeout_sec)
    try:
        for attempt in range(2):             # 服務暫時忙碌（503）時自動重試一次
            try:
                res = http.post(p.url, json=payload, headers={"Authorization": f"Bearer {p.key}"})
            except httpx.TimeoutException as exc:
                raise LLMError(f"{p.provider} 回應逾時（模型可能太忙），請稍後再試。") from exc
            except httpx.HTTPError as exc:
                raise LLMError(f"無法連線到 {p.provider}：{exc}") from exc
            if res.status_code != 503 or attempt == 1:
                break
            time.sleep(3)
    finally:
        if client is None:
            http.close()

    if res.status_code == 503:
        raise LLMError(f"{p.provider} 的模型 {p.model} 目前太忙（503），請稍後再試。")
    if res.status_code == 429:
        raise LLMError(f"{p.provider} 免費額度暫時用完（請求太頻繁），請稍等一分鐘再試。")
    if res.status_code == 413:
        raise LLMError(f"{p.provider}：送出的文字太長，超過免費方案上限。")
    if res.status_code >= 400:
        raise LLMError(f"{p.provider} 回傳錯誤 {res.status_code}：{_error_detail(res)}")
    try:
        text = res.json()["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"{p.provider} 回傳格式無法解析。") from exc
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def _error_detail(res: httpx.Response) -> str:
    """Groq 回傳 {"error": {...}}；Gemini 有時回傳 [{"error": {...}}]。"""
    try:
        body = res.json()
    except ValueError:
        return res.text[:300]
    if isinstance(body, list) and body:
        body = body[0]
    if isinstance(body, dict) and isinstance(body.get("error"), dict) and body["error"].get("message"):
        return body["error"]["message"]
    return res.text[:300]


def find_json(text: str, required_key: str | None = None) -> dict | None:
    """在模型輸出中找出第一個 JSON 物件（容許前後多餘文字、```json 區塊）。找不到回傳 None。"""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text or ""):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text, i)
        except ValueError:
            continue
        if isinstance(obj, dict) and (required_key is None or required_key in obj):
            return obj
    return None
