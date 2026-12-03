"""用「真的 AI」從頭跑一次：評分依據 → 教學教材評分 → 講解（真的語音 → STT → 校正）→ 聽眾 AI 出題 → 評分與摘要。

會讀 .env 的金鑰與模式（STT_MODE、LISTENER_MODE、TRANSCRIPT_CLEAN_MODE、EVALUATOR_MODE 要設成真的），
但資料庫一律用 qa_runs/real_ai/ 裡的 SQLite，不碰 dev.db 也不碰 Supabase。會用到 AI 額度（約 20 次呼叫）。

    .\\.venv\\Scripts\\python.exe tools/qa/run_real_ai.py              # 影片＋PDF
    .\\.venv\\Scripts\\python.exe tools/qa/run_real_ai.py --no-video   # 只用 PDF（評分 AI 讀影片有問題時）
    .\\.venv\\Scripts\\python.exe tools/qa/run_real_ai.py --all-videos # 研究方法三部影片（共 93 分鐘）＋PDF

結果：qa_runs/real_ai/report.md（每一步花多久、題目、逐字稿、分數、摘要）。
語音用 Windows 內建的中文語音（Microsoft Hanhan）合成，代替真人錄音。
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "qa_runs" / "real_ai"
RUN.mkdir(parents=True, exist_ok=True)
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
PORT = 8124
BASE = f"http://127.0.0.1:{PORT}"
DB = RUN / "e2e.db"
DB.unlink(missing_ok=True)

# 不設 S2L_ENV_FILE → 讀 .env（金鑰、模式）；下面的環境變數優先於 .env，所以資料庫一定是測試用的 SQLite
env = {k: v for k, v in os.environ.items() if k != "S2L_ENV_FILE"}
env.update({"DATABASE_URL": f"sqlite:///{DB.as_posix()}", "STORAGE_DIR": str(RUN / "storage"),
            "LOG_DIR": str(RUN / "logs"), "APP_ENV": "development", "AUTH_MODE": "local"})

VIDEO = ("https://youtu.be/3xZRc0D6cD0", 1054)        # 研究方法三部影片中最短的一部（17.5 分鐘）
ALL_VIDEOS = [("https://youtu.be/8C3p6Zpikao", 1759), VIDEO, ("https://youtu.be/7NIzmM6vZzo", 2761)]   # --all-videos：共 93 分鐘
PDF = ROOT / "正式教材" / "研究方法：信效度與模型預測績效評估_講義.pdf"
HANDOUT = ROOT / "正式教材" / "研究方法：信效度與模型預測績效評估.pptx"
VOICE_SEGMENT = ("信度指的是測量結果的一致性和穩定性。比如同一份問卷，隔兩週再測一次，分數差不多，就代表重測信度高。"
                 "另外，我們也會用克朗巴赫阿法係數來看內部一致性，通常要零點七以上。")
TEXT_SEGMENTS = ["效度是測量是否真的量到想量的概念，包含內容效度、建構效度與效標關聯效度。信度高不一定效度高。",
                 "評估分類模型時用混淆矩陣，算出準確率、精確率、召回率與 F1；類別不平衡時不能只看準確率，例如罕見疾病的篩檢。"]
VOICE_ANSWER = "因為信度只代表穩定，不代表準確。像體重計每次都多兩公斤，結果很一致，但量到的不是真正的體重，所以效度不好。"
TEXT_ANSWER = "我會先看資料是不是類別不平衡，如果是，就改看召回率和 F1，必要時畫 ROC 曲線比較不同門檻。"
JUDGE_WORDS = ["未提及", "沒有提到", "著墨較少", "並未", "不足", "缺乏", "不夠", "未能", "未說明"]   # 15-18：摘要不該有評價字眼

rows, timings, notes = [], [], []


def rec(name, ok, detail=""):
    ok = bool(ok)
    rows.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"  [{detail}]" if detail else ""), flush=True)


def timed(label, seconds):
    timings.append((label, seconds))
    print(f"  ⏱ {label}：{seconds:.1f} 秒", flush=True)


def tts(text, path):
    """Windows 內建語音合成成 16kHz wav（代替真人錄音）。"""
    ps = ("Add-Type -AssemblyName System.Speech;"
          "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;$s.SelectVoice('Microsoft Hanhan Desktop');$s.Rate=0;"
          f"$s.SetOutputToWaveFile('{path}');$s.Speak([IO.File]::ReadAllText('{path}.txt'));$s.Dispose()")
    Path(f"{path}.txt").write_text(text, encoding="utf-8")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    return Path(path).read_bytes()


def login(account):
    c = httpx.Client(base_url=BASE, timeout=300)
    r = c.post("/api/v1/auth/login", json={"account": account, "password": account.lower()})
    assert r.status_code == 200, r.text
    return c


def db_scalar(sql, *args):
    con = sqlite3.connect(DB)
    try:
        return con.execute(sql, args).fetchone()[0]
    finally:
        con.close()


def wait(cond, timeout, step=2.0):
    """輪詢到 cond() 有值。間隔要小於 uvicorn 的 keep-alive（5 秒），連線剛好被關掉時重試一次。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            v = cond()
        except httpx.TransportError:
            v = None
        if v:
            return v, time.time() - t0
        time.sleep(step)
    return None, time.time() - t0


server = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=ROOT, env=env,
                          stdout=open(RUN / "server.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT)
report = {}
try:
    for _ in range(150):
        try:
            httpx.get(f"{BASE}/login")
            break
        except Exception:
            time.sleep(0.2)

    # ---------- 先確認四個 AI 都是真的 ----------
    A = login("A001")
    svc = {s["key"]: s for s in A.get("/api/v1/admin/monitor").json()["services"]}
    real = all(s["status"] == "ready" for s in svc.values())
    rec("四個 AI 都設成真的（.env）", real, ", ".join(f"{k}={s['status']}" for k, s in svc.items()))
    if not real:
        sys.exit("有 AI 不是真的，先檢查 .env 的 *_MODE 與金鑰")
    report["models"] = {k: s.get("model") for k, s in svc.items()}

    # ---------- 老師：教材、任務、發布 → 評分依據 ----------
    T = login("T001")
    mats = []
    videos = [] if "--no-video" in sys.argv else ALL_VIDEOS if "--all-videos" in sys.argv else [VIDEO]
    t0 = time.time()
    for url, sec in videos:
        r = T.post("/api/v1/teacher/materials/youtube", json={"url": url, "duration_sec": sec})
        rec(f"老師：加入 YouTube 影片（{sec // 60} 分鐘）", r.status_code == 201, r.json().get("title", r.text[:60]))
        mats.append(r.json())
    if videos:                            # 2026-11-26 起：加入影片後評分 AI 在背景先讀，整理成重點
        def all_read():
            st = {m["material_id"]: (m.get("ai_read") or {}).get("status") for m in T.get("/api/v1/teacher/materials").json()}
            return all(st.get(m["material_id"]) == "ready" for m in mats) or None
        ok, _ = wait(all_read, 900, 3)
        timed(f"AI 先讀影片（加入時在背景，{len(videos)} 部共 {sum(s for _, s in videos) // 60} 分鐘）", time.time() - t0)
        rec("評分 AI：加入影片後在背景讀完", ok,
            str([(m["title"][:12], (m.get("ai_read") or {}).get("status")) for m in T.get("/api/v1/teacher/materials").json()]) if not ok else "")
    r = T.post("/api/v1/teacher/materials", files={"file": (PDF.name, PDF.read_bytes(), "application/pdf")})
    rec("老師：上傳講義 PDF", r.status_code == 201, r.text[:100] if r.status_code != 201 else "")
    mats.append(r.json())
    sid = {u["account"].upper(): u["user_id"] for u in T.get("/api/v1/teacher/students").json()}
    now = datetime.now(timezone.utc)
    task = T.post("/api/v1/teacher/tasks", json={
        "title": "研究方法：信效度與模型預測績效評估", "description": "看完影片與講義後，把信度、效度與模型評估教給聽眾 AI。",
        "start_at": (now - timedelta(hours=1)).isoformat(), "end_at": (now + timedelta(days=7)).isoformat(),
        "shallow_count": 1, "medium_count": 1, "deep_count": 1,
        "material_ids": [m["material_id"] for m in mats], "student_ids": [sid["S001"]]})
    tid = task.json()["task_id"]
    t0 = time.time()
    r = T.post(f"/api/v1/teacher/tasks/{tid}/publish")
    rec("老師：發布任務（題數 1／1／1）", r.status_code == 200)
    n, _ = wait(lambda: db_scalar("select count(*) from task_criteria where task_id=?", tid) == 6 or None, 600, 3)
    timed("發布 → 評分依據（影片用 AI 讀好的重點＋PDF）" if videos else "發布 → 評分依據（只有 PDF）", time.time() - t0)
    rec("評分 AI：產生 6 條評分依據", n)
    con = sqlite3.connect(DB)
    report["criteria"] = con.execute("select level_id, criteria_content from task_criteria where task_id=? order by level_id", (tid,)).fetchall()
    con.close()

    # ---------- 學生：教材（測試捷徑標記完成）→ 教學教材 ----------
    S = login("S001")
    con = sqlite3.connect(DB)
    for m in mats:
        con.execute("insert or replace into material_progress (user_id, task_id, material_id, watched_segments, completed_at) "
                    "values (?, ?, ?, ?, datetime('now'))", (sid["S001"], tid, m["material_id"], json.dumps([[0, VIDEO[1]]])))
    con.commit(); con.close()
    t = S.get(f"/api/v1/student/tasks/{tid}").json()
    rec("學生：（測試捷徑）教材標記完成 → 解鎖", t["unlocked"], f"{t['materials_done']}/{t['materials_total']}")

    t0 = time.time()
    r = S.post(f"/api/v1/student/tasks/{tid}/handouts", files={"file": (HANDOUT.name, HANDOUT.read_bytes())})
    rec("學生：上傳教學教材（PPT）", r.status_code == 201, r.text[:100] if r.status_code != 201 else "")
    hev, _ = wait(lambda: (S.get(f"/api/v1/student/tasks/{tid}/handouts").json()[0] or {}).get("evaluation"), 600, 3)
    timed("教學教材評分（文字內容分數）", time.time() - t0)
    rec("評分 AI：教學教材 3 項分數與建議", hev and len(hev["items"]) == 3,
        str([(i["level_name"], i["score"]) for i in hev["items"]]) if hev else "逾時")
    report["handout"] = hev

    # ---------- 講給 AI 聽：一段真的語音 + 兩段文字 ----------
    ses = S.post(f"/api/v1/student/tasks/{tid}/sessions").json()["session_id"]
    wav = tts(VOICE_SEGMENT, str(RUN / "segment.wav"))
    t0 = time.time()
    r = S.post(f"/api/v1/student/sessions/{ses}/segments", files={"audio": ("segment.wav", wav, "audio/wav")},
               data={"duration_sec": "20"})
    timed("語音講解一段（STT＋逐字稿校正）", time.time() - t0)
    rec("STT：語音講解轉成文字", r.status_code in (200, 201), r.text[:160])
    for txt in TEXT_SEGMENTS:
        r = S.post(f"/api/v1/student/sessions/{ses}/segments", data={"text": txt})
        rec(f"學生：文字講解一段（{len(txt)} 字）", r.status_code in (200, 201), r.text[:80] if r.status_code not in (200, 201) else "")

    # ---------- 問答：第一題用語音回答，之後用文字 ----------
    t0 = time.time()
    cur = S.post(f"/api/v1/student/sessions/{ses}/qa/start").json()
    timed("聽眾 AI 出第 1 題", time.time() - t0)
    answer_wav = tts(VOICE_ANSWER, str(RUN / "answer.wav"))
    asked = 0
    while cur.get("pending_question") and asked < 6:
        asked += 1
        t0 = time.time()
        if asked == 1:
            r = S.post(f"/api/v1/student/sessions/{ses}/qa/answer", files={"audio": ("answer.wav", answer_wav, "audio/wav")})
            label = "語音回答（STT）＋出下一題"
        else:
            r = S.post(f"/api/v1/student/sessions/{ses}/qa/answer", data={"text": TEXT_ANSWER})
            label = "文字回答＋出下一題" if r.is_success and r.json().get("pending_question") else "文字回答＋判斷問答結束"
        timed(f"第 {asked} 題：{label}", time.time() - t0)
        if r.status_code != 200:
            rec(f"回答第 {asked} 題", False, r.text[:160]); break
        cur = r.json()
    rec("聽眾 AI：依題數出 3 題（淺、中、深）", asked == 3, f"出了 {asked} 題")

    t0 = time.time()
    res, _ = wait(lambda: (S.get(f"/api/v1/student/tasks/{tid}/results").json().get("result")), 900, 3)
    timed("教學評分＋摘要（評分 AI）", time.time() - t0)
    rec("評分 AI：教學 6 項分數", res and len(res["teaching"]["items"]) == 6,
        str([(i["level_name"], i["score"]) for i in res["teaching"]["items"]]) if res else "逾時")
    report["session"] = res

    # ---------- 老師：盲評畫面的摘要 ----------
    T = login("T001")
    view = T.get(f"/api/v1/teacher/sessions/{ses}").json()
    rec("老師：評分前看得到 6 條摘要、看不到 AI 分數", len(view.get("summaries", [])) == 6 and view.get("comparison") is None)
    hits = sorted({w for s in view.get("summaries", []) for w in JUDGE_WORDS if w in s["text"]})
    rec("（參考）摘要沒有評價字眼（09 的 15-18）", not hits, "出現：" + "、".join(hits) if hits else "")
    report["summaries"] = view.get("summaries", [])
    report["segments"] = view.get("segments", [])
    report["qa"] = view.get("qa", [])

    err = [ln for ln in (RUN / "server.log").read_text(encoding="utf-8").splitlines() if "ERROR" in ln or "Traceback" in ln]
    rec("伺服器沒有錯誤紀錄", not err, "; ".join(err[:3]))
finally:
    server.terminate()

# ---------- 報告 ----------
L = [f"# 真的 AI 完整流程（{datetime.now():%Y-%m-%d %H:%M}）", "",
     f"模型：{json.dumps(report.get('models', {}), ensure_ascii=False)}", "",
     f"結果：{sum(ok for _, ok, _ in rows)}/{len(rows)} 通過", "", "## 每一步花多久", "", "| 步驟 | 秒 |", "|---|---|"]
L += [f"| {a} | {b:.1f} |" for a, b in timings]
L += ["", "## 檢查項目", ""] + [f"- {'✅' if ok else '❌'} {n}" + (f"：{d}" if d else "") for n, ok, d in rows]
if report.get("criteria"):
    L += ["", "## 評分依據", ""] + [f"- **{lv}**：{c}" for lv, c in report["criteria"]]
if report.get("handout"):
    L += ["", "## 教學教材評分", ""] + [f"- {i['level_name']} {i['score']}：{i['comment']}" for i in report["handout"]["items"]]
if report.get("segments"):
    L += ["", "## 逐字稿", ""]
    for s in report["segments"]:
        L.append(f"- 第 {s['seq']} 段（{s.get('source')}）：{s['text']}")
        if s.get("raw_text"):
            L.append(f"  - 原始辨識：{s['raw_text']}")
if report.get("qa"):
    L += ["", "## 問答", ""] + [f"- **{q['difficulty_label']}**　問：{q['question']}\n  　答：{q['answer']}" for q in report["qa"]]
if report.get("session"):
    L += ["", "## 教學評分（AI）", ""] + [f"- {i['level_name']} {i['score']}：{i['comment']}" for i in report["session"]["teaching"]["items"]]
if report.get("summaries"):
    L += ["", "## 摘要（老師評分前看到的）", ""] + [f"- {s['level_name']}：{s['text']}" for s in report["summaries"]]
(RUN / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
print(f"\n{sum(ok for _, ok, _ in rows)}/{len(rows)} 通過；報告：{RUN / 'report.md'}")
