# Meeting 相關

每次會議一份 PDF，最新的在最上面。會議要問的事來自 [docs/09 待討論清單](../docs/09_待討論清單.md)；有結論後記到 09 的「決議摘要」，並從待討論刪除。

| 會議 | 檔案 | 內容 |
|---|---|---|
| 2026-12-02 | [2026-12-02_會議流程.pdf](2026-12-02_會議流程.pdf)（原始檔 `.html`） | **實際開會用**（不用簡報，只分享畫面演示）：30 分鐘流程、完成的 8 件事、演示 9 步與口說稿（正式環境、用文字代替語音）、**要決定的 6 件事**（誰當評分老師、教材難度、講稿、AI 付費／分批、題數、實驗日期，各附原因與決議欄）、已知限制與下一步 |
| 2026-12-02 | [2026-12-02_會議資料.pptx](2026-12-02_會議資料.pptx)、[PDF](2026-12-02_會議資料.pdf) | 10 頁：系統已可用於正式實驗；11/24 後完成的 8 件事、實測耗時、已決定的 5 件事（教兩次不提示、教材在當伺服器的電腦上傳等）、**要決定的 2 題**（15-27 正式教材難度、15-28 教學教材要不要直接發，留「決議」欄）、正式實驗流程草案、已知限制、下一步（也要確認實驗日期、哪台當伺服器）。原本準備給 11/30（沒有開會），12/02 更新。產生方式：暫存區的 pptxgenjs 腳本，PDF 由 PowerPoint 匯出 |
| 2026-11-24 | [2026-11-24_創意提案.pdf](2026-11-24_創意提案.pdf) | 1 頁：已有設計背後的理由，加上 4 個創意提案（AI 學到了什麼、Bloom 學習輪廓、一句反思、AI 與老師意見不同），每個附依據、草圖、工作量 |
| 2026-11-24 | [2026-11-24_會議資料.pdf](2026-11-24_會議資料.pdf) | 2 頁：進度、已經決定的事、大家需要知道的事、今天要討論的 9 題（留「決議」欄手寫）、演示 5 步 |
| 2026-11-19 | [2026-11-19_會議重點整理.pdf](2026-11-19_會議重點整理.pdf) | 3 頁精簡版：要講的重點、演示流程、要問的 13 個問題 |
| 2026-11-19 | [2026-11-19_組內會議報告稿.pdf](2026-11-19_組內會議報告稿.pdf) | 逐字講稿（做了什麼、發現的問題、建議與待討論）、演示步驟、可能被問的問題 |

- 11/24 的 PDF 原始檔是 `2026-11-24_會議資料.html`：改完用 Edge 開、列印成 PDF（A4、邊界「無」、勾選「背景圖形」）。
- 11/24 原本的逐字講稿、3 頁重點整理、YouTube 優缺點比較已合併進上面那份；舊檔在 git 紀錄（commit `5e441f5` 以前）。

## 指令流程

以下都在專案資料夾的 PowerShell 執行（`cd "C:\Users\User\Desktop\Tony\開發\S2L"`）。用 **Chrome 或 Edge** 開網頁（不要用 IP、不要用 VS Code 側邊預覽）。

**每次開始前**
```powershell
git pull
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```
之前開著的伺服器先在它的視窗按 `Ctrl + C` 關掉（8000 埠一次只能一個）。

### A. 測試（演示、排練）：假 AI，不花錢、不動 Supabase

```powershell
.\.venv\Scripts\python.exe tools/demo_data.py              # 重建展示資料並開在 http://localhost:8000
.\.venv\Scripts\python.exe tools/demo_data.py --real-ai    # 同一份展示資料，但用真的 AI（會花額度，至少提早 10 分鐘開）
```
- 資料在 `demo/`，每次執行都清空重建；排練完 `Ctrl + C` 再執行一次就重設
- 登入頁點名字（王老師、劉同學…）就能登入；手動帳號密碼 T001／t001、S001／s001…（管理者 A001／a001）
- 最快測一次「講給 AI 聽」：用「超簡單加法」任務（只有一份 PDF，開啟就解鎖），講法在 `示範教材/README.md`
- 演示 5 步見 [docs/07](../docs/07_待辦事項與里程碑.md) 第四節；備案：用 [docs/12](../docs/12_系統畫面說明.md) 的截圖講
- `--real-ai` 出狀況（Gemini 太忙）時：`Ctrl + C`，改跑不加參數的版本

### B. 正式環境：真的 AI、資料存 Supabase、其他人用網址連進來（部署到 Render 之前用這台當伺服器）

開兩個 PowerShell 視窗，**兩個都不能關**，電腦插電、不能睡眠。

```powershell
# 視窗 1：開系統（不要加 --reload）
.\.venv\Scripts\python.exe -m uvicorn app.main:app

# 視窗 2：開通道，會印出 https://….trycloudflare.com 網址
& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --url http://localhost:8000
```
1. 用管理者（A001）開「AI 服務監控」，四個 AI 都是「真的 AI」
2. 老師在**這台電腦**上傳學習教材（上傳的檔案只存在上傳的那台）→ 建任務、發布 → 任務頁右上勾「**新帳號自動加入**」
3. 把通道網址給受試者：登入頁按「建立學生帳號」自己建，就會自動出現在任務裡（作業形式，不分批）
4. 每位用完按右上角「登出」
5. 結束：**先關視窗 2（通道）**，再關視窗 1；跑 `.\.venv\Scripts\python.exe tools/timing_report.py` 看耗時，ERROR 要 0

- 出現 `status 429: Tunnelstore request failed`：同一個網路短時間內開太多次通道，等 10～30 分鐘（不要一直重試）或改連手機熱點；**實驗當天提早開好、整場不要關**（網址每次重開都會變）
- 第一次用這台電腦開通道要先裝：`winget install --id Cloudflare.cloudflared`（裝完重開 PowerShell）
- 正式實驗前照 [docs/07](../docs/07_待辦事項與里程碑.md) 的「上線前檢查表」：`APP_ENV=production`、`SECRET_KEY`、改掉 A001、T001 的密碼
- 只在本機用、不讓別人連：只開視窗 1，開 `http://localhost:8000`

### C. 自動跑（改了程式之後、正式前確認）

```powershell
.\.venv\Scripts\python.exe -m pytest -q                    # 單元測試 92 項，約 30 秒（假 AI、暫存資料庫）
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe tools/qa/run_http.py            # 串接 14 項
.\.venv\Scripts\python.exe tools/qa/run_abuse.py           # 異常操作 77 項
.\.venv\Scripts\python.exe tools/qa/run_real.py            # 正式教材完整流程 35 項（要網路）
.\.venv\Scripts\python.exe tools/qa/run_ui.py              # 真的瀏覽器 10 項（會重建 demo/，展示伺服器要先關）
.\.venv\Scripts\python.exe tools/qa/run_real_ai.py         # 真的 AI 從頭跑一次並計時（會花額度；報告在 qa_runs/real_ai/report.md）
```
- 一支一支跑，不要同時跑；每支最後印出「x/y 通過」
- `run_real_ai.py` 讀 `.env` 的金鑰，但資料庫用自己的暫存 SQLite，**不會寫進 Supabase**；換正式教材後跑一次，看每一步要等多久
- 各腳本說明見 [tools/qa/README.md](../tools/qa/README.md)
