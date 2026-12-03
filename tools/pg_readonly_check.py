"""唯讀連線到 PostgreSQL（Supabase），列出資料表並和本系統的資料表（app/models.py，對應 ER v2）比對。

**完全不會寫入**：連線時設定 default_transaction_read_only=on，資料庫本身會拒絕任何新增、修改、刪除、建表。
只查 information_schema（資料表與欄位清單），不讀任何資料列。適合用在別人建的資料庫。

用法（PowerShell）：
  $env:S2L_PG_URL = "postgresql+psycopg://帳號:密碼@主機:5432/postgres"
  .\\.venv\\Scripts\\python.exe tools/pg_readonly_check.py              # 比對 public
  .\\.venv\\Scripts\\python.exe tools/pg_readonly_check.py --schema 其他schema
  （加 --count：另外統計每張表幾筆、帳號角色與密碼格式；只算數量，不讀內容）

連線字串：Supabase 專案上方「Connect」→ Session pooler。開頭 postgresql:// 改成 postgresql+psycopg://（兩種都接受）。
"""
import os
import sys

import psycopg

sys.path.insert(0, ".")
import app.models  # noqa: E402,F401
from app.db import Base  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
args = sys.argv[1:]
schema = args[args.index("--schema") + 1] if "--schema" in args else "public"
count_rows = "--count" in args

url = os.environ.get("S2L_PG_URL", "")
if not url.startswith("postgresql"):
    sys.exit("請先設定環境變數 S2L_PG_URL（postgresql+psycopg://…），見檔案開頭的說明")
plain = url.replace("postgresql+psycopg://", "postgresql://", 1)

# 唯讀有兩層：連上後立刻 SET default_transaction_read_only，再讓這次交易本身也是唯讀（BEGIN READ ONLY）。
# Supabase 的連線池（pooler）會忽略連線時的 options 參數，所以要連上後再設定，並確認真的生效才繼續。
with psycopg.connect(plain, connect_timeout=15, autocommit=True) as conn:
    conn.execute("SET default_transaction_read_only = on")
    conn.autocommit = False
    conn.read_only = True
    ro = conn.execute("SHOW transaction_read_only").fetchone()[0]
    if ro != "on":
        sys.exit("無法設定唯讀連線，為了安全停止執行")
    version = conn.execute("SHOW server_version").fetchone()[0]
    schemas = [r[0] for r in conn.execute(
        "SELECT schema_name FROM information_schema.schemata "
        "WHERE schema_name NOT LIKE 'pg\\_%' AND schema_name <> 'information_schema' ORDER BY 1")]
    rows = conn.execute(
        "SELECT table_name, column_name, data_type, is_nullable, column_default, is_identity FROM information_schema.columns "
        "WHERE table_schema = %s ORDER BY table_name, ordinal_position", (schema,)).fetchall()
    # 觸發器：同學的資料庫可能用觸發器擋寫入（例如 check_session_submitted：沒送出的教學場次不能寫評分）
    triggers = conn.execute(
        "SELECT event_object_table, trigger_name, action_timing, string_agg(event_manipulation, '/'), action_statement "
        "FROM information_schema.triggers WHERE trigger_schema = %s GROUP BY 1, 2, 3, 5 ORDER BY 1, 2", (schema,)).fetchall()
    counts, user_stats = {}, []
    if count_rows:
        # 只算數量：每張表幾筆；帳號依角色、狀態、密碼是否 bcrypt 分組計數。不讀出任何帳號、密碼或內容
        from psycopg import sql
        tables = sorted({r[0] for r in rows})
        for t in tables:
            counts[t] = conn.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(
                sql.Identifier(schema), sql.Identifier(t))).fetchone()[0]
        if "users" in tables:
            user_stats = conn.execute(sql.SQL(
                "SELECT role, user_status, (password_hash LIKE '$2%%') AS bcrypt, count(*) FROM {}.users "
                "GROUP BY 1, 2, 3 ORDER BY 1, 2, 3").format(sql.Identifier(schema))).fetchall()

print(f"PostgreSQL {version}｜唯讀連線（transaction_read_only = {ro}）")
print(f"資料庫裡的 schema：{', '.join(schemas)}")
print(f"\n比對 schema「{schema}」與本系統的資料表（ER v2）\n")

db: dict[str, dict[str, tuple[str, str, str | None]]] = {}
auto: dict[str, set[str]] = {}          # 有自動編號（identity 或 nextval 預設值）的欄位
for t, c, typ, null, default, identity in rows:
    db.setdefault(t.lower(), {})[c.lower()] = (typ, null, default)
    if identity == "YES" or (default or "").startswith("nextval("):
        auto.setdefault(t.lower(), set()).add(c.lower())

ours = {t.name.lower(): t for t in Base.metadata.sorted_tables}

# 型別比對：本系統的欄位型別 → 資料庫可以接受的型別（information_schema 的 data_type）
from app.db import JSONText, UTCDateTime  # noqa: E402
OK_TYPES = {
    "int": {"integer", "smallint", "bigint"},
    "str": {"character varying", "text", "character"},
    "datetime": {"timestamp without time zone", "timestamp with time zone"},
    "json": {"jsonb", "json", "text", "character varying"},     # JSONText 兩種都能寫（app/db.py）
}


def kind(col) -> str:
    t = col.type
    if isinstance(t, JSONText):
        return "json"
    if isinstance(t, UTCDateTime):
        return "datetime"
    try:
        py = t.python_type
    except NotImplementedError:
        return "?"
    return {int: "int", str: "str"}.get(py, "?")
missing = [t for t in ours if t not in db]
extra = [t for t in db if t not in ours]
print(f"資料庫有 {len(db)} 張表；本系統需要 {len(ours)} 張")
if missing:
    print(f"  ✗ 資料庫沒有：{', '.join(missing)}")
if extra:
    print(f"  ・資料庫多出（本系統沒用到，不影響）：{', '.join(extra)}")

problems = 0
blocking = 0          # 會讓本系統寫不進去的差異（缺欄位、多出「不能空又沒預設值」的欄位）
for name, table in ours.items():
    if name not in db:
        continue
    cols = db[name]
    lack = [c.name for c in table.columns if c.name.lower() not in cols]
    more = [c for c in cols if c not in {x.name.lower() for x in table.columns}]
    null_diff = [c.name for c in table.columns if c.name.lower() in cols and not c.primary_key
                 and (cols[c.name.lower()][1] == "YES") != bool(c.nullable)]
    # 多出的欄位：可以是空值或有預設值 → 不影響；不能空又沒預設值 → 本系統新增資料時會被拒絕
    more_bad = [c for c in more if cols[c][1] == "NO" and cols[c][2] is None]
    # 型別不相容（例如資料庫是 jsonb、列舉 USER-DEFINED，本系統送文字）→ 寫入會被拒絕
    type_bad = [(c.name, kind(c), cols[c.name.lower()][0]) for c in table.columns
                if c.name.lower() in cols and kind(c) in OK_TYPES and cols[c.name.lower()][0] not in OK_TYPES[kind(c)]]
    blocking += len(type_bad)
    if type_bad:
        problems += 1
        print(f"\n  {name}")
        for cname, k, dbt in type_bad:
            print(f"    ✗ 欄位 {cname} 型別不相容：資料庫是 {dbt}，本系統送 {k}（寫入會被拒絕，要改程式或資料庫）")
        continue
    # 本系統靠資料庫自動編號的主鍵（單一整數主鍵）：資料庫那邊一定要有 identity 或序號，不然新增會失敗
    pk = [c for c in table.primary_key.columns]
    need_auto = [pk[0].name] if len(pk) == 1 and pk[0].autoincrement in (True, "auto") \
        and pk[0].type.python_type is int and not pk[0].foreign_keys else []
    no_auto = [c for c in need_auto if c.lower() in cols and c.lower() not in auto.get(name, set())]
    blocking += len(lack) + len(more_bad) + len(no_auto)
    if no_auto:
        problems += 1
        print(f"\n  {name}\n    ✗ 主鍵 {', '.join(no_auto)} 沒有自動編號：本系統新增資料時會失敗（請資料庫負責人改成 identity）")
        continue
    if lack or more or null_diff:
        problems += 1
        print(f"\n  {name}")
        if lack:
            print(f"    ✗ 缺少欄位：{', '.join(lack)}")
        if more:
            for c in more:
                typ, null, default = cols[c]
                ok = null == "YES" or default is not None
                why = "可以是空值" if null == "YES" else f"有預設值 {default}" if default is not None else "不能是空值、也沒有預設值"
                print(f"    {'・' if ok else '✗'} 多出欄位 {c}（{typ}，{why}）{'：不影響' if ok else '：本系統新增資料時會被拒絕'}")
        if null_diff:
            print(f"    ・可否為空不同：{', '.join(null_diff)}")
    else:
        mark = "，主鍵自動編號" if need_auto else ""
        print(f"  ✓ {name}（{len(cols)} 欄{mark}）")

if triggers:
    print("\n觸發器（資料庫自己的規則，寫入時可能被擋；本系統已處理 check_session_submitted）")
    for table, name, timing, events, action in triggers:
        print(f"  {table}：{name}（{timing} {events}）→ {action}")
else:
    print("\n觸發器：沒有")

if count_rows:
    print("\n每張表的資料筆數（只算數量）")
    for t, n in counts.items():
        print(f"  {t}：{n}")
    if user_stats:
        print("\n帳號（依角色、狀態、密碼格式計數）")
        for role, status, is_bcrypt, n in user_stats:
            print(f"  {role}｜{status}｜密碼{'是 bcrypt（本系統登得進）' if is_bcrypt else '不是 bcrypt（本系統登不進）'}：{n} 個")
    elif "users" in counts:
        print("\n帳號：users 表是空的（本系統啟動時會自動建立測試帳號）")

print()
if missing or blocking:
    print("結論：有會讓本系統寫不進去的差異（見上面 ✗），先和資料庫負責人確認，不要自己改資料庫。")
elif problems:
    print("結論：本系統可以使用這個資料庫；上面標「・」的差異不影響寫入（例如多出可以是空值的欄位）。")
else:
    print("結論：資料表與欄位名稱都對得上，本系統可以直接使用這個資料庫（型別細節另外確認）。")
