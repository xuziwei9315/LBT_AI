from itertools import count
from pathlib import Path

_SAMPLES = [
    # 第一句故意有「聽錯」的詞（光和作用、也綠體），示範逐字稿校正（教學教材裡有正確的詞才會修正）
    "今天我要教的是光和作用，它是在也綠體裡面進行的，需要陽光、水和二氧化碳。",
    "今天我要介紹的主題，是這個單元最核心的概念。首先，它的定義是……",
    "接下來說明它為什麼重要。主要的原因有兩個，第一是……第二是……",
    "舉一個生活中的例子，就像我們平常在……的時候，其實就用到了這個原理。",
    "最後整理一下重點：這個概念包含三個部分，彼此之間的關係是……",
    "我覺得這個問題可以從兩個角度來看，一個是原因，另一個是結果。",
]
_n = count()


class MockSpeechToText:
    """假語音轉文字：不辨識內容，依序回傳範例句子，讓流程能走完。"""

    def transcribe(self, audio_path: Path, language: str = "zh-TW") -> str:
        size_kb = audio_path.stat().st_size / 1024
        return f"{_SAMPLES[next(_n) % len(_SAMPLES)]}（模擬逐字稿，錄音 {size_kb:.0f} KB）"
