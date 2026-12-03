"""第 3 類：真的瀏覽器（headless Edge）。YouTube 影片拖曳與完成度、失效影片、XSS、深色模式與小螢幕版面。需要網路（YouTube）。"""
import asyncio
import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import websockets

HERE = Path(__file__).parent
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from demo_data import ENV  # noqa: E402
from screenshots import BASE, PORT, demo_ids, plan  # noqa: E402

PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
OUT = ROOT / "qa_runs" / "ui"
OUT.mkdir(parents=True, exist_ok=True)
rows = []


def rec(name, ok, detail=""):
    ok = bool(ok)                 # 有些檢查是 `text and ...`，沒抓到文字時會是 ""，統計會出錯
    rows.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"  [{detail}]" if detail else ""))


class Page:
    def __init__(self, ws):
        self.ws, self.n, self.errors = ws, 0, []

    async def call(self, method, timeout=30, **params):
        self.n += 1
        my = self.n
        await self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), timeout))
            if msg.get("method") == "Runtime.exceptionThrown":
                self.errors.append(msg["params"]["exceptionDetails"].get("exception", {}).get("description", "?")[:200])
            if msg.get("id") == my:
                return msg.get("result")

    async def js(self, expr, await_promise=False):
        r = await self.call("Runtime.evaluate", expression=expr, awaitPromise=await_promise, returnByValue=True)
        return r["result"].get("value")

    async def open(self, user_id, path, w=1440, h=900, wait=2.0):
        await self.call("Network.clearBrowserCookies")
        if user_id:
            await self.call("Network.setCookie", name="mock_user", value=str(user_id), url=BASE)
        await self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=w < 600)
        await self.call("Page.navigate", url=BASE + path)
        await asyncio.sleep(wait)

    async def shot(self, name):
        s = await self.call("Page.captureScreenshot", format="png", captureBeyondViewport=True)
        (OUT / f"{name}.png").write_bytes(base64.b64decode(s["data"]))


async def main(ids):
    U, P = ids["users"], ids["photo"]
    proc = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--disable-extensions", "--remote-debugging-port=9361",
                             "--no-first-run", f"--user-data-dir={OUT / 'edge-profile'}", "--autoplay-policy=no-user-gesture-required",
                             "about:blank"])
    try:
        for _ in range(100):
            try:
                ws_url = next(t["webSocketDebuggerUrl"] for t in httpx.get("http://127.0.0.1:9361/json/list").json() if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        async with websockets.connect(ws_url, max_size=100_000_000) as ws:
            p = Page(ws)
            for m in ("Page.enable", "Runtime.enable", "Network.enable"):
                await p.call(m)

            # ---------- YouTube 影片（學生4，已看 0～45%）：可以跳，但跳過的部分不算；最快 2 倍 ----------
            vid = ids["video"]
            prog = lambda: next(m for m in httpx.get(f"{BASE}/api/v1/student/tasks/{P}", cookies={"mock_user": str(U["s004"])}).json()["materials"] if m["material_id"] == vid)["progress"]
            before = prog()
            dur = next(m for m in httpx.get(f"{BASE}/api/v1/student/tasks/{P}", cookies={"mock_user": str(U["s004"])}).json()["materials"] if m["material_id"] == vid)["duration_sec"]
            await p.open(U["s004"], f"/student/tasks/{P}/materials/{vid}", wait=8)
            ready = await p.js("!!window.__player")
            rec("YouTube 播放器在系統內載入", ready, await p.js("document.querySelector('#player-area')?.innerText.slice(0, 120)"))
            if ready:
                box = await p.js("(() => { const r = document.querySelector('#track').getBoundingClientRect(); return [r.left, r.top + r.height / 2, r.width]; })()")
                target = dur * 0.75                                   # 跳到還沒看過的 75%
                for typ in ("mousePressed", "mouseReleased"):
                    await p.call("Input.dispatchMouseEvent", type=typ, x=box[0] + box[2] * 0.75, y=box[1], button="left", clickCount=1)
                await asyncio.sleep(1.5)
                t = await p.js("window.__player.currentTime")
                rec("點進度條可以跳到還沒看過的位置", t is not None and abs(t - target) <= 3, f"currentTime={t}, 目標 {target:.0f}")
                await p.js("window.__player.player.mute(); window.__player.play()")   # headless 不允許有聲音的自動播放
                for _ in range(40):                                   # 等到真的開始播放（YouTube 要緩衝）
                    if await p.js("window.__player.state") == 1:
                        break
                    await asyncio.sleep(0.5)
                await asyncio.sleep(2)
                await p.js("window.__player.playbackRate = 16")
                await asyncio.sleep(0.5)
                rate = await p.js("window.__player.playbackRate")
                rec("速度最快 2 倍", rate is not None and rate <= 2, f"rate={rate}")
                sel = await p.js("[...document.querySelectorAll('#speed option')].map(o => o.value).join(',')")
                rec("速度選單最快 2 倍", sel and max(float(x) for x in sel.split(",")) <= 2, sel)
                await asyncio.sleep(6)
                played = await p.js("JSON.stringify([window.__player.state, Math.round(window.__player.currentTime)])")
                await p.js("window.__player.pause()")
                await asyncio.sleep(2)
                v = prog()
                gained = v["watched_sec"] - before["watched_sec"]
                rec("只算實際播放的片段（跳過的部分不算）", 3 <= gained <= 25 and not v["completed"] and len(v["segments"]) >= 2,
                    f"增加 {gained:.1f} 秒，segments={v['segments']}，播放器［狀態, 秒］={played}")
                await p.shot("video_after")

            # ---------- 影片無法播放（不存在的 YouTube 影片）：學生看到原因、老師看到提醒 ----------
            T = httpx.Client(base_url=BASE, cookies={"mock_user": str(U["t001"])})
            bad = T.post("/api/v1/teacher/materials/youtube", json={"url": "https://youtu.be/xxxxxxxxxx0", "title": "失效的影片", "duration_sec": 60}).json()
            now = time.time()
            iso = lambda x: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(x))
            bt = T.post("/api/v1/teacher/tasks", json={"title": "失效影片測試", "start_at": iso(now - 3600), "end_at": iso(now + 86400),
                        "shallow_count": 1, "medium_count": 0, "deep_count": 0, "material_ids": [bad["material_id"]],
                        "student_ids": [U["s004"]]}).json()
            T.post(f"/api/v1/teacher/tasks/{bt['task_id']}/publish")
            await p.open(U["s004"], f"/student/tasks/{bt['task_id']}/materials/{bad['material_id']}", wait=10)
            text = await p.js("document.querySelector('#player-area').innerText")
            rec("失效影片：學生看到「無法在系統內播放」與處理方式", text and "無法在系統內播放" in text and "重新載入" in text, (text or "")[:120])
            await p.shot("video_broken")
            row = next(m for m in T.get("/api/v1/teacher/materials").json() if m["material_id"] == bad["material_id"])
            rec("失效影片：老師的教材頁出現「學生回報無法播放」", bool(row["problem"]), str(row["problem"]))

            # ---------- XSS ----------
            evil = '<img src=x onerror="window.__xss=1">'
            T = httpx.Client(base_url=BASE, cookies={"mock_user": str(U["t001"])})
            T.patch(f"/api/v1/teacher/materials/{ids['pdf']}", json={"title": evil + "講義"})
            tasks = T.get("/api/v1/teacher/tasks").json()
            draft = next(t for t in tasks if t["status"] == "草稿")
            d = T.get(f"/api/v1/teacher/tasks/{draft['task_id']}").json()
            body = {"title": evil, "description": '<script>window.__xss=2</script>說明', "start_at": d["start_at"],
                    "end_at": d["end_at"], "shallow_count": 1, "medium_count": 0, "deep_count": 0,
                    "material_ids": [ids["pdf"]], "student_ids": [U["s005"]]}
            r = T.put(f"/api/v1/teacher/tasks/{draft['task_id']}", json=body)
            T.post(f"/api/v1/teacher/tasks/{draft['task_id']}/publish")
            S = httpx.Client(base_url=BASE, cookies={"mock_user": str(U["s005"])})
            S.get(f"/api/v1/materials/{ids['pdf']}/preview", params={"task_id": draft["task_id"]})
            S.post(f"/api/v1/student/tasks/{draft['task_id']}/handouts",
                   files={"file": (evil + ".pdf", (ROOT / "示範教材/超簡單加法/老師上傳_學習教材/超簡單加法講義.pdf").read_bytes(), "application/pdf")})
            sid = S.post(f"/api/v1/student/tasks/{draft['task_id']}/sessions").json()["session_id"]
            S.post(f"/api/v1/student/sessions/{sid}/segments", data={"text": evil + "講解內容"})
            pages = [(U["t001"], "/teacher"), (U["t001"], f"/teacher/tasks/{draft['task_id']}"),
                     (U["t001"], "/teacher/materials"), (U["t001"], f"/teacher/tasks/{draft['task_id']}/students/{U['s005']}"),
                     (U["s005"], "/student"), (U["s005"], f"/student/tasks/{draft['task_id']}"),
                     (U["s005"], f"/student/tasks/{draft['task_id']}/teach?session={sid}")]
            hit = []
            for uid, path in pages:
                await p.open(uid, path)
                x = await p.js("window.__xss || 0")
                shown = await p.js(f"document.body.innerText.includes({json.dumps('<img src=x')})")
                if x or not shown:
                    hit.append(f"{path} xss={x} 顯示原文={shown}")
            rec(f"惡意標題／說明／檔名／講解在 {len(pages)} 個頁面都只當文字顯示", not hit, "; ".join(hit))
            await p.shot("xss_teacher_detail")

            # ---------- 各頁版面：360px 手機＋深色、桌機 ----------
            await p.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}])
            overflow, jserr = [], []
            for name, acc, path, _ in plan(ids):
                for w in (360, 1440):
                    p.errors.clear()
                    await p.open(U[acc] if acc else None, path, w=w, h=780 if w == 360 else 900, wait=1.6)
                    sw = await p.js("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                    if sw and sw > 1:
                        overflow.append(f"{name}@{w}px 超出 {sw}px")
                    if p.errors:
                        jserr.append(f"{name}: {p.errors[0]}")
                    if w == 360 and name[:2] in ("05", "06", "08", "14", "15"):
                        await p.shot(f"dark360_{name}")
            rec("深色模式＋360px／1440px 所有頁面沒有左右捲動", not overflow, "; ".join(overflow))
            rec("所有頁面沒有 JavaScript 錯誤", not jserr, "; ".join(jserr))
    finally:
        proc.terminate()


env = {**os.environ, **ENV, "MOCK_AI_DELAY_SEC": "0", "YOUTUBE_CHECK": "false"}   # 才能建立失效影片來測
subprocess.run([PY, str(ROOT / "tools" / "demo_data.py"), "--no-serve"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
server = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=ROOT, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try:
            httpx.get(f"{BASE}/login"); break
        except Exception:
            time.sleep(0.2)
    asyncio.run(main(demo_ids()))
finally:
    server.terminate()
print(f"\n{sum(ok for _, ok in rows)}/{len(rows)} 通過")
