# Speak2Learn — 教師與學生資料流

**接手的人先看 [交接說明](交接說明.md)**（部署上線、評分提示詞、還沒定的事）。

需求來源見 [系統架構/](系統架構/README.md)（以 ER v2 為準），決議與待討論事項見 [docs/09](docs/09_待討論清單.md)。

## 目前進度（2026-11-27）

流程圖 v2 的功能都已完成；聽眾 AI、語音辨識（STT）、逐字稿校正、評分 AI 都已整合進本系統，並用**真的 AI** 從頭跑通；資料存在組內的 **Supabase**。

| 功能 | 狀態 |
|---|---|
| 教師：學習教材（YouTube 連結＋PDF；影片在系統內播放、失效時可更換連結；加入影片後評分 AI 在背景先讀） | ✅ |
| 教師：建立任務（選教材、指派學生、期限、淺／中／深題數）、發布後可編輯、學生學習狀態 | ✅ |
| 教師：Bloom 摘要＋逐字稿＋問答、人工評分（盲評）、AI／人工比較、CSV 匯出 | ✅ |
| 學生：觀看教材解鎖（影片實際看過 ≥80%）、上傳教學教材（多版本）與文字內容分數 | ✅ |
| 學生：講給 AI 聽（課堂畫面、分段錄音、逐字稿校正、要講到哪些內容的提示）、聽眾 AI 問答、結果（含逐字稿與問答） | ✅ |
| 管理者：帳號與權限、AI 服務監控、錯誤紀錄、AI 治理政策 | ✅ |
| 登入（帳號密碼、bcrypt）、亮暗切換、手機版 | ✅ |
| 真的 AI：Groq Whisper、Gemini（聽眾 AI、校正、評分）；收不到音的編造句與亂改的校正會擋掉 | ✅ |
| 資料庫：Supabase（不改結構，寫入有紀錄可還原） | ✅ |
| 多台電腦同時使用（需要 HTTPS 才能錄音） | ⏳ 未定（見 docs/09、07） |

還要做的事見 [docs/07](docs/07_待辦事項與里程碑.md)，已知問題見 [docs/10](docs/10_缺漏與已知問題.md)。

## 第一次執行

需要 Python 3.11 以上。在專案資料夾開啟 PowerShell：

```powershell
py -m venv .venv                     # 已建立過可略過（這台電腦打 python 會開商店，請用 py）
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

開啟 http://localhost:8000 ，在登入頁點測試身分（王老師、劉同學…），或輸入帳號密碼（測試帳號：王老師 `T001`；劉同學、徐同學、廖同學 `S001`～`S003`；**密碼是帳號的小寫**，例如 `T001`／`t001`。演示資料另有花同學、林同學、同同學 `S004`～`S006`）。
試用要上傳的檔案在 [示範教材/](示範教材/README.md)：「超簡單加法」（老師的講義 PDF、學生的簡報）。
API 文件在 http://localhost:8000/docs 。

**要用 Chrome 或 Edge 開，不要用 VS Code 的側邊預覽（Simple Browser）**：側邊預覽播不了 YouTube（影片一片黑），麥克風也可能不能用。

### 試用流程

1. 點「王老師」→「學習教材」貼上一個 YouTube 網址（按「檢查」→「加入」）、上傳一份 PDF
2. 「學習任務」→「建立任務」：選教材、勾選學生、設定題數 → 儲存並發布
3. 右上「登出」→ 點學生的測試身分 → 看完教材 → 上傳教學教材 → 開始講給 AI 聽（可用文字輸入代替錄音）→ 回答問題 → 看結果
4. 登出 → 點「王老師」 → 任務 → 點學生 → 人工評分 → 送出後看 AI／人工比較 → 匯出 CSV

- 麥克風只能在 `localhost` 或 HTTPS 下使用。
- 學習教材的影片是 YouTube，**看影片需要網路**（學生的電腦要能連到 YouTube）。
- 學生上傳舊格式 .ppt／.doc 的教學教材時，伺服器要裝 [LibreOffice](https://www.libreoffice.org/) 才抽得出文字給評分 AI（.pptx／.docx／.pdf 不需要）。
- 想重來：停止伺服器後刪除 `dev.db` 與 `storage/` 內的檔案。

## 啟動流程：模擬 vs 正式

| | 模擬流程（本機） | 正式流程（雲端） |
|---|---|---|
| 用途 | 開發、自己試用、報告演示 | 實驗、給老師和學生使用 |
| 登入 | 測試帳號（管理者 A001、教師 T001、學生 S001…，登入頁有測試身分按鈕） | 正式帳號（用管理者頁面 `/admin` 建立），**沒有**測試身分 |
| 語音辨識、聽眾 AI、評分 AI | 假的（mock），回傳範例內容 | 接組員的服務（`http`） |
| 資料庫 | 本機 SQLite（`dev.db` 或 `demo/demo.db`） | Supabase（PostgreSQL） |
| 網址 | http://localhost:8000 | 平台提供的 **HTTPS** 網址（沒有 HTTPS 學生不能錄音） |
| 需要 `.env` | 不用 | 一定要 |

### A. 模擬流程（不需要任何設定）

**A1. 一般開發**（資料會保留，下次啟動還在）

```powershell
git pull                                                          # 先取得另一台電腦的最新版
.\.venv\Scripts\python.exe -m pip install -r requirements.txt     # requirements 有改才需要
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload       # 改程式會自動重新載入
```

1. 開 http://localhost:8000
2. 點測試身分登入（王老師、劉同學…），照上面的「試用流程」操作
3. 結束時在終端機按 `Ctrl + C`

想從頭開始：停止伺服器 → 刪除 `dev.db` 與 `storage/` → 重新啟動（測試帳號會自動重建）。

**A2. 演示**（報告用；已經有 4 個任務、6 位學生在不同進度，**每次執行都清空重建**）

```powershell
.\.venv\Scripts\python.exe tools/demo_data.py
```

開 http://localhost:8000 ，點測試身分登入。資料在 `demo/`，不會動到 A1 的 `dev.db`。8000 被佔用時加 `--port 8001`。

> A1 和 A2 一次只能開一個。登入頁有 6 位學生的是演示，3 位的是一般開發。

### B. 正式流程（部署到雲端）

**開始前要準備好**（都還沒到位的話，先用模擬流程，見 [07](docs/07_待辦事項與里程碑.md)）

- [ ] Supabase 連線字串（資料庫負責人）
- [ ] 正式帳號已由管理者模組建立（[11 §6](docs/11_串接說明.md)）
- [ ] STT、聽眾 AI、評分 AI 的服務網址（[11 §3～§5](docs/11_串接說明.md)）
- [ ] 部署平台，且提供 HTTPS 網址

**B1. 連到 Supabase**（資料庫是同學建的：**不改架構**；可以寫入資料，但每一筆都會記錄，之後可以刪掉）

連線字串：Supabase 專案上方「Connect」→ **Session pooler**，開頭的 `postgresql://` 改成 `postgresql+psycopg://`。密碼只放在環境變數或 `.env`，不要進 Git。

```powershell
$env:S2L_PG_URL = "postgresql+psycopg://帳號:密碼@主機:5432/postgres"
.\.venv\Scripts\python.exe tools/pg_readonly_check.py      # ① 唯讀：比對資料表與欄位，完全不會寫入
# ② 對方同意後才做：在獨立的 s2l_test schema 跑全部測試（會建立／刪除 s2l_test）
$env:S2L_PG_ALLOW_WRITE = "yes"
.\.venv\Scripts\python.exe tools/run_pg_tests.py
```

- **用同學的資料庫啟動程式**：在 `.env` 寫 `DATABASE_URL=postgresql+psycopg://…`，照平常啟動即可。
  - 連到 SQLite 以外的資料庫時，**程式不會建表、不會改架構**；缺資料表會直接停止並列出缺哪些。
  - 本系統寫入的每一筆（新增、修改、刪除）都記在 `logs/db_journal.jsonl`。
  - 要把自己加的東西刪掉：`.\.venv\Scripts\python.exe tools/db_undo.py`（先預覽）→ 確認後加 `--apply`。也可以加 `--since 2026-11-24` 只還原某個時間之後的。
  - 紀錄只存在寫入的那台電腦；兩台都寫過就兩台各還原一次。

**B2. 在伺服器上取得程式並安裝**

```bash
git clone https://github.com/lastsecondsanctuary-stack/S2L.git
cd S2L
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt     # Linux 主機；Windows 改成 .\.venv\Scripts\python.exe
```

學生上傳舊格式 .ppt／.doc 的教學教材時，伺服器要裝 LibreOffice 才抽得出文字（.pptx／.docx／.pdf 不需要）。伺服器要能連到 YouTube（新增影片時檢查能否嵌入；連不上會略過檢查，不會擋）。

**B3. 建立 `.env`**：複製 `.env.example` 成 `.env`，至少改這些：

| 設定 | 正式環境的值 | 沒設會怎樣 |
|---|---|---|
| `APP_ENV` | `production` | 登入頁會出現測試身分 |
| `SECRET_KEY` | 隨機長字串（產生方式見下方） | 拒絕啟動 |
| `DATABASE_URL` | Supabase 連線字串（`postgresql+psycopg://…`） | 資料存在伺服器的 SQLite |
| `STT_MODE`、`LISTENER_MODE`、`EVALUATOR_MODE` | `http`，並填 `STT_URL`、`LISTENER_URL`、`EVALUATOR_URL` | 繼續用假的 AI |
| `PUBLIC_BASE_URL` | 正式的 HTTPS 網址 | 評分 AI 回傳不到結果 |
| `INTEGRATION_API_KEY` | 隨機長字串，同一把交給 AI 組 | 拒絕所有串接請求 |
| `TEST_LOGIN` | **不要設定** | — |

產生隨機字串：`python -c "import secrets;print(secrets.token_urlsafe(48))"`（兩把分別產生）。`.env` 只放在伺服器，**不要進 Git**。

**B4. 啟動**（正式環境不加 `--reload`）

```bash
.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

- 資料表不存在時會在啟動時自動建立；資料庫負責人已經建好的話就直接使用。
- 正式環境不會建立測試帳號，要用管理者模組建立的帳號登入。
- 上一次關機前沒評完的項目，啟動時會自動重新送給評分 AI。

**B5. 上線後實際走一次**：照 [07 的「上線前檢查表」](docs/07_待辦事項與里程碑.md) 逐項確認（登入頁沒有測試身分、老師與學生各走完一次流程、匯出 CSV、`logs/app.log` 沒有錯誤）。

### C. 半正式：本機只接一個真的模組（整合測試用）

保持模擬流程，在 `.env` 只改要測的那一個，例如只測評分 AI：

```
EVALUATOR_MODE=http
EVALUATOR_URL=http://對方的網址/evaluator
INTEGRATION_API_KEY=和對方約定的金鑰
PUBLIC_BASE_URL=對方連得到你的網址
```

其他維持 mock，測試帳號照常可用。測完把 `.env` 刪掉或改回 `mock`。各模組的格式見 [11 串接說明](docs/11_串接說明.md)。

## 多人同時使用（通道）

> 2026-12-02 起正式實驗改成部署上線（作業形式），通道只用在**部署前**讓別人試連這台電腦。

讓其他電腦或手機用 `https://` 網址連到這台電腦（瀏覽器只允許 https 或 localhost 使用麥克風）。用 Cloudflare 快速通道，免費、不用註冊。

**第一次：安裝 cloudflared**（裝完要關掉 PowerShell 重開一個）
```powershell
winget install --id Cloudflare.cloudflared
```

**每次使用**（兩個 PowerShell 視窗，都不能關）
```powershell
# 視窗 1：開系統（正式使用不加 --reload）
.\.venv\Scripts\python.exe -m uvicorn app.main:app
# 視窗 2：開通道，會印出一個 https://….trycloudflare.com 網址
cloudflared tunnel --url http://localhost:8000
```
把那個網址給受試者，用 Chrome 或 Edge 打開。受試者在登入頁按「建立學生帳號」自己建帳號（不用驗證）。

注意
- 開著系統的電腦**不能關機、不能睡眠**；網址每次重開通道都會變
- 出現 `status 429: Tunnelstore request failed`：同一個網路短時間內開太多次通道被 Cloudflare 暫時擋下。等 10～30 分鐘再試（期間不要一直重試），或換網路（手機熱點）。實驗當天提早開好、整場不要關
- 不用同一個網路，手機行動網路也連得到。知道網址的人都能進來並建立帳號，實驗結束就關掉通道（`Ctrl + C`）；要關閉自行建帳號：`.env` 設 `ALLOW_SIGNUP=false`
- 每批 3～4 人（免費 Gemini 每分鐘有呼叫上限）；每人一副耳機麥克風
- 正式實驗前 `.env` 設 `APP_ENV=production`，登入頁就不會出現測試身分（見 docs/07 檢查表）

## 換電腦

1. `git pull`，再 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`
2. 金鑰與資料庫密碼**不在 Git 裡**：從另一台電腦把 `自行搬動/` 資料夾（和 `其他檔案/`）自己搬過來（隨身碟或私人雲端），再把 `自行搬動/本系統.env` 複製到專案根目錄、改名為 `.env`。說明在 `自行搬動/README.txt`。

## 常用指令

`.\.venv\Scripts\python.exe` 是專案用的 Python，後面一定要接要做的事（只打它會進入 Python 互動模式 `>>>`，打 `exit()` 離開）。

### 該用哪個（2026-11-27）

| 用途 | 指令 | AI | 資料庫 |
|---|---|---|---|
| 測試畫面與流程（不花錢） | `.\.venv\Scripts\python.exe tools/demo_data.py` | mock（出題、辨識、評分都是假的） | `demo/`（每次重建） |
| 用真的 AI 演示 | `.\.venv\Scripts\python.exe tools/demo_data.py --real-ai` | 真的（會花額度；**至少提早 10 分鐘開**，等背景重新產生評分依據） | `demo/`（每次重建） |
| 實際使用（實驗） | `.\.venv\Scripts\python.exe -m uvicorn app.main:app` | 照 `.env`（目前四個都是真的） | `.env` 的 `DATABASE_URL`（沒設就是 `dev.db`） |
| 自動跑一次完整流程、量每一步時間 | `.\.venv\Scripts\python.exe tools/qa/run_real_ai.py` | 真的（會花額度） | `qa_runs/real_ai/`（不動 `dev.db`） |
| 改完程式、push 前 | `.\.venv\Scripts\python.exe -m pytest -q` | mock | 暫存（測完就刪） |

- **mock** 是系統內建的假 AI：不連 Gemini／Groq、不花額度，只依固定規則產生內容，讓流程走得完。
- 實際使用**不要加 `--reload`**（程式檔一改伺服器就重啟，學生操作會中斷）；開發時才加。正式實驗前照 [07](docs/07_待辦事項與里程碑.md) 的「本地端實驗前檢查表」（`APP_ENV=production`、`SECRET_KEY`、刪測試帳號）。
- 現在是 mock 還是真的 AI：用管理者 A001 開「AI 服務監控」，四張卡片顯示「真的 AI」或「mock（假資料）」。
- 真的 AI 出狀況（Gemini 太忙、額度）時，演示的備案是 `Ctrl + C` 停掉、改跑不加參數的 `tools/demo_data.py`。

### 所有指令

| 要做什麼 | 指令（`.\.venv\Scripts\python.exe` 後面接） | 資料存在哪 | 下次還在嗎 |
|---|---|---|---|
| 一般開發 | `-m uvicorn app.main:app --reload` | `dev.db`、`storage/`（或 `.env` 的 `DATABASE_URL`） | 在 |
| 演示（展示資料） | `tools/demo_data.py` | `demo/` | 不在，每次執行都清空重建 |
| 只建展示資料、不啟動 | `tools/demo_data.py --no-serve` | `demo/` | 同上 |
| 演示＋真的 AI | `tools/demo_data.py --real-ai`（讀 `.env` 的金鑰；啟動後約 5 分鐘在背景用真的 AI 重新產生評分依據，會花額度） | `demo/` | 同上 |
| 測試 | `-m pytest -q` | 暫存資料庫 | 測完就刪 |
| 給資料庫負責人的變更說明（Word）＋對照表（Excel） | `tools/db_report.py`（加 `--since 2026-11-27` 只列某天起；唯讀） | `docs/資料庫紀錄/` | 在 |
| 唯讀檢查 Supabase 的資料表 | 先設 `$env:S2L_PG_URL`，再 `tools/pg_readonly_check.py` | 不寫入 | — |
| 在 Supabase（PostgreSQL）上測試（**要資料庫負責人同意**） | 再設 `$env:S2L_PG_ALLOW_WRITE = "yes"`，執行 `tools/run_pg_tests.py` | Supabase 的 `s2l_test` schema | 每次重建 |
| 重做示範教材 | `tools/make_samples.py`（加 `--force` 全部重做） | `示範教材/` | 在 |
| 論文截圖 | `tools/screenshots.py`（深色版加 `--dark`） | `docs/screenshots/` | 在 |
| 實測腳本 | 見 `tools/qa/README.md` | `qa_runs/` | 在（可刪） |
| 安裝／更新套件 | `-m pip install -r requirements.txt` | — | — |

- 用 Chrome 或 Edge 開，不要用 VS Code 的側邊預覽（影片會一片黑）。
- 一般開發和演示都開在 http://localhost:8000，一次只能跑一個；換之前在終端機按 `Ctrl + C` 停掉。
- 分不出現在是哪個：登入頁有 6 位學生（多了花同學、林同學、同同學）的是演示模式；一般開發只有 3 位學生。
- 上面的資料都只在這台電腦，不會跟著 Git 同步。

## 測試

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 錯誤紀錄與工具

- 錯誤紀錄：`logs/app.log`（實驗當天出問題時看這裡）
- `tools/check_er.py dev.db`：程式資料表是否與 ER 一致、資料是否符合 ER 限制
- `tools/ddl.py`：產生 PostgreSQL（Supabase）建表語法（`docs/schema_postgresql.sql`），給資料庫負責人對照
- 給組員的串接方式：[docs/11_串接說明.md](docs/11_串接說明.md)

## 結構

```
app/
├─ models.py      資料表，完全對應 ER v2（表名、欄位名相同）
├─ domain.py      ER 的限定值（狀態、教材類型）與 Bloom 常數
├─ ports/         需要「別人」提供的介面：登入、STT、聽眾 AI、評分 AI、檔案儲存
├─ adapters/      上面介面的實作；目前都是 mock
├─ container.py   依 .env 選擇用哪個 adapter
├─ modules/       我負責的商業邏輯：materials、tasks、progress、handouts、teaching、reviews
├─ api/           REST API（teacher、student、files、account）
├─ pages.py       頁面路由（只輸出外框）
├─ templates/     頁面外框
└─ static/        CSS 與各頁面的 JS（資料一律透過 /api/v1 取得）
```

- 別人負責的部分換人、換做法 → 只新增一個 adapter，改 `container.py`
- UI 由別人重做 → 沿用同一套 API（/docs）即可，後端不用改
- 資料表改了 → 改 `models.py`；限定值改了 → 改 `domain.py`
