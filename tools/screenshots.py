r"""系統畫面截圖（論文、報告用）：用展示資料啟動伺服器，以 headless Edge 截下每一頁（電腦版＋手機版）。

用法（在專案資料夾）：
  .\.venv\Scripts\python.exe tools/screenshots.py             # 重建展示資料後截圖，存到 docs/screenshots/
  .\.venv\Scripts\python.exe tools/screenshots.py --dark      # 深色模式

需要 Microsoft Edge（websockets 已在 requirements）。
"""
import argparse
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from demo_data import DEMO, ENV  # noqa: E402

PORT = 8799
BASE = f"http://localhost:{PORT}"   # 不用 127.0.0.1：有版權的 YouTube 音樂影片在 IP 網址下不給嵌入（錯誤 150）
EDGE_PATHS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
DESKTOP = (1440, 900)
PHONE = (390, 844)


def plan(ids: dict) -> list[tuple]:
    """(檔名, 帳號, 網址, 尺寸)"""
    T, P, PL = ids["users"], ids["photo"], ids["plant"]
    v, d = ids["video"], ids["pdf"]
    return [
        ("01_登入", None, "/login", DESKTOP),
        ("02_教師_任務列表", "t001", "/teacher", DESKTOP),
        ("03_教師_學習教材", "t001", "/teacher/materials", DESKTOP),
        ("04_教師_建立任務", "t001", "/teacher/tasks/new", DESKTOP),
        ("05_教師_任務學習狀態", "t001", f"/teacher/tasks/{P}", DESKTOP),
        ("06_教師_評分前_摘要與逐字稿", "t001", f"/teacher/tasks/{P}/students/{T['s006']}", DESKTOP),
        ("07_教師_評分後_AI與人工比較", "t001", f"/teacher/tasks/{P}/students/{T['s001']}", DESKTOP),
        ("08_教師_全班評分", "t001", f"/teacher/tasks/{P}/scores", DESKTOP),
        ("09_學生_任務列表", "s001", "/student", DESKTOP),
        ("10_學生_任務_未解鎖", "s004", f"/student/tasks/{P}", DESKTOP),
        ("11_學生_觀看影片", "s004", f"/student/tasks/{P}/materials/{v}", DESKTOP),
        ("12_學生_閱讀講義", "s001", f"/student/tasks/{P}/materials/{d}", DESKTOP),
        ("13_學生_任務_已解鎖", "s001", f"/student/tasks/{P}", DESKTOP),
        ("14_學生_講給AI聽", "s003", f"/student/tasks/{P}/teach", DESKTOP),
        ("15_學生_學習結果", "s001", f"/student/tasks/{P}/results", DESKTOP),
        ("16_學生_任務已結束", "s002", f"/student/tasks/{PL}", DESKTOP),
        ("17_管理者_帳號與權限", "a001", "/admin", DESKTOP),
        ("18_管理者_AI服務監控", "a001", "/admin/monitor", DESKTOP),
        ("19_管理者_錯誤紀錄", "a001", "/admin/errors", DESKTOP),
        ("20_管理者_AI治理政策", "a001", "/admin/policy", DESKTOP),
        ("21_手機_學生_任務列表", "s001", "/student", PHONE),
        ("22_手機_學生_任務", "s004", f"/student/tasks/{P}", PHONE),
        ("23_手機_學生_講給AI聽", "s003", f"/student/tasks/{P}/teach", PHONE),
        ("24_手機_學生_學習結果", "s001", f"/student/tasks/{P}/results", PHONE),
        ("25_手機_教師_任務學習狀態", "t001", f"/teacher/tasks/{P}", PHONE),
    ]


def login_cookie(account: str) -> tuple[str, str]:
    """用測試帳號登入（和登入頁一樣走帳號密碼），回傳登入 cookie。account 不分大小寫。"""
    users = httpx.get(f"{BASE}/api/v1/auth/options").json()["test_users"]
    u = next(x for x in users if x["account"].lower() == account.lower())
    r = httpx.post(f"{BASE}/api/v1/auth/login", json={"account": u["account"], "password": u["password"]})
    r.raise_for_status()
    return next(iter(r.cookies.items()))


def demo_ids() -> dict:
    users = {u["account"].lower(): u["user_id"] for u in httpx.get(f"{BASE}/api/v1/auth/options").json()["test_users"]}
    t = httpx.Client(base_url=BASE, cookies=dict([login_cookie("t001")]))
    tasks = {x["title"]: x["task_id"] for x in t.get("/api/v1/teacher/tasks").json()}
    mats = {m["title"]: m["material_id"] for m in t.get("/api/v1/teacher/materials").json()}
    return {"users": users, "photo": tasks["光合作用"], "plant": tasks["植物的構造"],
            "video": mats["光合作用介紹"], "pdf": mats["光合作用講義"]}


async def shoot(pages, out: Path, dark: bool, users: dict):
    edge = next((p for p in EDGE_PATHS if Path(p).exists()), None)
    if edge is None:
        raise SystemExit("找不到 Microsoft Edge")
    port = 9351
    profile = DEMO / "edge-profile"
    proc = subprocess.Popen([edge, "--headless=new", "--disable-gpu", "--disable-extensions", "--hide-scrollbars",
                             "--disable-lcd-text",   # 文字用灰階反鋸齒：不同電腦的截圖一致、PNG 也小（ClearType 會有彩色邊）
                             f"--remote-debugging-port={port}", "--no-first-run", f"--user-data-dir={profile}",
                             "--use-fake-ui-for-media-stream", "about:blank"])
    problems = []
    try:
        for _ in range(100):
            try:
                ws_url = next(t["webSocketDebuggerUrl"] for t in httpx.get(f"http://127.0.0.1:{port}/json/list").json()
                              if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        async with websockets.connect(ws_url, max_size=100_000_000) as ws:
            n = 0
            errors: list[str] = []

            async def call(method, **params):
                nonlocal n
                n += 1
                my = n
                await ws.send(json.dumps({"id": my, "method": method, "params": params}))
                while True:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), 30))
                    if msg.get("method") == "Runtime.exceptionThrown":
                        errors.append(msg["params"]["exceptionDetails"].get("exception", {}).get("description", "?")[:200])
                    if msg.get("id") == my:
                        return msg.get("result")

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Network.enable")
            await call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme",
                                                                "value": "dark" if dark else "light"}])
            for name, account, path, (w, h) in pages:
                errors.clear()
                await call("Network.clearBrowserCookies")
                if account:
                    name_, value = login_cookie(account)
                    await call("Network.setCookie", name=name_, value=value, url=BASE)
                await call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=2, mobile=w < 600)
                await call("Page.navigate", url=BASE + path)
                await asyncio.sleep(2.5)
                if "/materials/" in path:            # YouTube 播放器要多等一下才會出現影片畫面
                    for _ in range(20):
                        r = await call("Runtime.evaluate", expression="window.__player?.state", returnByValue=True)
                        if r["result"].get("value") in (2, 5):
                            break
                        await asyncio.sleep(0.5)
                    await asyncio.sleep(2)
                m = await call("Page.getLayoutMetrics")
                full = int(min(m["cssContentSize"]["height"], 5000))
                await call("Emulation.setDeviceMetricsOverride", width=w, height=max(full, h), deviceScaleFactor=2,
                           mobile=w < 600)
                await asyncio.sleep(0.4)
                shot = await call("Page.captureScreenshot", format="png")
                (out / f"{name}.png").write_bytes(base64.b64decode(shot["data"]))
                status = "；".join(errors) if errors else "ok"
                if errors:
                    problems.append(name)
                print(f"  {name:32s} {status}")
    finally:
        proc.terminate()
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "docs" / "screenshots"))
    args = ap.parse_args()
    # 每次重建展示資料，截圖內容才會一致（開啟頁面本身會改變進度，例如閱讀講義＝完成）
    subprocess.run([sys.executable, str(ROOT / "tools" / "demo_data.py"), "--no-serve"], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL)
    out = Path(args.out) / ("dark" if args.dark else "")
    out.mkdir(parents=True, exist_ok=True)

    env = {**os.environ, **ENV, "MOCK_AI_DELAY_SEC": "0", "AUTH_MODE": "local"}   # 截到正式的登入頁
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)],
                              cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                httpx.get(f"{BASE}/login")
                break
            except Exception:
                time.sleep(0.2)
        ids = demo_ids()
        problems = asyncio.run(shoot(plan(ids), out, args.dark, ids["users"]))
    finally:
        server.terminate()
    print(f"截圖存在 {out}" + (f"；有錯誤的頁面：{problems}" if problems else ""))


if __name__ == "__main__":
    main()
