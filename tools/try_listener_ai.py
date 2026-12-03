"""試打一次真的聽眾 AI、逐字稿校正（和 STT），確認 .env 的金鑰能用。不碰資料庫。

用法（專案資料夾的 PowerShell）：
  .\\.venv\\Scripts\\python.exe tools/try_listener_ai.py
  .\\.venv\\Scripts\\python.exe tools/try_listener_ai.py --audio 錄音檔.webm   # 另外試 STT（Whisper）

會用到一點點免費額度（聽眾 AI 1 次、校正 1 次、STT 1 次）。金鑰讀 .env（GROQ_API_KEY、LISTENER_GEMINI_API_KEY）。
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")
sys.stdout.reconfigure(encoding="utf-8")

from app.adapters.listener_ai import AudienceListener, GroqSpeechToText, LLMTranscriptCleaner  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.listener_ai import llm  # noqa: E402
from app.ports.listener import ListenerContext, QAItem  # noqa: E402

s = get_settings()
print(f"金鑰：GROQ_API_KEY {'有' if s.groq_api_key else '沒有'}、LISTENER_GEMINI_API_KEY {'有' if s.listener_gemini_api_key else '沒有'}")
try:
    p = llm.profile(0.7)
    print(f"聽眾 AI 用：{p.provider}／{p.model}\n")
except llm.LLMError as e:
    sys.exit(f"✗ {e}")

TRANSCRIPT = ("今天我要教的是光合作用。光合作用是植物利用光能，把二氧化碳和水變成葡萄糖，同時放出氧氣。"
              "它是在葉綠體裡進行的，分成光反應和暗反應兩個階段。")
ok = True

print("① 聽眾 AI 出第 1 題（淺）")
t = time.time()
try:
    q = AudienceListener().next_question(ListenerContext(1, 1, 1, 1, TRANSCRIPT, []))
    print(f"   ✓ {time.time() - t:.1f} 秒｜難度 {q.difficulty}｜{q.text!r}")
    print("② 聽眾 AI 出第 2 題（中，已答 1 題）")
    t = time.time()
    q2 = AudienceListener().next_question(ListenerContext(1, 1, 1, 1, TRANSCRIPT, [
        QAItem(q.difficulty, q.text, "因為葉綠素可以吸收光，提供能量。")]))
    print(f"   ✓ {time.time() - t:.1f} 秒｜難度 {q2.difficulty}｜{q2.text!r}")
except Exception as e:  # noqa: BLE001
    ok = False
    print(f"   ✗ {e}")

print("③ 逐字稿校正")
t = time.time()
raw = "今天我要教的是光和作用，它是在也綠體裡面進行的。"
try:
    fixed = LLMTranscriptCleaner().clean(raw, "光合作用講稿：光合作用在葉綠體進行，分成光反應與暗反應。")
    print(f"   ✓ {time.time() - t:.1f} 秒\n     原始：{raw}\n     校正：{fixed}")
except Exception as e:  # noqa: BLE001
    ok = False
    print(f"   ✗ {e}")

if "--audio" in sys.argv:
    audio = Path(sys.argv[sys.argv.index("--audio") + 1])
    print(f"④ STT（Whisper）：{audio.name}")
    t = time.time()
    try:
        print(f"   ✓ {time.time() - t:.1f} 秒｜{GroqSpeechToText().transcribe(audio)}")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"   ✗ {e}")
else:
    print("④ STT：略過（加 --audio 錄音檔 才會試；或直接在系統裡錄音測）")

print("\n結論：" + ("金鑰可以用，可以在 .env 打開真的聽眾 AI／STT／校正" if ok else "有失敗的項目，把上面的訊息貼給我"))
