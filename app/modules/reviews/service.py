"""教師查看學習狀態與人工評分。

盲評規則（流程圖 v2）：
- 評分前：只看 Bloom 重點摘要（evaluation_summaries，不含分數）、逐字稿、問答、學生的教學教材。
- 送出後：才顯示 AI 評分（教學與教學教材）與兩者差異。送出後不能修改。
"""
import csv
import io
import logging

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.domain import BLOOM_LEVELS, TEACHING_LEVELS
from app.errors import ApiError, not_found
from app.models import (
    EvaluationItem, EvaluationSummary, Handout, MaterialProgress, Task, TeacherReview, TeacherReviewItem,
    TeachingSession, User,
)
from app.modules.handouts import service as handouts
from app.modules.tasks import service as tasks
from app.modules.teaching import service as teaching
from app.schemas import display_score, iso

log = logging.getLogger(__name__)


class ReviewItemIn(BaseModel):
    level_id: int = Field(ge=1, le=6)
    score: int = Field(ge=0, le=2)
    comment: str | None = Field(default=None, max_length=2000)


class ReviewIn(BaseModel):
    items: list[ReviewItemIn] = Field(min_length=6, max_length=6)


# ---------- 學習狀態 ----------

def student_rows(db: Session, teacher_id: int, task_id: int) -> dict:
    """任務總覽：每位學生的進度。不含任何 AI 分數。"""
    task = tasks.get_owned(db, teacher_id, task_id)
    mids = tasks.material_ids(db, task_id)
    done = {}
    for p in db.scalars(select(MaterialProgress).where(
            MaterialProgress.task_id == task_id, MaterialProgress.completed_at.is_not(None))):
        if p.material_id in mids:
            done[p.user_id] = done.get(p.user_id, 0) + 1
    rows = []
    for u in tasks.assigned_students(db, task_id):
        versions = handouts.list_versions(db, u.user_id, task_id, with_eval=False)
        sessions = teaching.history(db, u.user_id, task_id)
        evaluated = [s for s in sessions if s["evaluated"]]
        latest = evaluated[0] if evaluated else None
        rows.append({
            "user_id": u.user_id, "account": u.account, "name": u.name,
            "materials_done": done.get(u.user_id, 0), "materials_total": len(mids),
            "handout_versions": len(versions),
            "handout_uploaded_at": versions[0]["uploaded_at"] if versions else None,
            "session_count": len(sessions),
            "latest_phase": sessions[0]["phase"] if sessions else None,
            "evaluated_count": len(evaluated),
            "latest_idle": sessions[0]["idle"] if sessions else False,
            "latest_overdue": sessions[0]["evaluation_overdue"] if sessions else False,
            "last_activity": sessions[0]["last_activity"] if sessions else None,
            "latest_evaluated_session_id": latest["session_id"] if latest else None,
            "latest_reviewed": latest["reviewed"] if latest else None,
            "pending_reviews": sum(1 for s in evaluated if not s["reviewed"]),
        })
    return {"task": tasks.task_dict(task), "students": rows}


def _student_in_task(db: Session, teacher_id: int, task_id: int, student_id: int) -> tuple[Task, User]:
    task = tasks.get_owned(db, teacher_id, task_id)
    u = db.get(User, student_id)
    if u is None or u.user_id not in {s.user_id for s in tasks.assigned_students(db, task_id)}:
        raise not_found("學生")
    return task, u


def student_detail(db: Session, teacher_id: int, task_id: int, student_id: int) -> dict:
    from app.modules.progress import service as progress
    task, u = _student_in_task(db, teacher_id, task_id, student_id)
    return {
        "task": tasks.task_dict(task),
        "student": {"user_id": u.user_id, "account": u.account, "name": u.name},
        "materials": progress.material_states(db, u.user_id, task_id),
        "unlocked": progress.is_unlocked(db, u.user_id, task_id),
        # 不含 AI 分數，只告訴老師評分是否卡住（可重新送出）
        "handouts": [{k: v for k, v in h.items() if k != "evaluation"}
                     for h in handouts.list_versions(db, u.user_id, task_id, with_eval=True)],
        "sessions": teaching.history(db, u.user_id, task_id),
    }


# ---------- 單一場次 ----------

def _session_for_teacher(db: Session, teacher_id: int, session_id: int) -> tuple[TeachingSession, Handout, Task]:
    s = db.get(TeachingSession, session_id)
    h = db.get(Handout, s.handout_id) if s else None
    task = db.get(Task, h.task_id) if h else None
    if task is None or task.user_id != teacher_id:
        raise not_found("教學場次")
    return s, h, task


def session_view(db: Session, teacher_id: int, session_id: int) -> dict:
    s, h, task = _session_for_teacher(db, teacher_id, session_id)
    u = db.get(User, h.user_id)
    ev = teaching.evaluation_of(db, session_id)
    review = db.get(TeacherReview, ev.eval_id) if ev else None
    data = teaching.session_dict(db, s, h, task)
    out = {
        "session_id": s.session_id,
        "task": tasks.task_dict(task),
        "student": {"user_id": u.user_id, "account": u.account, "name": u.name},
        "status": s.session_status,
        "phase": data["phase"],
        "started_at": data["started_at"],
        "ended_at": data["ended_at"],
        "last_activity": data["last_activity"],
        "idle": data["idle"],
        "evaluation_overdue": data["evaluation_overdue"],
        "segments": data["segments"],
        "qa": data["qa"],
        "handout": {**handouts.to_dict(db, h, with_eval=False), "text_preview": handouts.text_preview(h)},
        "evaluated": ev is not None,
        "summaries": [],
        "reviewed": review is not None,
        "comparison": None,
    }
    if ev:
        out["summaries"] = [
            {"level_id": x.level_id, "level_name": BLOOM_LEVELS.get(x.level_id, "?"), "text": x.summary_text}
            for x in db.scalars(select(EvaluationSummary).where(EvaluationSummary.eval_id == ev.eval_id)
                                .order_by(EvaluationSummary.level_id))]
    if review:
        out["comparison"] = _comparison(db, ev.eval_id, h, review)
    return out


def _comparison(db: Session, eval_id: int, h: Handout, review: TeacherReview) -> dict:
    ai = {i.level_id: i for i in db.scalars(select(EvaluationItem).where(EvaluationItem.eval_id == eval_id))}
    tr = {i.level_id: i for i in db.scalars(select(TeacherReviewItem).where(TeacherReviewItem.eval_id == eval_id))}
    rows = []
    for level in TEACHING_LEVELS:
        a, t = ai.get(level), tr.get(level)
        rows.append({"level_id": level, "level_name": BLOOM_LEVELS[level],
                     "ai_score": a.ai_score if a else None, "ai_comment": a.ai_comment if a else None,
                     "teacher_score": t.teacher_score if t else None,
                     "teacher_comment": t.teacher_comment if t else None,
                     "diff": (t.teacher_score - a.ai_score) if a and t else None})
    return {"reviewed_at": iso(review.reviewed_at), "levels": rows,
            "ai_total": sum(r["ai_score"] or 0 for r in rows),
            "teacher_total": sum(r["teacher_score"] or 0 for r in rows),
            "max_total": 2 * len(rows),
            "handout_evaluation": handouts.evaluation(db, h.handout_id)}


def submit(db: Session, teacher_id: int, session_id: int, body: ReviewIn) -> None:
    s, h, task = _session_for_teacher(db, teacher_id, session_id)
    ev = teaching.evaluation_of(db, session_id)
    if ev is None:
        raise ApiError(409, "NOT_EVALUATED", "AI 尚未完成評量，暫時不能評分")
    if db.get(TeacherReview, ev.eval_id):
        raise ApiError(409, "ALREADY_REVIEWED", "這次教學已經評過分，不能修改")
    levels = sorted(i.level_id for i in body.items)
    if levels != list(TEACHING_LEVELS):
        raise ApiError(400, "INCOMPLETE", "六個指標都要評分")
    db.add(TeacherReview(eval_id=ev.eval_id, user_id=teacher_id, reviewed_at=utcnow()))
    db.flush()
    for i in body.items:
        db.add(TeacherReviewItem(eval_id=ev.eval_id, level_id=i.level_id, teacher_score=i.score,
                                 teacher_comment=(i.comment or "").strip() or None))
    db.commit()
    log.info("老師 %s 完成評分：session %s", teacher_id, session_id)


def retry_session_evaluation(db: Session, teacher_id: int, session_id: int) -> int:
    """評分 AI 太久沒結果時，老師可以重新送出。"""
    s, h, task = _session_for_teacher(db, teacher_id, session_id)
    if teaching.phase(db, s) != "evaluating":
        raise ApiError(409, "NOT_EVALUATING", "這次教學不在評分中")
    log.warning("老師 %s 重新送出評分：session %s", teacher_id, session_id)
    return s.session_id


# ---------- 全班評分 ----------

def class_scores(db: Session, teacher_id: int, task_id: int) -> dict:
    """全班總表：每位學生「最後一次已由老師評分」的教學。未評分的 AI 分數不顯示（盲評）。"""
    task = tasks.get_owned(db, teacher_id, task_id)
    rows = []
    for u in tasks.assigned_students(db, task_id):
        reviewed = None
        for s in teaching.sessions_of(db, u.user_id, task_id):          # 新到舊
            ev = teaching.evaluation_of(db, s.session_id)
            review = db.get(TeacherReview, ev.eval_id) if ev else None
            if review:
                reviewed = (s, ev, review)
                break
        row = {"user_id": u.user_id, "account": u.account, "name": u.name, "session_id": None}
        if reviewed:
            s, ev, review = reviewed
            h = db.get(Handout, s.handout_id)
            cmp = _comparison(db, ev.eval_id, h, review)
            hev = cmp["handout_evaluation"]
            row.update({"session_id": s.session_id, "started_at": iso(s.started_at), "reviewed_at": cmp["reviewed_at"],
                        "levels": [{"level_id": x["level_id"], "teacher": x["teacher_score"], "ai": x["ai_score"]}
                                   for x in cmp["levels"]],
                        "teacher_total": cmp["teacher_total"], "ai_total": cmp["ai_total"], "max_total": cmp["max_total"],
                        "handout_total": hev["total"] if hev else None,
                        "handout_max": hev["max_total"] if hev else None})
        rows.append(row)
    done = [r for r in rows if r["session_id"]]
    avg = (lambda k: round(sum(r[k] for r in done) / len(done), 2) if done else None)
    return {"task": tasks.task_dict(task), "levels": [{"level_id": k, "level_name": v} for k, v in BLOOM_LEVELS.items()],
            "students": rows, "reviewed_count": len(done),
            "average": {"teacher_total": avg("teacher_total"), "ai_total": avg("ai_total")}}


# ---------- 匯出 ----------

CSV_HEADER = ["任務", "學生帳號", "學生姓名", "場次編號", "教學開始（UTC）", "教學教材版本", "指標編號", "指標",
              "AI 教學分數", "教師分數", "差異（教師－AI）", "AI 文字內容分數", "教師評語"]


def export_csv(db: Session, teacher_id: int, task_id: int, student_id: int | None) -> tuple[str, bytes]:
    """匯出已完成教師評分的場次（未評分的場次 AI 分數不能先給老師看，所以不匯出）。"""
    task = tasks.get_owned(db, teacher_id, task_id)
    students = tasks.assigned_students(db, task_id)
    if student_id is not None:
        students = [u for u in students if u.user_id == student_id]
        if not students:
            raise not_found("學生")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEADER)
    for u in students:
        for s in reversed(teaching.sessions_of(db, u.user_id, task_id)):
            ev = teaching.evaluation_of(db, s.session_id)
            review = db.get(TeacherReview, ev.eval_id) if ev else None
            if not review:
                continue
            h = db.get(Handout, s.handout_id)
            hev = handouts.evaluation(db, h.handout_id) or {"items": []}
            hscore = {i["level_id"]: i["score"] for i in hev["items"]}
            for row in _comparison(db, ev.eval_id, h, review)["levels"]:
                w.writerow([task.task_title, u.account, u.name, s.session_id,
                            s.started_at.strftime("%Y-%m-%d %H:%M"), h.version, row["level_id"], row["level_name"],
                            display_score(row["ai_score"]), display_score(row["teacher_score"]),
                            display_score(row["diff"]), display_score(hscore.get(row["level_id"])),
                            row["teacher_comment"] or ""])
    suffix = f"_{students[0].account}" if student_id is not None else ""
    filename = f"task{task_id}{suffix}_scores.csv"
    return filename, ("﻿" + buf.getvalue()).encode("utf-8")      # BOM：Excel 才不會亂碼
