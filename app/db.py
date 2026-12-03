import json
from collections.abc import Iterator
from datetime import datetime, timezone

from functools import lru_cache

from sqlalchemy import DateTime, Unicode, create_engine, event, inspect, text
from sqlalchemy.types import TypeDecorator
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

_settings = get_settings()
engine = create_engine(
    _settings.database_url,
    connect_args={"check_same_thread": False} if _settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

if engine.dialect.name == "postgresql":
    # 每條連線都用 UTC：寫入不帶時區的時間時，資料庫才不會用別的時區解讀（Supabase 預設也是 UTC，這裡再保險一次）
    @event.listens_for(engine, "connect")
    def _utc_session(dbapi_conn, _record):
        with dbapi_conn.cursor() as cur:
            cur.execute("SET TIME ZONE 'UTC'")
        dbapi_conn.commit()

if _settings.journal_path:                 # 連到別人的資料庫時，記下本系統寫入的每一筆（見 app/db_journal.py）
    from app.db_journal import install
    install(SessionLocal, _settings.journal_path)


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """資料庫一律存 UTC、不帶時區（ER 的 datetime 型別沒有時區）。輸出給前端時再標上 Z。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


class UTCDateTime(TypeDecorator):
    """時間欄位：程式裡一律是「UTC、不帶時區」。

    別人建的資料庫可能用 timestamptz（帶時區），讀出來會帶時區，和程式裡的時間比較會出錯；
    這裡讀寫時都統一轉成 UTC、不帶時區。SQLite／SQL Server 的行為不變。
    """
    impl = DateTime
    cache_ok = True

    @property
    def python_type(self):          # tools/db_undo.py 依這個把紀錄裡的字串轉回 datetime
        return datetime

    def process_bind_param(self, value, dialect):
        return to_utc_naive(value) if isinstance(value, datetime) else value

    def process_result_value(self, value, dialect):
        return to_utc_naive(value) if isinstance(value, datetime) else value


class JSONText(TypeDecorator):
    """ER 規定存成文字的 JSON 欄位（watched_segments、transcripts.segments）。程式裡一律是 JSON 字串。

    別人建的 PostgreSQL 可能用 jsonb：寫入時改用 jsonb 送出（若欄位其實是文字，PostgreSQL 會自動轉成文字），
    讀出來是 list／dict 時轉回 JSON 字串。SQLite／SQL Server 照 ER 存文字（NVARCHAR(max)），行為不變。
    """
    impl = Unicode
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import JSONB
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(Unicode())

    def process_bind_param(self, value, dialect):
        if dialect.name == "postgresql" and isinstance(value, str):
            return json.loads(value)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and not isinstance(value, str):
            return json.dumps(value, ensure_ascii=False)
        return value

    @property
    def python_type(self):
        return str


@lru_cache
def _session_has_submitted() -> bool:
    try:
        return "is_submitted" in {c["name"] for c in inspect(engine).get_columns("teaching_sessions")}
    except Exception:
        return False


def mark_session_submitted(db: Session, session_id: int) -> None:
    """Supabase 的 teaching_sessions 多了 is_submitted／submitted_at（ER 沒有），而且有觸發器
    check_session_submitted()：沒送出的場次不能寫評分。問答完成時把它設為已送出。
    資料庫沒有這個欄位（SQLite、照 ER 建的資料庫）時什麼都不做。只更新還沒送出的，送出時間不會被蓋掉。"""
    if _session_has_submitted():
        db.execute(text("UPDATE teaching_sessions SET is_submitted = true, submitted_at = :now "
                        "WHERE session_id = :sid AND is_submitted IS NOT TRUE"), {"now": utcnow(), "sid": session_id})


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
