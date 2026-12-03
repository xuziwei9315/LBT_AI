"""假 AI（聽眾 AI、評分 AI）。只為了讓教師與學生資料流能完整走一遍。

mock 評分 AI 透過 app/modules/integration 寫入 ER 的評量相關資料表（和正式評分 AI 呼叫 API 的檢查相同）。
分數是依內容長度與雜湊產生的假資料，沒有任何評量意義。
"""
import hashlib
import logging
import time

from app.config import get_settings
from app.db import SessionLocal
from app.domain import BLOOM_LEVELS, HANDOUT_LEVELS, TEACHING_LEVELS
from app.modules.integration import service as integration
from app.ports.listener import ListenerContext, Question

log = logging.getLogger(__name__)

_QUESTIONS = {
    0: ["你剛剛提到的重點，可以用更簡單的話再說一次嗎？",
        "這個概念的定義是什麼？",
        "可以舉一個生活中的例子嗎？"],
    1: ["為什麼會這樣？背後的原因是什麼？",
        "你剛剛說的這兩個部分，彼此之間有什麼關係？",
        "如果條件改變了，結果會有什麼不同？"],
    2: ["你覺得這個方法有什麼限制或缺點？",
        "如果要用這個概念解決一個新的問題，你會怎麼做？",
        "有沒有其他的解釋方式？你覺得哪一種比較好，為什麼？"],
}


class MockListener:
    """依任務設定的題數，先問淺、再問中、最後問深。"""

    def next_question(self, ctx: ListenerContext) -> Question | None:
        plan = [0] * ctx.shallow_count + [1] * ctx.medium_count + [2] * ctx.deep_count
        asked = len(ctx.qa)
        if asked >= len(plan):
            return None
        level = plan[asked]
        nth = sum(1 for d in plan[:asked] if d == level)
        bank = _QUESTIONS[level]
        return Question(difficulty=level, text=bank[nth % len(bank)])


def _fake_score(seed: str, level: int, length: int) -> int:
    h = int(hashlib.sha256(f"{seed}:{level}".encode()).hexdigest(), 16)
    base = 0 if length < 30 else 1 if length < 300 else 2
    return max(0, min(2, base - (h % 3 == 0) + (level <= 2 and h % 5 == 0)))


_COMMENT = {
    0: "內容尚未展現此層次，建議補充說明。",
    1: "部分展現此層次，可以再多舉例或說明原因。",
    2: "充分展現此層次，說明清楚完整。",
}


class MockEvaluator:
    """寫入方式和評分 AI 呼叫 /api/v1/integration 相同（共用 app/modules/integration）。"""

    def _wait(self) -> None:
        delay = get_settings().mock_ai_delay_sec
        if delay > 0:
            time.sleep(delay)

    def build_task_criteria(self, task_id: int) -> None:
        with SessionLocal() as db:
            integration.save_criteria(db, task_id, [
                {"level_id": lv, "content": f"（模擬）學生能在教學中展現「{BLOOM_LEVELS[lv]}」層次。"}
                for lv in TEACHING_LEVELS])

    def evaluate_handout(self, handout_id: int) -> None:
        self._wait()
        with SessionLocal() as db:
            ctx = integration.handout_context(db, handout_id)
            if ctx["evaluated"]:
                return
            items = []
            for lv in HANDOUT_LEVELS:
                s = _fake_score(f"h{handout_id}", lv, len(ctx["extracted_text"]))
                items.append({"level_id": lv, "score": s,
                              "comment": f"【{BLOOM_LEVELS[lv]}】{_COMMENT[s]}（模擬評語）"})
            integration.save_handout_evaluation(db, handout_id, items)

    def evaluate_session(self, session_id: int) -> None:
        self._wait()
        with SessionLocal() as db:
            ctx = integration.session_context(db, session_id)
            if ctx["evaluated"]:
                return
            length = len(ctx["transcript"]) + sum(len(q["answer"]) for q in ctx["qa"])
            items = []
            for lv in TEACHING_LEVELS:
                s = _fake_score(f"s{session_id}", lv, length)
                items.append({"level_id": lv, "score": s,
                              "comment": f"【{BLOOM_LEVELS[lv]}】{_COMMENT[s]}（模擬評語）"})
            integration.save_session_evaluation(db, session_id, items)
            integration.save_session_summaries(db, session_id, [
                {"level_id": lv, "text": f"（模擬摘要）學生在「{BLOOM_LEVELS[lv]}」層次的講解重點：說明了主要概念，"
                                         f"並回答聽眾 AI 的提問。實際內容待評分 AI 接上後產生。"}
                for lv in TEACHING_LEVELS])
        log.info("mock 評分完成：session %s", session_id)
