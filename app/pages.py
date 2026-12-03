"""頁面路由。頁面只負責外框，資料一律由前端 JS 呼叫 /api/v1 取得。

之後若由其他人重做 UI，只要沿用同一套 API 即可（API 文件：/docs）。
"""
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.container import optional_user
from app.domain import Role
from app.ports import CurrentUser

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
router = APIRouter(include_in_schema=False)

HOME = {Role.TEACHER: "/teacher", Role.STUDENT: "/student", Role.ADMIN: "/admin"}


def _page(request: Request, user: CurrentUser | None, role: str, template: str, active: str, **ctx):
    if user is None:
        return RedirectResponse(f"/login?next={quote(str(request.url.path))}", status_code=303)
    if user.role != role:
        return RedirectResponse(HOME.get(user.role, "/login"), status_code=303)
    return templates.TemplateResponse(request, template, {
        "user": user, "active": active, "local_logout": get_settings().auth_mode in ("local", "mock"), **ctx})


@router.get("/")
def root(user: CurrentUser | None = Depends(optional_user)):
    return RedirectResponse(HOME.get(user.role, "/login") if user else "/login", status_code=303)


@router.get("/login")
def login(request: Request, next: str = "/"):
    settings = get_settings()
    if settings.auth_mode == "http" and settings.login_url:
        # 正式登入頁在別的服務：next 改成完整網址，登入後才導得回來；只接受本站路徑
        target = settings.public_base_url.rstrip("/") + (next if next.startswith("/") and not next.startswith("//") else "/")
        sep = "&" if "?" in settings.login_url else "?"
        return RedirectResponse(f"{settings.login_url}{sep}next={quote(target, safe='')}", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"user": None})


@router.get("/logout")
def logout():
    from app.adapters import local_auth
    from app.adapters.mock_auth import COOKIE
    resp = RedirectResponse("/login", status_code=303)
    local_auth.clear_session(resp)
    resp.delete_cookie(COOKIE)
    return resp


# ---------- 教師 ----------

@router.get("/teacher")
def teacher_home(request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.TEACHER, "teacher/tasks.html", "tasks")


@router.get("/teacher/materials")
def teacher_materials(request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.TEACHER, "teacher/materials.html", "materials")


@router.get("/teacher/tasks/new")
def teacher_task_new(request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.TEACHER, "teacher/task_form.html", "tasks", task_id=None)


@router.get("/teacher/tasks/{task_id}/edit")
def teacher_task_edit(task_id: int, request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.TEACHER, "teacher/task_form.html", "tasks", task_id=task_id)


@router.get("/teacher/tasks/{task_id}")
def teacher_task(task_id: int, request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.TEACHER, "teacher/task_detail.html", "tasks", task_id=task_id)


@router.get("/teacher/tasks/{task_id}/scores")
def teacher_scores(task_id: int, request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.TEACHER, "teacher/scores.html", "tasks", task_id=task_id)


@router.get("/teacher/tasks/{task_id}/students/{student_id}")
def teacher_review(task_id: int, student_id: int, request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.TEACHER, "teacher/review.html", "tasks",
                 task_id=task_id, student_id=student_id)


# ---------- 管理者（畫面取自聽眾 AI 同學的管理者端，2026-11-26） ----------

@router.get("/admin")
def admin_users(request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.ADMIN, "admin/users.html", "users")


@router.get("/admin/monitor")
def admin_monitor(request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.ADMIN, "admin/monitor.html", "monitor")


@router.get("/admin/errors")
def admin_errors(request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.ADMIN, "admin/errors.html", "errors")


@router.get("/admin/policy")
def admin_policy(request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.ADMIN, "admin/policy.html", "policy")


# ---------- 學生 ----------

@router.get("/student")
def student_home(request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.STUDENT, "student/tasks.html", "tasks")


@router.get("/student/tasks/{task_id}")
def student_task(task_id: int, request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.STUDENT, "student/task.html", "tasks", task_id=task_id)


@router.get("/student/tasks/{task_id}/materials/{material_id}")
def student_material(task_id: int, material_id: int, request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.STUDENT, "student/material.html", "tasks",
                 task_id=task_id, material_id=material_id)


@router.get("/student/tasks/{task_id}/teach")
def student_teach(task_id: int, request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.STUDENT, "student/teach.html", "tasks", task_id=task_id)


@router.get("/student/tasks/{task_id}/results")
def student_results(task_id: int, request: Request, user=Depends(optional_user)):
    return _page(request, user, Role.STUDENT, "student/results.html", "tasks", task_id=task_id)
