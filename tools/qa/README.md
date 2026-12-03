# 手動測試腳本（QA）

自動測試（`pytest`）以外，用真的伺服器、真的瀏覽器跑的檢查。改了流程或畫面後可以再跑一次。結果與暫存資料在 `qa_runs/`（不進 Git）。

| 腳本 | 測什麼 | 時間 |
|---|---|---|
| `run_http.py` | `*_MODE=http`：用 `fake_ai.py` 假裝 STT、聽眾 AI、評分 AI，透過網路走完整流程；外部服務掛掉時的處理 | 約 30 秒 |
| `run_abuse.py` | 異常操作 77 項：錯誤檔案、空檔、表單亂填、越權、同時重複送出、偽造觀看進度、期限後操作 | 約 30 秒 |
| `run_real.py` | 用真實教材（`正式教材/` 的「研究方法：信效度」：3 部 YouTube＋講義／投影片 PDF＋73 張 PPT）從老師到學生走完整流程；真瀏覽器播放 YouTube | 約 1 分鐘 |
| `run_real_ai.py` | **真的 AI**（讀 `.env` 的金鑰與模式，資料庫仍用 `qa_runs/real_ai/` 的 SQLite）：評分依據 → 教學教材評分 → 語音講解（Windows 內建中文語音合成）→ STT＋校正 → 聽眾 AI 出 3 題 → 評分與摘要。量每一步花多久，報告在 `qa_runs/real_ai/report.md`。會用到 AI 額度；`--no-video` 只用 PDF | 約 3 分鐘 |
| `run_ui.py` | headless Edge：影片可拖曳但跳過的部分不算、16 倍速被擋、惡意標題（XSS）、深色模式＋360px／1440px 版面、JS 錯誤 | 約 2 分鐘 |

- 瀏覽器測試（`run_ui`、`run_real`）**一支一支跑**，不要同時跑。出現「無畫面 Edge 沒有啟動」或 `ws_url` 錯誤時，通常是上次測試留下的無畫面 Edge 沒關（佔住同一個資料夾）：用工作管理員結束命令列含 `S2L\qa_runs` 的 msedge，或重開機

```powershell
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe tools/qa/run_abuse.py
```
