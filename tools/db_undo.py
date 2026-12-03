"""照寫入紀錄（logs/db_journal.jsonl）把本系統對資料庫做的事還原：新增的刪掉、修改的改回去、刪掉的補回去。

用法（在專案資料夾，.env 的 DATABASE_URL 指到要還原的資料庫）：
  .\\.venv\\Scripts\\python.exe tools/db_undo.py                    # 預覽：列出會還原哪些資料（不會動資料庫）
  .\\.venv\\Scripts\\python.exe tools/db_undo.py --since 2026-11-24  # 只還原這個時間之後的紀錄
  .\\.venv\\Scripts\\python.exe tools/db_undo.py --apply            # 真的執行（一個交易，失敗就全部不動）

- 只改資料，不改資料表架構。
- 由新到舊依序還原；執行成功後，已還原的紀錄移到 logs/db_journal.undone-時間.jsonl，紀錄檔只留下沒還原的部分。
- 已經被別人改過或刪掉的資料會列為「找不到」，不會出錯。
- 紀錄只在寫入的那台電腦上：兩台電腦都寫過的話，要在兩台各跑一次。
"""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

os.environ.setdefault("DB_JOURNAL", "false")     # 還原本身不要再產生紀錄
sys.path.insert(0, ".")
sys.stdout.reconfigure(encoding="utf-8")

from sqlalchemy import and_, delete, insert, update  # noqa: E402

import app.models  # noqa: E402,F401
from app.config import get_settings  # noqa: E402
from app.db import Base, engine  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--apply", action="store_true", help="真的執行（預設只預覽）")
ap.add_argument("--since", help="只還原這個時間（含）之後的紀錄，例如 2026-11-24 或 2026-11-24T13:00")
ap.add_argument("--file", help="紀錄檔（預設 logs/db_journal.jsonl）")
args = ap.parse_args()

path = Path(args.file) if args.file else get_settings().log_dir / "db_journal.jsonl"
if not path.exists():
    sys.exit(f"沒有寫入紀錄：{path}（本系統還沒寫入過這個資料庫，或在另一台電腦）")
lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
since = args.since
chosen = [i for i, e in enumerate(lines) if not since or e["at"][:len(since)] >= since]
if not chosen:
    sys.exit("沒有符合條件的紀錄")

host = engine.url.host or engine.url.database
print(f"資料庫：{engine.url.get_backend_name()}／{host}")
print(f"紀錄檔：{path}，共 {len(lines)} 筆，這次要還原 {len(chosen)} 筆（{lines[chosen[0]]['at']} ～ {lines[chosen[-1]]['at']}）")
summary = Counter((lines[i]["table"], lines[i]["op"]) for i in chosen)
label = {"insert": "新增 → 刪除", "update": "修改 → 改回", "delete": "刪除 → 補回"}
for (table, op), n in sorted(summary.items()):
    print(f"  {table:24s} {label[op]:10s} {n} 筆")

if not args.apply:
    print("\n這是預覽，資料庫沒有任何變動。確認後加 --apply 執行。")
    sys.exit(0)


def conv(col, v):
    if v is None or not isinstance(v, str):
        return v
    try:
        t = col.type.python_type
    except NotImplementedError:
        return v
    if t is datetime:
        return datetime.fromisoformat(v)
    if t is date:
        return date.fromisoformat(v)
    return v


missing = 0
with engine.begin() as conn:
    for i in reversed(chosen):
        e = lines[i]
        t = Base.metadata.tables[e["table"]]
        where = and_(*[t.c[k] == conv(t.c[k], v) for k, v in e["pk"].items()])
        if e["op"] == "insert":
            r = conn.execute(delete(t).where(where))
        elif e["op"] == "update":
            r = conn.execute(update(t).where(where).values({k: conv(t.c[k], v) for k, v in e["old"].items()}))
        else:
            exists = conn.execute(t.select().where(where)).first()
            if exists:
                continue
            r = conn.execute(insert(t).values({k: conv(t.c[k], v) for k, v in e["row"].items()}))
        if r.rowcount == 0:
            missing += 1

stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
done = path.with_name(f"db_journal.undone-{stamp}.jsonl")
keep = set(range(len(lines))) - set(chosen)
done.write_text("".join(json.dumps(lines[i], ensure_ascii=False) + "\n" for i in chosen), encoding="utf-8")
path.write_text("".join(json.dumps(lines[i], ensure_ascii=False) + "\n" for i in sorted(keep)), encoding="utf-8")
print(f"\n已還原 {len(chosen) - missing} 筆；找不到（已被改過或刪掉）{missing} 筆。")
print(f"已還原的紀錄移到 {done}")
