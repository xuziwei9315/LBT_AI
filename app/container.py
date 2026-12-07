"""依設定選擇各 port 的實作。要換成正式版本時，只改這個檔案與 .env。"""
import logging
from functools import lru_cache

from fastapi import Depends, Request

from app.adapters.http_clients import HttpAuth, HttpEvaluator, HttpListener, HttpSpeechToText
from app.adapters.local_auth import LocalAuth
from app.adapters.scoring_ai import ScoringAiEvaluator
from app.adapters.listener_ai import AudienceListener, GroqSpeechToText, LLMTranscriptCleaner
from app.adapters.local_storage import LocalStorage
from app.adapters.mock_ai import MockEvaluator, MockListener
from app.adapters.mock_auth import MockAuth
from app.adapters.mock_stt import MockSpeechToText
from app.adapters.mock_transcript import MockTranscriptCleaner, NoTranscriptCleaner
from app.config import get_settings
from app.errors import ApiError
from app.ports import AuthProvider, CurrentUser, EvaluatorAI, FileStorage, ListenerAI, SpeechToText, TranscriptCleaner


def _pick(mode: str, name: str, options: dict):
    if mode not in options:
        raise RuntimeError(f"{name}_MODE={mode!r} 尚未實作，可用：{list(options)}")
    return options[mode]()


@lru_cache
def auth() -> AuthProvider:
    settings = get_settings()
    if settings.is_production and settings.auth_mode == "mock":
        raise RuntimeError("正式環境（APP_ENV=production）不可使用假登入，請設定 AUTH_MODE=local 或 http")
    if settings.is_production and settings.auth_mode == "local" and settings.secret_key == "dev-only-change-me":
        raise RuntimeError("正式環境要在 .env 設定 SECRET_KEY（隨機長字串）")
    return _pick(settings.auth_mode, "AUTH", {"local": LocalAuth, "mock": MockAuth, "http": HttpAuth})


@lru_cache
def stt() -> SpeechToText:
    return _pick(get_settings().stt_mode, "STT", {"mock": MockSpeechToText, "http": HttpSpeechToText,
                                                 "groq": GroqSpeechToText})


@lru_cache
def transcript_cleaner() -> TranscriptCleaner:
    return _pick(get_settings().transcript_clean_mode, "TRANSCRIPT_CLEAN",
                 {"mock": MockTranscriptCleaner, "off": NoTranscriptCleaner, "llm": LLMTranscriptCleaner})


@lru_cache
def listener() -> ListenerAI:
    return _pick(get_settings().listener_mode, "LISTENER", {"mock": MockListener, "http": HttpListener,
                                                           "audience_ai": AudienceListener})


@lru_cache
def evaluator() -> EvaluatorAI:
    return _pick(get_settings().evaluator_mode, "EVALUATOR", {"mock": MockEvaluator, "http": HttpEvaluator,
                                                                 "scoring_ai": ScoringAiEvaluator})


def material_reader():
    """評分 AI 要不要在老師加入影片時先讀（只有 scoring_ai 有，2026-11-26）。回傳 read_material(material_id) 或 None。"""
    return getattr(evaluator(), "read_material", None)


@lru_cache
def storage() -> FileStorage:
    s = get_settings()
    if s.storage_mode == "supabase":
        from app.adapters.supabase_storage import SupabaseStorage
        try:
            return SupabaseStorage(s.storage_dir, s.supabase_url, s.supabase_service_key, s.supabase_bucket,
                                   buckets=tuple(b.strip() for b in s.supabase_buckets.split(",") if b.strip()))
        except RuntimeError as e:
            # 設定有誤時退回本機儲存，系統照常運作（檔案暫存本機，重啟會清空），錯誤寫進紀錄
            logging.getLogger(__name__).error("Supabase Storage 設定有誤，暫時改用本機儲存：%s", e)
            return LocalStorage(s.storage_dir)
    if s.storage_mode != "local":
        raise RuntimeError(f"STORAGE_MODE 只能是 local 或 supabase，現在是 {s.storage_mode!r}")
    return LocalStorage(s.storage_dir)


# ---- FastAPI 依賴 ----

def optional_user(request: Request) -> CurrentUser | None:
    return auth().current_user(request)


def current_user(user: CurrentUser | None = Depends(optional_user)) -> CurrentUser:
    if user is None:
        raise ApiError(401, "NOT_LOGGED_IN", "請先登入")
    return user


def require_role(*roles: str):
    def checker(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise ApiError(403, "FORBIDDEN", "權限不足")
        return user
    return checker


teacher_only = require_role("teacher")
student_only = require_role("student")
admin_only = require_role("admin")
