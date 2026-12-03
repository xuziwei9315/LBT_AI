"""在 PostgreSQL（Supabase）上跑全部測試。

用法（PowerShell）：
  $env:S2L_PG_URL = "postgresql+psycopg://帳號:密碼@主機:5432/postgres"
  .\\.venv\\Scripts\\python.exe tools/run_pg_tests.py

- 連線字串在 Supabase 專案的 Project Settings → Database → Connection string（選 Session pooler 或 Direct）。
  開頭的 postgresql:// 要改成 postgresql+psycopg://。密碼只放在環境變數，不要寫進檔案或 Git。
- 測試只在獨立的 schema `s2l_test` 裡建表、寫資料：每次執行前整個 schema 刪掉重建，
  不會動到正式資料所在的 public。
- **這個工具會寫入資料庫**（建立、刪除 s2l_test）。別人建的資料庫要先取得對方同意，
  再加設 $env:S2L_PG_ALLOW_WRITE = "yes" 才會執行。只想看資料表對不對得上，用唯讀的 tools/pg_readonly_check.py。
"""
import os
import subprocess
import sys

import psycopg

SCHEMA = "s2l_test"

url = os.environ.get("S2L_PG_URL", "")
if not url.startswith("postgresql"):
    sys.exit("請先設定環境變數 S2L_PG_URL（postgresql+psycopg://…），見檔案開頭的說明")

if os.environ.get("S2L_PG_ALLOW_WRITE") != "yes":
    sys.exit("這個工具會在資料庫建立／刪除 schema s2l_test（會寫入）。\n"
             "確認資料庫負責人同意後，再設定 $env:S2L_PG_ALLOW_WRITE = \"yes\"。\n"
             r"只想唯讀檢查資料表：.\.venv\Scripts\python.exe tools/pg_readonly_check.py")

plain = url.replace("postgresql+psycopg://", "postgresql://", 1)
with psycopg.connect(plain, autocommit=True, connect_timeout=15) as conn:
    conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
    conn.execute(f"CREATE SCHEMA {SCHEMA}")
    version = conn.execute("SHOW server_version").fetchone()[0]
print(f"PostgreSQL {version}：已重建 schema {SCHEMA}")

# 讓這次測試的所有連線都只看得到 s2l_test（search_path）
sep = "&" if "?" in url else "?"
test_url = f"{url}{sep}options=-csearch_path%3D{SCHEMA}"
env = {**os.environ, "TEST_DATABASE_URL": test_url, "DB_CREATE_TABLES": "true"}   # 只在 s2l_test 裡建表
code = subprocess.call([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], env=env)
sys.exit(code)
