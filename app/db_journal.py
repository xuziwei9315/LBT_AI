"""寫入紀錄（journal）：連到別人的資料庫時，記下本系統新增／修改／刪除的每一筆資料，之後可以還原。

- 只記「資料」，本系統不會改資料表架構（非 SQLite 時啟動不自動建表，見 app/main.py）。
- 一行一筆 JSON，交易成功（commit）後才寫入；交易失敗（rollback）的不記。
  insert：記主鍵（還原時刪掉）
  update：記主鍵、改之前的值（還原時改回去）
  delete：記整筆資料（還原時補回去）
- 還原：tools/db_undo.py（預設只預覽，加 --apply 才執行）。
- 只記得到「經過本系統」的寫入；同學或其他模組直接寫進資料庫的不會被記錄，也不會被還原。
"""
import json
import logging
import threading
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import event, inspect, select
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

log = logging.getLogger(__name__)
_lock = threading.Lock()
_KEY = "s2l_journal"


def _val(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, bytes):
        return v.hex()
    return v


def _cols(obj):
    """(欄位名稱, 屬性名稱, 是否主鍵)"""
    m = inspect(obj).mapper
    pks = set(m.primary_key)
    return [(c.name, m.get_property_by_column(c).key, c in pks) for c in m.columns]


def _pending(session: Session) -> list:
    return session.info.setdefault(_KEY, [])


def _after_flush(session: Session, _ctx) -> None:
    out = _pending(session)
    for obj in session.new:
        out.append({"op": "insert", "table": obj.__table__.name,
                    "pk": {c: _val(getattr(obj, a)) for c, a, pk in _cols(obj) if pk}})
    for obj in session.dirty:
        if not session.is_modified(obj, include_collections=False):
            continue
        st = inspect(obj)
        old, new = {}, {}
        for c, a, pk in _cols(obj):
            h = st.attrs[a].history
            if h.has_changes():
                old[c] = _val(h.deleted[0]) if h.deleted else None
                new[c] = _val(h.added[0]) if h.added else None
        if old:
            out.append({"op": "update", "table": obj.__table__.name,
                        "pk": {c: _val(getattr(obj, a)) for c, a, pk in _cols(obj) if pk}, "old": old, "new": new})
    for obj in session.deleted:
        out.append({"op": "delete", "table": obj.__table__.name,
                    "pk": {c: _val(getattr(obj, a)) for c, a, pk in _cols(obj) if pk},
                    "row": {c: _val(getattr(obj, a)) for c, a, _ in _cols(obj)}})


def _bulk(state: ORMExecuteState) -> None:
    """db.execute(delete(...)／update(...)) 這類一次改多筆的語法：執行前先把會被影響的資料記下來。"""
    if not (state.is_delete or state.is_update):
        return
    stmt = state.statement
    table = stmt.table
    where = stmt.whereclause
    query = select(table) if where is None else select(table).where(where)
    rows = state.session.connection().execute(query).mappings().all()
    pkcols = [c.name for c in table.primary_key.columns]
    out = _pending(state.session)
    for r in rows:
        row = {k: _val(v) for k, v in r.items()}
        pk = {k: row[k] for k in pkcols}
        if state.is_delete:
            out.append({"op": "delete", "table": table.name, "pk": pk, "row": row})
        else:
            out.append({"op": "update", "table": table.name, "pk": pk, "old": row, "new": None, "bulk": True})


def install(factory: sessionmaker, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    def after_commit(session: Session) -> None:
        entries = session.info.pop(_KEY, None)
        if not entries:
            return
        at = datetime.now().astimezone().isoformat(timespec="seconds")
        with _lock, open(path, "a", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps({"at": at, **e}, ensure_ascii=False) + "\n")

    def after_rollback(session: Session) -> None:
        session.info.pop(_KEY, None)

    event.listen(factory, "after_flush", _after_flush)
    event.listen(factory, "do_orm_execute", _bulk)
    event.listen(factory, "after_commit", after_commit)
    event.listen(factory, "after_soft_rollback", lambda s, _t: after_rollback(s))
    log.info("寫入紀錄已開啟：%s", path)
