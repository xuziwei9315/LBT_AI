from typing import Protocol


class EvaluatorTemporaryError(Exception):
    """暫時性失敗（太頻繁、服務忙、連不上、逾時）：系統會隔一段時間自動再送（app/modules/recovery.py）。
    其他例外視為資料或設定問題，不自動重試，只寫入錯誤紀錄並在老師畫面顯示。"""


class EvaluatorAI(Protocol):
    """評分 AI（AI 組負責）。

    我這端只在適當時機「通知」評分 AI，結果由評分 AI 寫進 ER 的評量相關資料表：
      - build_task_criteria   → task_criteria（任務發布時）
      - evaluate_handout      → handout_evaluations、handout_eval_items（學生上傳教學教材後）
      - evaluate_session      → teaching_evaluations、evaluation_items、evaluation_summaries，
                                並把 teaching_sessions.session_status 改為「已評分」→「已摘要」（問答結束後）
    這些函式在背景執行；我這端用輪詢資料表得知是否完成。
    """

    def build_task_criteria(self, task_id: int) -> None: ...

    def evaluate_handout(self, handout_id: int) -> None: ...

    def evaluate_session(self, session_id: int) -> None: ...
