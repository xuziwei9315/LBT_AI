"""評分 AI 的三個功能：產生評分依據、講義評分、教學評分。

取自評分 AI 同學 scoring_ai/app/service.py：格式或層級不對時重試（最多 SCORING_MAX_ATTEMPTS 次），
拒答、截斷、金鑰問題不重試。差別：改成一般函式（本系統在背景執行緒呼叫），回傳 AI 的結構化輸出，
由 app/adapters/scoring_ai.py 轉成本系統的格式寫入資料庫。
"""
from pydantic import BaseModel

from app.config import get_settings

from . import prompts
from .llm import LLMError, structured_call
from .rubric import HANDOUT_LEVEL_IDS, TEACHING_LEVEL_IDS
from .schemas import (
    GenerateCriteriaRequest, HandoutEvaluationRequest, LLMCriteriaOutput, LLMHandoutOutput, LLMMaterialNotesOutput,
    LLMTeachingOutput,
    TeachingEvaluationRequest,
)


def _check_levels(items: list[BaseModel], expected: tuple[int, ...], what: str) -> None:
    got = sorted(i.level_id for i in items)
    if got != sorted(expected):
        raise LLMError(f"AI 的{what}層級不正確：預期 {list(expected)}，實際 {got}", retryable=True)


def _call_with_retry(system, user, model, validate, thinking=None, client=None):
    """只重試「輸出格式或層級不對」這類重試有機會成功的錯誤；拒答、截斷、金鑰、額度問題重試只會重複花錢。"""
    last_err: LLMError | None = None
    for _ in range(max(1, get_settings().scoring_max_attempts)):
        try:
            out = structured_call(system, user, model, thinking=thinking, client=client)
            validate(out)
            return out
        except LLMError as e:
            last_err = e
            if not e.retryable:
                break
    assert last_err is not None
    raise last_err


class _Resolved:
    def __init__(self, blocks: list[dict]):
        self.blocks = blocks


def generate_criteria(req: GenerateCriteriaRequest, materials: list[list[dict]], client=None) -> LLMCriteriaOutput:
    """materials：每份教材的內容區塊（app/adapters/scoring_ai.py 依教材類型產生，格式同同學的 materials.py）。"""
    out = _call_with_retry(
        prompts.CRITERIA_SYSTEM,
        prompts.build_criteria_user(req, [_Resolved(b) for b in materials]),
        LLMCriteriaOutput,
        lambda o: _check_levels(o.criteria, TEACHING_LEVEL_IDS, "評分依據"),
        thinking=get_settings().scoring_thinking_criteria,
        client=client,
    )
    out.criteria.sort(key=lambda c: c.level_id)
    return out


def evaluate_handout(req: HandoutEvaluationRequest, client=None) -> LLMHandoutOutput:
    out = _call_with_retry(
        prompts.HANDOUT_SYSTEM, prompts.build_handout_user(req), LLMHandoutOutput,
        lambda o: _check_levels(o.items, HANDOUT_LEVEL_IDS, "評分"), client=client,
    )
    out.items.sort(key=lambda i: i.level_id)
    return out


def evaluate_teaching(req: TeachingEvaluationRequest, client=None) -> LLMTeachingOutput:
    def validate(o: LLMTeachingOutput) -> None:
        _check_levels(o.items, TEACHING_LEVEL_IDS, "評分")
        _check_levels(o.summaries, TEACHING_LEVEL_IDS, "摘要")

    out = _call_with_retry(prompts.TEACHING_SYSTEM, prompts.build_teaching_user(req), LLMTeachingOutput, validate,
                           client=client)
    out.items.sort(key=lambda i: i.level_id)
    out.summaries.sort(key=lambda s: s.level_id)
    return out


def material_notes(title: str, uri: str, start_sec: float | None = None, end_sec: float | None = None,
                   client=None) -> str:
    """讀一段影片，回傳整理好的教學重點（本系統加的，2026-11-26，見 prompts.MATERIAL_NOTES_SYSTEM）。"""
    video = {"kind": "video", "uri": uri}
    if end_sec is not None:
        video.update(start=start_sec or 0, end=end_sec)
    blocks = [video, {"kind": "text", "text": prompts.build_material_notes_user(title, start_sec, end_sec)}]

    def validate(o: LLMMaterialNotesOutput) -> None:
        if len(o.notes.strip()) < 50:
            raise LLMError("AI 整理的影片重點太短，可能沒有讀到影片內容", retryable=True)

    out = _call_with_retry(prompts.MATERIAL_NOTES_SYSTEM, blocks, LLMMaterialNotesOutput, validate,
                           thinking=get_settings().scoring_thinking_criteria, client=client)
    return out.notes.strip()
