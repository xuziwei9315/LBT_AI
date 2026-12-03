"""其他模組的串接：/api/v1/integration（評分 AI 寫回結果）與 *_MODE=http 的 adapter。"""
import json

import httpx
import pytest

from tests.test_flow import _setup_task
from tests.test_reliability import _finish_teaching

API = "/api/v1/integration"


class Recorder:
    """假的對方服務：記錄收到的請求，回傳指定內容。"""

    def __init__(self, respond=None):
        self.requests: list[httpx.Request] = []
        self.respond = respond or (lambda req: httpx.Response(202, json={"ok": True}))

    def client(self) -> httpx.Client:
        def handler(req: httpx.Request):
            self.requests.append(req)
            return self.respond(req)
        return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def http_evaluator(monkeypatch):
    """把評分 AI 換成 HTTP 版本：只通知、不評分，結果要由測試透過 integration API 寫回。"""
    from app import container
    from app.adapters.http_clients import HttpEvaluator
    rec = Recorder()
    ev = HttpEvaluator(url="http://ai.test/evaluator", client=rec.client())
    monkeypatch.setattr(container, "evaluator", lambda: ev)
    return rec


def test_evaluator_writes_back_through_api(as_user, users, client, http_evaluator):
    tid, vid, did = _setup_task(as_user, users)
    sid = _finish_teaching(as_user, tid, vid, did, answers=2)

    # 本系統依序通知評分 AI：建立評分依據、評量教學教材、評量教學
    paths = [r.url.path for r in http_evaluator.requests]
    assert paths == ["/evaluator/task-criteria", "/evaluator/handout-evaluations", "/evaluator/session-evaluations"]
    note = json.loads(http_evaluator.requests[2].content)
    assert note["session_id"] == sid and note["result_url"].endswith(f"{API}/sessions/{sid}/evaluation")

    # 評分 AI 讀取資料
    t = client.get(f"{API}/tasks/{tid}").json()
    assert [m["material_id"] for m in t["materials"]] == [vid, did] and t["criteria"] == []
    assert client.get(t["materials"][1]["download_url"]).status_code == 200
    assert t["materials"][0]["youtube_url"].startswith("https://www.youtube.com/watch?v=")
    assert t["materials"][0]["download_url"] is None
    ctx = client.get(f"{API}/sessions/{sid}").json()
    assert ctx["status"] == "問答完成" and "講解內容" in ctx["transcript"]
    assert len(ctx["qa"]) == 2 and ctx["qa"][0]["answer"] == "回答0"
    hid = ctx["handout"]["handout_id"]
    assert client.get(f"{API}/handouts/{hid}").json()["evaluated"] is False
    pend = client.get(f"{API}/pending").json()
    assert tid in pend["tasks"] and hid in pend["handouts"] and sid in pend["sessions"]

    # 寫入評分依據
    crit = [{"level_id": lv, "content": f"依據{lv}"} for lv in range(1, 7)]
    assert client.put(f"{API}/tasks/{tid}/criteria", json={"items": crit[:5]}).status_code == 422
    assert client.put(f"{API}/tasks/{tid}/criteria", json={"items": crit}).status_code == 200
    assert len(client.get(f"{API}/handouts/{hid}").json()["criteria"]) == 6

    # 教學教材評量：只能 level 1、2、4，分數 0～2，同一版只能評一次
    bad = [{"level_id": lv, "score": 1} for lv in (1, 2, 3)]
    assert client.post(f"{API}/handouts/{hid}/evaluation", json={"items": bad}).json()["detail"]["code"] == "INVALID_LEVELS"
    too_high = [{"level_id": lv, "score": 3} for lv in (1, 2, 4)]
    assert client.post(f"{API}/handouts/{hid}/evaluation", json={"items": too_high}).json()["detail"]["code"] == "INVALID_SCORE"
    good = [{"level_id": lv, "score": 2, "comment": "很好"} for lv in (1, 2, 4)]
    assert client.post(f"{API}/handouts/{hid}/evaluation", json={"items": good}).status_code == 201
    assert client.post(f"{API}/handouts/{hid}/evaluation", json={"items": good}).status_code == 409

    # 教學評量：先分數（已評分），再摘要（已摘要）
    summaries = [{"level_id": lv, "text": f"摘要{lv}"} for lv in range(1, 7)]
    assert client.post(f"{API}/sessions/{sid}/summaries", json={"items": summaries}).status_code == 409
    scores = [{"level_id": lv, "score": lv % 3, "comment": f"評語{lv}"} for lv in range(1, 7)]
    r = client.post(f"{API}/sessions/{sid}/evaluation", json={"items": scores})
    assert r.status_code == 201 and r.json()["eval_id"]
    assert client.post(f"{API}/sessions/{sid}/evaluation", json={"items": scores}).status_code == 409
    assert client.get(f"{API}/sessions/{sid}").json()["status"] == "已評分"
    assert client.post(f"{API}/sessions/{sid}/summaries", json={"items": summaries}).status_code == 201
    assert client.get(f"{API}/sessions/{sid}").json()["status"] == "已摘要"
    assert sid not in client.get(f"{API}/pending").json()["sessions_waiting_summary"]

    # 學生端看得到結果
    s = as_user("s001").get(f"/api/v1/student/sessions/{sid}").json()
    assert s["phase"] == "done"


def test_api_key(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "integration_api_key", "secret-key")
    assert client.get(f"{API}/pending").status_code == 401
    assert client.get(f"{API}/pending", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get(f"{API}/pending", headers={"X-API-Key": "secret-key"}).status_code == 200


def test_api_key_required_in_production(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert client.get(f"{API}/pending").json()["detail"]["code"] == "INTEGRATION_DISABLED"


def test_http_stt(tmp_path):
    from app.adapters.http_clients import HttpSpeechToText
    rec = Recorder(lambda req: httpx.Response(200, json={"text": "辨識結果"}))
    audio = tmp_path / "seg.webm"
    audio.write_bytes(b"fake-audio")
    assert HttpSpeechToText(url="http://stt.test/transcribe", client=rec.client()).transcribe(audio) == "辨識結果"
    body = rec.requests[0].content
    assert b'name="audio"' in body and b"fake-audio" in body and b"zh-TW" in body


def test_http_listener():
    from app.adapters.http_clients import HttpListener
    from app.ports.listener import ListenerContext, QAItem
    ctx = ListenerContext(session_id=7, shallow_count=1, medium_count=1, deep_count=0, transcript="講解",
                          qa=[QAItem(difficulty=0, question="Q1", answer="A1")])
    replies = iter([{"question": {"difficulty": 1, "text": "為什麼？"}}, {"question": None},
                    {"question": {"difficulty": 5, "text": "x"}}])
    rec = Recorder(lambda req: httpx.Response(200, json=next(replies)))
    lis = HttpListener(url="http://ai.test/next", client=rec.client())
    q = lis.next_question(ctx)
    assert (q.difficulty, q.text) == (1, "為什麼？")
    sent = json.loads(rec.requests[0].content)
    assert sent["question_counts"] == {"shallow": 1, "medium": 1, "deep": 0}
    assert sent["qa"] == [{"difficulty": 0, "question": "Q1", "answer": "A1"}]
    assert lis.next_question(ctx) is None
    with pytest.raises(ValueError):
        lis.next_question(ctx)


def test_http_auth():
    from starlette.requests import Request

    from app.adapters.http_clients import HttpAuth

    def respond(req):
        if req.headers.get("cookie") == "sid=ok":
            return httpx.Response(200, json={"user_id": 3, "role": "teacher", "name": "王老師", "account": "t001"})
        return httpx.Response(401)

    rec = Recorder(respond)
    auth = HttpAuth(url="http://login.test/me", client=rec.client())

    def req(cookie=None):
        headers = [(b"cookie", cookie.encode())] if cookie else []
        return Request({"type": "http", "headers": headers})

    u = auth.current_user(req("sid=ok"))
    assert (u.id, u.role, u.name) == (3, "teacher", "王老師")
    auth.current_user(req("sid=ok"))
    assert len(rec.requests) == 1               # 30 秒內快取，不重複詢問
    assert auth.current_user(req("sid=bad")) is None
    assert auth.current_user(req()) is None     # 沒有 cookie 不用問


def test_login_redirects_to_external_page(client, monkeypatch):
    from app.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "auth_mode", "http")
    monkeypatch.setattr(s, "login_url", "http://login.test/login")
    r = client.get("/login", params={"next": "/teacher"}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "http://login.test/login?next=http%3A%2F%2Flocalhost%3A8000%2Fteacher"
    r = client.get("/login", params={"next": "//evil.test"}, follow_redirects=False)
    assert r.headers["location"].endswith("next=http%3A%2F%2Flocalhost%3A8000%2F")
