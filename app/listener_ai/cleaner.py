"""逐字稿校正（09 的 15-22）：用學生的教學教材當詞彙參考，修正語音辨識聽錯的詞。

規則（docs/11 §5.2）：只改發音相近、聽錯的詞；不補學生沒講的內容、不改寫句子、不修正學生講錯的觀念。
本系統另外有防護：AI 改的地方要發音相近才保留（keep_sound_alike，2026-11-27）；校正後比原文長 20% 以上就不採用、失敗就用原文（app/modules/teaching/service.py）。
"""
import re as _re
from difflib import SequenceMatcher

from pypinyin import lazy_pinyin

from app.listener_ai import llm

REFERENCE_LIMIT = 6000          # 教學教材文字最多帶多少字（免費額度保護）

SYSTEM = """你是語音辨識的校對員。使用者會給你一段「學生口語講解的語音辨識結果」和一份「參考詞彙來源」（學生自己的講稿）。

語音辨識常把發音相近的詞聽錯，例如「光合作用」被聽成「光和作用」。你的工作只有一件事：
把聽錯的詞，改成參考詞彙來源裡發音相近的正確寫法。

規則（一定要遵守）：
1. 只能替換「發音相近、明顯聽錯」的詞；其他字一個都不要改，標點也盡量不動。
2. 不能增加或刪除任何內容，不能改寫句子、不能潤飾、不能補上講稿裡有但學生沒講的東西。
3. 學生講錯的觀念、用詞不精確的地方，照原樣保留（這是評分的一部分）。
4. 參考詞彙來源只用來對照「正確寫法」，不是要你照著寫。
5. 和講稿無關的話（閒聊、口頭禪、不雅用語、發音不像講稿任何詞的內容）照原樣保留，絕不能換成講稿裡的詞。
6. 沒有需要修正的地方，就原文輸出。

只輸出 JSON：{"text": "校正後的全文"}"""


def clean(raw: str, reference: str, client=None) -> str:
    user = (f"<語音辨識結果>\n{raw}\n</語音辨識結果>\n\n"
            f"<參考詞彙來源>\n{(reference or '')[:REFERENCE_LIMIT]}\n</參考詞彙來源>")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    obj = llm.find_json(llm.chat(llm.profile(0.0), messages, client=client), "text")
    if not obj or not isinstance(obj.get("text"), str):
        raise llm.LLMError("校正結果格式不正確")
    return obj["text"].strip()


# ---------- 本系統的防護：AI 改的詞發音要相近（2026-11-27） ----------
# 實測：學生說「去你媽」，Whisper 聽成「請你媽」，AI 校正卻改成教材裡的「光合作用」（發音完全不同）。
# 提示詞已經寫了只改發音相近的詞，但 AI 不一定照做，所以由程式逐處比對：
# 發音相近的修改（光和→光合、也綠體→葉綠體）保留；發音不像、增加或刪除內容的修改退回原文。
_CJK = _re.compile(r"[㐀-鿿]")
_PUNCT = _re.compile(r"^[\s\W_]*$")


def _sound(ch: str) -> str:
    """一個字的近似發音：不分聲調；zh/z、ch/c、sh/s、n/l、-ng/-n 視為相同（台灣口音常見）。"""
    p = lazy_pinyin(ch)[0].lower().replace("v", "u")
    for a, b in (("zh", "z"), ("ch", "c"), ("sh", "s")):
        if p.startswith(a):
            p = b + p[len(a):]
    if p.startswith("n"):
        p = "l" + p[1:]
    return p[:-1] if p.endswith("ng") else p


def _sounds_alike(old: str, new: str) -> bool:
    if len(old) != len(new) or not old:
        return False
    if not all(_CJK.match(c) for c in old + new):
        return False
    return all(_sound(a) == _sound(b) for a, b in zip(old, new))


def keep_sound_alike(raw: str, cleaned: str) -> tuple[str, list[tuple[str, str]]]:
    """只保留發音相近的替換（標點的調整也保留），其他改動退回原文。回傳（結果, 被退回的（原文, AI 改成））。"""
    out, rejected = [], []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, raw, cleaned, autojunk=False).get_opcodes():
        old, new = raw[i1:i2], cleaned[j1:j2]
        if tag == "equal":
            out.append(old)
        elif _PUNCT.match(old) and _PUNCT.match(new):
            out.append(new)
        elif tag == "replace" and _sounds_alike(old, new):
            out.append(new)
        else:
            out.append(old)
            rejected.append((old, new))
    return "".join(out), rejected
