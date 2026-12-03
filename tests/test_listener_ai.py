"""聽眾 AI 同學程式的整合（app/listener_ai、app/adapters/listener_ai.py）。

用假的 HTTP 回應測試，不會真的呼叫 Groq／Gemini、不花額度。
"""
import json

import httpx
import pytest

from app.adapters.listener_ai import AudienceListener, GroqSpeechToText, LLMTranscriptCleaner
from app.config import get_settings
from app.listener_ai import llm, stt
from app.ports.listener import ListenerContext, QAItem


@pytest.fixture
def keys(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "groq_api_key", "gsk_test")
    monkeypatch.setattr(s, "listener_gemini_api_key", "gem_test")
    monkeypatch.setattr(s, "listener_llm_provider", "gemini")
    return s


def chat_reply(content: str, sent: list):
    def handler(req: httpx.Request):
        sent.append(req)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
    return httpx.Client(transport=httpx.MockTransport(handler))


def ctx(n_answered: int, counts=(1, 1, 1)) -> ListenerContext:
    qa = [QAItem(difficulty=0, question=f"問題{i}", answer=f"回答{i}") for i in range(1, n_answered + 1)]
    return ListenerContext(session_id=1, shallow_count=counts[0], medium_count=counts[1], deep_count=counts[2],
                           transcript="光合作用需要陽光、水和二氧化碳。", qa=qa)


def test_listener_follows_plan_and_ends(keys):
    sent = []
    client = chat_reply(json.dumps({"reaction": "喔～原來是這樣", "question": "那為什麼需要陽光？"}), sent)
    ai = AudienceListener(client)
    q = ai.next_question(ctx(1))                         # 已答 1 題 → 第 2 題，順序是 淺、中、深 → 中
    assert q.difficulty == 1 and q.text == "喔～原來是這樣\n那為什麼需要陽光？"
    body = json.loads(sent[0].content)
    assert sent[0].url.host == "generativelanguage.googleapis.com"
    assert body["messages"][0]["role"] == "system" and "光合作用需要陽光" in body["messages"][0]["content"]
    assert "【本題指示】這是第 2 / 3 題" in body["messages"][-1]["content"]
    assert ai.next_question(ctx(3)) is None                # 3 題都答完 → 結束
    assert len(sent) == 1                                  # 結束時不再呼叫模型


def test_listener_errors_are_raised(keys):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429, json={})))
    with pytest.raises(Exception, match="額度"):
        AudienceListener(client).next_question(ctx(0))


def test_listener_without_keys(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "groq_api_key", "")
    monkeypatch.setattr(s, "listener_gemini_api_key", "")
    with pytest.raises(llm.LLMError, match="金鑰"):
        llm.profile(0.7)


def test_groq_stt(keys, tmp_path):
    sent = []

    def handler(req):
        sent.append(req)
        return httpx.Response(200, json={"text": "光合作用需要陽光,水和二氧化碳?"})
    audio = tmp_path / "rec.webm"
    audio.write_bytes(b"\x1a\x45\xdf\xa3fake")
    text = GroqSpeechToText(httpx.Client(transport=httpx.MockTransport(handler))).transcribe(audio)
    assert text == "光合作用需要陽光，水和二氧化碳？"                  # 中文旁的半形標點改全形
    assert sent[0].url.path.endswith("/audio/transcriptions") and b"whisper-large-v3" in sent[0].content
    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429, json={})))
    with pytest.raises(stt.STTError, match="額度"):
        GroqSpeechToText(bad).transcribe(audio)


def test_llm_transcript_cleaner(keys):
    sent = []
    client = chat_reply(json.dumps({"text": "今天要教光合作用"}), sent)
    c = LLMTranscriptCleaner(client)
    assert c.clean("今天要教光和作用", "光合作用的講稿") == "今天要教光合作用"
    assert "<參考詞彙來源>" in json.loads(sent[0].content)["messages"][1]["content"]
    assert c.clean("今天要教光和作用", "  ") == "今天要教光和作用"          # 沒有講稿文字：不校正、不呼叫
    assert len(sent) == 1


def test_stt_drops_whisper_hallucinations():
    """收不到音時 Whisper 自己編的句子要刪掉（2026-11-27 實測遇到的兩句），真的講解要保留。"""
    drop = stt.drop_hallucinations
    seg = lambda text, nsp=0.01, lp=-0.2: {"text": text, "no_speech_prob": nsp, "avg_logprob": lp}
    # 實際遇到的：整段都是編的 → 空字串（呼叫端會請學生重錄）
    assert drop({"text": "請不吝點贊 訂閱 打賞 打賞 打賞", "segments": [seg("請不吝點贊 訂閱 打賞 打賞 打賞")]}) == ""
    assert drop({"text": "請看下方的影片。", "segments": [seg("請看下方的影片。")]}) == ""
    assert drop({"text": "謝謝觀看"}) == ""                                   # 沒有分段資訊時看整句
    # Whisper 自己判斷沒有人聲（no_speech_prob 高、信心低）
    assert drop({"text": "嗯嗯", "segments": [seg("嗯嗯", nsp=0.9, lp=-1.5)]}) == ""
    # 真的講解：前面講了、最後收音不好冒出一句 → 只刪那句
    body = {"text": "信度是測量結果的一致性。謝謝大家觀看", "segments": [seg("信度是測量結果的一致性。"), seg("謝謝大家觀看")]}
    assert drop(body) == "信度是測量結果的一致性。"
    # 正常的講解不受影響（包含「觀看」「影片」等一般用詞）
    ok = {"text": "學生先觀看影片，再說明效度。", "segments": [seg("學生先觀看影片，"), seg("再說明效度。")]}
    assert drop(ok) == "學生先觀看影片，再說明效度。"
    assert drop({"text": "光合作用需要陽光", "segments": [seg("光合作用需要陽光", nsp=0.9, lp=-0.3)]}) == "光合作用需要陽光"  # 信心高就保留


def test_no_speech_recording_asks_to_record_again(as_user, users, monkeypatch, tmp_path):
    """整段都是編的句子 → 不寫進逐字稿，回 422 請學生重錄。"""
    from app import container
    from tests.test_flow import _setup_task
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={
        "text": "請看下方的影片。", "segments": [{"text": "請看下方的影片。", "no_speech_prob": 0.1, "avg_logprob": -0.3}]})))
    s = get_settings()
    monkeypatch.setattr(s, "groq_api_key", "gsk_test")
    monkeypatch.setattr(container, "stt", lambda: GroqSpeechToText(client))
    tid, vid, did = _setup_task(as_user, users)
    c = as_user("s001")
    from datetime import datetime, timezone
    from app.db import SessionLocal
    from app.models import MaterialProgress
    with SessionLocal() as db:                                   # 測試捷徑：教材都看完
        for mid in (vid, did):
            db.merge(MaterialProgress(user_id=users["s001"], task_id=tid, material_id=mid,
                                      completed_at=datetime.now(timezone.utc).replace(tzinfo=None)))
        db.commit()
    from tests.conftest import make_pdf
    assert c.post(f"/api/v1/student/tasks/{tid}/handouts", files={"file": ("講稿.pdf", make_pdf(), "application/pdf")}).status_code == 201
    sid = c.post(f"/api/v1/student/tasks/{tid}/sessions").json()["session_id"]
    r = c.post(f"/api/v1/student/sessions/{sid}/segments", files={"audio": ("rec.webm", b"\x1a\x45\xdf\xa3" * 50, "audio/webm")})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "NO_SPEECH" and "麥克風" in r.json()["detail"]["message"]
    assert c.get(f"/api/v1/student/sessions/{sid}").json()["segments"] == []     # 沒有寫進逐字稿
