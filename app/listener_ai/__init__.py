"""聽眾 AI＋STT＋逐字稿校正（整合聽眾 AI 同學的 audience_ai，2026-11-25）。

依 09 的 15-7「放進同一支程式」：只取用它的 AI 部分，畫面與資料庫用本系統。
- prompts.py：提示詞（原樣搬過來）
- llm.py：呼叫 Groq／Gemini（OpenAI 相容的 chat/completions；改用 httpx 與本系統設定）
- core.py：聽眾 AI 的出題邏輯（build_level_plan、generate_question 等，邏輯與原程式相同）
- stt.py：Groq Whisper 語音轉文字
- cleaner.py：逐字稿校正（本系統新增，09 的 15-22）
接到本系統介面的轉接在 app/adapters/listener_ai.py。
"""
