"""給其他模組（主要是評分 AI）的資料讀取與結果寫入。

評分 AI 可以直接連資料庫寫入，也可以呼叫 /api/v1/integration 的 API；
兩種做法最後都由這裡的函式檢查格式後寫入，確保資料符合 ER（層次、分數範圍、狀態變化）。
mock 評分 AI 也走這裡。
"""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow, mark_session_submitted
from app.domain import BLOOM_LEVELS, HANDOUT_LEVELS, MAX_SCORE, TEACHING_LEVELS, MaterialType, SessionStatus
from app.errors import ApiError, not_found
from app.models import (
    EvaluationItem, EvaluationSummary, Handout, HandoutEvalItem, HandoutEvaluation, Material, SessionQA, Task,
    TaskCriteria, TaskMaterial, TeachingEvaluation, TeachingSession, Transcript,
)
from app.schemas import iso

API = "/api/v1/integration"


# ---------- 檢查 ----------

def _check_levels(given: list[int], expected: tuple[int, ...], what: str) -> None:
    if sorted(given) != sorted(expected):
        raise ApiError(422, "INVALID_LEVELS",
                       f"{what}必須剛好包含層次 {list(expected)} 各一筆，收到 {sorted(given)}")


def _check_scores(items: list[dict]) -> None:
    for it in items:
        if not isinstance(it["score"], int) or not 0 <= it["score"] <= MAX_SCORE:
            raise ApiError(422, "INVALID_SCORE", f"層次 {it['level_id']} 的分數必須是 0、1、2（顯示為 0／0.5／1）")


def _levels(levels) -> list[dict]:
    return [{"level_id": lv, "name": BLOOM_LEVELS[lv]} for lv in levels]


# ---------- 讀取 ----------

def criteria(db: Session, task_id: int) -> list[dict]:
    rows = db.scalars(select(TaskCriteria).where(TaskCriteria.task_id == task_id).order_by(TaskCriteria.level_id)).all()
    return [{"level_id": c.level_id, "content": c.criteria_content} for c in rows]


def _material_dict(m: Material) -> dict:
    """學習教材：PDF 有 download_url；影片是 YouTube 連結（youtube_url），沒有檔案可下載。"""
    video = m.material_type == MaterialType.VIDEO
    return {"material_id": m.material_id, "title": m.material_title, "type": m.material_type,
            "duration_sec": m.duration_sec,
            "youtube_url": m.material_file_url if video else None,
            "file_key": None if video else m.material_file_url,
            "download_url": None if video else f"{API}/materials/{m.material_id}/file"}


def task_context(db: Session, task_id: int) -> dict:
    """建立評分依據需要的資料：任務與學習教材。"""
    t = db.get(Task, task_id)
    if t is None:
        raise not_found("任務")
    mats = db.scalars(select(Material).join(TaskMaterial, TaskMaterial.material_id == Material.material_id)
                      .where(TaskMaterial.task_id == task_id).order_by(Material.material_id)).all()
    return {
        "task_id": t.task_id, "title": t.task_title, "description": t.description or "",
        "status": t.task_status, "published_at": iso(t.published_at),
        "materials": [_material_dict(m) for m in mats],
        "criteria": criteria(db, task_id),
        "levels": _levels(TEACHING_LEVELS),
    }


def _handout_dict(h: Handout) -> dict:
    return {"handout_id": h.handout_id, "student_id": h.user_id, "task_id": h.task_id, "version": h.version,
            "title": h.handout_title, "type": h.handout_type, "uploaded_at": iso(h.handout_uploaded_at),
            "extracted_text": h.extracted_text or "", "file_key": h.handout_file_url,
            "download_url": f"{API}/handouts/{h.handout_id}/file"}


def handout_context(db: Session, handout_id: int) -> dict:
    """評量教學教材需要的資料：教學教材文字與任務評分依據。"""
    h = db.get(Handout, handout_id)
    if h is None:
        raise not_found("教學教材")
    return {**_handout_dict(h), "criteria": criteria(db, h.task_id), "levels": _levels(HANDOUT_LEVELS),
            "evaluated": db.get(HandoutEvaluation, handout_id) is not None}


def session_context(db: Session, session_id: int) -> dict:
    """評量教學需要的資料：逐字稿、問答紀錄、教學教材、評分依據。"""
    s = db.get(TeachingSession, session_id)
    if s is None:
        raise not_found("教學場次")
    h = db.get(Handout, s.handout_id)
    t = db.get(Task, h.task_id)
    tr = db.scalar(select(Transcript).where(Transcript.session_id == session_id))
    qa = db.scalars(select(SessionQA).where(SessionQA.session_id == session_id).order_by(SessionQA.seq)).all()
    ev = db.scalar(select(TeachingEvaluation).where(TeachingEvaluation.session_id == session_id))
    return {
        "session_id": s.session_id, "student_id": h.user_id, "task_id": t.task_id, "status": s.session_status,
        "started_at": iso(s.started_at), "ended_at": iso(s.ended_at),
        "question_counts": {"shallow": t.shallow_count, "medium": t.medium_count, "deep": t.deep_count},
        "transcript": tr.full_text if tr else "",
        "segments": json.loads(tr.segments) if tr and tr.segments else [],
        "qa": [{"seq": q.seq, "difficulty": q.difficulty, "question": q.question_text, "answer": q.answer_text}
               for q in qa],
        "handout": _handout_dict(h),
        "criteria": criteria(db, t.task_id),
        "levels": _levels(TEACHING_LEVELS),
        "evaluated": ev is not None,
        "summarized": s.session_status == SessionStatus.SUMMARIZED,
    }


def pending(db: Session) -> dict[str, list[int]]:
    """還在等評分 AI 處理的項目（評分 AI 若用輪詢方式工作，可定期查這裡）。"""
    from app.modules import recovery   # 避免循環 import（recovery → container → mock_ai → 這裡）
    todo = recovery.pending(db)
    summ = db.scalars(select(TeachingSession.session_id)
                      .where(TeachingSession.session_status == SessionStatus.EVALUATED)).all()
    return {"tasks": todo["tasks"], "handouts": todo["handouts"], "sessions": todo["sessions"],
            "sessions_waiting_summary": list(summ)}


# ---------- 寫入 ----------

def save_criteria(db: Session, task_id: int, items: list[dict]) -> None:
    """任務評分依據：6 筆（level 1～6）。可重複送出，會覆蓋舊的內容。"""
    if db.get(Task, task_id) is None:
        raise not_found("任務")
    _check_levels([i["level_id"] for i in items], TEACHING_LEVELS, "評分依據")
    for it in items:
        row = db.get(TaskCriteria, (task_id, it["level_id"]))
        if row is None:
            db.add(TaskCriteria(task_id=task_id, level_id=it["level_id"], criteria_content=it["content"]))
        else:
            row.criteria_content = it["content"]
    db.commit()


def save_handout_evaluation(db: Session, handout_id: int, items: list[dict]) -> None:
    """教學教材評量：3 筆（level 1、2、4），分數 0／1／2。每一版只能評一次。"""
    if db.get(Handout, handout_id) is None:
        raise not_found("教學教材")
    if db.get(HandoutEvaluation, handout_id) is not None:
        raise ApiError(409, "ALREADY_EVALUATED", "這一版教學教材已經有評量結果")
    _check_levels([i["level_id"] for i in items], HANDOUT_LEVELS, "教學教材評量")
    _check_scores(items)
    db.add(HandoutEvaluation(handout_id=handout_id, handout_evaluated_at=utcnow()))
    db.flush()
    for it in items:
        db.add(HandoutEvalItem(handout_id=handout_id, level_id=it["level_id"],
                               handout_score=it["score"], handout_comment=it.get("comment", "")))
    db.commit()


def save_session_evaluation(db: Session, session_id: int, items: list[dict]) -> int:
    """教學評量：6 筆（level 1～6），分數 0／1／2。完成後場次變成「已評分」。回傳 eval_id。"""
    s = db.get(TeachingSession, session_id)
    if s is None:
        raise not_found("教學場次")
    if db.scalar(select(TeachingEvaluation).where(TeachingEvaluation.session_id == session_id)):
        raise ApiError(409, "ALREADY_EVALUATED", "這一場教學已經有評量結果")
    if s.session_status != SessionStatus.QA_DONE:
        raise ApiError(409, "NOT_READY", f"場次狀態是「{s.session_status}」，問答完成後才能評分")
    _check_levels([i["level_id"] for i in items], TEACHING_LEVELS, "教學評量")
    _check_scores(items)
    mark_session_submitted(db, session_id)     # 舊的場次（修正前就問答完成的）也補上「已送出」
    ev = TeachingEvaluation(session_id=session_id, ai_evaluated_at=utcnow())
    db.add(ev)
    db.flush()
    for it in items:
        db.add(EvaluationItem(eval_id=ev.eval_id, level_id=it["level_id"],
                              ai_score=it["score"], ai_comment=it.get("comment", "")))
    s.session_status = SessionStatus.EVALUATED
    db.commit()
    return ev.eval_id


def save_session_summaries(db: Session, session_id: int, items: list[dict]) -> None:
    """Bloom 重點摘要：6 筆（level 1～6），不含分數（老師評分前會看到）。完成後場次變成「已摘要」。"""
    s = db.get(TeachingSession, session_id)
    if s is None:
        raise not_found("教學場次")
    ev = db.scalar(select(TeachingEvaluation).where(TeachingEvaluation.session_id == session_id))
    if ev is None:
        raise ApiError(409, "NOT_READY", "請先送出教學評量分數，再送摘要")
    if s.session_status == SessionStatus.SUMMARIZED:
        raise ApiError(409, "ALREADY_SUMMARIZED", "這一場教學已經有摘要")
    _check_levels([i["level_id"] for i in items], TEACHING_LEVELS, "重點摘要")
    for it in items:
        db.add(EvaluationSummary(eval_id=ev.eval_id, level_id=it["level_id"], summary_text=it["text"]))
    s.session_status = SessionStatus.SUMMARIZED
    db.commit()
