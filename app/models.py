"""資料表：完全對應 系統架構/ER_資料表_v2.xlsx（表名、欄位名相同）。

型別對照：int → Integer（自動編號）、nvarchar(n) → Unicode(n)、nvarchar(max) → NVarCharMax、
varchar(n) → String(n)、tinyint → TinyInt。用 Unicode 才會在 SQL Server 建成 NVARCHAR（中文不會變亂碼）。
JSON 欄位依 ER 存成文字（nvarchar(max)）。
ER 的 19_bloom_levels 寫在程式內（app/domain.py），不建表。
"""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, SmallInteger, String, Unicode
from sqlalchemy.dialects.mssql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, JSONText, UTCDateTime, utcnow

# ER 型別在 SQL Server 上要完全一致：nvarchar(max)（不是已淘汰的 ntext）、tinyint
NVarCharMax = Unicode()                                        # SQL Server → NVARCHAR(max)
TinyInt = SmallInteger().with_variant(TINYINT(), "mssql")      # SQL Server → TINYINT


# 01 使用者（登入由組員負責；此表我只讀取）
class User(Base):
    __tablename__ = "users"
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account: Mapped[str] = mapped_column(Unicode(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(Unicode(50))
    role: Mapped[str] = mapped_column(Unicode(20))
    user_status: Mapped[str] = mapped_column(Unicode(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 02 學習教材（老師上傳）
class Material(Base):
    __tablename__ = "materials"
    material_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    material_title: Mapped[str] = mapped_column(Unicode(100))
    material_type: Mapped[str] = mapped_column(Unicode(20))
    material_file_url: Mapped[str] = mapped_column(Unicode(500))
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    material_uploaded_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 03 學習任務
class Task(Base):
    __tablename__ = "tasks"
    task_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    task_title: Mapped[str] = mapped_column(Unicode(100))
    description: Mapped[str | None] = mapped_column(NVarCharMax)
    start_at: Mapped[datetime] = mapped_column(UTCDateTime)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime)
    shallow_count: Mapped[int] = mapped_column(TinyInt)
    medium_count: Mapped[int] = mapped_column(TinyInt)
    deep_count: Mapped[int] = mapped_column(TinyInt)
    task_status: Mapped[str] = mapped_column(Unicode(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    @property
    def question_total(self) -> int:
        return self.shallow_count + self.medium_count + self.deep_count


# 04 任務教材
class TaskMaterial(Base):
    __tablename__ = "task_materials"
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.task_id"), primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.material_id"), primary_key=True)


# 05 任務指派
class TaskAssignment(Base):
    __tablename__ = "task_assignments"
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.task_id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), primary_key=True)
    assigned_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 06 評分依據（評分 AI 建立）
class TaskCriteria(Base):
    __tablename__ = "task_criteria"
    __table_args__ = (CheckConstraint("level_id BETWEEN 1 AND 6"),)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.task_id"), primary_key=True)
    level_id: Mapped[int] = mapped_column(TinyInt, primary_key=True)
    criteria_content: Mapped[str] = mapped_column(NVarCharMax)


# 07 教材觀看進度
class MaterialProgress(Base):
    __tablename__ = "material_progress"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.task_id"), primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.material_id"), primary_key=True)
    watched_segments: Mapped[str | None] = mapped_column(JSONText)      # JSON：[[開始秒, 結束秒], ...]
    last_position_sec: Mapped[int | None] = mapped_column(Integer)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


# 08 教學教材（學生自製，每次上傳新增一個版本）
class Handout(Base):
    __tablename__ = "handouts"
    handout_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.task_id"))
    handout_title: Mapped[str] = mapped_column(Unicode(100))
    handout_type: Mapped[str] = mapped_column(Unicode(20))
    handout_file_url: Mapped[str] = mapped_column(Unicode(500))
    extracted_text: Mapped[str | None] = mapped_column(NVarCharMax)
    version: Mapped[int] = mapped_column(Integer)
    handout_uploaded_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 09 教學教材評分（評分 AI）
class HandoutEvaluation(Base):
    __tablename__ = "handout_evaluations"
    handout_id: Mapped[int] = mapped_column(ForeignKey("handouts.handout_id"), primary_key=True)
    handout_evaluated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 10 教學教材評分細項
class HandoutEvalItem(Base):
    __tablename__ = "handout_eval_items"
    __table_args__ = (CheckConstraint("level_id IN (1, 2, 4)"),)
    handout_id: Mapped[int] = mapped_column(ForeignKey("handout_evaluations.handout_id"), primary_key=True)
    level_id: Mapped[int] = mapped_column(TinyInt, primary_key=True)
    handout_score: Mapped[int] = mapped_column(TinyInt)
    handout_comment: Mapped[str] = mapped_column(NVarCharMax)


# 11 教學場次（綁定使用的教學教材版本）
class TeachingSession(Base):
    __tablename__ = "teaching_sessions"
    session_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    handout_id: Mapped[int] = mapped_column(ForeignKey("handouts.handout_id"))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    session_status: Mapped[str] = mapped_column(Unicode(20))


# 12 教學逐字稿（每場一份）
class Transcript(Base):
    __tablename__ = "transcripts"
    transcript_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("teaching_sessions.session_id"), unique=True)
    full_text: Mapped[str] = mapped_column(NVarCharMax)
    segments: Mapped[str] = mapped_column(JSONText)                     # JSON：含時間軸的分段
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 13 聽眾 AI 問答
class SessionQA(Base):
    __tablename__ = "session_qa"
    qa_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("teaching_sessions.session_id"))
    seq: Mapped[int] = mapped_column(Integer)
    difficulty: Mapped[int] = mapped_column(TinyInt)
    question_text: Mapped[str] = mapped_column(NVarCharMax)
    answer_text: Mapped[str] = mapped_column(NVarCharMax)                  # NOT NULL：尚未回答時存空字串


# 14 教學 AI 評分
class TeachingEvaluation(Base):
    __tablename__ = "teaching_evaluations"
    eval_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("teaching_sessions.session_id"), unique=True)
    ai_evaluated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 15 教學 AI 評分細項
class EvaluationItem(Base):
    __tablename__ = "evaluation_items"
    __table_args__ = (CheckConstraint("level_id BETWEEN 1 AND 6"),)
    eval_id: Mapped[int] = mapped_column(ForeignKey("teaching_evaluations.eval_id"), primary_key=True)
    level_id: Mapped[int] = mapped_column(TinyInt, primary_key=True)
    ai_score: Mapped[int] = mapped_column(TinyInt)
    ai_comment: Mapped[str] = mapped_column(NVarCharMax)


# 16 評量摘要（不含分數，給老師看）
class EvaluationSummary(Base):
    __tablename__ = "evaluation_summaries"
    summary_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    eval_id: Mapped[int] = mapped_column(ForeignKey("teaching_evaluations.eval_id"))
    level_id: Mapped[int] = mapped_column(TinyInt)
    summary_text: Mapped[str] = mapped_column(NVarCharMax)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 17 教師評分
class TeacherReview(Base):
    __tablename__ = "teacher_reviews"
    eval_id: Mapped[int] = mapped_column(ForeignKey("teaching_evaluations.eval_id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    reviewed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 18 教師評分細項
class TeacherReviewItem(Base):
    __tablename__ = "teacher_review_items"
    __table_args__ = (CheckConstraint("level_id BETWEEN 1 AND 6"),)
    eval_id: Mapped[int] = mapped_column(ForeignKey("teacher_reviews.eval_id"), primary_key=True)
    level_id: Mapped[int] = mapped_column(TinyInt, primary_key=True)
    teacher_score: Mapped[int] = mapped_column(TinyInt)
    teacher_comment: Mapped[str | None] = mapped_column(NVarCharMax)
