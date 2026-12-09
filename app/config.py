import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # 讀哪個設定檔：預設 .env。自動測試與演示設 S2L_ENV_FILE=""，完全不讀 .env（不會用到真的資料庫、AI 或金鑰）
    model_config = SettingsConfigDict(env_file=os.environ.get("S2L_ENV_FILE", ".env") or None, extra="ignore")

    app_env: str = "development"            # development | production
    database_url: str = "sqlite:///./dev.db"
    # 啟動時自動建表。沒設定時：只有 SQLite 會建；連到別人的資料庫（Supabase 等）不建，不會改到架構
    db_create_tables: bool | None = None
    # 寫入紀錄（新增／修改／刪除了哪些資料，可用 tools/db_undo.py 還原）。沒設定時：非 SQLite 自動開，存在 logs/db_journal.jsonl
    db_journal: bool | None = None

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def create_tables(self) -> bool:
        return self.is_sqlite if self.db_create_tables is None else self.db_create_tables

    @property
    def journal_path(self) -> Path | None:
        on = (not self.is_sqlite) if self.db_journal is None else self.db_journal
        return self.log_dir / "db_journal.jsonl" if on else None
    storage_dir: Path = Path("storage")
    # 檔案存哪裡：local（只存 STORAGE_DIR）或 supabase（存 Supabase Storage，STORAGE_DIR 當快取；Render 免費方案用，2026-12-08）
    storage_mode: str = "local"
    supabase_url: str = ""                  # 例如 https://xxxx.supabase.co
    supabase_service_key: str = ""          # Supabase 的 service_role 金鑰（只放環境變數，不進 Git）
    # 路徑開頭是這些名稱的檔案存進同名 bucket（資料庫負責人已建好的私有 bucket：handouts、materials）
    supabase_buckets: str = "handouts,materials"
    supabase_bucket: str = "materials"      # 其他檔案（settings/ 等）放這個 bucket 的 _system/ 底下

    # 可替換的外部模組（見 app/container.py）
    auth_mode: str = "local"                # local：本機帳號密碼登入；mock：只有測試身分（自動測試用）；http：外部登入服務
    stt_mode: str = "mock"
    # 逐字稿校正：mock（示範，依教學教材修正聽錯的詞）、llm（語言模型）、off（不校正）（09 的 15-22）
    transcript_clean_mode: str = "mock"
    # 聽眾 AI 同學的程式（app/listener_ai/）：LISTENER_MODE=audience_ai、STT_MODE=groq、TRANSCRIPT_CLEAN_MODE=llm 時使用
    groq_api_key: str = ""                  # Groq：Whisper 語音轉文字（也可當聽眾 AI 的模型）
    listener_gemini_api_key: str = ""       # Gemini：聽眾 AI、逐字稿校正
    listener_llm_provider: str = "gemini"   # gemini 或 groq（沒有那把金鑰時自動換另一個）
    listener_model: str = ""                # 空白＝用預設模型（gemini-3.5-flash-lite／llama-3.3-70b-versatile）
    listener_timeout_sec: float = 60.0
    stt_model: str = "whisper-large-v3"
    stt_prompt: str = "以下是一位學生用繁體中文進行的教學講解。"
    listener_mode: str = "mock"
    evaluator_mode: str = "mock"
    # 評分 AI 同學的程式（app/scoring_ai/）：EVALUATOR_MODE=scoring_ai 時使用（值取自同學 .env 的 GEMINI_API_KEY、BLOOM_*）
    scoring_gemini_api_key: str = ""
    scoring_model: str = "gemini-3.5-flash-lite"
    scoring_thinking: str = "high"             # 講義、教學評分的思考深度（low／medium／high）
    scoring_thinking_criteria: str = "low"     # 產生評分依據只需讀懂教材，high 會明顯變慢甚至逾時
    scoring_max_tokens: int = 32000            # 輸出上限（思考內容也會占用）
    scoring_max_attempts: int = 2              # AI 輸出缺層級或格式不符時的嘗試次數
    scoring_temperature: float = 0.0           # 評分要穩定：同一份資料多次評分盡量一致
    scoring_timeout_sec: float = 180.0         # 讀長影片時可能要一兩分鐘
    scoring_http_attempts: int = 3             # Gemini 回 503（太忙）／429 時，幾秒內自動再試的總次數
    # 讀影片的解析度（low／medium／high；空白＝Gemini 預設）。2026-11-26 實測：17.5 分鐘影片＋講義 PDF 用預設一直回 503，
    # 用 low 14 秒完成、內容照樣讀得懂；任務影片合計 93 分鐘時 low 也不行
    scoring_media_resolution: str = "low"

    # *_MODE=http 時呼叫的網址（格式見 docs/11）
    auth_verify_url: str = ""        # 驗證目前使用者：轉送 Cookie／Authorization，回傳使用者資料
    login_url: str = ""              # 正式登入頁；未登入時導向這裡（附 ?next=）
    stt_url: str = ""
    listener_url: str = ""
    evaluator_url: str = ""          # 評分 AI 的根網址，底下有 /task-criteria 等三個路徑
    http_timeout_sec: float = 30.0
    # 本系統對外的網址：通知評分 AI 時附上資料與回傳結果的完整網址
    public_base_url: str = "http://localhost:8000"
    # 其他模組呼叫 /api/v1/integration 用的金鑰（標頭 X-API-Key）；我呼叫對方時也帶同一把
    integration_api_key: str = ""

    # 本機登入（AUTH_MODE=local）：簽 cookie 用的金鑰，正式環境一定要換成隨機長字串
    secret_key: str = "dev-only-change-me"
    # 登入頁的「測試身分」（點一下直接進入）。沒設定時：開發環境開、正式環境關
    test_login: bool | None = None
    # 登入頁「建立帳號」：受試者自己建立學生帳號，不用驗證（2026-11-29 決定；受試者由我們控制）。實驗結束可設 false 關掉
    allow_signup: bool = True

    @property
    def test_login_enabled(self) -> bool:
        if self.auth_mode == "mock":
            return True
        if self.auth_mode != "local":
            return False
        return (not self.is_production) if self.test_login is None else self.test_login

    # 每個任務可以「講給 AI 聽」幾次：0＝不限（2026-12-09 Meeting 改回不限；2026-12-02 Meeting 曾改成只教一次＝1）
    # 因1209改回不限次數，故將此程式保留但不使用：目前沒有程式讀這個設定（檢查的地方在 teaching/service.py、api/student.py，已註解）
    teach_limit: int = 0

    # 學習教材完成條件
    video_complete_ratio: float = 0.8
    max_playback_rate: float = 2.0

    # 學習教材的影片是 YouTube 連結：新增時伺服器用 oEmbed 檢查能否嵌入播放（連不上 YouTube 時自動略過）
    youtube_check: bool = True

    # 上傳上限（技術上限，防止伺服器被塞爆；不是產品規則）
    max_document_mb: int = 100              # 學生的教學教材
    max_material_pdf_mb: int = 50           # 老師的學習教材 PDF：和評分 AI（Gemini）直接讀 PDF 的上限一致
    max_audio_mb: int = 200

    mock_ai_delay_sec: float = 2.0
    soffice_path: str | None = None

    # AI 評分超過這個時間還沒結果 → 畫面提示「評分時間過久」，老師可重新送出
    ai_timeout_min: int = 10
    # 評分 AI 暫時失敗（太頻繁 429、服務忙 503、連不上）時，隔多久自動再送（秒，逗號分隔；次數＝個數）
    ai_retry_delays: str = "60,180,600"
    # 教學中（講解／問答）超過這個時間沒有新的動作 → 老師端顯示「可能已中斷」
    idle_minutes: int = 60
    log_dir: Path = Path("logs")

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
