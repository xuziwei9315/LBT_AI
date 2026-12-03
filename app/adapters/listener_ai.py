"""把聽眾 AI 同學的程式（app/listener_ai/）接到本系統的介面。

  LISTENER_MODE=audience_ai      → AudienceListener（ListenerAI）
  STT_MODE=groq                  → GroqSpeechToText（SpeechToText）
  TRANSCRIPT_CLEAN_MODE=llm      → LLMTranscriptCleaner（TranscriptCleaner）

金鑰放在 .env（GROQ_API_KEY、LISTENER_GEMINI_API_KEY），見 自行搬動/本系統.env。
失敗時一律丟出例外：本系統會讓學生重錄（STT）、按「重新請聽眾 AI 出題」（聽眾 AI），或改用原始辨識結果（校正）。
"""
from pathlib import Path

from app.listener_ai import cleaner, core, stt
from app.ports.listener import ListenerContext, Question

_MIME = {".webm": "audio/webm", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".mp4": "audio/mp4",
         ".mp3": "audio/mpeg", ".wav": "audio/wav"}


class AudienceListener:
    """依老師設定的淺／中／深題數，照順序一題一題問；題數問完回傳 None（問答結束）。"""

    def __init__(self, client=None):
        self.client = client

    def next_question(self, ctx: ListenerContext) -> Question | None:
        plan = core.build_level_plan({"shallow_count": ctx.shallow_count, "medium_count": ctx.medium_count,
                                      "deep_count": ctx.deep_count})
        turn = len(ctx.qa) + 1
        if turn > len(plan):
            return None
        level = plan[turn - 1]
        logs = []
        for q in ctx.qa:
            logs += [{"role": "ai", "content": q.question}, {"role": "student", "content": q.answer}]
        result = core.generate_question(ctx.transcript, logs, level, turn, len(plan), client=self.client)
        return Question(difficulty=core.DIFFICULTY[level], text=core.format_utterance(result))


class GroqSpeechToText:
    def __init__(self, client=None):
        self.client = client

    def transcribe(self, audio_path: Path, language: str = "zh-TW") -> str:
        mime = _MIME.get(audio_path.suffix.lower(), "application/octet-stream")
        return stt.transcribe(audio_path, mime, client=self.client)


class LLMTranscriptCleaner:
    def __init__(self, client=None):
        self.client = client

    def clean(self, raw: str, reference: str) -> str:
        if not (reference or "").strip():
            return raw                     # 沒有教學教材文字可對照：不校正
        return cleaner.clean(raw, reference, client=self.client)
