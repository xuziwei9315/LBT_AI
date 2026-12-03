from typing import Protocol


class TranscriptCleaner(Protocol):
    """逐字稿校正（2026-11-25 起由我整合實作，可沿用聽眾 AI 程式的 llm.chat；規則見 docs/11 §5.2）。

    語音辨識常把發音相近的詞聽錯（例如「光和作用」→「光合作用」）。校正時把學生自己的
    教學教材文字當作「詞彙參考」，只修正聽錯的詞，**不能補上學生沒講的內容**：
    聽眾 AI 的知識要從學生講的話開始（09 的 3-1），評分 AI 也要評學生真正講了什麼。
    校正失敗時丟出例外即可，系統會改用原始辨識結果。
    """

    def clean(self, raw: str, reference: str) -> str: ...
