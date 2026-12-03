"""耗時報告：從 logs/app.log 算出實測時每一步花多久（不用自己按碼表）。

用法（測完再跑，伺服器開著或關掉都可以）：
    .\\.venv\\Scripts\\python.exe tools/timing_report.py              # 今天
    .\\.venv\\Scripts\\python.exe tools/timing_report.py --since "2026-11-29 17:00"
    .\\.venv\\Scripts\\python.exe tools/timing_report.py --out docs/實測耗時.md

算法
- 學生等畫面的時間（講解一段、出題、回答）：伺服器收到請求到回應的時間（main.py 的 [app.timing]）。
  不含網路傳輸與瀏覽器錄音上傳的時間，用通道連線時實際感受會再多一點。
- 背景的 AI 工作（評分依據、教學教材評分、教學評分、讀影片）：開始與完成兩筆紀錄的時間差。
  教學教材評分以「上傳」當開始；同時有好幾個人上傳時可能對錯，僅供參考。
"""
import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),(\d{3}) (\w+) \[([\w.]+)\] (.*)$")

REQUESTS = [   # (路徑規則, 名稱)
    (r"/sessions/\d+/segments$", "講解一段（語音辨識＋校正；文字講解也算在這）"),
    (r"/sessions/\d+/qa/start$", "按「講解完畢」→ 出第 1 題"),
    (r"/sessions/\d+/qa/answer$", "回答一題 → 出下一題（最後一題：判斷結束）"),
    (r"/sessions/\d+/qa/next$", "重新出題（上次出題失敗）"),
    (r"/tasks/\d+/handouts$", "學生上傳教學教材"),
    (r"/teacher/materials$", "老師上傳 PDF"),
    (r"/teacher/materials/youtube$", "老師新增 YouTube"),
    (r"/teacher/tasks/\d+/publish$", "老師發布任務"),
    (r"/teacher/sessions/\d+/review$", "老師送出評分"),
    (r"/auth/(login|signup)$", "登入／建立帳號"),
]
BACKGROUND = [  # (名稱, 開始規則, 完成規則)；兩邊用同一個編號配對
    ("產生評分依據（發布後，背景）", r"\[app\.timing\] POST /api/v1/teacher/tasks/(\d+)/publish 200", r"已產生任務 (\d+) 的評分依據"),
    ("評分 AI 讀影片（新增影片後，背景）", r"新增 YouTube 學習教材 (\d+)", r"已讀完教材 (\d+)"),
    ("教學評分（問答結束 → 看到分數）", r"送交評分 AI：session (\d+)", r"完成教學評分：session (\d+)"),
]
HANDOUT = ("教學教材評分（上傳 → 看到分數）", r"\[app\.timing\] POST /api/v1/student/tasks/\d+/handouts 201",
           r"完成教學教材評分：handout \d+")


def read_lines(since: datetime, log_dir: Path):
    files = sorted(log_dir.glob("app.log*"), key=lambda p: p.stat().st_mtime)
    for f in files:
        for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = LINE.match(raw)
            if not m:
                continue
            t = datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S").replace(microsecond=int(m[2]) * 1000)
            if t >= since:
                yield t, m[3], m[4], f"[{m[4]}] {m[5]}", m[5]


def stats(xs):
    xs = sorted(xs)
    return f"{len(xs)} 次｜平均 {sum(xs) / len(xs):.1f} 秒｜最快 {xs[0]:.1f}｜最慢 {xs[-1]:.1f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="從這個時間開始（例如 2026-11-29 17:00）；沒給就是今天")
    ap.add_argument("--out", help="另外存成 Markdown 檔")
    ap.add_argument("--log-dir", default=str(LOG_DIR), help="紀錄資料夾（預設 logs/）")
    a = ap.parse_args()
    since = datetime.strptime(a.since, "%Y-%m-%d %H:%M") if a.since else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

    req: dict[str, list[float]] = {}
    bg: dict[str, list[float]] = {}
    started: dict[tuple[str, str], datetime] = {}
    handout_start: list[datetime] = []
    errors = 0
    for t, level, name, tagged, msg in read_lines(since, Path(a.log_dir)):
        if level == "ERROR":
            errors += 1
        if name == "app.timing":
            method, path, status, sec = msg.split()
            for pat, label in REQUESTS:
                if re.search(pat, path) and status.startswith("2"):
                    req.setdefault(label, []).append(float(sec))
                    break
        for label, s_pat, e_pat in BACKGROUND:
            if (m := re.search(s_pat, tagged)):
                started[(label, m[1])] = t
            elif (m := re.search(e_pat, tagged)) and (label, m[1]) in started:
                bg.setdefault(label, []).append((t - started.pop((label, m[1]))).total_seconds())
        if re.search(HANDOUT[1], tagged):
            handout_start.append(t)
        elif re.search(HANDOUT[2], tagged) and handout_start:
            bg.setdefault(HANDOUT[0], []).append((t - handout_start.pop(0)).total_seconds())

    out = [f"# 實測耗時（{since:%Y-%m-%d %H:%M} 起）", "", "## 學生／老師按下去等多久", ""]
    out += [f"- {label}：{stats(req[label])}" for _, label in REQUESTS if label in req] or ["- （沒有紀錄）"]
    out += ["", "## 背景 AI 工作", ""]
    out += [f"- {label}：{stats(bg[label])}" for label in [b[0] for b in BACKGROUND] + [HANDOUT[0]] if label in bg] or ["- （沒有紀錄）"]
    pending = [f"{label} #{i}" for (label, i) in started]
    if pending:
        out += ["", "還沒完成（或完成紀錄在 --since 之前／之後）：" + "、".join(pending)]
    out += ["", f"這段時間的 ERROR：{errors} 筆" + ("（到 logs/app.log 搜尋 ERROR）" if errors else "")]
    text = "\n".join(out)
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
        print(f"\n已存到 {a.out}")


if __name__ == "__main__":
    main()
