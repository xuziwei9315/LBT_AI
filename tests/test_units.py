from app.adapters.mock_ai import MockListener
from app.fileutil import safe_filename
from app.modules.progress.service import covered, merge_intervals, trim_to_budget, watched_until
from app.ports import ListenerContext, QAItem


def test_merge_overlapping_and_adjacent():
    assert merge_intervals([[0, 100], [99.5, 200], [300, 350]]) == [[0, 200], [300, 350]]
    assert merge_intervals([[50, 60], [0, 10], [5, 20]]) == [[0, 20], [50, 60]]


def test_rewatch_counts_once():
    assert covered(merge_intervals([[0, 50], [0, 50], [10, 40]])) == 50


def test_watched_until():
    assert watched_until([[0, 30], [50, 60]]) == 30
    assert watched_until([[10, 30]]) == 0


def test_trim_to_budget():
    out = trim_to_budget([[0, 10]], [[10, 100]], budget=20)
    assert abs(covered(out) - 30) < 0.01
    assert trim_to_budget([[0, 10]], [[0, 10]], budget=0) == [[0, 10]]     # 重看不扣額度


def test_safe_filename():
    assert safe_filename("../../我的 講稿 v2.pptx") == "我的_講稿_v2.pptx"
    long = safe_filename("長" * 300 + ".pdf")          # Windows 路徑上限：縮短但保留副檔名
    assert long.endswith(".pdf") and len(long) <= 60
    assert safe_filename("???", "x.pdf") == "x.pdf"


def test_mock_listener_follows_counts():
    ctx = ListenerContext(session_id=1, shallow_count=2, medium_count=1, deep_count=1, transcript="x")
    order = []
    for _ in range(5):
        q = MockListener().next_question(ctx)
        if q is None:
            break
        order.append(q.difficulty)
        ctx = ListenerContext(**{**ctx.__dict__, "qa": [*ctx.qa, QAItem(q.difficulty, q.text, "a")]})
    assert order == [0, 0, 1, 2]



def test_extract_text_pptx_docx(tmp_path):
    """教學教材的文字要抽得出來給評分 AI（python-pptx 需要 Pillow，少了會靜靜地回傳 None）。"""
    from docx import Document
    from pptx import Presentation

    from app.fileutil import extract_text
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "光合作用"
    slide.placeholders[1].text = "需要陽光、水與二氧化碳"
    prs.save(tmp_path / "a.pptx")
    doc = Document()
    doc.add_paragraph("葉綠體是光合作用的場所")
    doc.save(tmp_path / "b.docx")
    assert "二氧化碳" in (extract_text(tmp_path / "a.pptx", None) or "")
    assert "葉綠體" in (extract_text(tmp_path / "b.docx", None) or "")


def test_transcript_cleaning(monkeypatch):
    """逐字稿校正（09 的 15-22）：只修正教學教材裡有的詞；校正後明顯變長就不採用。"""
    from app import container
    from app.adapters.mock_transcript import MockTranscriptCleaner
    from app.modules.teaching.service import _clean_transcript
    raw = "今天要教光和作用，在也綠體進行"
    assert MockTranscriptCleaner().clean(raw, "光合作用與葉綠體") == "今天要教光合作用，在葉綠體進行"
    assert MockTranscriptCleaner().clean(raw, "跟這個主題無關的講稿") == raw          # 講稿裡沒有正確的詞：不改

    class Adds:      # 把講稿內容整段補進去的壞校正
        def clean(self, raw, ref): return raw + "。" + ref * 3
    class Boom:
        def clean(self, raw, ref): raise RuntimeError("AI down")
    for bad in (Adds(), Boom()):
        monkeypatch.setattr(container, "transcript_cleaner", lambda b=bad: b)
        assert _clean_transcript(raw, "光合作用與葉綠體的完整說明") == (raw, None)
    monkeypatch.setattr(container, "transcript_cleaner", lambda: MockTranscriptCleaner())
    assert _clean_transcript(raw, "光合作用、葉綠體") == ("今天要教光合作用，在葉綠體進行", raw)

    # 2026-11-27 實際遇到：「請你媽」被 AI 改成講稿裡的「光合作用」→ 發音不像，退回原文
    class Swap:
        def __init__(self, out): self.out = out
        def clean(self, raw, ref): return self.out
    monkeypatch.setattr(container, "transcript_cleaner", lambda: Swap("光合作用光合作用光合作用"))
    assert _clean_transcript("請你媽請你媽請你媽", "光合作用") == ("請你媽請你媽請你媽", None)
    # 同一句裡有對有錯：發音相近的保留（力線→粒線），發音不像的退回（暗反應 ← 今天天氣）
    monkeypatch.setattr(container, "transcript_cleaner", lambda: Swap("粒線體很重要，暗反應不錯"))
    assert _clean_transcript("力線體很重要，今天天氣不錯", "粒線體、暗反應") == ("粒線體很重要，今天天氣不錯", "力線體很重要，今天天氣不錯")
    from app.listener_ai.cleaner import keep_sound_alike
    assert keep_sound_alike("信杜和效杜", "信度和效度")[0] == "信度和效度"          # 同音：保留
    assert keep_sound_alike("光和作用", "光合作用。")[0] == "光合作用。"            # 標點調整：保留
    assert keep_sound_alike("我講完了", "我講完了光合作用")[0] == "我講完了"        # 補內容：退回


def test_utc_datetime_type():
    """時間欄位：別人的資料庫回傳帶時區的時間時，一律轉成 UTC、不帶時區（程式裡比較才不會出錯）。"""
    from datetime import datetime, timedelta, timezone
    from app.db import UTCDateTime
    t = UTCDateTime()
    taipei = datetime(2026, 11, 25, 20, 0, tzinfo=timezone(timedelta(hours=8)))
    assert t.process_result_value(taipei, None) == datetime(2026, 11, 25, 12, 0)
    assert t.process_bind_param(taipei, None) == datetime(2026, 11, 25, 12, 0)
    naive = datetime(2026, 11, 25, 12, 0)
    assert t.process_result_value(naive, None) == naive and t.process_bind_param(None, None) is None


def test_extracted_text_has_no_control_chars():
    """PDF 抽出的文字常夾帶 \x00，PostgreSQL（Supabase）文字欄位不接受，教學教材會存不進去（2026-11-30）。換行、tab 保留。"""
    from app.fileutil import _clean
    assert _clean("光合\x00作用\x07需要\x1f陽光") == "光合作用需要陽光"
    assert _clean("第一行\n\n第二行\t結尾") == "第一行\n\n第二行 結尾"
    assert _clean("\x00\x00") is None
