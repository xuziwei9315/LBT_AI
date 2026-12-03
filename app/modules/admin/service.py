"""管理者：帳號與權限、AI 服務監控、系統錯誤紀錄、AI 治理政策（2026-11-26）。

畫面取自聽眾 AI 同學 audience_ai 的管理者端（四個分頁），資料用本系統的：
- 帳號寫在 users 表（ER 01，role 可為 admin），密碼一律 bcrypt（和登入同一套，09 的 15-12）
- AI 服務狀態讀 .env 的開關，不回傳金鑰本身
- 錯誤紀錄讀 logs/app.log（不另外建表）
"""
import re
import time
from collections import Counter
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters import local_auth
from app.config import get_settings
from app.domain import BLOOM_LEVELS, Role, UserStatus
from app.errors import ApiError
from app.models import Handout, Material, Task, TeachingEvaluation, TeachingSession, User
from app.schemas import iso

ROLE_LABEL = {Role.ADMIN: "管理者", Role.TEACHER: "教師", Role.STUDENT: "學生"}
ROLE_ORDER = {Role.ADMIN: 0, Role.TEACHER: 1, Role.STUDENT: 2}
MIN_PASSWORD = 6


# ---------- 帳號與權限 ----------

def _user_dict(u: User) -> dict:
    return {"user_id": u.user_id, "account": u.account, "name": u.name, "role": u.role,
            "role_label": ROLE_LABEL.get(u.role, u.role), "user_status": u.user_status, "created_at": iso(u.created_at)}


def list_users(db: Session) -> list[dict]:
    users = db.scalars(select(User)).all()
    users.sort(key=lambda u: (ROLE_ORDER.get(u.role, 9), u.account.lower()))
    return [_user_dict(u) for u in users]


def _check_role(role: str) -> None:
    if role not in ROLE_LABEL:
        raise ApiError(400, "INVALID_ROLE", "角色只能是管理者、教師或學生")


def _check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ApiError(400, "PASSWORD_TOO_SHORT", f"密碼至少 {MIN_PASSWORD} 個字元")


def create_user(db: Session, account: str, name: str, role: str, password: str) -> dict:
    account, name = account.strip(), name.strip()
    if not account or re.search(r"\s", account):
        raise ApiError(400, "INVALID_ACCOUNT", "帳號不能空白，也不能有空格")
    if not name:
        raise ApiError(400, "INVALID_NAME", "請輸入姓名")
    _check_role(role)
    _check_password(password)
    if db.scalar(select(User).where(func.lower(User.account) == account.lower())):
        raise ApiError(409, "ACCOUNT_EXISTS", f"帳號 {account} 已經有人使用")
    u = User(account=account, name=name, role=role, user_status=UserStatus.ACTIVE,
             password_hash=local_auth.hash_password(password))
    db.add(u)
    db.commit()
    if role == Role.STUDENT:
        # 新學生自動加入老師勾選的任務（登入頁自己建、管理者建都算；2026-11-30）
        from app.modules.tasks import auto_assign
        auto_assign.assign_new_student(db, u.user_id)
    return _user_dict(u)


def _active_admins(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User).where(
        User.role == Role.ADMIN, User.user_status == UserStatus.ACTIVE)) or 0


def update_user(db: Session, me_id: int, user_id: int, name: str | None = None, role: str | None = None,
                user_status: str | None = None, password: str | None = None) -> dict:
    u = db.get(User, user_id)
    if u is None:
        raise ApiError(404, "NOT_FOUND", "找不到這個帳號")
    if role is not None:
        _check_role(role)
    if user_status is not None and user_status not in (UserStatus.ACTIVE, UserStatus.DISABLED):
        raise ApiError(400, "INVALID_STATUS", "狀態只能是啟用或停用")
    # 不能把自己鎖在外面：自己的角色與狀態不能改；也不能讓系統沒有任何啟用中的管理者
    if u.user_id == me_id and ((role and role != u.role) or (user_status and user_status != u.user_status)):
        raise ApiError(400, "SELF_LOCKOUT", "不能修改自己的角色或停用自己的帳號")
    losing_admin = u.role == Role.ADMIN and u.user_status == UserStatus.ACTIVE and (
        (role and role != Role.ADMIN) or user_status == UserStatus.DISABLED)
    if losing_admin and _active_admins(db) <= 1:
        raise ApiError(400, "LAST_ADMIN", "至少要保留一個啟用中的管理者")
    if name is not None:
        if not name.strip():
            raise ApiError(400, "INVALID_NAME", "請輸入姓名")
        u.name = name.strip()
    if role is not None:
        u.role = role
    if user_status is not None:
        u.user_status = user_status
    if password:
        _check_password(password)
        u.password_hash = local_auth.hash_password(password)
    db.commit()
    return _user_dict(u)


# ---------- 平台設定與 AI 服務監控 ----------

def _listener_profile() -> tuple[str, str]:
    from app.listener_ai import llm
    try:
        p = llm.profile(0)
        return p.provider, p.model
    except llm.LLMError:
        return "", ""


def services() -> list[dict]:
    """各 AI 模組目前用哪一種（mock／真的）、金鑰有沒有設定。不回傳金鑰本身。"""
    s = get_settings()
    provider, model = _listener_profile()
    listener_key = bool(s.groq_api_key or s.listener_gemini_api_key)
    rows = [
        {"key": "stt", "name": "語音轉文字（STT）", "mode": s.stt_mode, "real": s.stt_mode == "groq",
         "configured": bool(s.groq_api_key), "model": f"Groq {s.stt_model}" if s.stt_mode == "groq" else ""},
        {"key": "listener", "name": "聽眾 AI", "mode": s.listener_mode, "real": s.listener_mode == "audience_ai",
         "configured": listener_key, "model": f"{provider} {model}".strip() if s.listener_mode == "audience_ai" else ""},
        {"key": "clean", "name": "逐字稿校正", "mode": s.transcript_clean_mode, "real": s.transcript_clean_mode == "llm",
         "configured": listener_key, "model": f"{provider} {model}".strip() if s.transcript_clean_mode == "llm" else ""},
        {"key": "scoring", "name": "評分 AI", "mode": s.evaluator_mode, "real": s.evaluator_mode == "scoring_ai",
         "configured": bool(s.scoring_gemini_api_key),
         "model": f"Gemini {s.scoring_model}" if s.evaluator_mode == "scoring_ai" else ""},
    ]
    for r in rows:
        if r["mode"] == "mock":
            r["status"], r["note"] = "mock", "示範用的假資料，不呼叫外部服務"
        elif r["mode"] == "off":
            r["status"], r["note"] = "off", "關閉"
        elif r["mode"] == "http":
            r["status"], r["note"] = "http", "呼叫外部服務（HTTP 接法，docs/11）"
        elif r["real"]:
            r["status"] = "ready" if r["configured"] else "missing_key"
            r["note"] = "已設定金鑰" if r["configured"] else "缺少金鑰，見 .env（自行搬動/本系統.env）"
        else:
            r["status"], r["note"] = "unknown", f"未知的設定：{r['mode']}"
    return rows


def _database_label() -> str:
    s = get_settings()
    if s.is_sqlite:
        return f"SQLite（{s.database_url.split('///')[-1]}）"
    host = urlparse(s.database_url.replace("+psycopg", "")).hostname or ""
    return f"PostgreSQL（{host}）" if host else "PostgreSQL"


def monitor(db: Session) -> dict:
    s = get_settings()

    def counts(column, model) -> dict:
        return dict(db.execute(select(column, func.count()).select_from(model).group_by(column)).all())

    users = Counter()
    for role, status, n in db.execute(select(User.role, User.user_status, func.count()).group_by(User.role, User.user_status)):
        users[ROLE_LABEL.get(role, role) + ("" if status == UserStatus.ACTIVE else "（停用）")] += n
    return {
        "services": services(),
        "settings": [
            {"label": "執行模式", "value": "正式環境" if s.is_production else "開發環境"},
            {"label": "資料庫", "value": _database_label()},
            {"label": "登入", "value": {"local": "本機帳號密碼", "mock": "測試身分（自動測試用）", "http": "外部登入服務"}.get(s.auth_mode, s.auth_mode)
             + ("・登入頁有測試身分" if s.test_login_enabled else "")},
            {"label": "影片完成門檻", "value": f"實際播放 {s.video_complete_ratio:.0%}，最快 {s.max_playback_rate:g} 倍速"},
            {"label": "上傳上限", "value": f"教學教材 {s.max_document_mb} MB、學習教材 PDF {s.max_material_pdf_mb} MB、錄音 {s.max_audio_mb} MB"},
            {"label": "評分逾時提示", "value": f"{s.ai_timeout_min} 分鐘；暫時失敗時自動重送間隔 {s.ai_retry_delays} 秒"},
        ],
        "counts": {
            "帳號": dict(users),
            "任務": counts(Task.task_status, Task),
            "教學場次": counts(TeachingSession.session_status, TeachingSession),
            "其他": {"學習教材": db.scalar(select(func.count()).select_from(Material)) or 0,
                   "教學教材（含各版本）": db.scalar(select(func.count()).select_from(Handout)) or 0,
                   "教學評量": db.scalar(select(func.count()).select_from(TeachingEvaluation)) or 0},
        },
    }


class _Ping(BaseModel):
    reply: str


def test_service(key: str) -> dict:
    """實際連一次外部服務（會用到一點點額度）。mock、沒有金鑰時不呼叫。"""
    row = next((r for r in services() if r["key"] == key), None)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "沒有這個服務")
    if not row["real"]:
        raise ApiError(400, "NOT_REAL", f"{row['name']}目前是 {row['mode']}，不用測試連線")
    if not row["configured"]:
        raise ApiError(400, "MISSING_KEY", f"{row['name']}缺少金鑰，見 .env")
    s = get_settings()
    started = time.monotonic()
    try:
        if key == "stt":   # 只查詢模型清單：確認金鑰有效，不上傳音檔、不花額度
            res = httpx.get("https://api.groq.com/openai/v1/models", timeout=20,
                            headers={"Authorization": f"Bearer {s.groq_api_key}"})
            if res.status_code >= 400:
                raise RuntimeError(f"Groq 回傳 {res.status_code}")
            reply = "金鑰有效"
        elif key in ("listener", "clean"):
            from app.listener_ai import llm
            reply = llm.chat(llm.profile(0), [{"role": "user", "content": "這是連線測試，請只回覆「正常」兩個字。"}],
                             json_mode=False, max_tokens=20)
        else:
            from app.scoring_ai import llm as scoring_llm
            reply = scoring_llm.structured_call("這是連線測試。", "請在 reply 欄位回覆「正常」。", _Ping, thinking="low").reply
    except Exception as e:   # noqa: BLE001 －把原因顯示給管理者看
        return {"key": key, "ok": False, "ms": round((time.monotonic() - started) * 1000), "message": str(e)[:300]}
    return {"key": key, "ok": True, "ms": round((time.monotonic() - started) * 1000), "message": reply.strip()[:100]}


# ---------- 系統錯誤紀錄（logs/app.log） ----------

LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ (\w+) \[([^\]]+)\] (.*)$")
LEVELS = {"WARNING": "警告", "ERROR": "錯誤", "CRITICAL": "嚴重"}


def error_log(limit: int = 200, errors_only: bool = False) -> dict:
    path = get_settings().log_dir / "app.log"
    entries: list[dict] = []
    if path.exists():
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-5000:]
        cur = None
        for line in lines:
            m = LINE.match(line)
            if m:
                cur = None
                when, level, source, msg = m.groups()
                if level in LEVELS and (not errors_only or level != "WARNING"):
                    cur = {"time": when, "level": level, "level_label": LEVELS[level], "source": source, "message": msg, "detail": ""}
                    entries.append(cur)
            elif cur is not None and len(cur["detail"]) < 6000:   # Traceback 等多行內容接在上一筆
                cur["detail"] += line + "\n"
    entries.reverse()
    total = Counter(e["level"] for e in entries)
    return {"file": str(path), "entries": entries[:limit], "counts": {LEVELS[k]: total.get(k, 0) for k in LEVELS}}


# ---------- AI 治理政策（唯讀） ----------

def policy() -> dict:
    from app.scoring_ai import bloom
    rubric = bloom.rubric_as_dict()
    return {
        "rules": [
            {"title": "不做自動化學習", "body": "系統沒有訓練、微調模型的程式；學生的講解、回答、分數不會拿去訓練 AI。每次呼叫只送當次需要的資料。"},
            {"title": "Bloom 規準寫死在程式", "body": "評分規準在 app/scoring_ai/bloom.py，不存資料庫、沒有修改介面，管理者與 AI 都不能在系統裡改。要改只能改程式並重新啟動。"},
            {"title": "聽眾 AI 知識從空白開始", "body": "只讀這一場的逐字稿與問答，不讀學習教材、教學教材或評分依據（09 決議 3-1）。"},
            {"title": "評分 AI 的輸出要經過檢查", "body": "層次、分數 0～2、場次狀態都檢查後才寫入資料庫；格式不對會重試，仍不對就交給系統稍後重送。"},
            {"title": "老師盲評", "body": "老師評分前只看重點摘要與逐字稿，看不到 AI 分數；送出後才顯示 AI 與人工比較。人工評分另存，不覆蓋 AI 評分。"},
            {"title": "評分要穩定", "body": f"評分 AI 的 temperature 設為 {get_settings().scoring_temperature:g}，同一份資料多次評分盡量一致。"},
            {"title": "金鑰只放伺服器", "body": "AI 服務的金鑰只放在伺服器的 .env，不進 Git、不顯示在畫面上。"},
        ],
        "levels": [{"level_id": lv["order"], "name": lv["name"], "name_en": lv["name_en"], "definition": lv["definition"],
                    "subcategories": [{"code": sc["code"], "name": sc["name"], "definition": sc["definition"], "example": sc["example"]}
                                      for sc in lv["subcategories"]]}
                   for lv in rubric["levels"]],
        "source": rubric["source"],
        "level_names": BLOOM_LEVELS,
    }
