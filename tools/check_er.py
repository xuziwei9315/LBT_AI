r"""比對程式的資料表（app/models.py）與 ER Excel，並檢查實際資料是否符合 ER 的限制。

用法（在專案資料夾）：
  .\.venv\Scripts\python.exe tools/check_er.py                        # 只比對結構
  .\.venv\Scripts\python.exe tools/check_er.py dev.db                 # 再檢查 dev.db 的資料
  .\.venv\Scripts\python.exe tools/check_er.py dev.db --er 系統架構/ER_資料表_v3.xlsx
ER 改版時跑一次，就知道程式要改哪些欄位。
"""
import json
import re
import sqlite3
import sys

try:
    import openpyxl
except ImportError:
    sys.exit(r"請先安裝 openpyxl：.\.venv\Scripts\python.exe -m pip install openpyxl")
from sqlalchemy.dialects import mssql

sys.path.insert(0, ".")
import app.models  # noqa: E402,F401
from app.db import Base  # noqa: E402

args = sys.argv[1:]
ER = "系統架構/ER_資料表_v2.xlsx"
if "--er" in args:
    i = args.index("--er")
    ER = args[i + 1]
    del args[i:i + 2]
DB = args[0] if args else None

problems, notes = [], []


def norm_type(t: str) -> str:
    return t.lower().replace(" ", "")


def model_type(col) -> str:
    t = col.type.compile(dialect=mssql.dialect()).lower()
    t = t.replace("nvarchar(max)", "nvarchar(max)")
    return {"integer": "int", "datetime": "datetime"}.get(t, t)


# ---------- 1. 讀 ER ----------
wb = openpyxl.load_workbook(ER, data_only=True)
er = {}
for ws in list(wb)[1:]:
    rows = list(ws.iter_rows(values_only=True))
    table = next(r[2] for r in rows if r and r[0] == "檔名")
    cols = {}
    for r in rows[3:]:
        r = list(r) + [None] * 7
        if r[0] is None or not str(r[0]).isdigit():
            continue
        cols[r[2]] = {"type": norm_type(str(r[3])), "key": str(r[4] or ""), "null": "NOT NULL" not in str(r[5] or ""),
                      "note": str(r[6] or "")}
    er[table] = cols

models = {t.name: t for t in Base.metadata.sorted_tables}

# ---------- 2. 結構比對 ----------
for table, cols in er.items():
    if table == "bloom_levels":
        notes.append("bloom_levels：ER 註明寫在程式內，不建表（app/domain.py 的 BLOOM_LEVELS）")
        continue
    m = models.get(table)
    if m is None:
        problems.append(f"[{table}] 程式沒有這張表")
        continue
    for name, spec in cols.items():
        c = m.columns.get(name)
        if c is None:
            problems.append(f"[{table}.{name}] 程式沒有這個欄位")
            continue
        mt = model_type(c)
        et = spec["type"]
        ok = mt == et or (et == "tinyint" and mt == "tinyint*") or (et == "nvarchar(max)" and mt == "nvarchar(max)")
        if not ok:
            problems.append(f"[{table}.{name}] 型別不同：ER {et}，程式 {mt}")
        if c.nullable != spec["null"] and not c.primary_key:
            problems.append(f"[{table}.{name}] 可否為空不同：ER {'可空' if spec['null'] else 'NOT NULL'}，程式 {'可空' if c.nullable else 'NOT NULL'}")
        if ("PK" in spec["key"]) != c.primary_key:
            problems.append(f"[{table}.{name}] 主鍵不同：ER {spec['key'] or '無'}，程式 {'PK' if c.primary_key else '無'}")
        if "FK" in spec["key"] and not c.foreign_keys:
            problems.append(f"[{table}.{name}] ER 有外鍵，程式沒有")
        if "UK" in spec["key"] and not (c.unique or c.primary_key):
            problems.append(f"[{table}.{name}] ER 是 UNIQUE，程式沒有")
    for name in m.columns.keys():
        if name not in cols:
            problems.append(f"[{table}.{name}] 程式多了 ER 沒有的欄位")
for name in models:
    if name not in er:
        problems.append(f"[{name}] 程式多了 ER 沒有的表")
if any("tinyint*" in model_type(c) for t in models.values() for c in t.columns):
    notes.append("tinyint 欄位程式用 SmallInteger（SQL Server 建成 smallint）；ER 是 tinyint，值都在 0～255 內，匯入相容")

# ---------- 3. 實際資料檢查 ----------
ENUMS = {}
for table, cols in er.items():
    for name, spec in cols.items():
        m = re.search(r"限定值：(.+)", spec["note"])
        if m:
            ENUMS[(table, name)] = {v.strip() for v in m.group(1).split("/")}
LENGTH = {(t, n): int(re.search(r"\((\d+)\)", s["type"]).group(1))
          for t, cols in er.items() for n, s in cols.items() if re.search(r"varchar\((\d+)\)", s["type"])}
JSON_COLS = {("material_progress", "watched_segments"), ("transcripts", "segments")}

checked = 0
if DB:
    con = sqlite3.connect(DB)
    for table, cols in er.items():
        if table not in models:
            continue
        names = list(cols)
        try:
            rows = con.execute(f"select {', '.join(names)} from {table}").fetchall()
        except sqlite3.Error as e:
            problems.append(f"[資料 {table}] 讀不到：{e}")
            continue
        for row in rows:
            checked += 1
            for name, v in zip(names, row):
                spec = cols[name]
                if v is None and not spec["null"]:
                    problems.append(f"[資料 {table}.{name}] NOT NULL 卻是空值")
                if v is None:
                    continue
                if (table, name) in ENUMS and v not in ENUMS[(table, name)]:
                    problems.append(f"[資料 {table}.{name}] 值「{v}」不在 ER 限定值 {sorted(ENUMS[(table, name)])}")
                if (table, name) in LENGTH and isinstance(v, str) and len(v) > LENGTH[(table, name)]:
                    problems.append(f"[資料 {table}.{name}] 長度 {len(v)} 超過 {LENGTH[(table, name)]}")
                if spec["type"] == "tinyint" and not (0 <= int(v) <= 255):
                    problems.append(f"[資料 {table}.{name}] {v} 超出 tinyint")
                if "CHECK" in spec["note"] and name == "level_id":
                    allowed = {1, 2, 4} if "1, 2, 4" in spec["note"] else set(range(1, 7))
                    if int(v) not in allowed:
                        problems.append(f"[資料 {table}.{name}] {v} 不符合 {spec['note']}")
                if (table, name) in JSON_COLS:
                    try:
                        json.loads(v)
                    except ValueError:
                        problems.append(f"[資料 {table}.{name}] 不是合法 JSON")
                if name.endswith("_score") and int(v) not in (0, 1, 2):
                    problems.append(f"[資料 {table}.{name}] 分數 {v} 不是 0/1/2")
        notes.append(f"{table}: {len(rows)} 筆")

print("===== 結構與資料檢查 =====")
print(f"ER 資料表 {len(er)} 張，程式資料表 {len(models)} 張，檢查資料 {checked} 筆")
print(f"\n問題（{len(problems)}）：")
for p in problems:
    print(" -", p)
print("\n備註：")
for n in notes:
    print(" -", n)

sys.exit(1 if problems else 0)
