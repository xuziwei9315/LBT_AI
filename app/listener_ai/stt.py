"""語音轉文字：Groq 的 Whisper（取自 audience_ai/services/stt.py，改用 httpx 與本系統設定）。"""
import logging
import re
from pathlib import Path

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)
URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MAX_BYTES = 25 * 1024 * 1024        # Groq 免費方案單檔上限
_CJK = r"[㐀-鿿　-〿＀-￯]"
_PUNCT = {",": "，", "?": "？", "!": "！", ":": "：", ";": "；"}


class STTError(Exception):
    """語音轉文字失敗。"""


def transcribe(path: Path, mimetype: str = "audio/webm", client: httpx.Client | None = None) -> str:
    s = get_settings()
    if not s.groq_api_key:
        raise STTError("伺服器未設定 GROQ_API_KEY")
    data = path.read_bytes()
    if not data:
        raise STTError("沒有收到錄音內容")
    if len(data) > MAX_BYTES:
        raise STTError("錄音太長（超過 25 MB），請分段錄")
    http = client or httpx.Client(timeout=120)
    try:
        res = http.post(URL, headers={"Authorization": f"Bearer {s.groq_api_key}"},
                        files={"file": (path.name, data, mimetype)},
                        data={"model": s.stt_model, "language": "zh", "prompt": s.stt_prompt,
                              "response_format": "verbose_json", "temperature": "0"})
    except httpx.HTTPError as exc:
        raise STTError(f"無法連線到語音轉文字服務：{exc}") from exc
    finally:
        if client is None:
            http.close()
    if res.status_code == 429:
        raise STTError("語音轉文字的免費額度暫時用完，請稍等一分鐘再試")
    if res.status_code >= 400:
        raise STTError(f"語音轉文字失敗（{res.status_code}）：{_error_text(res)}")
    return cjk_punct(drop_hallucinations(res.json()))


# ---------- 收不到音時 Whisper 自己編的句子（2026-11-27） ----------
# 錄到的幾乎是靜音或雜音時，Whisper 會冒出影片片尾常見的句子（它是用網路影片字幕訓練的），
# 例如實測：「請不吝點贊 訂閱 打賞 打賞 打賞」「請看下方的影片。」。這些不是學生講的，不能進逐字稿
# （聽眾 AI 會拿去出題、評分 AI 會拿去評分）。整段都被刪掉時回傳空字串，呼叫端會請學生重錄。
_HALLUCINATION = re.compile(
    r"點[贊讚]|訂閱|轉發|打賞|請不吝|小鈴鐺|請看下方|下方(的)?(影片|視頻|連結|鏈接)|字幕(由|提供|製作|志願者)|Amara|"
    r"(謝謝|感謝)(大家)?(觀看|收看|收聽)|歡迎(收看|觀看|訂閱)|下(期|集|次)(再見|見)|明鏡|獨播劇場",
    re.IGNORECASE)
# Whisper 自己判斷「這段沒有人聲」的規則（同 openai-whisper 的 no_speech_threshold／logprob_threshold 預設值）
_NO_SPEECH_PROB = 0.6
_LOW_LOGPROB = -1.0


def _is_hallucination(seg: dict) -> bool:
    text = (seg.get("text") or "").strip()
    if not text:
        return True
    if _HALLUCINATION.search(text):
        return True
    return (seg.get("no_speech_prob") or 0) > _NO_SPEECH_PROB and (seg.get("avg_logprob") or 0) < _LOW_LOGPROB


def drop_hallucinations(body: dict) -> str:
    """回傳刪掉「收不到音時編出來的句子」後的文字。verbose_json 有分段就逐段判斷，沒有就看整句。"""
    segments = body.get("segments")
    if not segments:
        text = (body.get("text") or "").strip()
        return "" if _is_hallucination({"text": text}) else text
    kept = [s for s in segments if not _is_hallucination(s)]
    if len(kept) < len(segments):
        log.warning(
            "語音辨識刪掉 %d／%d 段疑似「收不到音時自己編的句子」：%s", len(segments) - len(kept), len(segments),
            " ／ ".join((s.get("text") or "").strip() for s in segments if s not in kept)[:200])
    if len(kept) == len(segments):
        return (body.get("text") or "").strip()
    return "".join((s.get("text") or "").strip() for s in kept)


def cjk_punct(text: str) -> str:
    """Whisper 常在中文句子裡輸出半形標點，緊鄰中文字時改成全形。"""
    return re.sub(rf"(?<={_CJK})\s*([,?!:;])\s*|\s*([,?!:;])\s*(?={_CJK})",
                  lambda m: _PUNCT[m.group(1) or m.group(2)], text)


def _error_text(res: httpx.Response) -> str:
    try:
        return res.json().get("error", {}).get("message") or res.text[:200]
    except ValueError:
        return res.text[:200]
