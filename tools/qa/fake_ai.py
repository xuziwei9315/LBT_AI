"""假的外部服務（模擬組員）：STT、聽眾 AI、評分 AI。評分 AI 收到通知後，用 integration API 讀資料、寫回結果。"""
import threading
import time

import httpx
from fastapi import FastAPI, File, Form, Header, Request, UploadFile

KEY = "qa-key"
app = FastAPI()
log: list[dict] = []


def _check(key):
    if key != KEY:
        raise RuntimeError(f"bad key {key!r}")


@app.post("/stt")
async def stt(audio: UploadFile = File(...), language: str = Form(...), x_api_key: str = Header(None)):
    _check(x_api_key)
    data = await audio.read()
    log.append({"svc": "stt", "bytes": len(data), "name": audio.filename, "type": audio.content_type, "lang": language})
    return {"text": f"（STT）收到 {len(data)} bytes 的錄音"}


@app.post("/listener")
async def listener(req: Request, x_api_key: str = Header(None)):
    _check(x_api_key)
    body = await req.json()
    log.append({"svc": "listener", "qa": len(body["qa"]), "counts": body["question_counts"],
                "transcript_len": len(body["transcript"])})
    c = body["question_counts"]
    plan = [0] * c["shallow"] + [1] * c["medium"] + [2] * c["deep"]
    n = len(body["qa"])
    if n >= len(plan):
        return {"question": None}
    return {"question": {"difficulty": plan[n], "text": f"第 {n + 1} 題：可以再解釋一下嗎？"}}


def _work(kind: str, body: dict):
    time.sleep(0.5)
    h = {"X-API-Key": KEY}
    try:
        ctx = httpx.get(body["context_url"], headers=h, timeout=10).json()
        if kind == "task-criteria":
            items = [{"level_id": lv["level_id"], "content": f"依據 {lv['name']}"} for lv in ctx["levels"]]
            r = httpx.put(body["result_url"], json={"items": items}, headers=h)
        elif kind == "handout-evaluations":
            items = [{"level_id": lv["level_id"], "score": 1, "comment": f"{lv['name']} 還可以"} for lv in ctx["levels"]]
            r = httpx.post(body["result_url"], json={"items": items}, headers=h)
        else:
            items = [{"level_id": lv["level_id"], "score": 2, "comment": "好"} for lv in ctx["levels"]]
            r = httpx.post(body["result_url"], json={"items": items}, headers=h)
            log.append({"svc": "eval-scores", "status": r.status_code})
            sm = [{"level_id": lv["level_id"], "text": f"講到 {lv['name']}"} for lv in ctx["levels"]]
            r = httpx.post(body["summary_url"], json={"items": sm}, headers=h)
        log.append({"svc": f"eval-{kind}", "status": r.status_code, "ctx_keys": sorted(ctx)[:6]})
    except Exception as e:
        log.append({"svc": f"eval-{kind}", "error": repr(e)})


@app.post("/evaluator/{kind}")
async def evaluator(kind: str, req: Request, x_api_key: str = Header(None)):
    _check(x_api_key)
    body = await req.json()
    log.append({"svc": "notify", "kind": kind, "body": body})
    threading.Thread(target=_work, args=(kind, body), daemon=True).start()
    return {"accepted": True}


@app.get("/log")
def get_log():
    return log
