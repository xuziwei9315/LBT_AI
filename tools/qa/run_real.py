"""用真實教材（正式教材/ 的研究方法：信效度）從頭跑一次：老師 → 學生 → 老師。資料在 qa_runs/real/，不碰 dev.db。"""
import asyncio
import base64
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import websockets

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "qa_runs" / "real"
RUN.mkdir(parents=True, exist_ok=True)
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 8123
BASE = f"http://127.0.0.1:{PORT}"
DB = RUN / "e2e.db"
for p in (DB,):
    p.unlink(missing_ok=True)
env = {**os.environ, "DATABASE_URL": f"sqlite:///{DB.as_posix()}", "STORAGE_DIR": str(RUN / "storage"),
       "LOG_DIR": str(RUN / "logs"), "APP_ENV": "development", "MOCK_AI_DELAY_SEC": "2", "AUTH_MODE": "local", "S2L_ENV_FILE": ""}
rows = []


def rec(name, ok, detail=""):
    rows.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"  [{detail}]" if detail else ""), flush=True)


def login(account):
    c = httpx.Client(base_url=BASE, timeout=60)
    r = c.post("/api/v1/auth/login", json={"account": account, "password": account.lower()})
    assert r.status_code == 200, r.text
    return c


VIDEOS = ["https://youtu.be/8C3p6Zpikao", "https://youtu.be/3xZRc0D6cD0", "https://youtu.be/7NIzmM6vZzo"]
LENGTHS = [1759, 1054, 2761]     # YouTube 頁面上的長度（老師瀏覽器會自動讀到）


async def browser_play(cookie, tid, mid):
    """真的瀏覽器：開學生的影片頁、靜音播放 6 秒，回傳 (播放器狀態, 錯誤)。"""
    # 每次用自己的資料夾：三部影片連續開三次 Edge，共用同一個資料夾時，前一個還沒完全關掉，
    # 新的會把自己交給舊的然後結束，連不上除錯埠（2026-11-30 偶發）
    proc = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--remote-debugging-port=9381", "--no-first-run",
                             f"--user-data-dir={RUN / f'edge-{mid}'}", "--autoplay-policy=no-user-gesture-required", "about:blank"])
    try:
        ws_url = None
        for _ in range(150):
            try:
                ws_url = next(t["webSocketDebuggerUrl"] for t in httpx.get("http://127.0.0.1:9381/json/list").json() if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.3)
        if ws_url is None:
            return None, "無畫面 Edge 45 秒內沒有啟動（可能有上次測試留下的 Edge 沒關，見 tools/qa/README.md）"
        async with websockets.connect(ws_url, max_size=10**8) as ws:
            n = 0
            async def call(m, **p):
                nonlocal n
                n += 1
                my = n
                await ws.send(json.dumps({"id": my, "method": m, "params": p}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("id") == my:
                        return msg.get("result")
            async def js(e):
                r = await call("Runtime.evaluate", expression=e, returnByValue=True)
                return r["result"].get("value")
            await call("Network.enable")
            await call("Network.setCookie", name=cookie[0], value=cookie[1], url=BASE)
            await call("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)
            await call("Page.navigate", url=f"{BASE}/student/tasks/{tid}/materials/{mid}")
            for _ in range(30):
                await asyncio.sleep(0.5)
                if await js("!!window.__player"):
                    break
            if not await js("!!window.__player"):
                return None, await js("document.querySelector('#player-area')?.innerText.slice(0,150)")
            await js("window.__player.player.mute(); window.__player.play()")
            for _ in range(40):
                if await js("window.__player.state") == 1:
                    break
                await asyncio.sleep(0.5)
            await asyncio.sleep(6)
            await js("window.__player.pause()")
            await asyncio.sleep(2)
            shot = await call("Page.captureScreenshot", format="png")
            (RUN / f"video_{mid}.png").write_bytes(base64.b64decode(shot["data"]))
            return await js("window.__player.state"), None
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)        # 等它關乾淨，下一部影片才能用同一個除錯埠
        except subprocess.TimeoutExpired:
            proc.kill()
        time.sleep(1)


server = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=ROOT, env=env,
                          stdout=open(RUN / "server.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT)
try:
    for _ in range(100):
        try:
            httpx.get(f"{BASE}/login")
            break
        except Exception:
            time.sleep(0.2)

    # ================= 老師：準備教材與任務 =================
    T = login("T001")
    mats = []
    for url, sec in zip(VIDEOS, LENGTHS):
        chk = T.post("/api/v1/teacher/materials/youtube/check", json={"url": url})
        ok = chk.status_code == 200 and chk.json()["checked"]
        rec(f"老師：檢查 {url}", ok, chk.json().get("title") if ok else chk.text[:120])
        r = T.post("/api/v1/teacher/materials/youtube", json={"url": url, "duration_sec": sec})
        rec(f"老師：加入影片（名稱自動用 YouTube 標題）", r.status_code == 201, r.json().get("title", r.text[:100]))
        mats.append(r.json())
    for name in ("講義.pdf", "投影片.pdf"):
        r = T.post("/api/v1/teacher/materials", files={"file": (f"研究方法_{name}", (ROOT / "正式教材" / f"研究方法：信效度與模型預測績效評估_{name}").read_bytes(), "application/pdf")})
        rec(f"老師：上傳 {name}", r.status_code == 201, f"{r.json().get('title')}" if r.status_code == 201 else r.text[:100])
        mats.append(r.json())
    for f in ("研究方法：信效度與模型預測績效評估.docx", "研究方法：信效度與模型預測績效評估.pptx"):
        r = T.post("/api/v1/teacher/materials", files={"file": (f, (ROOT / "正式教材" / f).read_bytes())})
        rec(f"老師：直接上傳 {f[-4:]} 會被擋並提示另存 PDF", r.status_code == 400 and "PDF" in r.text, r.json()["detail"]["message"])

    sid = {u["account"].upper(): u["user_id"] for u in T.get("/api/v1/teacher/students").json()}
    now = datetime.now(timezone.utc)
    body = {"title": "研究方法：信效度與模型預測績效評估", "description": "看完三部影片與講義後，把信度、效度與模型評估教給聽眾 AI。",
            "start_at": (now - timedelta(hours=1)).isoformat(), "end_at": (now + timedelta(days=7)).isoformat(),
            "shallow_count": 2, "medium_count": 2, "deep_count": 1,
            "material_ids": [m["material_id"] for m in mats], "student_ids": [sid["S001"]]}
    task = T.post("/api/v1/teacher/tasks", json=body)
    rec("老師：建立任務（5 份教材、題數 2／2／1）", task.status_code == 201, task.text[:100] if task.status_code != 201 else "")
    tid = task.json()["task_id"]
    r = T.post(f"/api/v1/teacher/tasks/{tid}/publish")
    rec("老師：發布任務", r.status_code == 200 and r.json()["status"] == "已發布")

    # ================= 學生：看教材 =================
    S = login("S001")
    t = S.get(f"/api/v1/student/tasks/{tid}").json()
    rec("學生：看得到任務、教學教材還鎖著", t["materials_total"] == 5 and not t["unlocked"], f"{t['materials_done']}/{t['materials_total']}")
    for m in mats[3:]:
        r = S.get(f"/api/v1/materials/{m['material_id']}/preview", params={"task_id": tid})
        rec(f"學生：在系統內開啟 {m['title']}", r.status_code == 200 and r.headers["content-type"] == "application/pdf")
    cookie = next(iter(S.cookies.items()))
    for m in mats[:3]:
        state, err = asyncio.run(browser_play(cookie, tid, m["material_id"]))
        p = next(x for x in S.get(f"/api/v1/student/tasks/{tid}").json()["materials"] if x["material_id"] == m["material_id"])["progress"]
        rec(f"學生：真瀏覽器播放「{m['title'][:24]}」並記錄片段", err is None and p["watched_sec"] > 2,
            err or f"已記錄 {p['watched_sec']} 秒，完成度 {p['ratio']:.1%}")
    # 影片要實際播滿 80%（三部共 93 分鐘）。這裡直接在測試資料庫標記完成，以便繼續走後面的流程
    con = sqlite3.connect(DB)
    con.execute("update material_progress set completed_at = datetime('now') where task_id = ?", (tid,))
    con.commit(); con.close()
    t = S.get(f"/api/v1/student/tasks/{tid}").json()
    rec("學生：（測試捷徑）影片標記完成後 → 解鎖", t["unlocked"] and t["materials_done"] == 5, f"{t['materials_done']}/5")

    # ================= 學生：教學教材 → 教學 → 問答 =================
    f = ROOT / "正式教材" / "研究方法：信效度與模型預測績效評估.pptx"
    r = S.post(f"/api/v1/student/tasks/{tid}/handouts", files={"file": (f.name, f.read_bytes())})
    rec("學生：上傳教學教材（73 張 PPT）", r.status_code == 201, r.text[:100] if r.status_code != 201 else "")
    hs = S.get(f"/api/v1/student/tasks/{tid}/handouts").json()
    latest = hs[0] if isinstance(hs, list) else hs
    con = sqlite3.connect(DB)
    n_text = con.execute("select length(extracted_text) from handouts order by handout_id desc limit 1").fetchone()[0]
    con.close()
    rec("系統：從 PPT 抽出文字給評分 AI", (n_text or 0) > 1000, f"{n_text} 字")
    time.sleep(3)

    s = S.post(f"/api/v1/student/tasks/{tid}/sessions")
    rec("學生：開始講給 AI 聽", s.status_code in (200, 201), s.text[:100] if s.status_code not in (200, 201) else "")
    ses = s.json()["session_id"]
    parts = ["信度是測量結果的一致性與穩定性，例如重測信度、內部一致性 Cronbach's alpha。",
             "效度是測量是否真的量到想量的概念，包含內容效度、建構效度與效標關聯效度。",
             "評估分類模型時用混淆矩陣，算出準確率、精確率、召回率與 F1，類別不平衡時不能只看準確率。"]
    for txt in parts:
        r = S.post(f"/api/v1/student/sessions/{ses}/segments", data={"text": txt})
        rec(f"學生：文字講解一段（{len(txt)} 字）", r.status_code in (200, 201), r.text[:80] if r.status_code not in (200, 201) else "")
    q = S.post(f"/api/v1/student/sessions/{ses}/qa/start")
    rec("學生：講解完成、開始問答", q.status_code == 200, q.text[:100] if q.status_code != 200 else "")
    asked = 0
    for _ in range(10):
        cur = S.get(f"/api/v1/student/sessions/{ses}").json()
        if not cur.get("pending_question"):
            break
        asked += 1
        r = S.post(f"/api/v1/student/sessions/{ses}/qa/answer", data={"text": "因為信度高不代表效度高，例如體重計每次都多兩公斤，很穩定但不準確。"})
        if r.status_code != 200:
            rec("學生：回答問題", False, r.text[:120]); break
    rec("學生：回答聽眾 AI 的問題（題數 2＋2＋1）", asked == 5, f"回答了 {asked} 題")
    for _ in range(20):
        time.sleep(1)
        res = S.get(f"/api/v1/student/tasks/{tid}/results").json()
        if ((res.get("result") or {}).get("teaching") or {}).get("items"):
            break
    rec("系統：評分 AI（mock）完成評分，學生看得到結果", len(((res.get("result") or {}).get("teaching") or {}).get("items", [])) == 6, str([i["score"] for i in res["result"]["teaching"]["items"]]) if res.get("result") else "")

    # ================= 老師：盲評、比較、匯出 =================
    T = login("T001")
    rows_ = T.get(f"/api/v1/teacher/tasks/{tid}/students").json()
    rec("老師：任務學習狀態看得到學生", bool(rows_), json.dumps(rows_, ensure_ascii=False)[:120])
    view = T.get(f"/api/v1/teacher/sessions/{ses}").json()
    leaked = "ai" in json.dumps(view, ensure_ascii=False).lower() and "score" in json.dumps(view.get("ai") or {}, ensure_ascii=False)
    rec("老師：評分前看不到 AI 分數（盲評）", not leaked)
    r = T.post(f"/api/v1/teacher/sessions/{ses}/review",
               json={"items": [{"level_id": i, "score": s_, "comment": "測試"} for i, s_ in zip(range(1, 7), [2, 2, 1, 1, 1, 0])]})
    rec("老師：送出人工評分", r.status_code in (200, 201), r.text[:120] if r.status_code not in (200, 201) else "")
    csv = T.get(f"/api/v1/teacher/tasks/{tid}/export.csv")
    rec("老師：匯出 CSV", csv.status_code == 200 and len(csv.content) > 50, f"{len(csv.content)} bytes")
    res = S.get(f"/api/v1/student/tasks/{tid}/results").json()
    rec("學生：看得到老師評分", bool((res.get("result") or {}).get("teacher")))

    # 給 AI 組的串接資料
    ctx = httpx.get(f"{BASE}/api/v1/integration/tasks/{tid}").json()
    yt = [m for m in ctx["materials"] if m["youtube_url"]]
    rec("串接 API：任務資料附 YouTube 網址與 PDF 下載網址", len(yt) == 3 and all(m["download_url"] for m in ctx["materials"] if not m["youtube_url"]))

    err = [ln for ln in (RUN / "server.log").read_text(encoding="utf-8").splitlines() if "ERROR" in ln or "Traceback" in ln]
    rec("伺服器沒有錯誤紀錄", not err, "; ".join(err[:3]))
finally:
    server.terminate()

print(f"\n{sum(ok for _, ok in rows)}/{len(rows)} 通過")
