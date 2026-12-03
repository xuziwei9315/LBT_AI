from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class QAItem:
    difficulty: int          # 0 淺 1 中 2 深
    question: str
    answer: str


@dataclass(frozen=True)
class ListenerContext:
    """聽眾 AI 產生下一題需要的資料。聽眾 AI 知識從空白開始，只看學生講的內容。"""
    session_id: int
    shallow_count: int
    medium_count: int
    deep_count: int
    transcript: str
    qa: list[QAItem] = field(default_factory=list)


@dataclass(frozen=True)
class Question:
    difficulty: int
    text: str


class ListenerAI(Protocol):
    """聽眾 AI（AI 組負責）。回傳下一題；問答結束時回傳 None。

    題數、難度順序、何時結束都由 AI 組決定，我這端只負責顯示與記錄。
    """

    def next_question(self, ctx: ListenerContext) -> Question | None: ...
