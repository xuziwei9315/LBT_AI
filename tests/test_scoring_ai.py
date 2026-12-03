"""評分 AI 同學程式的整合（app/scoring_ai、app/adapters/scoring_ai.py）。

用假的 Gemini 回應測試，不會真的呼叫 Gemini、不花額度。
"""
import json

import httpx
import pytest

from app.adapters import scoring_ai as adapter
from app.adapters.scoring_ai import ScoringAiEvaluator
from app.config import get_settings
from app.ports.evaluator import EvaluatorTemporaryError
from app.scoring_ai.llm import LLMError
from tests.test_flow import _setup_task

CRITERIA = {"criteria": [{"level_id": i, "criteria_content": f"第 {i} 層的評分依據"} for i in range(1, 7)]}
HANDOUT = {"items": [{"level_id": i, "evidence": ["講義原文"], "comment": f"評語 {i}", "score": 1} for i in (1, 2, 4)]}
TEACHING = {"items": [{"level_id": i, "evidence": ["[Q1] 回答"], "comment": f"評語 {i}", "score": i % 3} for i in range(1, 7)],
            "summaries": [{"level_id": i, "summary_text": f"摘要 {i}"} for i in range(1, 7)]}
NOTES = {"notes": "影片重點：光合作用把光能轉成化學能，需要葉綠素吸收紅光與藍光，原料是水和二氧化碳，產物是葡萄糖和氧氣。"}


@pytest.fixture
def key(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "scoring_gemini_api_key", "gem_test")
    monkeypatch.setattr(s, "scoring_max_attempts", 2)
    return s


def gemini(sent: list, replies: list):
    """依序回覆 replies（dict → 正常輸出；int → HTTP 錯誤碼；str → 原樣文字）。"""
    def handler(req: httpx.Request):
        sent.append(json.loads(req.content))
        r = replies[min(len(sent), len(replies)) - 1]
        if isinstance(r, int):
            return httpx.Response(r, json={"error": {"message": "測試錯誤"}})
        text = r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
        return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "（思考內容）", "thought": True}, {"text": text}]}}], "usageMetadata": {}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_build_criteria_sends_video_and_pdf(key, as_user, users):
    from app.db import SessionLocal
    from app.models import TaskCriteria
    tid, vid, did = _setup_task(as_user, users)
    with SessionLocal() as db:                                  # mock 評分 AI 發布時已產生，先清掉
        db.query(TaskCriteria).filter(TaskCriteria.task_id == tid).delete()
        db.commit()
    sent = []
    ScoringAiEvaluator(gemini(sent, [NOTES, CRITERIA])).build_task_criteria(tid)
    # 第 1 次：先看影片、整理成重點（2026-11-26；影片 100 秒，整部一次讀）
    parts = sent[0]["contents"][0]["parts"]
    assert {"fileData": {"fileUri": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}} in parts      # 影片交給 Gemini 直接看
    assert "整理" in sent[0]["systemInstruction"]["parts"][0]["text"]
    assert sent[0]["generationConfig"]["mediaResolution"] == "MEDIA_RESOLUTION_LOW"   # 低解析度（長影片用預設會一直 503）
    # 第 2 次：產生評分依據，影片換成重點文字，PDF 照舊直接讀
    parts = sent[1]["contents"][0]["parts"]
    assert not any("fileData" in p for p in parts)
    assert any(NOTES["notes"] in p.get("text", "") for p in parts)
    assert any(p.get("inlineData", {}).get("mimeType") == "application/pdf" for p in parts)       # PDF 直接讀
    assert "Bloom" in sent[1]["systemInstruction"]["parts"][0]["text"]                            # 同學的提示詞
    cfg = sent[1]["generationConfig"]
    assert cfg["responseMimeType"] == "application/json" and cfg["temperature"] == 0
    assert cfg["thinkingConfig"]["thinkingLevel"] == "low"                                        # 產生評分依據用 low
    assert "mediaResolution" not in cfg

    # 再產生一次（例如同一部影片用在別的任務）：不用再看影片
    with SessionLocal() as db:
        db.query(TaskCriteria).filter(TaskCriteria.task_id == tid).delete()
        db.commit()
    sent = []
    ScoringAiEvaluator(gemini(sent, [CRITERIA])).build_task_criteria(tid)
    assert len(sent) == 1 and not any("fileData" in p for p in sent[0]["contents"][0]["parts"])
    with SessionLocal() as db:
        rows = db.query(TaskCriteria).filter(TaskCriteria.task_id == tid).order_by(TaskCriteria.level_id).all()
        assert [r.criteria_content for r in rows] == [f"第 {i} 層的評分依據" for i in range(1, 7)]


def _criteria():
    return [{"level_id": i, "content": f"依據 {i}"} for i in range(1, 7)]


def test_handout_and_session(key, monkeypatch):
    saved = {}
    monkeypatch.setattr(adapter.integ, "criteria", lambda db, tid: _criteria())
    monkeypatch.setattr(adapter.integ, "handout_context", lambda db, hid: {
        "evaluated": "handout" in saved, "extracted_text": "光合作用需要光", "title": "講稿", "task_id": 1})
    monkeypatch.setattr(adapter.integ, "save_handout_evaluation", lambda db, hid, items: saved.setdefault("handout", items))
    sent = []
    ScoringAiEvaluator(gemini(sent, [HANDOUT])).evaluate_handout(5)
    assert saved["handout"] == [{"level_id": i, "score": 1, "comment": f"評語 {i}"} for i in (1, 2, 4)]
    assert "<handout title=\"講稿\">" in sent[0]["contents"][0]["parts"][0]["text"]
    assert sent[0]["generationConfig"]["thinkingConfig"]["thinkingLevel"] == "high"
    assert "mediaResolution" not in sent[0]["generationConfig"]      # 沒有影片就不設

    ctx = {"evaluated": False, "summarized": False, "task_id": 1, "transcript": "全文",
           "segments": [{"offset_sec": 65, "duration_sec": 5, "text": "第一段"}],
           "qa": [{"seq": 1, "difficulty": 0, "question": "什麼是葉綠素？", "answer": "吸光的色素"},
                  {"seq": 2, "difficulty": 1, "question": "還沒回答", "answer": None}],
           "handout": {"extracted_text": "講義文字"}}
    monkeypatch.setattr(adapter.integ, "session_context", lambda db, sid: ctx)
    monkeypatch.setattr(adapter.integ, "save_session_evaluation", lambda db, sid, items: saved.setdefault("eval", items))
    monkeypatch.setattr(adapter.integ, "save_session_summaries", lambda db, sid, items: saved.setdefault("sum", items))
    sent = []
    ScoringAiEvaluator(gemini(sent, [TEACHING])).evaluate_session(9)
    user = sent[0]["contents"][0]["parts"][0]["text"]
    assert "[01:05] 第一段" in user and "<question>什麼是葉綠素？</question>" in user and "還沒回答" not in user
    assert "<handout_reference>\n講義文字" in user
    assert saved["eval"][2] == {"level_id": 3, "score": 0, "comment": "評語 3"}
    assert saved["sum"][0] == {"level_id": 1, "text": "摘要 1"}


def test_retry_on_wrong_levels_then_give_up(key, monkeypatch):
    monkeypatch.setattr(adapter.integ, "criteria", lambda db, tid: _criteria())
    monkeypatch.setattr(adapter.integ, "handout_context", lambda db, hid: {
        "evaluated": False, "extracted_text": "x", "title": "t", "task_id": 1})
    bad = {"items": HANDOUT["items"][:2]}                                    # 少一層
    sent = []
    with pytest.raises(LLMError, match="層級不正確"):
        ScoringAiEvaluator(gemini(sent, [bad, bad])).evaluate_handout(1)
    assert len(sent) == 2                                                    # 重試一次就停
    saved = []
    monkeypatch.setattr(adapter.integ, "save_handout_evaluation", lambda db, hid, items: saved.append(items))
    sent = []
    ScoringAiEvaluator(gemini(sent, ["不是 JSON", HANDOUT])).evaluate_handout(1)   # 格式錯 → 重試成功
    assert len(sent) == 2 and saved


def test_busy_then_ok(key, monkeypatch):
    """Gemini 回 503（太忙）時幾秒內自動再試（同學的設定）；成功就不用等系統重送。"""
    from app.scoring_ai import llm
    monkeypatch.setattr(llm, "_sleep", lambda sec: None)
    monkeypatch.setattr(adapter.integ, "criteria", lambda db, tid: _criteria())
    monkeypatch.setattr(adapter.integ, "handout_context", lambda db, hid: {
        "evaluated": False, "extracted_text": "x", "title": "t", "task_id": 1})
    saved = []
    monkeypatch.setattr(adapter.integ, "save_handout_evaluation", lambda db, hid, items: saved.append(items))
    sent = []
    ScoringAiEvaluator(gemini(sent, [503, 503, HANDOUT])).evaluate_handout(1)
    assert len(sent) == 3 and saved


@pytest.mark.parametrize("code,err,calls", [(429, EvaluatorTemporaryError, 3), (503, EvaluatorTemporaryError, 3),
                                            (500, EvaluatorTemporaryError, 1), (403, LLMError, 1)])
def test_errors(key, monkeypatch, code, err, calls):
    from app.scoring_ai import llm
    monkeypatch.setattr(llm, "_sleep", lambda sec: None)
    monkeypatch.setattr(adapter.integ, "criteria", lambda db, tid: _criteria())
    monkeypatch.setattr(adapter.integ, "handout_context", lambda db, hid: {
        "evaluated": False, "extracted_text": "x", "title": "t", "task_id": 1})
    sent = []
    with pytest.raises(err):
        ScoringAiEvaluator(gemini(sent, [code])).evaluate_handout(1)
    assert len(sent) == calls              # 429／503 先在幾秒內再試；還是不行就交給系統稍後再送


def test_without_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "scoring_gemini_api_key", "")
    monkeypatch.setattr(adapter.integ, "criteria", lambda db, tid: _criteria())
    monkeypatch.setattr(adapter.integ, "handout_context", lambda db, hid: {
        "evaluated": False, "extracted_text": "x", "title": "t", "task_id": 1})
    with pytest.raises(LLMError, match="SCORING_GEMINI_API_KEY"):
        ScoringAiEvaluator(gemini([], [HANDOUT])).evaluate_handout(1)


# ---------- 老師加入影片時先讀（2026-11-26，docs/10 的 A15） ----------

def test_read_plan_splits_long_videos():
    from app.modules.materials.ai_notes import plan
    assert plan(600) == [None] and plan(1054) == [None]           # 18 分鐘內整部讀
    p = plan(2761)                                                # 46 分鐘 → 4 段，每段不超過 15 分鐘
    assert len(p) == 4 and p[0][0] == 0 and p[-1][1] == 2761 and all(b - a <= 900 for a, b in p)
    assert all(p[i][1] == p[i + 1][0] for i in range(3))          # 段與段接起來，不漏


def test_read_long_video_in_parts_and_resume(key, as_user, users, monkeypatch):
    from app.db import SessionLocal
    from app.models import Material
    from app.modules.materials import ai_notes
    from app.scoring_ai import llm
    monkeypatch.setattr(llm, "_sleep", lambda sec: None)
    _, vid, _ = _setup_task(as_user, users, video_sec=2761)
    ev = ScoringAiEvaluator

    sent = []
    with pytest.raises(EvaluatorTemporaryError):                 # 第 2 段一直 503 → 系統稍後自動再送
        ev(gemini(sent, [NOTES, 503, 503, 503])).read_material(vid)
    seg = sent[0]["contents"][0]["parts"][0]
    assert seg["videoMetadata"] == {"startOffset": "0s", "endOffset": "691s"}
    with SessionLocal() as db:
        m = db.get(Material, vid)
        saved = ai_notes.load(m)
        assert saved and not saved["complete"] and len(saved["parts"]) == 1 and ai_notes.ready(m) is None

    sent = []                                                     # 重試：已讀好的第 1 段不重讀
    ev(gemini(sent, [NOTES] * 3)).read_material(vid)
    assert [s["contents"][0]["parts"][0]["videoMetadata"]["startOffset"] for s in sent] == ["691s", "1382s", "2073s"]
    with SessionLocal() as db:
        m = db.get(Material, vid)
        notes = ai_notes.ready(m)
        assert notes and len(notes["parts"]) == 4
        assert "【00:00～11:31】" in ai_notes.as_text(notes) and "【34:33～46:01】" in ai_notes.as_text(notes)

    sent = []
    ev(gemini(sent, [NOTES])).read_material(vid)                  # 已讀完：不再呼叫
    assert sent == []

    # 更換連結後舊重點作廢，要重讀
    as_user("t001").put(f"/api/v1/teacher/materials/{vid}/youtube",
                        json={"url": "https://youtu.be/9bZkp7q19f0", "duration_sec": 300})
    with SessionLocal() as db:
        assert ai_notes.ready(db.get(Material, vid)) is None


def test_material_page_shows_ai_read_status(key, as_user, users, monkeypatch):
    from app import container
    c = as_user("t001")
    pdf_only = c.get("/api/v1/teacher/materials").json()
    assert all(m["ai_read"] is None for m in pdf_only)            # mock：不顯示、不讀

    calls = []
    monkeypatch.setattr(container, "material_reader", lambda: calls.append)
    r = c.post("/api/v1/teacher/materials/youtube", json={"url": "https://youtu.be/dQw4w9WgXcQ", "duration_sec": 1200})
    mid = r.json()["material_id"]
    assert calls == [mid]                                         # 加入影片後在背景讀
    m = next(x for x in c.get("/api/v1/teacher/materials").json() if x["material_id"] == mid)
    assert m["ai_read"] == {"status": "none", "done": 0, "total": 2}
    assert c.post(f"/api/v1/teacher/materials/{mid}/ai-read").status_code == 200 and calls == [mid, mid]
    doc = c.post("/api/v1/teacher/materials", files={"file": ("a.pdf", b"%PDF-1.4 test", "application/pdf")}).json()
    assert doc["ai_read"] is None
    assert c.post(f"/api/v1/teacher/materials/{doc['material_id']}/ai-read").status_code == 400


def test_save_notes_retries_when_windows_locks_file(as_user, users, monkeypatch):
    """Windows 上換檔名遇到「存取被拒」（防毒掃描等）要稍等再試，不能讓評分依據停住（2026-11-27 演示時遇到）。"""
    import pathlib
    from app.db import SessionLocal
    from app.models import Material
    from app.modules.materials import ai_notes
    monkeypatch.setattr(ai_notes.time, "sleep", lambda s: None)
    _, vid, _ = _setup_task(as_user, users)
    real_replace, calls = pathlib.Path.replace, []

    def flaky(self, target):
        calls.append(1)
        if len(calls) <= 2:
            raise PermissionError(5, "存取被拒")
        return real_replace(self, target)
    monkeypatch.setattr(pathlib.Path, "replace", flaky)
    with SessionLocal() as db:
        m = db.get(Material, vid)
        ai_notes.save(m, [{"start": None, "end": None, "notes": "重點"}], complete=True)
        assert len(calls) == 3 and ai_notes.ready(m)["parts"][0]["notes"] == "重點"
