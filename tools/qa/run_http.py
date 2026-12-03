"""第 1 類：S2L 以 *_MODE=http 呼叫假的外部服務，走完整流程。"""
import io
import os
import shutil
import struct
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

HERE = Path(__file__).parent
ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
WORK = ROOT / "qa_runs" / "http"
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
S2L, AI = "http://127.0.0.1:8900", "http://127.0.0.1:8901"

env = {**os.environ,
       "DATABASE_URL": f"sqlite:///{(WORK / 'qa.db').as_posix()}", "STORAGE_DIR": str(WORK / "storage"),
       "LOG_DIR": str(WORK / "logs"), "APP_ENV": "development", "AUTH_MODE": "mock", "S2L_ENV_FILE": "",
       "STT_MODE": "http", "STT_URL": f"{AI}/stt",
       "LISTENER_MODE": "http", "LISTENER_URL": f"{AI}/listener",
       "EVALUATOR_MODE": "http", "EVALUATOR_URL": f"{AI}/evaluator",
       "INTEGRATION_API_KEY": "qa-key", "PUBLIC_BASE_URL": S2L,
       "TEACH_LIMIT": "0"}          # 後半段同一位學生再教一次，測外部服務掛掉時（正式是每個任務只教一次）
procs = [
    subprocess.Popen([PY, "-m", "uvicorn", "fake_ai:app", "--port", "8901"], cwd=HERE,
                     stdout=open(WORK / "ai.log", "w"), stderr=subprocess.STDOUT),
    subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--port", "8900"], cwd=ROOT, env=env,
                     stdout=open(WORK / "s2l.log", "w"), stderr=subprocess.STDOUT),
]
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def wait(fn, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


try:
    wait(lambda: httpx.get(f"{S2L}/login").status_code == 200 and httpx.get(f"{AI}/log").status_code == 200, 20)
    users = {u["account"].lower(): u["user_id"] for u in httpx.get(f"{S2L}/api/v1/mock/users").json()}
    T = httpx.Client(base_url=S2L, cookies={"mock_user": str(users["t001"])}, timeout=30)
    S = httpx.Client(base_url=S2L, cookies={"mock_user": str(users["s001"])}, timeout=30)

    from pypdf import PdfWriter
    w = PdfWriter(); w.add_blank_page(width=200, height=200); b = io.BytesIO(); w.write(b)
    doc = T.post("/api/v1/teacher/materials", files={"file": ("講義.pdf", b.getvalue(), "application/pdf")}).json()
    now = datetime.now(timezone.utc)
    tid = T.post("/api/v1/teacher/tasks", json={
        "title": "HTTP 串接測試", "description": "", "start_at": (now - timedelta(hours=1)).isoformat(),
        "end_at": (now + timedelta(days=1)).isoformat(), "shallow_count": 1, "medium_count": 1, "deep_count": 1,
        "material_ids": [doc["material_id"]], "student_ids": [users["s001"]]}).json()["task_id"]
    r = T.post(f"/api/v1/teacher/tasks/{tid}/publish")
    check("發布任務（會通知評分 AI）", r.status_code == 200, r.text)
    check("評分 AI 經 API 寫回評分依據",
          wait(lambda: len(httpx.get(f"{S2L}/api/v1/integration/tasks/{tid}", headers={"X-API-Key": "qa-key"}).json()["criteria"]) == 6))

    S.get(f"/api/v1/materials/{doc['material_id']}/preview", params={"task_id": tid})
    h = S.post(f"/api/v1/student/tasks/{tid}/handouts",
               files={"file": ("稿.pdf", b.getvalue(), "application/pdf")}).json()
    check("教學教材評分由外部評分 AI 寫回",
          wait(lambda: any(v["evaluation"] for v in S.get(f"/api/v1/student/tasks/{tid}").json()["handouts"])),
          "")
    sid = S.post(f"/api/v1/student/tasks/{tid}/sessions").json()["session_id"]
    audio = b"\x1aE\xdf\xa3" + os.urandom(3000)   # 假 webm
    r = S.post(f"/api/v1/student/sessions/{sid}/segments", files={"audio": ("seg.webm", audio, "audio/webm")},
               data={"duration_sec": "5.2"})
    check("錄音送到外部 STT 並取回文字", r.status_code == 200 and "收到 3004 bytes" in r.text, r.text[:200])
    r = S.post(f"/api/v1/student/sessions/{sid}/qa/start")
    check("開始問答：外部聽眾 AI 出第 1 題", r.status_code == 200 and "第 1 題" in r.text, r.text[:200])
    for i in range(3):
        r = S.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": f"回答 {i}"})
    check("回答 3 題後聽眾 AI 結束問答", r.status_code == 200, r.text[:200])
    ok = wait(lambda: S.get(f"/api/v1/student/sessions/{sid}").json()["phase"] == "done", 15)
    check("教學評分＋摘要由外部評分 AI 寫回，學生看到結果", ok, S.get(f"/api/v1/student/sessions/{sid}").text[:300])

    log = httpx.get(f"{AI}/log").json()
    stt = [x for x in log if x["svc"] == "stt"]
    check("STT 收到正確的音檔與語言", stt and stt[0]["bytes"] == 3004 and stt[0]["lang"] == "zh-TW", stt)
    lis = [x for x in log if x["svc"] == "listener"]
    check("聽眾 AI 收到逐字稿與題數", lis and lis[0]["transcript_len"] > 0 and lis[0]["counts"] == {"shallow": 1, "medium": 1, "deep": 1}, lis[:1])
    errs = [x for x in log if "error" in x or x.get("status", 200) >= 400]
    check("評分 AI 寫回全部成功", not errs, errs)

    # 外部服務掛掉時
    procs[0].terminate(); procs[0].wait()
    sid2 = None
    r = S.post(f"/api/v1/student/tasks/{tid}/sessions")
    sid2 = r.json()["session_id"]
    r = S.post(f"/api/v1/student/sessions/{sid2}/segments", files={"audio": ("seg.webm", audio, "audio/webm")})
    check("STT 掛掉：回傳錯誤訊息（不是 500 當機）", r.status_code in (502, 503, 400, 422) and "detail" in r.text,
          f"{r.status_code} {r.text[:200]}")
    r = S.post(f"/api/v1/student/sessions/{sid2}/segments", data={"text": "改用文字輸入"})
    check("STT 掛掉時可改用文字輸入", r.status_code == 200, r.text[:200])
    r = S.post(f"/api/v1/student/sessions/{sid2}/qa/start")
    check("聽眾 AI 掛掉：回傳錯誤訊息（不是 500 當機）", r.status_code in (502, 503) and "detail" in r.text,
          f"{r.status_code} {r.text[:200]}")
    st = S.get(f"/api/v1/student/sessions/{sid2}").json()
    check("聽眾 AI 掛掉後場次仍停在講解、可重試", st["phase"] == "teaching", st.get("phase"))
finally:
    for p in procs:
        p.terminate()
print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
