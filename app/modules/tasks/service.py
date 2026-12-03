"""學習任務：老師建立／發布；學生的存取規則。"""
from datetime import datetime

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import to_utc_naive, utcnow
from app.domain import Role, TaskStatus, UserStatus
from app.errors import ApiError, not_found
from app.models import (EvaluationItem, EvaluationSummary, Handout, HandoutEvalItem, HandoutEvaluation, Material,
                        MaterialProgress, SessionQA, Task, TaskAssignment, TaskCriteria, TaskMaterial, TeacherReview,
                        TeacherReviewItem, TeachingEvaluation, TeachingSession, Transcript, User)
from app.modules.materials import service as materials
from app.schemas import iso


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    start_at: datetime
    end_at: datetime
    shallow_count: int = Field(ge=0, le=20)
    medium_count: int = Field(ge=0, le=20)
    deep_count: int = Field(ge=0, le=20)
    material_ids: list[int] = Field(default_factory=list, max_length=50)
    student_ids: list[int] = Field(default_factory=list, max_length=500)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("任務名稱不能空白")
        return v


# ---------- 狀態 ----------

def refresh_status(db: Session, task: Task) -> Task:
    """過了截止時間的已發布任務自動改為「已結束」。"""
    if task.task_status == TaskStatus.PUBLISHED and utcnow() >= task.end_at:
        task.task_status = TaskStatus.ENDED
        db.commit()
    return task


def phase(task: Task) -> str:
    """給學生看的狀態：draft / upcoming / open / ended。"""
    if task.task_status == TaskStatus.DRAFT:
        return "draft"
    if task.task_status == TaskStatus.ENDED:
        return "ended"
    return "upcoming" if utcnow() < task.start_at else "open"


def task_dict(task: Task) -> dict:
    return {
        "task_id": task.task_id,
        "title": task.task_title,
        "description": task.description,
        "start_at": iso(task.start_at),
        "end_at": iso(task.end_at),
        "shallow_count": task.shallow_count,
        "medium_count": task.medium_count,
        "deep_count": task.deep_count,
        "question_total": task.question_total,
        "status": task.task_status,
        "phase": phase(task),
        "created_at": iso(task.created_at),
        "published_at": iso(task.published_at),
    }


def material_ids(db: Session, task_id: int) -> list[int]:
    return list(db.scalars(select(TaskMaterial.material_id).where(TaskMaterial.task_id == task_id)))


def task_materials(db: Session, task_id: int) -> list[Material]:
    return list(db.scalars(select(Material).join(TaskMaterial, TaskMaterial.material_id == Material.material_id)
                           .where(TaskMaterial.task_id == task_id).order_by(Material.material_title)))


def assigned_students(db: Session, task_id: int) -> list[User]:
    return list(db.scalars(select(User).join(TaskAssignment, TaskAssignment.user_id == User.user_id)
                           .where(TaskAssignment.task_id == task_id).order_by(User.account)))


# ---------- 老師 ----------

def get_owned(db: Session, teacher_id: int, task_id: int) -> Task:
    t = db.get(Task, task_id)
    if t is None or t.user_id != teacher_id:
        raise not_found("任務")
    return refresh_status(db, t)


def list_for_teacher(db: Session, teacher_id: int) -> list[dict]:
    tasks = db.scalars(select(Task).where(Task.user_id == teacher_id).order_by(Task.created_at.desc())).all()
    n_students = dict(db.execute(select(TaskAssignment.task_id, func.count()).group_by(TaskAssignment.task_id)).all())
    n_materials = dict(db.execute(select(TaskMaterial.task_id, func.count()).group_by(TaskMaterial.task_id)).all())
    out = []
    for t in tasks:
        refresh_status(db, t)
        d = task_dict(t)
        d["student_count"] = n_students.get(t.task_id, 0)
        d["material_count"] = n_materials.get(t.task_id, 0)
        out.append(d)
    return out


def detail_for_teacher(db: Session, teacher_id: int, task_id: int) -> dict:
    t = get_owned(db, teacher_id, task_id)
    d = task_dict(t)
    d["materials"] = [materials.to_dict(m) for m in task_materials(db, task_id)]
    active = active_students(db, task_id)
    d["students"] = [{"user_id": u.user_id, "account": u.account, "name": u.name, "started": u.user_id in active}
                     for u in assigned_students(db, task_id)]
    from app.modules.tasks import auto_assign
    d["auto_assign"] = auto_assign.is_on(task_id)   # 新建立的學生帳號自動加入這個任務（2026-11-30）
    d["started"] = bool(active)          # 已有學生開始 → 學習教材、提問題數不能再改，任務不能刪（09 的 13-28）
    return d


def active_students(db: Session, task_id: int) -> set[int]:
    """已經開始這個任務的學生：看過學習教材（有觀看進度）或上傳過教學教材（教學一定先有教學教材）。"""
    a = set(db.scalars(select(MaterialProgress.user_id).where(MaterialProgress.task_id == task_id)))
    return a | set(db.scalars(select(Handout.user_id).where(Handout.task_id == task_id)))


def _validate(db: Session, teacher_id: int, body: TaskIn) -> tuple[datetime, datetime]:
    start, end = to_utc_naive(body.start_at), to_utc_naive(body.end_at)
    if end <= start:
        raise ApiError(400, "BAD_PERIOD", "截止時間必須晚於開始時間")
    if body.material_ids:
        owned = set(db.scalars(select(Material.material_id).where(
            Material.user_id == teacher_id, Material.material_id.in_(body.material_ids))))
        if owned != set(body.material_ids):
            raise ApiError(400, "BAD_MATERIAL", "選擇的教材不存在")
    if body.student_ids:
        ok = set(db.scalars(select(User.user_id).where(
            User.user_id.in_(body.student_ids), User.role == Role.STUDENT, User.user_status == UserStatus.ACTIVE)))
        if ok != set(body.student_ids):
            raise ApiError(400, "BAD_STUDENT", "選擇的學生不存在或已停用")
    return start, end


def _apply(db: Session, t: Task, body: TaskIn, start: datetime, end: datetime) -> None:
    t.task_title = body.title.strip()
    t.description = (body.description or "").strip() or None
    t.start_at, t.end_at = start, end
    t.shallow_count, t.medium_count, t.deep_count = body.shallow_count, body.medium_count, body.deep_count
    db.flush()
    # 只刪「被移除的」、只加「新的」，沒變的那幾列不動（2026-11-30）。
    # 原本是整批刪掉再加回去；同學的 Supabase 設了串聯刪除：刪 task_assignments 會連帶刪掉該學生在這個任務的
    # handouts、material_progress，刪 task_materials 會連帶刪掉 material_progress。學生已教學時會被外鍵擋下
    # （編輯存不了），還沒教學時則會悄悄刪掉學生的觀看進度與教學教材。
    want_m = list(dict.fromkeys(body.material_ids))
    have_m = set(db.scalars(select(TaskMaterial.material_id).where(TaskMaterial.task_id == t.task_id)))
    if gone := have_m - set(want_m):
        db.execute(sa_delete(TaskMaterial).where(TaskMaterial.task_id == t.task_id, TaskMaterial.material_id.in_(gone)))
    for mid in want_m:
        if mid not in have_m:
            db.add(TaskMaterial(task_id=t.task_id, material_id=mid))
    want_s = list(dict.fromkeys(body.student_ids))
    have_s = set(db.scalars(select(TaskAssignment.user_id).where(TaskAssignment.task_id == t.task_id)))
    if gone := have_s - set(want_s):
        db.execute(sa_delete(TaskAssignment).where(TaskAssignment.task_id == t.task_id, TaskAssignment.user_id.in_(gone)))
    now = utcnow()
    for sid in want_s:
        if sid not in have_s:
            db.add(TaskAssignment(task_id=t.task_id, user_id=sid, assigned_at=now))


def create(db: Session, teacher_id: int, body: TaskIn) -> Task:
    start, end = _validate(db, teacher_id, body)
    t = Task(user_id=teacher_id, task_status=TaskStatus.DRAFT, created_at=utcnow(),
             task_title="", start_at=start, end_at=end, shallow_count=0, medium_count=0, deep_count=0)
    db.add(t)
    db.flush()
    _apply(db, t, body, start, end)
    db.commit()
    return t


def update(db: Session, teacher_id: int, task_id: int, body: TaskIn) -> bool:
    """修改任務（09 的 13-28，2026-11-25 改）。回傳 True 表示評分依據要重新產生。

    草稿：全部可改。發布後（含已結束）：
    - 名稱、說明、開始／截止時間、指派學生隨時可改；已經開始的學生不能取消指派（他的紀錄會看不到）
    - 學習教材、提問題數：還沒有學生開始才能改；改了學習教材，評分依據要依新教材重新產生
    - 截止時間不能設在過去；已結束的任務把期限改到未來，會重新開放
    """
    t = get_owned(db, teacher_id, task_id)
    start, end = _validate(db, teacher_id, body)
    if t.task_status == TaskStatus.DRAFT:
        _apply(db, t, body, start, end)
        db.commit()
        return False
    if end <= utcnow():
        raise ApiError(400, "IN_PAST", "截止時間已經過了；要結束任務請設成稍後的時間")
    if not body.student_ids:
        raise ApiError(400, "NO_STUDENT", "已發布的任務至少要指派一位學生")
    if not body.material_ids:
        raise ApiError(400, "NO_MATERIAL", "已發布的任務至少要有一份學習教材")
    if body.shallow_count + body.medium_count + body.deep_count < 1:
        raise ApiError(400, "NO_QUESTION", "提問題數合計至少 1 題")
    active = active_students(db, task_id)
    materials_changed = set(body.material_ids) != set(material_ids(db, task_id))
    counts_changed = (body.shallow_count, body.medium_count, body.deep_count) != (
        t.shallow_count, t.medium_count, t.deep_count)
    if active and (materials_changed or counts_changed):
        raise ApiError(409, "STARTED", "已經有學生開始這個任務，學習教材與提問題數不能再改（避免學生之間的條件不同）")
    removed = active - set(body.student_ids)
    if removed:
        names = [u.name for u in assigned_students(db, task_id) if u.user_id in removed]
        raise ApiError(409, "STUDENT_STARTED", f"{'、'.join(names) or '有學生'}已經開始這個任務，不能取消指派")
    _apply(db, t, body, start, end)
    if t.task_status == TaskStatus.ENDED:
        t.task_status = TaskStatus.PUBLISHED
    if materials_changed:            # 評分依據是依學習教材產生的，教材換了就重新產生
        db.execute(sa_delete(TaskCriteria).where(TaskCriteria.task_id == task_id))
    db.commit()
    return materials_changed


def publish(db: Session, teacher_id: int, task_id: int) -> Task:
    t = get_owned(db, teacher_id, task_id)
    if t.task_status != TaskStatus.DRAFT:
        raise ApiError(409, "NOT_DRAFT", "任務已經發布")
    problems = []
    if not material_ids(db, task_id):
        problems.append("至少選一份學習教材")
    if not assigned_students(db, task_id):
        problems.append("至少指派一位學生")
    if t.question_total < 1:
        problems.append("提問題數合計至少 1 題")
    if t.end_at <= utcnow():
        problems.append("截止時間已經過了")
    if problems:
        raise ApiError(400, "INCOMPLETE", "任務設定不完整：" + "、".join(problems))
    t.task_status = TaskStatus.PUBLISHED
    t.published_at = utcnow()
    db.commit()
    return t


class ExtendIn(BaseModel):
    end_at: datetime


def extend(db: Session, teacher_id: int, task_id: int, new_end: datetime) -> Task:
    """發布後延長期限（09 的 15-4）：只能往後延。已結束的任務延長後回到「已發布」。（任意改期限用 update）"""
    t = get_owned(db, teacher_id, task_id)
    if t.task_status == TaskStatus.DRAFT:
        raise ApiError(409, "IS_DRAFT", "草稿可以直接編輯期限，不用延長")
    end = to_utc_naive(new_end)
    if end <= t.end_at:
        raise ApiError(400, "NOT_LATER", "新的截止時間要比原本的晚")
    if end <= utcnow():
        raise ApiError(400, "IN_PAST", "新的截止時間已經過了")
    t.end_at = end
    if t.task_status == TaskStatus.ENDED:
        t.task_status = TaskStatus.PUBLISHED
    db.commit()
    return t


def delete(db: Session, teacher_id: int, task_id: int) -> list[str]:
    """刪除任務（2026-11-29 改：已有學生開始也能刪，畫面要輸入任務名稱確認）。
    連同學生在這個任務的觀看進度、教學教材、教學場次、逐字稿、問答、AI 評分、摘要、老師評分一起刪
    （寫入紀錄會記下，可用 tools/db_undo.py 還原資料；上傳的檔案不會還原）。回傳要刪的檔案路徑，由呼叫端刪檔。"""
    t = get_owned(db, teacher_id, task_id)
    handouts = db.scalars(select(Handout).where(Handout.task_id == task_id)).all()
    hids = [h.handout_id for h in handouts]
    files = [h.handout_file_url for h in handouts if h.handout_file_url]
    if hids:
        sids = select(TeachingSession.session_id).where(TeachingSession.handout_id.in_(hids))
        eids = select(TeachingEvaluation.eval_id).where(TeachingEvaluation.session_id.in_(sids))
        for model, col, ids in ((TeacherReviewItem, TeacherReviewItem.eval_id, eids),
                                (TeacherReview, TeacherReview.eval_id, eids),
                                (EvaluationSummary, EvaluationSummary.eval_id, eids),
                                (EvaluationItem, EvaluationItem.eval_id, eids),
                                (TeachingEvaluation, TeachingEvaluation.session_id, sids),
                                (SessionQA, SessionQA.session_id, sids),
                                (Transcript, Transcript.session_id, sids),
                                (TeachingSession, TeachingSession.handout_id, hids),
                                (HandoutEvalItem, HandoutEvalItem.handout_id, hids),
                                (HandoutEvaluation, HandoutEvaluation.handout_id, hids),
                                (Handout, Handout.handout_id, hids)):
            db.execute(sa_delete(model).where(col.in_(ids)).execution_options(synchronize_session=False))
    db.execute(sa_delete(MaterialProgress).where(MaterialProgress.task_id == task_id))
    db.execute(sa_delete(TaskCriteria).where(TaskCriteria.task_id == task_id))
    db.execute(sa_delete(TaskMaterial).where(TaskMaterial.task_id == task_id))
    db.execute(sa_delete(TaskAssignment).where(TaskAssignment.task_id == task_id))
    db.delete(t)
    db.commit()
    from app.modules.tasks import auto_assign
    auto_assign.set_on(task_id, False)          # 「新帳號自動加入」的設定一起移除
    return files


def list_students(db: Session) -> list[dict]:
    rows = db.scalars(select(User).where(User.role == Role.STUDENT, User.user_status == UserStatus.ACTIVE)
                      .order_by(User.account))
    return [{"user_id": u.user_id, "account": u.account, "name": u.name} for u in rows]


# ---------- 學生 ----------

def get_for_student(db: Session, student_id: int, task_id: int) -> Task:
    """學生只能看到指派給自己、且已發布（或已結束）的任務。"""
    t = db.get(Task, task_id)
    if (t is None or t.task_status == TaskStatus.DRAFT
            or db.get(TaskAssignment, (task_id, student_id)) is None):
        raise not_found("任務")
    return refresh_status(db, t)


def ensure_open(task: Task) -> None:
    """學習活動（看教材、上傳、教學）只能在期限內進行。"""
    p = phase(task)
    if p == "upcoming":
        raise ApiError(403, "NOT_STARTED", "任務尚未開始")
    if p == "ended":
        raise ApiError(403, "TASK_ENDED", "任務已結束，不能再進行學習活動")


def list_for_student(db: Session, student_id: int) -> list[Task]:
    tasks = db.scalars(select(Task).join(TaskAssignment, TaskAssignment.task_id == Task.task_id)
                       .where(TaskAssignment.user_id == student_id, Task.task_status != TaskStatus.DRAFT)
                       .order_by(Task.end_at)).all()
    return [refresh_status(db, t) for t in tasks]
