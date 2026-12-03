"""真的呼叫一次評分 AI（Gemini），確認 .env 的 SCORING_GEMINI_API_KEY 能用。不讀寫資料庫。

會呼叫兩次 Gemini（用一小段文字教材產生評分依據 → 評一份短講義），約 20～60 秒，會用到一點免費額度。

用法：
  .\\.venv\\Scripts\\python.exe tools/try_scoring_ai.py
"""
import sys
import time

sys.path.insert(0, ".")
sys.stdout.reconfigure(encoding="utf-8")

from app.config import get_settings  # noqa: E402
from app.ports.evaluator import EvaluatorTemporaryError  # noqa: E402
from app.scoring_ai import core  # noqa: E402
from app.scoring_ai.llm import LLMError  # noqa: E402
from app.scoring_ai.schemas import Criterion, GenerateCriteriaRequest, HandoutEvaluationRequest  # noqa: E402

s = get_settings()
print(f"模型 {s.scoring_model}｜思考 {s.scoring_thinking}（評分依據 {s.scoring_thinking_criteria}）｜"
      f"金鑰 {'有' if s.scoring_gemini_api_key else '沒有（.env 的 SCORING_GEMINI_API_KEY）'}")
if not s.scoring_gemini_api_key:
    sys.exit(1)

MATERIAL = ("光合作用是植物利用光能，把二氧化碳和水轉變成葡萄糖並釋放氧氣的過程，發生在葉綠體。"
            "分成光反應（在類囊體膜，產生 ATP、NADPH 與氧氣）與碳反應（在基質，卡爾文循環固定二氧化碳）。"
            "影響速率的因素有光照強度、二氧化碳濃度與溫度。")


def run():
    t = time.monotonic()
    out = core.generate_criteria(GenerateCriteriaRequest(task_id=0, task_title="光合作用", description=None), [[
        {"kind": "text", "text": '<material id="0" type="pdf" title="光合作用講義">'},
        {"kind": "text", "text": MATERIAL}, {"kind": "text", "text": "</material>"}]])
    print()
    print(f"① 評分依據（{time.monotonic() - t:.1f} 秒）")
    for c in out.criteria:
        print(f"  第 {c.level_id} 層：{c.criteria_content[:60].replace(chr(10), ' ')}…")

    t = time.monotonic()
    crit = [Criterion(level_id=c.level_id, criteria_content=c.criteria_content)
            for c in out.criteria if c.level_id in (1, 2, 4)]
    ev = core.evaluate_handout(HandoutEvaluationRequest(
        handout_id=0, handout_title="我的講稿", criteria=crit,
        extracted_text="光合作用是植物用陽光把水和二氧化碳變成葡萄糖和氧氣，在葉綠體進行。"))
    print()
    print(f"② 講義評分（{time.monotonic() - t:.1f} 秒）")
    for i in ev.items:
        print(f"  第 {i.level_id} 層：{i.score} 分｜{i.comment[:60]}…")


try:
    run()
except EvaluatorTemporaryError as e:
    print()
    print(f"暫時失敗（金鑰沒問題，是 Gemini 那邊太忙或限流）：{e}")
    sys.exit("過幾分鐘再跑一次；系統裡遇到這種情況會自動重送。")
except LLMError as e:
    print()
    sys.exit(f"失敗：{e}")
print()
print("成功：評分 AI 可以使用")
