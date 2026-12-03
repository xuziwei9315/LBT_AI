"""聽眾 AI 的出題邏輯（取自 audience_ai/services/audience_ai.py，邏輯相同）。

- 知識初始空白：只讀本場逐字稿與本場問答，不讀教材、講稿、評分依據（09 的 3-1）
- build_level_plan：依老師設定的淺／中／深題數排出題目順序（淺 → 中 → 深）
- generate_question：產生 {reaction, question}；format_utterance 合成一則存進 session_qa.question_text
"""
from app.listener_ai import llm, prompts

LEVEL_ORDER = [("shallow_count", "淺"), ("medium_count", "中"), ("deep_count", "深")]
DIFFICULTY = {"淺": 0, "中": 1, "深": 2}          # session_qa.difficulty
OPENING_USER_MESSAGE = "（我講解完了，請開始提問。）"
TEMPERATURE = 0.7                                # 口語提問，稍有變化較自然（原程式設定）


class AudienceAIError(Exception):
    """產生問題失敗。"""


def build_level_plan(counts: dict) -> list[str]:
    """例：shallow 2、medium 1、deep 0 → ["淺", "淺", "中"]"""
    plan = []
    for key, level in LEVEL_ORDER:
        plan.extend([level] * int(counts.get(key) or 0))
    return plan


def format_utterance(result: dict) -> str:
    """把 {reaction, question} 合成一則。"""
    reaction = (result.get("reaction") or "").strip()
    question = (result.get("question") or "").strip()
    return f"{reaction}\n{question}" if reaction else question


def generate_question(transcript: str, logs: list[dict], level: str, turn: int, total: int, client=None) -> dict:
    """transcript：逐字稿全文（聽眾 AI 唯一的知識來源）；logs：本場問答 [{role: ai|student, content}]。"""
    try:
        text = llm.chat(llm.profile(TEMPERATURE),
                        build_messages(transcript, logs, prompts.build_level_instruction(level, turn, total)),
                        client=client)
    except llm.LLMError as exc:
        raise AudienceAIError(str(exc)) from exc
    return parse_question(text)


def build_messages(transcript: str, logs: list[dict], level_instruction: str) -> list[dict]:
    messages = [{"role": "user", "content": OPENING_USER_MESSAGE}]
    for log in logs:
        role = "assistant" if log["role"] == "ai" else "user"
        if messages[-1]["role"] == role:
            messages[-1]["content"] += "\n" + log["content"]
        else:
            messages.append({"role": role, "content": log["content"]})
    if messages[-1]["role"] != "user":
        raise AudienceAIError("對話紀錄的最後一則必須是學生回答。")
    messages[-1]["content"] += "\n\n" + level_instruction
    return [{"role": "system", "content": prompts.build_system_prompt(transcript)}] + messages


def parse_question(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise AudienceAIError("模型沒有輸出任何內容。")
    obj = llm.find_json(text, "question")
    if obj and str(obj.get("question") or "").strip():
        return {"reaction": str(obj.get("reaction") or "").strip(), "question": str(obj["question"]).strip()}
    return {"reaction": "", "question": text}
