"""評分 AI 的輸入資料與 AI 輸出結構（取自評分 AI 同學 scoring_ai/app/schemas.py，只留 AI 函式用得到的部分）。

同學程式裡的 HTTP 回應格式（CriterionOut、…Response）不需要：結果直接用本系統的 integration 檢查寫入資料庫。
"""
from typing import Literal

from pydantic import BaseModel, Field

LevelId = Literal[1, 2, 3, 4, 5, 6]


class Criterion(BaseModel):
    """task_criteria 的一列。"""
    level_id: LevelId
    criteria_content: str = Field(min_length=1)


class GenerateCriteriaRequest(BaseModel):
    task_id: int
    task_title: str
    description: str | None = None


class HandoutEvaluationRequest(BaseModel):
    handout_id: int
    handout_title: str
    extracted_text: str = Field(min_length=1)
    criteria: list[Criterion] = Field(min_length=1)


class TranscriptSegment(BaseModel):
    start_sec: float
    end_sec: float
    text: str


class TranscriptInput(BaseModel):
    full_text: str = Field(min_length=1)
    segments: list[TranscriptSegment] = Field(default_factory=list)


class QAInput(BaseModel):
    seq: int
    difficulty: Literal[0, 1, 2] = Field(description="0 淺 / 1 中 / 2 深")
    question_text: str
    answer_text: str


class TeachingEvaluationRequest(BaseModel):
    session_id: int
    transcript: TranscriptInput
    qa: list[QAInput] = Field(default_factory=list)
    criteria: list[Criterion] = Field(min_length=6, max_length=6)
    handout_text: str | None = None


# ---------- AI 結構化輸出（Gemini 結構化輸出用） ----------
# 這裡不用 Literal，改用整數範圍：JSON schema 較單純（type+minimum+maximum），Gemini 支援度最好；層級是否齊全由 core 檢查。

class _LLMCriterion(BaseModel):
    level_id: int = Field(ge=1, le=6, description="Bloom 層級編號 1–6")
    criteria_content: str


class LLMCriteriaOutput(BaseModel):
    criteria: list[_LLMCriterion]


class _LLMScoredItem(BaseModel):
    level_id: int = Field(ge=1, le=6, description="Bloom 層級編號 1–6")
    evidence: list[str]
    comment: str
    score: int = Field(ge=0, le=2, description="分數 0 / 1 / 2")


class LLMHandoutOutput(BaseModel):
    items: list[_LLMScoredItem]


class _LLMSummary(BaseModel):
    level_id: int = Field(ge=1, le=6, description="Bloom 層級編號 1–6")
    summary_text: str


class LLMTeachingOutput(BaseModel):
    items: list[_LLMScoredItem]
    summaries: list[_LLMSummary]


class LLMMaterialNotesOutput(BaseModel):
    """讀一段影片後整理的教學重點（本系統加的，2026-11-26；用來代替直接把長影片交給產生評分依據的那一步）。"""
    notes: str
