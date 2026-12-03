"""寫入紀錄與還原：連到別人的資料庫時，本系統寫入的資料要能照紀錄完整還原（tools/db_undo.py）。

用獨立的 SQLite 與子程序跑，才能用不同的設定（DB_JOURNAL、DB_CREATE_TABLES）啟動 app.db。
"""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SETUP = """
from app.db import Base, engine, SessionLocal
import app.models
from app.models import User, Material
from app.db import utcnow
Base.metadata.create_all(engine)
with SessionLocal() as db:
    db.add(User(account="c001", password_hash="x", name="同學的老師", role="teacher", user_status="啟用"))
    db.flush()
    db.add(Material(user_id=1, material_title="同學的教材", material_type="pdf", material_file_url="a.pdf", material_uploaded_at=utcnow()))
    db.add(Material(user_id=1, material_title="同學的影片", material_type="影片", material_file_url="https://www.youtube.com/watch?v=AAAAAAAAAAA", duration_sec=60, material_uploaded_at=utcnow()))
    db.commit()
"""

WRITES = """
from sqlalchemy import delete
from app.db import SessionLocal
import app.models
from app.models import User, Material
from app.db import utcnow
with SessionLocal() as db:
    db.add(User(account="s999", password_hash="x", name="我加的學生", role="student", user_status="啟用"))
    db.get(User, 1).name = "被我改過的名字"
    db.delete(db.get(Material, 1))
    db.commit()
with SessionLocal() as db:
    db.execute(delete(Material).where(Material.material_id == 2))   # 一次刪多筆的語法
    db.commit()
with SessionLocal() as db:                                           # 失敗的交易不記
    db.add(User(account="rollback", password_hash="x", name="x", role="student", user_status="啟用"))
    db.flush()
    db.rollback()
"""


def _run(code: str, env: dict) -> None:
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr


def _dump(db: Path) -> dict:
    con = sqlite3.connect(db)
    out = {t: sorted(con.execute(f"select * from {t}").fetchall()) for t in ("users", "materials")}
    con.close()
    return out


def test_journal_and_undo(tmp_path):
    db = tmp_path / "other.db"
    base = {**os.environ, "DATABASE_URL": f"sqlite:///{db.as_posix()}", "LOG_DIR": str(tmp_path / "logs"),
            "PYTHONIOENCODING": "utf-8"}
    _run(SETUP, {**base, "DB_JOURNAL": "false"})
    before = _dump(db)

    _run(WRITES, {**base, "DB_JOURNAL": "true"})
    journal = tmp_path / "logs" / "db_journal.jsonl"
    entries = [json.loads(x) for x in journal.read_text(encoding="utf-8").splitlines()]
    assert [(e["table"], e["op"]) for e in entries] == [
        ("users", "insert"), ("users", "update"), ("materials", "delete"), ("materials", "delete")]
    assert entries[1]["old"] == {"name": "同學的老師"}
    assert _dump(db) != before

    # 預覽不會動資料庫
    r = subprocess.run([sys.executable, "tools/db_undo.py"], cwd=ROOT, env=base, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "預覽" in r.stdout, r.stderr
    assert _dump(db) != before

    r = subprocess.run([sys.executable, "tools/db_undo.py", "--apply"], cwd=ROOT, env=base,
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert _dump(db) == before                                    # 完全回到寫入前
    assert journal.read_text(encoding="utf-8") == ""             # 已還原的紀錄移走
    assert list((tmp_path / "logs").glob("db_journal.undone-*.jsonl"))


def test_no_create_tables_on_other_db(tmp_path):
    """非 SQLite（別人的資料庫）預設不建表；設定上也可以對 SQLite 關掉建表來測試。"""
    from app.config import Settings
    assert Settings(database_url="postgresql+psycopg://u:p@h/db").create_tables is False
    assert Settings(database_url="postgresql+psycopg://u:p@h/db").journal_path is not None
    assert Settings(database_url="sqlite:///x.db").create_tables is True
    assert Settings(database_url="sqlite:///x.db").journal_path is None
