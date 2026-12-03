r"""產生「寫入 Supabase 的變更說明」（Word）與「資料庫對照表」（Excel），給資料庫負責同學看、自己留紀錄。

    .\.venv\Scripts\python.exe tools/db_report.py                  # 全部的寫入紀錄
    .\.venv\Scripts\python.exe tools/db_report.py --since 2026-11-27

- 連線一律**唯讀**（SET TRANSACTION READ ONLY），不會改資料庫。連線網址取 $env:S2L_PG_URL，沒有就用 .env 的 DATABASE_URL（註解掉的也可以）
- 變更來源：logs/db_journal.jsonl（系統每次寫入 Supabase 都會記一筆，見 app/db.py）。只有「這台電腦」的寫入；
  別台電腦寫的在那台的 logs/。新增的資料列只記了主鍵，內容從資料庫查（之後被刪掉的會註明）
- 不輸出密碼雜湊（password_hash）
- 輸出到 docs/資料庫紀錄/：YYYY-MM-DD_資料庫變更說明.docx、YYYY-MM-DD_資料庫對照表.xlsx
"""
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import openpyxl
import psycopg
from docx import Document
from docx.shared import Pt
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("S2L_ENV_FILE", "")          # 只為了讀程式的資料表定義，不連 .env 的資料庫
from app.db import Base  # noqa: E402
import app.models  # noqa: E402,F401

JOURNAL = ROOT / "logs" / "db_journal.jsonl"
ER = ROOT / "系統架構" / "ER_資料表_v2.xlsx"
OUT = ROOT / "docs" / "資料庫紀錄"
HIDDEN = {"password_hash"}                       # 不輸出
LONG = 300                                        # Word 裡長文字只放前幾個字（Excel 放全文）
OP = {"insert": "新增", "update": "修改", "delete": "刪除"}
TABLE_ZH = {}                                     # 從 ER 總表讀


def pg_url() -> str:
    url = os.environ.get("S2L_PG_URL", "")
    if not url:
        for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
            m = re.match(r"\s*#?\s*DATABASE_URL\s*=\s*(postgresql\S+)", line)
            if m:
                url = m.group(1)
                break
    if not url.startswith("postgresql"):
        sys.exit("找不到 Supabase 的連線網址（$env:S2L_PG_URL 或 .env 的 DATABASE_URL）")
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def read_er() -> dict:
    wb = openpyxl.load_workbook(ER, data_only=True)
    for r in wb["總表"].iter_rows(values_only=True):
        if r and r[2] and r[1] and r[1] != "檔案中文名":
            TABLE_ZH[r[2]] = r[1]
    er = {}
    for ws in list(wb)[1:]:
        rows = list(ws.iter_rows(values_only=True))
        table = next((r[2] for r in rows if r and r[0] == "檔名"), None)
        if not table:
            continue
        cols = {}
        for r in rows[3:]:
            r = list(r) + [None] * 7
            if r[0] is None or not str(r[0]).isdigit():
                continue
            cols[r[2]] = {"zh": r[1] or "", "type": str(r[3] or ""), "key": str(r[4] or ""),
                          "null": "NOT NULL" not in str(r[5] or ""), "note": str(r[6] or "")}
        er[table] = cols
    return er


def cell(v) -> str:
    if v is None:
        return "（空）"
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="只列這一天（含）之後的寫入，例如 2026-11-27")
    args = ap.parse_args()
    today = datetime.now().strftime("%Y-%m-%d")
    er = read_er()
    journal = [json.loads(line) for line in JOURNAL.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if JOURNAL.exists() else []
    if args.since:
        journal = [j for j in journal if str(j.get("at", ""))[:10] >= args.since]

    with psycopg.connect(pg_url()) as con:
        con.execute("SET TRANSACTION READ ONLY")
        cols_db = defaultdict(dict)
        for t, c, dt, nullable, default in con.execute(
                "SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
                "WHERE table_schema = 'public' ORDER BY table_name, ordinal_position"):
            cols_db[t][c] = {"type": dt, "null": nullable == "YES", "default": default}
        triggers = con.execute(
            "SELECT event_object_table, trigger_name, action_timing, string_agg(event_manipulation, '/' ORDER BY event_manipulation), "
            "action_statement FROM information_schema.triggers WHERE trigger_schema = 'public' GROUP BY 1, 2, 3, 5 ORDER BY 1, 2").fetchall()
        funcs = {}
        for (stmt,) in {(t[4],) for t in triggers}:
            m = re.search(r"FUNCTION\s+(?:public\.)?(\w+)\(", stmt)
            if m:
                r = con.execute("SELECT pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                                "WHERE p.proname = %s AND n.nspname = 'public'", (m.group(1),)).fetchone()
                funcs[m.group(1)] = r[0] if r else ""
        counts = {t: con.execute(f'SELECT count(*) FROM public."{t}"').fetchone()[0]
                  for t in sorted(cols_db) if t in er or t in Base.metadata.tables}

        # 變更明細：每個欄位一列
        changes = []
        for j in journal:
            table, pk, op = j["table"], j.get("pk", {}), j["op"]
            key = "、".join(f"{k}={v}" for k, v in pk.items())
            base = {"at": str(j.get("at", ""))[:19].replace("T", " "), "op": OP.get(op, op), "table": table, "key": key}
            if op == "update":
                for col, new in (j.get("new") or {}).items():
                    if col in HIDDEN:
                        continue
                    changes.append({**base, "col": col, "old": cell((j.get("old") or {}).get(col)), "new": cell(new)})
            elif op == "insert":
                where = " AND ".join(f'"{k}" = %s' for k in pk)
                row = con.execute(f'SELECT * FROM public."{table}" WHERE {where}', tuple(pk.values())).fetchone() if pk else None
                if row is None:
                    changes.append({**base, "col": "（整列）", "old": "（無）", "new": "（之後已被刪除或還原）"})
                    continue
                names = [d.name for d in con.execute(f'SELECT * FROM public."{table}" LIMIT 0').description]
                for col, val in zip(names, row):
                    if col in HIDDEN:
                        val = "（不顯示）"
                    changes.append({**base, "col": col, "old": "（無）", "new": cell(val)})
            else:
                changes.append({**base, "col": "（整列）", "old": json.dumps(j.get("old") or {}, ensure_ascii=False), "new": "（刪除）"})
        con.rollback()

    # 結構對照：ER v2 × Supabase × 本系統程式
    models = {t.name: t for t in Base.metadata.sorted_tables}
    schema_rows = []
    for table in sorted(set(er) | set(models) | {t for t in cols_db if t in counts}):
        names = list(er.get(table, {})) + [c for c in cols_db.get(table, {}) if c not in er.get(table, {})]
        for col in names:
            e, d = er.get(table, {}).get(col), cols_db.get(table, {}).get(col)
            m = models[table].columns.get(col) if table in models else None
            diff = []
            if table == "bloom_levels":
                diff.append("依 ER 寫在程式內（app/domain.py），不建表")
            elif e and not d:
                diff.append("Supabase 沒有這個欄位")
            if d and not e:
                diff.append("Supabase 多出的欄位（ER 沒有）")
            if e and d and e["null"] != d["null"]:
                diff.append("可否為空不同")
            if d and e and d["type"] in ("jsonb", "json") and "nvarchar" in e["type"].lower():
                diff.append("型別不同：ER 是文字、Supabase 是 jsonb（本系統已處理）")
            schema_rows.append([table, TABLE_ZH.get(table, ""), col, (e or {}).get("zh", ""), (e or {}).get("type", "—"),
                                "可" if (e or {}).get("null") else ("否" if e else "—"), (d or {}).get("type", "—"),
                                "可" if (d or {}).get("null") else ("否" if d else "—"), (d or {}).get("default") or "",
                                str(m.type) if m is not None else "（程式沒用到）", "；".join(diff) or "一致"])

    OUT.mkdir(parents=True, exist_ok=True)
    xlsx = OUT / f"{today}_資料庫對照表.xlsx"
    docx = OUT / f"{today}_資料庫變更說明.docx"
    write_xlsx(xlsx, changes, schema_rows, triggers, funcs, counts, journal, args.since)
    write_docx(docx, changes, schema_rows, triggers, counts, journal, args.since)
    print(f"寫入紀錄 {len(journal)} 筆（{len(changes)} 個欄位變動）\n→ {docx}\n→ {xlsx}")


# ---------- Excel ----------

HEAD_FILL = PatternFill("solid", fgColor="E8E4F2")
FONT = "Arial"


def sheet(wb, title, headers, rows, widths):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for r in rows:
        ws.append([v[:32000] if isinstance(v, str) else v for v in r])
    for c in ws[1]:
        c.font = Font(name=FONT, bold=True)
        c.fill = HEAD_FILL
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.font = Font(name=FONT)
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def write_xlsx(path, changes, schema_rows, triggers, funcs, counts, journal, since):
    wb = openpyxl.Workbook()
    info = wb.active
    info.title = "說明"
    lines = [
        ("S2L 資料庫對照表", True),
        (f"產生時間：{datetime.now():%Y-%m-%d %H:%M}（tools/db_report.py，唯讀查詢 Supabase）", False),
        (f"寫入紀錄範圍：{since + ' 起' if since else '全部'}；共 {len(journal)} 筆（只含這台電腦的寫入，來源 logs/db_journal.jsonl）", False),
        ("資料表結構：本系統沒有修改 Supabase 的資料表（沒有新增、刪除、修改欄位或資料表），只新增／修改資料列", False),
        ("工作表：變更明細（每個欄位一列，修改前→修改後）、結構對照（ER v2 × Supabase × 本系統程式）、觸發器、目前筆數", False),
        ("密碼雜湊（password_hash）不顯示；資料庫裡的時間是 UTC（台灣時間要 +8 小時），「時間」欄是台灣時間", False),
    ]
    for i, (t, bold) in enumerate(lines, 1):
        info.cell(row=i, column=1, value=t).font = Font(name=FONT, bold=bold, size=14 if bold else 11)
    info.column_dimensions["A"].width = 110
    sheet(wb, "變更明細", ["時間", "動作", "資料表", "主鍵", "欄位", "修改前", "修改後"],
          [[c["at"], c["op"], c["table"], c["key"], c["col"], c["old"], c["new"]] for c in changes],
          [19, 7, 22, 26, 20, 30, 60])
    sheet(wb, "結構對照", ["資料表", "中文名", "欄位", "欄位中文名", "ER v2 型別", "ER 可空", "Supabase 型別", "Supabase 可空",
                       "Supabase 預設值", "本系統程式型別", "差異"], schema_rows, [20, 12, 20, 14, 16, 8, 22, 10, 24, 18, 40])
    sheet(wb, "觸發器", ["資料表", "觸發器", "時機", "事件", "執行", "函式內容"],
          [[t[0], t[1], t[2], t[3], t[4], funcs.get((re.search(r"FUNCTION\s+(?:public\.)?(\w+)\(", t[4]) or [None, ""])[1], "")]
           for t in triggers], [20, 36, 8, 14, 40, 80])
    sheet(wb, "目前筆數", ["資料表", "中文名", "目前筆數（產生時）"],
          [[t, TABLE_ZH.get(t, ""), n] for t, n in counts.items()], [24, 16, 18])
    wb.save(path)


# ---------- Word ----------

def write_docx(path, changes, schema_rows, triggers, counts, journal, since):
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Arial"
    st.font.size = Pt(10.5)
    doc.add_heading("S2L 寫入 Supabase 的變更說明", 0)
    doc.add_paragraph(f"產生時間：{datetime.now():%Y-%m-%d %H:%M}　範圍：{since + ' 起' if since else '全部紀錄'}　"
                      "來源：本系統的寫入紀錄（logs/db_journal.jsonl），內容以唯讀方式查詢 Supabase")

    doc.add_heading("一、摘要", 1)
    by_table = Counter((j["table"], OP.get(j["op"], j["op"])) for j in journal)
    doc.add_paragraph("資料表結構沒有修改：本系統沒有新增、刪除或修改任何資料表或欄位（沒有 CREATE／ALTER／DROP），只新增或修改資料列。", style="List Bullet")
    doc.add_paragraph(f"這段期間共寫入 {len(journal)} 筆。只包含這台電腦的寫入；其他電腦的寫入在該電腦的紀錄。", style="List Bullet")
    doc.add_paragraph("時間：「時間」是台灣時間；資料內容裡的時間（例如 created_at）是資料庫存的 UTC，要 +8 小時。密碼雜湊不顯示。", style="List Bullet")
    t = doc.add_table(rows=1, cols=4)
    t.style = "Light Grid Accent 1"
    for c, h in zip(t.rows[0].cells, ["資料表", "中文名", "動作", "筆數"]):
        c.text = h
    for (table, op), n in sorted(by_table.items()):
        r = t.add_row().cells
        r[0].text, r[1].text, r[2].text, r[3].text = table, TABLE_ZH.get(table, ""), op, str(n)

    doc.add_heading("二、修改的資料（修改前 → 修改後）", 1)
    upd = [c for c in changes if c["op"] == "修改"]
    if upd:
        t = doc.add_table(rows=1, cols=5)
        t.style = "Light Grid Accent 1"
        for c, h in zip(t.rows[0].cells, ["時間", "資料表", "主鍵", "欄位", "修改前 → 修改後"]):
            c.text = h
        for c in upd:
            r = t.add_row().cells
            r[0].text, r[1].text, r[2].text, r[3].text, r[4].text = c["at"], c["table"], c["key"], c["col"], f"{c['old']} → {c['new']}"
    else:
        doc.add_paragraph("沒有修改既有資料。")

    doc.add_heading("三、新增的資料", 1)
    ins = defaultdict(list)
    for c in changes:
        if c["op"] == "新增":
            ins[(c["table"], c["key"], c["at"])].append(c)
    for (table, key, at), cols in ins.items():
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(f"{table}（{TABLE_ZH.get(table, '')}）{key}").bold = True
        p.add_run(f"　{at}")
        doc.add_paragraph("；".join(f"{c['col']}＝{c['new'][:LONG] + ('…' if len(c['new']) > LONG else '')}" for c in cols))
    if not ins:
        doc.add_paragraph("沒有新增資料。")

    doc.add_heading("四、資料表結構對照（與 ER v2 不同的地方）", 1)
    diffs = [r for r in schema_rows if r[-1] != "一致"]
    doc.add_paragraph(f"共比對 {len(schema_rows)} 個欄位，{len(schema_rows) - len(diffs)} 個一致。以下是不同的地方（完整對照在 Excel 的「結構對照」）：")
    t = doc.add_table(rows=1, cols=4)
    t.style = "Light Grid Accent 1"
    for c, h in zip(t.rows[0].cells, ["資料表", "欄位", "ER v2 → Supabase", "說明"]):
        c.text = h
    for r in diffs:
        row = t.add_row().cells
        row[0].text, row[1].text, row[2].text, row[3].text = r[0], r[2], f"{r[4]} → {r[6]}", r[-1]
    doc.add_heading("五、觸發器", 1)
    for tr in triggers:
        doc.add_paragraph(f"{tr[0]}：{tr[1]}（{tr[2]} {tr[3]}）→ {tr[4]}", style="List Bullet")
    doc.add_paragraph("本系統的處理：問答完成時把 teaching_sessions.is_submitted 設為 true、記錄 submitted_at（只更新還沒送出的場次，"
                      "送出時間不會再改），之後才寫評分，所以兩個觸發器都不會擋下本系統的寫入。")

    doc.add_heading("六、還原方式", 1)
    doc.add_paragraph("每一筆寫入都記在 logs/db_journal.jsonl。要撤銷時執行 tools/db_undo.py（依紀錄反向刪除新增的資料、把修改改回原值）；"
                      "執行前請先和本系統負責人確認。")
    doc.add_heading("七、目前各資料表筆數", 1)
    doc.add_paragraph("、".join(f"{TABLE_ZH.get(k, k)} {v}" for k, v in counts.items()))
    doc.save(path)


if __name__ == "__main__":
    main()
