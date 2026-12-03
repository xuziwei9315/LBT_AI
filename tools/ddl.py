r"""輸出 PostgreSQL（Supabase）建表語法（由 app/models.py 產生，與 ER v2 一致），給資料庫負責人對照。

用法：.\.venv\Scripts\python.exe tools/ddl.py > docs/schema_postgresql.sql

2026-11-27：資料庫確定用 Supabase（09 的 15-1），由 SQL Server 版改成 PostgreSQL 版（07 的 T11）。
Supabase 上的資料表由資料庫負責人建立、我們不改結構；這份只用來對照，實際比對用 tools/pg_readonly_check.py。
"""
import sys

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

sys.path.insert(0, ".")
import app.models  # noqa: E402,F401
from app.db import Base  # noqa: E402

print("-- 由 tools/ddl.py 自動產生（app/models.py -> PostgreSQL），請勿手動修改")
print("-- 對應 系統架構/ER_資料表_v2.xlsx；bloom_levels 依 ER 寫在程式內，不建表")
print()
for table in Base.metadata.sorted_tables:
    print(str(CreateTable(table).compile(dialect=postgresql.dialect())).strip() + ";")
    print()
