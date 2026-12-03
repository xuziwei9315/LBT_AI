"""逐字稿校正的 mock：只示範「依教學教材修正聽錯的詞」這個流程，不呼叫 AI。

規則和正式版一樣保守：只有正確的詞真的出現在學生的教學教材裡，才把聽錯的版本換掉；
不增加任何內容。正式版用語言模型實作（見 app/ports/transcript.py、docs/11 §5.2）。
"""

# 聽錯的寫法 → 正確的詞（示範用的同音、近音字）
_HOMOPHONES = {
    "光和作用": "光合作用", "也綠體": "葉綠體", "也綠素": "葉綠素", "案反應": "暗反應",
    "細包呼吸": "細胞呼吸", "力線體": "粒線體", "生太系": "生態系", "信杜": "信度", "效杜": "效度",
}


class MockTranscriptCleaner:
    def clean(self, raw: str, reference: str) -> str:
        text = raw
        for wrong, right in _HOMOPHONES.items():
            if wrong != right and wrong in text and right in (reference or ""):
                text = text.replace(wrong, right)
        return text


class NoTranscriptCleaner:
    """不校正（TRANSCRIPT_CLEAN_MODE=off）：直接用原始辨識結果。"""

    def clean(self, raw: str, reference: str) -> str:
        return raw
