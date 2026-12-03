from pathlib import Path
from typing import Protocol


class SpeechToText(Protocol):
    """語音轉文字（STT 負責人）。HTTP 接法見 app/adapters/http_clients.py 與 docs/11 §5。"""

    def transcribe(self, audio_path: Path, language: str = "zh-TW") -> str: ...
