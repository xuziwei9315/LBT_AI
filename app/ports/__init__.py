"""對外接口（port）。

這裡只定義「我需要別人提供什麼」，不寫實作。
實作放在 app/adapters/，由 app/container.py 依 .env 選擇 mock 或正式版本。
分工或做法改變時，通常只需要新增／替換 adapter，不必改功能模組。
"""
from app.ports.auth import AuthProvider, CurrentUser
from app.ports.evaluator import EvaluatorAI, EvaluatorTemporaryError
from app.ports.listener import ListenerAI, ListenerContext, QAItem, Question
from app.ports.storage import FileStorage
from app.ports.stt import SpeechToText
from app.ports.transcript import TranscriptCleaner

__all__ = [
    "AuthProvider", "CurrentUser", "EvaluatorAI", "EvaluatorTemporaryError", "FileStorage",
    "ListenerAI", "ListenerContext", "QAItem", "Question", "SpeechToText", "TranscriptCleaner",
]
