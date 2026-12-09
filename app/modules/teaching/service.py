"""講給 AI 聽（原「語音教學」）的場次：講解（錄音分段 → STT → 逐字稿）→ 聽眾 AI 問答 → 交給評分 AI。

場次階段（由 session_status 與問答紀錄推得）：
  teaching    教學中、尚未開始問答：可以新增講解段落
  qa          教學中、已有問答：回答聽眾 AI 的問題
  evaluating  問答完成：等待評分 AI
  done        已評分／已摘要：可以看結果
錄音檔不保存（09 的 13-5）：辨識完就刪除。
"""
import json
import logging
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import container
from app.config import get_settings
from app.db import utcnow, mark_session_submitted
from app.domain import BLOOM_LEVELS, Difficulty, SessionStatus
from app.errors import ApiError, not_found
from app.models import (
    EvaluationItem, Handout, SessionQA, Task, TeacherReview, TeacherReviewItem, TeachingEvaluation,
    TeachingSession, Transcript,
)
from app.modules import recovery
from app.modules.handouts import service as handouts
from app.modules.progress import service as progress
from app.modules.tasks import service as tasks
from app.ports import ListenerContext, QAItem
from app.schemas import iso

log = logging.getLogger(__name__)

AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav"}
MAX_TEXT = 20000


# ---------- 查詢 ----------

def sessions_of(db: Session, user_id: int, task_id: int) -> list[TeachingSession]:
    return list(db.scalars(
        select(TeachingSession).join(Handout, Handout.handout_id == TeachingSession.handout_id)
        .where(Handout.user_id == user_id, Handout.task_id == task_id)
        .order_by(TeachingSession.started_at.desc(), TeachingSession.session_id.desc())))


def owner_of(db: Session, s: TeachingSession) -> Handout:
    return db.get(Handout, s.handout_id)


def get_for_student(db: Session, user_id: int, session_id: int) -> tuple[TeachingSession, Handout, Task]:
    s = db.get(TeachingSession, session_id)
    h = owner_of(db, s) if s else None
    if s is None or h is None or h.user_id != user_id:
        raise not_found("教學場次")
    return s, h, tasks.refresh_status(db, db.get(Task, h.task_id))


def qa_rows(db: Session, session_id: int) -> list[SessionQA]:
    return list(db.scalars(select(SessionQA).where(SessionQA.session_id == session_id).order_by(SessionQA.seq)))


def transcript(db: Session, session_id: int) -> Transcript | None:
    return db.scalar(select(Transcript).where(Transcript.session_id == session_id))


def phase(db: Session, s: TeachingSession) -> str:
    if s.session_status in SessionStatus.FINISHED:
        return "done"
    if s.session_status == SessionStatus.QA_DONE:
        return "evaluating"
    return "qa" if qa_rows(db, s.session_id) else "teaching"


def evaluation_of(db: Session, session_id: int) -> TeachingEvaluation | None:
    return db.scalar(select(TeachingEvaluation).where(TeachingEvaluation.session_id == session_id))


def segments(tr: Transcript | None) -> list[dict]:
    return json.loads(tr.segments) if tr else []


def last_activity(db: Session, s: TeachingSession) -> datetime:
    """最後一次動作的時間：最後一段講解的時間；沒有就用開始時間。（ER 的問答沒有時間欄位）"""
    segs = segments(transcript(db, s.session_id))
    if segs and segs[-1].get("created_at"):
        return datetime.fromisoformat(segs[-1]["created_at"].replace("Z", "+00:00")).replace(tzinfo=None)
    return s.started_at


def health(db: Session, s: TeachingSession, current_phase: str) -> dict:
    """給畫面判斷是否卡住：idle＝教學中太久沒動作（可能中斷）；overdue＝評分 AI 太久沒結果。"""
    last = last_activity(db, s)
    idle = current_phase in ("teaching", "qa") and utcnow() - last > timedelta(minutes=get_settings().idle_minutes)
    overdue = current_phase == "evaluating" and recovery.is_overdue(s.ended_at)
    return {"last_activity": iso(last), "idle": idle, "evaluation_overdue": overdue}


def session_dict(db: Session, s: TeachingSession, h: Handout, task: Task) -> dict:
    rows = qa_rows(db, s.session_id)
    pending = rows[-1] if rows and rows[-1].answer_text == "" else None
    current = phase(db, s)
    return {
        **health(db, s, current),
        "session_id": s.session_id,
        "task_id": task.task_id,
        "task_title": task.task_title,
        "task_description": task.description or "",      # 老師寫的教學重點，講解時給學生看（09 的 15-3，2026-11-27）
        "status": s.session_status,
        "phase": current,
        "started_at": iso(s.started_at),
        "ended_at": iso(s.ended_at),
        "handout": {"handout_id": h.handout_id, "title": h.handout_title, "version": h.version},
        "segments": segments(transcript(db, s.session_id)),
        "qa": [qa_dict(q) for q in rows if q.answer_text != ""],
        "pending_question": qa_dict(pending) if pending else None,
        "question_total": task.question_total,
        "answered": sum(1 for q in rows if q.answer_text != ""),
        "task_open": tasks.phase(task) == "open",
    }


def qa_dict(q: SessionQA) -> dict:
    return {"seq": q.seq, "difficulty": q.difficulty, "difficulty_label": Difficulty.LABELS.get(q.difficulty, "?"),
            "question": q.question_text, "answer": q.answer_text}


# ---------- 開始／續做 ----------

def start_or_resume(db: Session, user_id: int, task: Task) -> TeachingSession:
    tasks.ensure_open(task)
    progress.ensure_unlocked(db, user_id, task.task_id)
    done = 0
    for s in sessions_of(db, user_id, task.task_id):
        if s.session_status == SessionStatus.TEACHING:
            return s                                  # 上次沒做完，接續
        done += 1
    # 因1209改回不限次數，故將此程式保留但不使用（限次數時，第 N+1 次回 409 ALREADY_TAUGHT）
    # limit = get_settings().teach_limit
    # if limit and done >= limit:
    #     raise ApiError(409, "ALREADY_TAUGHT", f"這個任務已經講給 AI 聽過 {done} 次，每個任務最多 {limit} 次。可以到「評量結果」查看結果")
    h = handouts.latest(db, user_id, task.task_id)
    if h is None:
        raise ApiError(403, "NO_HANDOUT", "請先上傳教學教材")
    s = TeachingSession(handout_id=h.handout_id, started_at=utcnow(), session_status=SessionStatus.TEACHING)
    db.add(s)
    db.commit()
    return s


# ---------- 輸入（錄音或文字） ----------

def _to_text(audio: UploadFile | None, text: str | None) -> tuple[str, str]:
    """回傳（文字, 來源 voice/text）。錄音交給 STT，辨識完刪除暫存檔。"""
    if audio is not None:
        mime = (audio.content_type or "").split(";")[0].strip().lower()
        if mime not in AUDIO_TYPES:
            raise ApiError(400, "BAD_AUDIO", f"不支援的音訊格式：{audio.content_type}")
        limit = get_settings().max_audio_mb * 1024 * 1024
        suffix = Path(audio.filename or "rec.webm").suffix or ".webm"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"rec{suffix}"
            size = 0
            with open(path, "wb") as out:
                while chunk := audio.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise ApiError(413, "TOO_LARGE", "錄音檔太大")
                    out.write(chunk)
            if size == 0:
                raise ApiError(400, "EMPTY", "錄音是空的")
            try:
                result = container.stt().transcribe(path).strip()
            except Exception:
                log.exception("STT 失敗")
                raise ApiError(502, "STT_FAILED", "語音辨識失敗，請再錄一次")
        if not result:
            raise ApiError(422, "NO_SPEECH", "沒有聽清楚你說的話（可能音量太小、離麥克風太遠或講太短），請靠近麥克風再錄一次")
        return result[:MAX_TEXT], "voice"
    if text is not None and text.strip():
        return text.strip()[:MAX_TEXT], "text"
    raise ApiError(400, "EMPTY", "需要錄音或文字")


def _clean_transcript(raw: str, reference: str) -> tuple[str, str | None]:
    """用學生的教學教材當詞彙參考，修正語音辨識聽錯的詞（09 的 15-22）。

    回傳（要存的文字, 原始辨識結果；沒有改動時為 None）。校正失敗、或校正後明顯變長
    （可能補上了學生沒講的內容）時，一律用原始辨識結果。
    """
    try:
        cleaned = (container.transcript_cleaner().clean(raw, reference) or "").strip()
    except Exception:
        log.exception("逐字稿校正失敗，改用原始辨識結果")
        return raw, None
    if not cleaned or cleaned == raw:
        return raw, None
    # AI 改的地方要發音相近才保留（2026-11-27：學生說的「請你媽」被改成教材裡的「光合作用」）
    from app.listener_ai.cleaner import keep_sound_alike
    cleaned, rejected = keep_sound_alike(raw, cleaned)
    if rejected:
        log.warning("逐字稿校正有 %d 處發音不像，退回原文：%s", len(rejected),
                    "；".join(f"{a or '（無）'}→{b or '（刪除）'}" for a, b in rejected)[:300])
    if cleaned == raw:
        return raw, None
    if len(cleaned) > len(raw) * 1.2 + 10:
        log.warning("逐字稿校正後明顯變長（%d → %d 字），可能加了學生沒講的內容，改用原始辨識結果", len(raw), len(cleaned))
        return raw, None
    return cleaned[:MAX_TEXT], raw


def _ensure_active(db: Session, s: TeachingSession, task: Task, expected: str) -> None:
    tasks.ensure_open(task)
    current = phase(db, s)
    if current != expected:
        raise ApiError(409, "WRONG_PHASE", {"teaching": "目前不是講解階段", "qa": "目前不是問答階段"}[expected])


def add_segment(db: Session, s: TeachingSession, task: Task,
                audio: UploadFile | None, text: str | None, duration_sec: float | None) -> dict:
    _ensure_active(db, s, task, "teaching")
    content, source = _to_text(audio, text)
    raw = None
    if source == "voice":
        content, raw = _clean_transcript(content, owner_of(db, s).extracted_text or "")
    tr = transcript(db, s.session_id)
    if tr is None:
        tr = Transcript(session_id=s.session_id, full_text="", segments="[]", created_at=utcnow())
        db.add(tr)
    segs = segments(tr)
    offset = sum(x.get("duration_sec") or 0 for x in segs)
    seg = {"seq": len(segs) + 1, "source": source, "text": content,
           "offset_sec": round(offset, 1), "duration_sec": round(duration_sec, 1) if duration_sec else None,
           "created_at": iso(utcnow())}
    if raw is not None:
        seg["raw_text"] = raw          # 校正前的原始辨識結果（存在 segments JSON 裡，資料表不改）
    segs.append(seg)
    tr.segments = json.dumps(segs, ensure_ascii=False)
    tr.full_text = "\n".join(x["text"] for x in segs)
    db.commit()
    return seg


def delete_last_segment(db: Session, s: TeachingSession, task: Task) -> None:
    """講解階段可以刪掉最後一段重錄。"""
    _ensure_active(db, s, task, "teaching")
    tr = transcript(db, s.session_id)
    segs = segments(tr)
    if not segs:
        raise ApiError(400, "EMPTY", "沒有可以刪除的段落")
    segs.pop()
    tr.segments = json.dumps(segs, ensure_ascii=False)
    tr.full_text = "\n".join(x["text"] for x in segs)
    db.commit()


# ---------- 問答 ----------

def _context(db: Session, s: TeachingSession, task: Task) -> ListenerContext:
    tr = transcript(db, s.session_id)
    return ListenerContext(
        session_id=s.session_id, shallow_count=task.shallow_count, medium_count=task.medium_count,
        deep_count=task.deep_count, transcript=tr.full_text if tr else "",
        qa=[QAItem(q.difficulty, q.question_text, q.answer_text) for q in qa_rows(db, s.session_id)])


def _ask_next(db: Session, s: TeachingSession, task: Task) -> bool:
    """請聽眾 AI 出下一題；沒有下一題時結束問答並回傳 False。"""
    try:
        q = container.listener().next_question(_context(db, s, task))
    except Exception:
        log.exception("聽眾 AI 失敗：session %s", s.session_id)
        raise ApiError(502, "LISTENER_FAILED", "聽眾 AI 暫時沒有回應，你的內容已經保存，請稍後再試一次")
    if q is None:
        s.session_status = SessionStatus.QA_DONE
        s.ended_at = utcnow()
        mark_session_submitted(db, s.session_id)        # Supabase 的觸發器要求「已送出」才能寫評分
        db.commit()
        log.info("教學完成，送交評分 AI：session %s", s.session_id)
        return False
    seq = len(qa_rows(db, s.session_id)) + 1
    db.add(SessionQA(session_id=s.session_id, seq=seq, difficulty=q.difficulty,
                     question_text=q.text, answer_text=""))
    db.commit()
    return True


def start_qa(db: Session, s: TeachingSession, task: Task) -> bool:
    _ensure_active(db, s, task, "teaching")
    tr = transcript(db, s.session_id)
    if tr is None or not tr.full_text.strip():
        raise ApiError(400, "NO_TEACHING", "請先完成至少一段講解")
    return _ask_next(db, s, task)


def answer(db: Session, s: TeachingSession, task: Task, audio: UploadFile | None, text: str | None) -> bool:
    _ensure_active(db, s, task, "qa")
    rows = qa_rows(db, s.session_id)
    pending = rows[-1] if rows and rows[-1].answer_text == "" else None
    if pending is None:
        raise ApiError(409, "NO_QUESTION", "目前沒有待回答的問題")
    content, _ = _to_text(audio, text)
    # 條件式更新：同時送出兩個回答時，只有一個會寫入，另一個回 409（避免回答被覆蓋或重複出題）
    done = db.execute(update(SessionQA).where(SessionQA.qa_id == pending.qa_id, SessionQA.answer_text == "")
                      .values(answer_text=content)).rowcount
    db.commit()
    if done != 1:
        raise ApiError(409, "ALREADY_ANSWERED", "這一題已經回答過了")
    db.refresh(pending)
    return _ask_next(db, s, task)


def retry_question(db: Session, s: TeachingSession, task: Task) -> bool:
    """回答已送出、但聽眾 AI 當時沒出下一題（例如服務暫時失敗）：重新請聽眾 AI 出題。"""
    _ensure_active(db, s, task, "qa")
    rows = qa_rows(db, s.session_id)
    if rows and rows[-1].answer_text == "":
        raise ApiError(409, "HAS_QUESTION", "目前已經有待回答的問題")
    return _ask_next(db, s, task)


# ---------- 結果（學生） ----------

def result(db: Session, s: TeachingSession, h: Handout) -> dict | None:
    """評量結果：文字內容分數（該場次使用的教學教材版本）＋教學評量分數＋教師評分（若已評）。"""
    ev = evaluation_of(db, s.session_id)
    if ev is None:
        return None
    items = db.scalars(select(EvaluationItem).where(EvaluationItem.eval_id == ev.eval_id)
                       .order_by(EvaluationItem.level_id)).all()
    review = db.get(TeacherReview, ev.eval_id)
    teacher = None
    if review:
        t_items = db.scalars(select(TeacherReviewItem).where(TeacherReviewItem.eval_id == ev.eval_id)
                             .order_by(TeacherReviewItem.level_id)).all()
        teacher = {"reviewed_at": iso(review.reviewed_at),
                   "items": [{"level_id": i.level_id, "level_name": BLOOM_LEVELS[i.level_id],
                              "score": i.teacher_score, "comment": i.teacher_comment} for i in t_items],
                   "total": sum(i.teacher_score for i in t_items), "max_total": 2 * len(t_items)}
    return {
        "eval_id": ev.eval_id,
        "evaluated_at": iso(ev.ai_evaluated_at),
        "handout": {"version": h.version, "title": h.handout_title, "evaluation": handouts.evaluation(db, h.handout_id)},
        "teaching": {"items": [{"level_id": i.level_id, "level_name": BLOOM_LEVELS[i.level_id],
                                "score": i.ai_score, "comment": i.ai_comment} for i in items],
                     "total": sum(i.ai_score for i in items), "max_total": 2 * len(items)},
        "teacher": teacher,
        # 個人學習紀錄要有教學逐字稿與聽眾 AI 問答（圖三的註記，2026-11-26）
        "segments": segments(transcript(db, s.session_id)),
        "qa": [qa_dict(q) for q in qa_rows(db, s.session_id) if q.answer_text != ""],
    }


def history(db: Session, user_id: int, task_id: int) -> list[dict]:
    out = []
    for s in sessions_of(db, user_id, task_id):
        h = owner_of(db, s)
        ev = evaluation_of(db, s.session_id)
        current = phase(db, s)
        out.append({**health(db, s, current),
                    "session_id": s.session_id, "started_at": iso(s.started_at), "ended_at": iso(s.ended_at),
                    "status": s.session_status, "phase": current, "handout_version": h.version,
                    "evaluated": ev is not None,
                    "reviewed": bool(ev and db.get(TeacherReview, ev.eval_id))})
    return out
