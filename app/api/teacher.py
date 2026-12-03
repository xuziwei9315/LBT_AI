"""教師端 API。"""
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app import container
from app.container import teacher_only
from app.db import get_db
from app.errors import ApiError, file_or_404
from app.modules import recovery
from app.modules.handouts import service as handouts
from app.modules.materials import service as materials
from app.modules.reviews import service as reviews
from app.modules.tasks import service as tasks
from app.ports import CurrentUser

router = APIRouter(prefix="/api/v1/teacher", tags=["教師"])


# ---------- 學習教材 ----------

@router.get("/materials", summary="我的學習教材")
def list_materials(db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    return materials.list_for_teacher(db, me.id)


@router.post("/materials", status_code=201, summary="上傳學習教材（PDF）")
def upload_material(file: UploadFile = File(...), title: str | None = Form(None),
                    db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    return materials.to_dict(materials.upload(db, me.id, file, title), 0)


class YoutubeCheckIn(BaseModel):
    url: str = Field(min_length=1, max_length=500)


class YoutubeIn(YoutubeCheckIn):
    title: str | None = Field(None, max_length=100)
    duration_sec: int | None = Field(None, ge=1, description="影片長度（秒）：老師瀏覽器的播放器讀到的，或手動輸入")


class YoutubeReplaceIn(YoutubeCheckIn):
    duration_sec: int | None = Field(None, ge=1)


@router.post("/materials/youtube/check", summary="檢查 YouTube 連結（解析網址、能否嵌入）；不新增")
def check_youtube(body: YoutubeCheckIn, me: CurrentUser = Depends(teacher_only)):
    return materials.check_youtube(body.url)


def _read_later(background: BackgroundTasks, material_id: int) -> None:
    """評分 AI 在背景先讀影片、整理重點（只有 EVALUATOR_MODE=scoring_ai，2026-11-26）。"""
    reader = container.material_reader()
    if reader is not None:
        background.add_task(recovery.safe("material", reader), material_id)


@router.post("/materials/youtube", status_code=201, summary="新增 YouTube 影片學習教材")
def add_youtube(body: YoutubeIn, background: BackgroundTasks, db: Session = Depends(get_db),
                me: CurrentUser = Depends(teacher_only)):
    m = materials.add_youtube(db, me.id, body.url, body.title, body.duration_sec)
    _read_later(background, m.material_id)
    return materials.to_dict(m, 0)


@router.put("/materials/{material_id}/youtube", summary="更換 YouTube 連結（影片失效時；已用在任務中也可換）")
def replace_youtube(material_id: int, body: YoutubeReplaceIn, background: BackgroundTasks,
                    db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    m = materials.replace_youtube(db, me.id, material_id, body.url, body.duration_sec)
    recovery.clear_error("material", material_id)
    _read_later(background, material_id)
    return materials.to_dict(m)


@router.post("/materials/{material_id}/ai-read", summary="請評分 AI（重新）讀這部影片（之前失敗或還沒讀時）")
def read_material(material_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
                  me: CurrentUser = Depends(teacher_only)):
    m = materials.get_owned(db, me.id, material_id)
    if container.material_reader() is None or not materials.is_video(m):
        raise ApiError(400, "NOT_NEEDED", "這份教材不需要評分 AI 先讀")
    recovery.clear_error("material", material_id)
    _read_later(background, material_id)
    return {"ok": True}


class RenameIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)

    @field_validator("title")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("名稱不能空白")
        return v.strip()


@router.patch("/materials/{material_id}", summary="修改學習教材名稱")
def rename_material(material_id: int, body: RenameIn, db: Session = Depends(get_db),
                    me: CurrentUser = Depends(teacher_only)):
    return materials.to_dict(materials.rename(db, me.id, material_id, body.title))


@router.delete("/materials/{material_id}", status_code=204, summary="刪除學習教材（未用在任務中才可刪）")
def delete_material(material_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    materials.delete(db, me.id, material_id)


# ---------- 任務 ----------

@router.get("/students", summary="可指派的學生")
def list_students(db: Session = Depends(get_db), _: CurrentUser = Depends(teacher_only)):
    return tasks.list_students(db)


@router.get("/tasks", summary="我的任務")
def list_tasks(db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    return tasks.list_for_teacher(db, me.id)


@router.post("/tasks", status_code=201, summary="建立任務（草稿）")
def create_task(body: tasks.TaskIn, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    t = tasks.create(db, me.id, body)
    return tasks.detail_for_teacher(db, me.id, t.task_id)


@router.get("/tasks/{task_id}", summary="任務內容")
def get_task(task_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    return tasks.detail_for_teacher(db, me.id, task_id)


class AutoAssignIn(BaseModel):
    enabled: bool


@router.put("/tasks/{task_id}/auto-assign", summary="新建立的學生帳號自動加入這個任務（開／關；設定存在伺服器，不進資料庫）")
def set_auto_assign(task_id: int, body: AutoAssignIn, db: Session = Depends(get_db),
                    me: CurrentUser = Depends(teacher_only)):
    from app.modules.tasks import auto_assign
    t = tasks.get_owned(db, me.id, task_id)
    from app.domain import TaskStatus
    if body.enabled and t.task_status == TaskStatus.ENDED:
        raise ApiError(400, "TASK_ENDED", "任務已結束，新帳號不會加入；要繼續請先延長期限")
    auto_assign.set_on(task_id, body.enabled)
    return {"task_id": task_id, "auto_assign": body.enabled}


@router.put("/tasks/{task_id}", summary="修改任務（發布後：教材與題數只在還沒有學生開始前可改）")
def update_task(task_id: int, body: tasks.TaskIn, background: BackgroundTasks, db: Session = Depends(get_db),
                me: CurrentUser = Depends(teacher_only)):
    if tasks.update(db, me.id, task_id, body):          # 學習教材換了 → 評分依據重新產生
        recovery.clear_error("task_criteria", task_id)
        background.add_task(recovery.safe("task_criteria", container.evaluator().build_task_criteria), task_id)
    return tasks.detail_for_teacher(db, me.id, task_id)


@router.delete("/tasks/{task_id}", status_code=204,
               summary="刪除任務（連同學生的教學紀錄與評分；畫面要輸入任務名稱確認）")
def delete_task(task_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    storage = container.storage()
    for key in tasks.delete(db, me.id, task_id):
        try:
            storage.delete(key)          # 學生上傳的教學教材檔；刪不掉（例如在另一台電腦）不影響
        except Exception:  # noqa: BLE001
            pass


@router.get("/tasks/{task_id}/criteria", summary="評分依據與產生狀態（只看，不能修改）")
def task_criteria(task_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    return recovery.criteria_state(db, tasks.get_owned(db, me.id, task_id))


@router.post("/tasks/{task_id}/criteria/retry", summary="評分依據產生失敗時重新產生（已有評分依據時不能重做）")
def retry_criteria(task_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
                   me: CurrentUser = Depends(teacher_only)):
    t = tasks.get_owned(db, me.id, task_id)
    state = recovery.criteria_state(db, t)
    if state["status"] == "draft":
        raise ApiError(409, "DRAFT", "任務發布後才會產生評分依據")
    if state["status"] == "ready":
        raise ApiError(409, "ALREADY_READY", "評分依據已經產生，不能重做（避免學生評分標準不一致）")
    recovery.clear_error("task_criteria", task_id)
    background.add_task(recovery.safe("task_criteria", container.evaluator().build_task_criteria), task_id)
    return {**state, "status": "pending", "error": None}


@router.post("/tasks/{task_id}/publish", summary="發布任務（學生端可見；通知評分 AI 建立評分依據）")
def publish_task(task_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
                 me: CurrentUser = Depends(teacher_only)):
    tasks.publish(db, me.id, task_id)
    background.add_task(recovery.safe("task_criteria", container.evaluator().build_task_criteria), task_id)
    return tasks.detail_for_teacher(db, me.id, task_id)


@router.post("/tasks/{task_id}/extend", summary="延長期限（已結束的任務會重新開放）")
def extend_task(task_id: int, body: tasks.ExtendIn, db: Session = Depends(get_db),
                me: CurrentUser = Depends(teacher_only)):
    tasks.extend(db, me.id, task_id, body.end_at)
    return tasks.detail_for_teacher(db, me.id, task_id)


# ---------- 學習狀態與評分 ----------

@router.get("/tasks/{task_id}/students", summary="任務內每位學生的學習狀態")
def task_students(task_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    return reviews.student_rows(db, me.id, task_id)


@router.get("/tasks/{task_id}/scores", summary="全班評分總表（每位學生最後一次已評分的教學）")
def task_scores(task_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    return reviews.class_scores(db, me.id, task_id)


@router.get("/tasks/{task_id}/students/{student_id}", summary="單一學生在任務內的紀錄")
def task_student(task_id: int, student_id: int, db: Session = Depends(get_db),
                 me: CurrentUser = Depends(teacher_only)):
    return reviews.student_detail(db, me.id, task_id, student_id)


@router.get("/sessions/{session_id}", summary="教學場次（評分前不含 AI 分數）")
def get_session(session_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    return reviews.session_view(db, me.id, session_id)


@router.post("/sessions/{session_id}/review", summary="送出人工評分（送出後不能修改）")
def submit_review(session_id: int, body: reviews.ReviewIn, db: Session = Depends(get_db),
                  me: CurrentUser = Depends(teacher_only)):
    reviews.submit(db, me.id, session_id, body)
    return reviews.session_view(db, me.id, session_id)


@router.post("/sessions/{session_id}/retry-evaluation", summary="評分 AI 太久沒結果時，重新送出")
def retry_session(session_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
                  me: CurrentUser = Depends(teacher_only)):
    sid = reviews.retry_session_evaluation(db, me.id, session_id)
    background.add_task(recovery.safe("session", container.evaluator().evaluate_session), sid)
    return {"ok": True}


@router.post("/handouts/{handout_id}/retry-evaluation", summary="教學教材評分太久沒結果時，重新送出")
def retry_handout(handout_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
                  me: CurrentUser = Depends(teacher_only)):
    h = handouts.get_for_teacher(db, me.id, handout_id)
    if handouts.evaluation(db, h.handout_id) is not None:
        raise ApiError(409, "ALREADY_EVALUATED", "這份教學教材已經評分完成")
    background.add_task(recovery.safe("handout", container.evaluator().evaluate_handout), h.handout_id)
    return {"ok": True}


@router.get("/handouts/{handout_id}/file", summary="下載學生的教學教材")
def handout_file(handout_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(teacher_only)):
    h = handouts.get_for_teacher(db, me.id, handout_id)
    path = file_or_404(container.storage().local_path(h.handout_file_url), "教學教材")
    return FileResponse(path, filename=path.name)


@router.get("/tasks/{task_id}/export.csv", summary="匯出評分（個人或全班，CSV）")
def export(task_id: int, student_id: int | None = Query(None), db: Session = Depends(get_db),
           me: CurrentUser = Depends(teacher_only)):
    filename, data = reviews.export_csv(db, me.id, task_id, student_id)
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
