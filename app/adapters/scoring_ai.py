"""評分 AI（EVALUATOR_MODE=scoring_ai）：同學的 AI 函式放在同一支程式裡（09 的 15-7），不另開服務。

我們從資料庫讀資料 → 交給 app/scoring_ai（提示詞與評分邏輯是同學的）→ 用 app/modules/integration
的同一套檢查寫入（層次、分數範圍、狀態）。

格式轉換（資料庫不改）：
- 評分依據：我們的 content ↔ 同學的 criteria_content
- 逐字稿分段：我們存 offset_sec／duration_sec，同學要 start_sec／end_sec
- 問答：question／answer ↔ question_text／answer_text
- 學習教材：PDF 讀檔後直接交給 Gemini；影片（2026-11-26 改）在老師加入時先由評分 AI 逐段看過、整理成文字重點
  （read_material），產生評分依據時交的是重點。原因：長影片＋PDF 一次送 Gemini 會一直 503（docs/10 的 A15）

接法取自 2026-11-23 試接成功的版本（git tag scoring-ai-trial-ok），差別只在不經過 HTTP。
錯誤：暫時性問題（逾時、429、5xx）→ EvaluatorTemporaryError，系統自動再送；其他（金鑰、資料不完整）不重送，老師畫面顯示原因。
"""
import logging

from sqlalchemy import select

from app.db import SessionLocal
from app.domain import BLOOM_LEVELS, HANDOUT_LEVELS, TEACHING_LEVELS, MaterialType
from app.models import Material, Task, TaskMaterial
from app.modules.integration import service as integ
from app.modules.materials import ai_notes
from app.scoring_ai import core
from app.scoring_ai.schemas import (
    Criterion, GenerateCriteriaRequest, HandoutEvaluationRequest, QAInput, TeachingEvaluationRequest, TranscriptInput,
    TranscriptSegment,
)

log = logging.getLogger(__name__)


class ScoringAiError(RuntimeError):
    """資料不完整、評分 AI 讀不到教材等（不會自動重試）。"""


class ScoringAiEvaluator:
    def __init__(self, client=None):
        self.client = client          # 測試時注入假的 httpx.Client

    @staticmethod
    def _criteria(db, task_id: int) -> list[Criterion]:
        return [Criterion(level_id=c["level_id"], criteria_content=c["content"]) for c in integ.criteria(db, task_id)]

    def _ensure_criteria(self, task_id: int) -> list[Criterion]:
        """評分講義或教學前，評分依據一定要先有；沒有就先產生（例如發布時產生失敗）。"""
        with SessionLocal() as db:
            have = self._criteria(db, task_id)
        if len(have) < len(TEACHING_LEVELS):
            log.info("任務 %s 還沒有評分依據，先產生再評分", task_id)
            self.build_task_criteria(task_id)
            with SessionLocal() as db:
                have = self._criteria(db, task_id)
        return have

    # ---------- 0. 讀教材（老師加入影片時，2026-11-26） ----------

    def read_material(self, material_id: int) -> None:
        """讀一部影片、逐段整理成文字重點存起來（app/modules/materials/ai_notes.py）。已讀完就跳過；
        中途失敗時已讀好的片段會保留，重試只讀剩下的。"""
        with ai_notes.lock(material_id):
            with SessionLocal() as db:
                m = db.get(Material, material_id)
                if m is None or m.material_type != MaterialType.VIDEO or ai_notes.ready(m):
                    return
                db.expunge(m)
            ai_notes.mark_running(material_id, True)
            try:
                old = ai_notes.load(m)
                parts = [p for p in (old or {}).get("parts", [])]
                done = {(p.get("start"), p.get("end")) for p in parts}
                for span in ai_notes.plan(m.duration_sec):
                    start, end = span if span else (None, None)
                    if (start, end) in done:
                        continue
                    notes = core.material_notes(m.material_title, m.material_file_url, start, end, client=self.client)
                    parts.append({"start": start, "end": end, "notes": notes})
                    parts.sort(key=lambda p: p.get("start") or 0)
                    ai_notes.save(m, parts, complete=False)      # 每讀完一段就存，失敗重來不用重讀
                ai_notes.save(m, parts, complete=True)
                log.info("評分 AI 已讀完教材 %s（%s 段）", material_id, len(parts))
            finally:
                ai_notes.mark_running(material_id, False)

    # ---------- 1. 評分依據 ----------

    def build_task_criteria(self, task_id: int) -> None:
        from app import container          # 放在這裡：container 也會 import 這個檔案
        storage = container.storage()
        with SessionLocal() as db:
            videos = db.scalars(select(Material.material_id)
                                .join(TaskMaterial, TaskMaterial.material_id == Material.material_id)
                                .where(TaskMaterial.task_id == task_id, Material.material_type == MaterialType.VIDEO)).all()
        for mid in videos:                 # 影片先讀成重點（加入時已讀過就直接用；沒讀過的在這裡補讀）
            self.read_material(mid)
        with SessionLocal() as db:
            t = db.get(Task, task_id)
            if t is None:
                raise ScoringAiError(f"找不到任務 {task_id}")
            mats = db.query(Material).join(TaskMaterial, TaskMaterial.material_id == Material.material_id) \
                .filter(TaskMaterial.task_id == task_id).order_by(Material.material_id).all()
            blocks = []
            for m in mats:
                head = {"kind": "text",
                        "text": f'<material id="{m.material_id}" type="{m.material_type}" title="{m.material_title}">'}
                if m.material_type == MaterialType.VIDEO:
                    notes = ai_notes.ready(m)
                    if notes is None:
                        raise ScoringAiError(f"影片教材 {m.material_id} 還沒有讀完，無法產生評分依據")
                    head["text"] = (f'<material id="{m.material_id}" type="影片（評分 AI 看過影片後整理的重點）" '
                                    f'title="{m.material_title}">')
                    body = {"kind": "text", "text": ai_notes.as_text(notes)}
                elif m.material_type == MaterialType.PDF:
                    pdf = storage.local_path(m.material_file_url)
                    if not pdf.is_file():          # 在別台電腦上傳的（docs/10 的 A15）
                        raise ScoringAiError(f"學習教材「{m.material_title}」的檔案不在這台電腦上（可能是在另一台電腦上傳的），"
                                             "評分 AI 讀不到；請在這台電腦重新上傳，或把檔案複製到 storage 資料夾後按「重新產生」")
                    body = {"kind": "pdf", "data": pdf.read_bytes()}
                else:
                    log.warning("任務 %s 的教材 %s 是 %s（舊格式），評分 AI 無法讀取，略過", task_id, m.material_id, m.material_type)
                    continue
                blocks.append([head, body, {"kind": "text", "text": "</material>"}])
            req = GenerateCriteriaRequest(task_id=t.task_id, task_title=t.task_title, description=t.description or None)
        if not blocks:
            raise ScoringAiError(f"任務 {task_id} 沒有評分 AI 讀得到的學習教材（YouTube 或 PDF）")
        out = core.generate_criteria(req, blocks, client=self.client)
        with SessionLocal() as db:
            integ.save_criteria(db, task_id, [{"level_id": c.level_id, "content": c.criteria_content.strip()}
                                              for c in out.criteria])
        log.info("評分 AI 已產生任務 %s 的評分依據", task_id)

    # ---------- 2. 教學教材 ----------

    def evaluate_handout(self, handout_id: int) -> None:
        with SessionLocal() as db:
            ctx = integ.handout_context(db, handout_id)
        if ctx["evaluated"]:
            return
        if not ctx["extracted_text"].strip():
            raise ScoringAiError(f"教學教材 {handout_id} 抽不到文字，評分 AI 無法評分")
        criteria = [c for c in self._ensure_criteria(ctx["task_id"]) if c.level_id in HANDOUT_LEVELS]
        out = core.evaluate_handout(HandoutEvaluationRequest(
            handout_id=handout_id, handout_title=ctx["title"], extracted_text=ctx["extracted_text"], criteria=criteria),
            client=self.client)
        _log_evidence("handout", handout_id, out.items)
        with SessionLocal() as db:
            if integ.handout_context(db, handout_id)["evaluated"]:     # 等候期間別的程序已寫入
                return
            integ.save_handout_evaluation(db, handout_id, [
                {"level_id": i.level_id, "score": i.score, "comment": i.comment.strip()} for i in out.items])
        log.info("評分 AI 完成教學教材評分：handout %s", handout_id)

    # ---------- 3. 教學 ----------

    def evaluate_session(self, session_id: int) -> None:
        with SessionLocal() as db:
            ctx = integ.session_context(db, session_id)
        if ctx["evaluated"] and ctx["summarized"]:
            return
        criteria = self._ensure_criteria(ctx["task_id"])
        segments = []
        for s in ctx["segments"]:
            start = float(s.get("offset_sec") or 0)
            segments.append(TranscriptSegment(start_sec=start, end_sec=start + float(s.get("duration_sec") or 0),
                                              text=s.get("text", "")))
        req = TeachingEvaluationRequest(
            session_id=session_id,
            transcript=TranscriptInput(full_text=ctx["transcript"] or " ", segments=segments),
            qa=[QAInput(seq=q["seq"], difficulty=q["difficulty"], question_text=q["question"], answer_text=q["answer"])
                for q in ctx["qa"] if q["answer"]],
            criteria=criteria,
            handout_text=ctx["handout"]["extracted_text"] or None,
        )
        out = core.evaluate_teaching(req, client=self.client)
        _log_evidence("session", session_id, out.items)
        with SessionLocal() as db:
            now = integ.session_context(db, session_id)
            if not now["evaluated"]:
                integ.save_session_evaluation(db, session_id, [
                    {"level_id": i.level_id, "score": i.score, "comment": i.comment.strip()} for i in out.items])
            if not now["summarized"]:
                integ.save_session_summaries(db, session_id, [
                    {"level_id": s.level_id, "text": s.summary_text.strip()} for s in out.summaries])
        log.info("評分 AI 完成教學評分：session %s", session_id)


def _log_evidence(kind: str, item_id: int, items) -> None:
    """評分的原文依據（evidence）資料庫沒有欄位，先寫進紀錄檔方便查（09 的 15-16）。"""
    for i in items:
        if i.evidence:
            log.info("評分依據原文 %s %s 第 %s 層（%s）：%s", kind, item_id, i.level_id,
                     BLOOM_LEVELS.get(i.level_id, ""), " ／ ".join(i.evidence)[:500])
