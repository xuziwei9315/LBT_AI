"""學生端 API。"""
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import container
from app.config import get_settings
from app.container import student_only
from app.db import get_db
from app.errors import ApiError, file_or_404, not_found
from app.models import Material
from app.modules import recovery
from app.modules.handouts import service as handouts
from app.modules.materials import service as materials
from app.modules.progress import service as progress
from app.modules.tasks import service as tasks
from app.modules.teaching import service as teaching
from app.ports import CurrentUser

router = APIRouter(prefix="/api/v1/student", tags=["學生"])


class VideoProgressIn(BaseModel):
    intervals: list[tuple[float, float]] = Field(default_factory=list, max_length=500)
    position: float = 0


def _overview(db: Session, me: CurrentUser, t) -> dict:
    d = tasks.task_dict(t)
    states = progress.material_states(db, me.id, t.task_id)
    sessions = teaching.history(db, me.id, t.task_id)
    d.update({
        "materials_done": sum(1 for m in states if m["progress"]["completed"]),
        "materials_total": len(states),
        "unlocked": progress.is_unlocked(db, me.id, t.task_id),
        "handout_versions": len(handouts.list_versions(db, me.id, t.task_id, with_eval=False)),
        "session_count": len(sessions),
        "has_result": any(s["evaluated"] for s in sessions),
        "active_session_id": next((s["session_id"] for s in sessions if s["phase"] in ("teaching", "qa")), None),
    })
    # 因1209改回不限次數，故將此程式保留但不使用（can_teach_again：還能不能再教；前端沒有這個欄位時一律顯示「再講一次」）
    # limit = get_settings().teach_limit
    # d["can_teach_again"] = not limit or sum(1 for s in sessions if s["phase"] not in ("teaching", "qa")) < limit
    return d
    return d


@router.get("/tasks", summary="指派給我的任務")
def list_tasks(db: Session = Depends(get_db), me: CurrentUser = Depends(student_only)):
    return [_overview(db, me, t) for t in tasks.list_for_student(db, me.id)]


@router.get("/tasks/{task_id}", summary="任務內容與我的進度")
def get_task(task_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(student_only)):
    t = tasks.get_for_student(db, me.id, task_id)
    d = _overview(db, me, t)
    d["materials"] = progress.material_states(db, me.id, task_id)
    d["handouts"] = handouts.list_versions(db, me.id, task_id, with_eval=True)
    d["sessions"] = teaching.history(db, me.id, task_id)
    return d


def _material_in_task(db: Session, task_id: int, material_id: int) -> Material:
    if material_id not in tasks.material_ids(db, task_id):
        raise not_found("學習教材")
    return db.get(Material, material_id)


@router.post("/tasks/{task_id}/materials/{material_id}/video", summary="回報影片觀看區段")
def report_video(task_id: int, material_id: int, body: VideoProgressIn, db: Session = Depends(get_db),
                 me: CurrentUser = Depends(student_only)):
    t = tasks.get_for_student(db, me.id, task_id)
    tasks.ensure_open(t)
    m = _material_in_task(db, task_id, material_id)
    return progress.record_video(db, me.id, t, m, [list(i) for i in body.intervals], body.position)


class PlaybackProblemIn(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


@router.post("/tasks/{task_id}/materials/{material_id}/problem", status_code=204,
             summary="回報 YouTube 影片無法播放（老師的教材頁會顯示提醒）")
def report_problem(task_id: int, material_id: int, body: PlaybackProblemIn, db: Session = Depends(get_db),
                   me: CurrentUser = Depends(student_only)):
    tasks.get_for_student(db, me.id, task_id)
    m = _material_in_task(db, task_id, material_id)
    if not materials.is_video(m):
        raise ApiError(400, "NOT_VIDEO", "這份教材不是影片")
    materials.report_problem(m, body.reason)


# ---------- 教學教材 ----------

@router.post("/tasks/{task_id}/handouts", status_code=201, summary="上傳教學教材（新版本，不覆蓋舊版）")
def upload_handout(task_id: int, background: BackgroundTasks, file: UploadFile = File(...),
                   title: str | None = Form(None), db: Session = Depends(get_db),
                   me: CurrentUser = Depends(student_only)):
    t = tasks.get_for_student(db, me.id, task_id)
    tasks.ensure_open(t)
    progress.ensure_unlocked(db, me.id, task_id)
    h = handouts.upload(db, me.id, t, file, title)
    background.add_task(recovery.safe("handout", container.evaluator().evaluate_handout), h.handout_id)
    return handouts.to_dict(db, h, with_eval=True)


@router.get("/tasks/{task_id}/handouts", summary="我的教學教材（所有版本與 AI 評分）")
def list_handouts(task_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(student_only)):
    tasks.get_for_student(db, me.id, task_id)
    return handouts.list_versions(db, me.id, task_id, with_eval=True)


@router.get("/handouts/{handout_id}/file", summary="下載我上傳的教學教材")
def handout_file(handout_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(student_only)):
    h = handouts.get_for_student(db, me.id, handout_id)
    path = file_or_404(container.storage().local_path(h.handout_file_url), "教學教材")
    return FileResponse(path, filename=path.name)


# ---------- 講給 AI 聽（原「語音教學」） ----------

@router.post("/tasks/{task_id}/sessions", summary="開始教學（有未完成的場次時接續）")
def start_session(task_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(student_only)):
    t = tasks.get_for_student(db, me.id, task_id)
    s = teaching.start_or_resume(db, me.id, t)
    s, h, t = teaching.get_for_student(db, me.id, s.session_id)
    return teaching.session_dict(db, s, h, t)


@router.get("/sessions/{session_id}", summary="教學場次內容")
def get_session(session_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(student_only)):
    s, h, t = teaching.get_for_student(db, me.id, session_id)
    return teaching.session_dict(db, s, h, t)


@router.post("/sessions/{session_id}/segments", summary="新增一段講解（錄音或文字）")
def add_segment(session_id: int, audio: UploadFile | None = File(None), text: str | None = Form(None),
                duration_sec: float | None = Form(None, ge=0), db: Session = Depends(get_db),
                me: CurrentUser = Depends(student_only)):
    s, h, t = teaching.get_for_student(db, me.id, session_id)
    teaching.add_segment(db, s, t, audio, text, duration_sec)
    return teaching.session_dict(db, s, h, t)


@router.delete("/sessions/{session_id}/segments/last", summary="刪除最後一段講解")
def delete_last_segment(session_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(student_only)):
    s, h, t = teaching.get_for_student(db, me.id, session_id)
    teaching.delete_last_segment(db, s, t)
    return teaching.session_dict(db, s, h, t)


def _after_qa_step(background: BackgroundTasks, db: Session, s, h, t, has_next: bool) -> dict:
    if not has_next:
        background.add_task(recovery.safe("session", container.evaluator().evaluate_session), s.session_id)
    return teaching.session_dict(db, s, h, t)


@router.post("/sessions/{session_id}/qa/start", summary="講解結束，開始問答")
def start_qa(session_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
             me: CurrentUser = Depends(student_only)):
    s, h, t = teaching.get_for_student(db, me.id, session_id)
    return _after_qa_step(background, db, s, h, t, teaching.start_qa(db, s, t))


@router.post("/sessions/{session_id}/qa/next", summary="重新請聽眾 AI 出下一題（上次出題失敗時）")
def retry_question(session_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
                   me: CurrentUser = Depends(student_only)):
    s, h, t = teaching.get_for_student(db, me.id, session_id)
    return _after_qa_step(background, db, s, h, t, teaching.retry_question(db, s, t))


@router.post("/sessions/{session_id}/qa/answer", summary="回答目前的問題（錄音或文字）")
def answer(session_id: int, background: BackgroundTasks, audio: UploadFile | None = File(None),
           text: str | None = Form(None), db: Session = Depends(get_db), me: CurrentUser = Depends(student_only)):
    s, h, t = teaching.get_for_student(db, me.id, session_id)
    return _after_qa_step(background, db, s, h, t, teaching.answer(db, s, t, audio, text))


# ---------- 結果 ----------

@router.get("/tasks/{task_id}/results", summary="評量結果（預設最後一次）與歷次紀錄")
def results(task_id: int, session_id: int | None = Query(None), db: Session = Depends(get_db),
            me: CurrentUser = Depends(student_only)):
    t = tasks.get_for_student(db, me.id, task_id)
    hist = teaching.history(db, me.id, task_id)
    evaluated = [x for x in hist if x["evaluated"]]
    chosen = session_id if session_id is not None else (evaluated[0]["session_id"] if evaluated else None)
    detail = None
    if chosen is not None:
        if chosen not in {x["session_id"] for x in hist}:
            raise not_found("教學場次")
        s, h, _ = teaching.get_for_student(db, me.id, chosen)
        detail = teaching.result(db, s, h)
        if detail is None:
            raise ApiError(409, "NOT_EVALUATED", "這次教學還在評分中")
    return {"task": tasks.task_dict(t), "sessions": hist, "session_id": chosen, "result": detail}
