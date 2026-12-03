r"""展示用資料：一個指令建好完整情境，報告或展示時直接打開就有畫面。

用法（在專案資料夾）：
  .\.venv\Scripts\python.exe tools/demo_data.py            # 重建展示資料並啟動伺服器（http://localhost:8000）
  .\.venv\Scripts\python.exe tools/demo_data.py --no-serve # 只重建資料
  .\.venv\Scripts\python.exe tools/demo_data.py --port 8001
  .\.venv\Scripts\python.exe tools/demo_data.py --real-ai  # 資料一樣，但現場操作用真的 AI（讀 .env；會花額度）

資料放在 demo/（不進 Git），和開發用的 dev.db、storage/ 分開；每次執行都會清掉重建。

情境（王老師，6 位學生；登入頁按鈕為教師1、學生1～6）：
  - 「光合作用」已發布：每位學生停在不同進度（完成且老師已評、等老師評分、講解中、只看一半影片、還沒開始…）
  - 「植物的構造」已結束；「細胞呼吸」已發布、還沒人開始；「生態系」草稿
  - 「簡單加法」已發布、還沒人開始：只有一份 PDF（開啟就解鎖）、題數 1／1／1，快速測試「講給 AI 聽」用
  - 「超簡單加法」同上，講義更小（三個算式、一個規則、一個例子），學生講三、四句就夠
  - 「研究方法：信效度與模型預測績效評估」（正式教材，教材/）已發布：三部 YouTube＋講義／投影片 PDF；
    林同學已看完教材、可直接上傳教學教材並教學（影片共約 93 分鐘，現場看不完），其他人還沒開始
AI 的提問、評分、摘要是手寫的範例內容（模擬正式 AI 的輸出格式），不是真的 AI 產生。
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "示範教材"      # 留在專案裡的示範教材（只有超簡單加法）
# 其他主題（光合作用等）的檔案只給演示用：每次建演示資料時由 tools/make_samples.py 產生到 demo/samples（2026-12-02）
DEMO_TOPICS = ("簡單加法", "光合作用", "植物的構造", "細胞呼吸", "生態系")

# 各主題的 YouTube 影片（2026-11-22 決議：影片用 YouTube 連結）。名稱、網址、長度（秒）。
# 2026-11-22 確認過都可以嵌入播放；影片失效時換成別部，長度要跟著改（YouTube 影片右下角）。
DEMO_VIDEOS = {
    # 演示主線（花同學看影片）用短片：1:14，2 倍速約 30 秒看完，現場看得到解鎖。2026-11-27 由〈Love Song〉換掉（有版權的音樂影片嵌入常被擋）
    "光合作用": ("光合作用介紹", "https://www.youtube.com/watch?v=DcEc7Wzd_NI", 74),
    "植物的構造": ("植物的構造介紹", "https://www.youtube.com/watch?v=LQPR67ud3UI", 381),
    "細胞呼吸": ("細胞呼吸介紹", "https://www.youtube.com/watch?v=WOiVHK_URxg", 816),
    "生態系": ("生態系介紹", "https://www.youtube.com/watch?v=EYJw24Xm6h8", 1459),
}
DEMO = ROOT / "demo"

# 正式教材（教材/，2026-11-22 加入）：研究方法：信效度與模型預測績效評估。三部 YouTube 共約 93 分鐘＋講義／投影片 PDF
REAL = ROOT / "正式教材"
REAL_TITLE = "研究方法：信效度與模型預測績效評估"
REAL_VIDEOS = [  # (名稱, 網址, 長度秒)
    ("[研究方法]06-02 信度分析、Cronbach alpha, Fless/Cohen Kappa", "https://youtu.be/7NIzmM6vZzo", 2761),
    ("[研究方法]06-03 效度分析：內容效度、表面效度、專家效度、校標效度、同時效度、預測效度、收斂效度、區別效度",
     "https://youtu.be/3xZRc0D6cD0", 1054),
    ("[研究方法]06-04 模型預測績效評估：混淆矩陣、ROC曲線、AUC、正確率、精確率、召回率、F1-Score",
     "https://youtu.be/8C3p6Zpikao", 1759),
]
REAL_PDFS = [("研究方法_講義.pdf", f"{REAL_TITLE}_講義.pdf"), ("研究方法_投影片.pdf", f"{REAL_TITLE}_投影片.pdf")]

ENV = {
    "DATABASE_URL": f"sqlite:///{(DEMO / 'demo.db').as_posix()}",
    "STORAGE_DIR": str(DEMO / "storage"),
    "LOG_DIR": str(DEMO / "logs"),
    "MOCK_AI_DELAY_SEC": "2",
    "APP_ENV": "development",
    "S2L_ENV_FILE": "",                 # 不讀 .env：演示一律是模擬環境（本機 demo/ 資料庫、mock AI）
    "AUTH_MODE": "mock", "STT_MODE": "mock", "LISTENER_MODE": "mock", "EVALUATOR_MODE": "mock",
}

EXTRA_STUDENTS = [("S004", "花同學"), ("S005", "林同學"), ("S006", "同同學")]   # 與 app/seed.py 的 TEST_NAMES 一致

# ---------- 範例內容 ----------

QUESTIONS = [  # (難度, 題目)：聽眾 AI 只依學生講的內容提問
    (0, "你說植物會把二氧化碳和水變成葡萄糖，那需要什麼條件才能做到？"),
    (1, "你提到光反應和暗反應，這兩個階段之間有什麼關係？"),
    (2, "如果把植物整天放在黑暗的地方，你覺得會發生什麼事？為什麼？"),
]
PLANT_QUESTIONS = [
    (0, "你說根有根毛，根毛對植物有什麼幫助？"),
    (1, "水是怎麼從根跑到葉子的？中間經過哪裡？"),
]

RESEARCH_QUESTIONS = [   # 「研究方法」：題數 淺 2／中 2／深 1
    (0, "你提到信度，信度是在檢查問卷的什麼？"),
    (0, "Cronbach's alpha 大概要多少以上才算可以接受？"),
    (1, "信度和效度有什麼不一樣？可以舉一個例子說明嗎？"),
    (1, "混淆矩陣裡的精確率和召回率，分別在看什麼？"),
    (2, "如果一個模型正確率很高、召回率卻很低，你覺得可能是什麼原因？要怎麼判斷這個模型好不好？"),
]
RESEARCH_CRITERIA = {
    1: "能說出信度、效度的定義，以及 Cronbach's alpha、混淆矩陣、正確率、精確率、召回率等名詞。",
    2: "能用自己的話解釋信度與效度的差別，以及各種效度（內容、校標、收斂、區別）在檢查什麼。",
    3: "能把信效度分析或模型評估指標用在具體情境，例如判斷一份問卷的 alpha 值是否可接受。",
    4: "能分析不同指標之間的關係，例如精確率與召回率的取捨、正確率在資料不平衡時的限制。",
    5: "能判斷一份研究或一個模型的評估方式是否恰當，並說明理由。",
    6: "能自己設計檢驗信效度的流程，或提出評估模型的方案。",
}

ADD_CRITERIA = {   # 「簡單加法」（2026-11-27，快速測試用）；--real-ai 時會由真的評分 AI 依講義重新產生
    1: "能說出 1＋1＝2、2＋2＝4 等基本加法的結果，以及「＋」「＝」的讀法。",
    2: "能用「把東西合起來數」的生活例子解釋加法的意思。",
    3: "能算出講義沒有列出的題目，例如 5＋6，並說明怎麼算。",
    4: "能比較 2＋2 與 2×2 為什麼答案相同，而 3＋3 與 3×3 不同。",
    5: "能判斷別人的算式對不對（例如有人說 3＋3＝9），並說明理由。",
    6: "能自己設計一個生活中的加法題目，或想出新的方法檢查答案。",
}

TINY_CRITERIA = {   # 「超簡單加法」（2026-11-27）；--real-ai 時由真的評分 AI 依講義重新產生
    1: "能說出 1＋1＝2、2＋2＝4、3＋3＝6。",
    2: "能解釋「前後交換，答案不變」，例如 2＋3＝3＋2＝5。",
    3: "能用生活例子說明 1＋1＝2，例如左右手各 1 顆蘋果合起來是 2 顆。",
    4: "能說明為什麼交換前後答案不會變（合起來的東西一樣多）。",
    5: "能判斷別人的算式對不對並說明理由，例如有人說 2＋2＝5。",
    6: "能自己想一個新的生活加法例子。",
}

PLANT = {   # 「植物的構造」的講解與回答
    "segments": [
        "今天要教植物的構造。植物主要分成根、莖、葉，每個部位負責不同的工作。",
        "根負責吸收水分和礦物質，也把植物固定在土裡。根上有很多根毛，可以增加吸收的面積。",
        "莖負責運輸和支持。木質部把水從根往上送，韌皮部把葉子做好的養分送到全身。葉子主要進行光合作用。",
    ],
    "answers": [
        "根毛讓根的表面積變大，可以吸收更多水和礦物質。",
        "水從根毛進來，經過莖裡面的木質部往上送到葉子，葉子的蒸散作用也會幫忙把水往上拉。",
    ],
}
SUMMARY_PLANT = {
    1: "說出植物分成根、莖、葉，以及根毛、木質部、韌皮部等名稱。",
    2: "說明根吸收與固定、莖運輸與支持、葉進行光合作用的功能。",
    3: "回答「水如何從根到葉」時，能把木質部與蒸散作用連起來說明。",
    4: "比較木質部與韌皮部運送的物質與方向。",
    5: "沒有評論不同說法或判斷哪個說法比較好。",
    6: "沒有提出自己設計的例子或實驗。",
}

GOOD = {
    "segments": [
        "今天我要教的是光合作用。光合作用是植物利用光能，把二氧化碳和水轉換成葡萄糖，同時放出氧氣的過程。",
        "它是在葉綠體裡面進行的。葉綠體有葉綠素，可以吸收紅光和藍光，所以葉子看起來是綠色的。",
        "光合作用分成兩個階段：光反應在類囊體，需要光，會產生能量和氧氣；暗反應在基質，用光反應的能量把二氧化碳固定成葡萄糖。",
    ],
    "answers": [
        "需要光，還有葉綠素。光提供能量，葉綠素負責吸收光。",
        "光反應先把光能轉成 ATP 和 NADPH，暗反應再用這些能量把二氧化碳變成葡萄糖，所以暗反應要靠光反應。",
        "光反應會停止，沒有 ATP 和 NADPH，暗反應也做不下去，植物就沒辦法製造養分，時間久了會枯萎。",
    ],
}
OK = {
    "segments": [
        "光合作用就是植物用陽光製造食物的過程，原料是二氧化碳和水，產物是葡萄糖和氧氣。",
        "它在葉子裡的葉綠體進行，分成光反應跟暗反應。",
    ],
    "answers": [
        "要有陽光。",
        "光反應要光，暗反應不用光，所以晚上也可以做暗反應。",
        "植物會沒有養分，因為沒辦法做光合作用。",
    ],
}

CRITERIA = {
    1: "能正確說出光合作用的原料（二氧化碳、水）、產物（葡萄糖、氧氣）與進行位置（葉綠體）。",
    2: "能用自己的話解釋光能如何轉換成化學能，並說明葉綠素的作用。",
    3: "能用光合作用的概念解釋生活中的現象，例如植物照不到光會枯萎。",
    4: "能分析光反應與暗反應的關係，說明兩者如何互相依賴。",
    5: "能判斷關於光合作用的說法是否正確，例如「暗反應完全不需要光」，並說明理由。",
    6: "能提出自己的例子或實驗設計，例如設計比較不同光照下植物生長的實驗。",
}

EVAL_GOOD = {
    1: (2, "原料、產物、位置都說得完整正確。"),
    2: (2, "清楚說明光能轉換成化學能，也提到葉綠素吸收紅藍光。"),
    3: (2, "能推論植物長期照不到光會枯萎，並說明原因。"),
    4: (2, "正確說明暗反應需要光反應提供 ATP 與 NADPH。"),
    5: (1, "有說明暗反應依賴光反應，但沒有直接指出「暗反應完全不需要光」這個說法的問題。"),
    6: (0, "沒有提出自己的例子或實驗設計。"),
}
EVAL_OK = {
    1: (2, "原料、產物與位置都有提到。"),
    2: (1, "說明「用陽光製造食物」，但沒有解釋能量如何轉換。"),
    3: (1, "知道沒有光植物會缺養分，但推論過程較簡略。"),
    4: (0, "認為暗反應不用光、晚上也能進行，沒有說明兩階段的依賴關係。"),
    5: (0, "沒有判斷或評論任何說法。"),
    6: (0, "沒有提出自己的例子或實驗設計。"),
}
SUMMARY_GOOD = {
    1: "說明光合作用的原料是二氧化碳和水，產物是葡萄糖和氧氣，在葉綠體進行。",
    2: "解釋光能被葉綠素吸收後轉成化學能；提到葉綠素吸收紅光與藍光，所以葉子呈綠色。",
    3: "回答「整天放在黑暗中」時，推論光反應停止、無法製造養分，植物會逐漸枯萎。",
    4: "說明光反應產生 ATP 與 NADPH，暗反應使用這些能量固定二氧化碳。",
    5: "提到暗反應要靠光反應提供能量，未針對其他說法進行判斷。",
    6: "講解與問答中未出現自己設計的例子或實驗。",
}
SUMMARY_OK = {
    1: "提到原料是二氧化碳和水、產物是葡萄糖和氧氣，在葉綠體進行。",
    2: "以「植物用陽光製造食物」描述光合作用。",
    3: "回答沒有光時植物會缺乏養分。",
    4: "提到光反應需要光、暗反應不需要光，認為暗反應晚上也能進行。",
    5: "講解與問答中未出現對說法的判斷。",
    6: "講解與問答中未出現自己設計的例子或實驗。",
}
HANDOUT_EVAL = {
    "v1": {1: (1, "有寫出原料和產物，但沒有提到葉綠體。"), 2: (1, "只寫「用陽光做食物」，建議說明光能如何變成化學能。"),
           4: (0, "沒有提到光反應和暗反應，建議補充兩個階段的關係。")},
    "v2": {1: (2, "原料、產物、位置都完整。"), 2: (2, "清楚說明能量轉換與葉綠素的作用。"),
           4: (1, "有列出兩個階段，可以再說明暗反應為什麼需要光反應。")},
    "ok": {1: (2, "原料、產物、位置都有寫到。"), 2: (1, "可以再說明光能如何轉換成化學能。"),
           4: (0, "「暗反應晚上也能進行」的說法需要再確認，建議補充兩階段的關係。")},
}
REVIEW = {1: (2, "很完整"), 2: (2, ""), 3: (2, "推論合理"), 4: (2, ""), 5: (1, "可以再多比較不同說法"), 6: (1, "有一點自己的例子")}


def make_pptx(lines: list[str], topic: str = "光合作用") -> bytes:
    from pptx import Presentation
    prs = Presentation()
    for i, line in enumerate(lines):
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = topic if i == 0 else f"重點 {i}"
        s.placeholders[1].text = line
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------- 建立資料 ----------

def build():
    import logging

    from fastapi.testclient import TestClient

    from app import container
    from app.db import SessionLocal, utcnow
    from app.domain import Role, UserStatus
    from app.main import app
    from app.models import Material, Task, User
    from app.seed import add_user
    from app.modules.integration import service as integration
    from app.modules.progress import service as progress
    from app.ports.listener import Question

    class DemoListener:
        def next_question(self, ctx):
            n, total = len(ctx.qa), ctx.shallow_count + ctx.medium_count + ctx.deep_count
            if any(k in ctx.transcript for k in ("信度", "效度", "alpha", "混淆矩陣", "召回")):   # 依講解內容挑題目
                qs = RESEARCH_QUESTIONS
            else:
                qs = PLANT_QUESTIONS if "根" in ctx.transcript else QUESTIONS
            return Question(*qs[n]) if n < min(total, len(qs)) else None

    class SilentEvaluator:   # 評分結果由下面手動寫入
        def build_task_criteria(self, _): pass
        def evaluate_handout(self, _): pass
        def evaluate_session(self, _): pass

    logging.getLogger("httpx").setLevel(logging.WARNING)
    container.listener = lambda: DemoListener()
    container.evaluator = lambda: SilentEvaluator()
    # 展示資料直接標記觀看區段（正式使用時伺服器會限制回報速度，防止偽造）
    progress.trim_to_budget = lambda old, new, budget: progress.merge_intervals(old + new)

    with TestClient(app) as client:
        with SessionLocal() as db:
            for account, name in EXTRA_STUDENTS:
                add_user(db, account, name, Role.STUDENT)
            db.commit()
            users = {u.account.lower(): u.user_id for u in db.query(User)}   # key 用小寫：users["t001"]

        def as_(account):
            client.cookies.set("mock_user", str(users[account]))
            return client

        def ok(r, code=(200, 201)):
            assert r.status_code in code, r.text
            return r.json()

        def scores(table):
            return [{"level_id": lv, "score": s, "comment": c} for lv, (s, c) in table.items()]

        def texts(table):
            return [{"level_id": lv, "text": t} for lv, t in table.items()]

        # 老師：學習教材（每個主題一部 YouTube 影片＋一份 PDF 講義，見 示範教材/README.md）
        t = as_("t001")

        def material(topic, filename):
            base = SAMPLES if (SAMPLES / topic).is_dir() else DEMO / "samples"
            path = base / topic / "老師上傳_學習教材" / filename
            return ok(t.post("/api/v1/teacher/materials", files={"file": (filename, path.read_bytes())}))

        def youtube(topic):
            title, url, sec = DEMO_VIDEOS[topic]
            return ok(t.post("/api/v1/teacher/materials/youtube", json={"url": url, "title": title, "duration_sec": sec}))

        video, pdf = youtube("光合作用"), material("光合作用", "光合作用講義.pdf")
        vid, did = video["material_id"], pdf["material_id"]
        VIDEO_SEC = video["duration_sec"]
        p_video, p_doc = youtube("植物的構造"), material("植物的構造", "植物的構造講義.pdf")
        c_video, c_doc = youtube("細胞呼吸"), material("細胞呼吸", "細胞呼吸講義.pdf")
        e_video, e_pdf = youtube("生態系"), material("生態系", "生態系講義.pdf")
        add_pdf = material("簡單加法", "簡單加法講義.pdf")
        tiny_pdf = material("超簡單加法", "超簡單加法講義.pdf")

        now = datetime.now(timezone.utc)
        all_students = [users[a] for a in ("s001", "s002", "s003", "s004", "s005", "s006")]

        def task(title, desc, mats, students, days=7, counts=(1, 1, 1), publish=True, criteria=CRITERIA):
            body = {"title": title, "description": desc,
                    "start_at": (now - timedelta(days=1)).isoformat(), "end_at": (now + timedelta(days=days)).isoformat(),
                    "shallow_count": counts[0], "medium_count": counts[1], "deep_count": counts[2],
                    "material_ids": mats, "student_ids": students}
            tid = ok(as_("t001").post("/api/v1/teacher/tasks", json=body))["task_id"]
            if publish:
                ok(as_("t001").post(f"/api/v1/teacher/tasks/{tid}/publish"))
                with SessionLocal() as db:
                    integration.save_criteria(db, tid, [{"level_id": lv, "content": c} for lv, c in criteria.items()])
            return tid

        photo = task("光合作用", "先看影片與講義，準備好你的講稿，再把光合作用教給聽眾 AI。聽眾 AI 什麼都不懂，請用自己的話講清楚。",
                     [vid, did], all_students)
        plant = task("植物的構造", "認識根、莖、葉的構造與功能。", [p_video["material_id"], p_doc["material_id"]],
                     [users["s001"], users["s002"]], days=1, counts=(1, 1, 0))
        task("細胞呼吸", "比較細胞呼吸與光合作用。", [c_video["material_id"], c_doc["material_id"]], all_students, days=14)
        # 「簡單加法」（2026-11-27）：快速測試「講給 AI 聽」用。只有一份 PDF（開啟就解鎖），全部學生，題數 1／1／1，還沒有人開始
        task("簡單加法", "這次要教：加法的意思和「＋」「＝」的念法、1＋1 到 5＋5、交換律、加 0 不變、連加，以及加法和乘法容易搞混的地方。", [add_pdf["material_id"]], all_students,
             days=30, criteria=ADD_CRITERIA)
        task("超簡單加法", "這次要教：1＋1＝2、2＋2＝4、3＋3＝6；前後交換答案不變（2＋3＝3＋2）；舉一個生活例子說明 1＋1＝2。", [tiny_pdf["material_id"]],
             all_students, days=30, criteria=TINY_CRITERIA)
        task("生態系", "食物鏈與能量流動。", [e_video["material_id"], e_pdf["material_id"]], [], publish=False)

        # 正式教材「研究方法」：三部 YouTube＋講義／投影片 PDF，全部學生，題數 2／2／1
        r_videos = [ok(t.post("/api/v1/teacher/materials/youtube", json={"url": u, "title": n, "duration_sec": s}))
                    for n, u, s in REAL_VIDEOS]
        r_pdfs = [ok(t.post("/api/v1/teacher/materials", files={"file": (name, (REAL / src).read_bytes(), "application/pdf")}))
                  for name, src in REAL_PDFS]
        research = task(REAL_TITLE, "看完三部影片與講義後，把信度、效度與模型評估教給聽眾 AI。",
                        [m["material_id"] for m in r_videos + r_pdfs], all_students, days=14, counts=(2, 2, 1),
                        criteria=RESEARCH_CRITERIA)

        def watch(account, tid, upto, mid=None):
            ok(as_(account).post(f"/api/v1/student/tasks/{tid}/materials/{mid or vid}/video",
                                 json={"intervals": [[0, upto]], "position": upto}))

        def open_doc(account, tid, mid=None):
            # 開啟或下載 PDF 就算完成
            as_(account).get(f"/api/v1/materials/{mid or did}/file", params={"task_id": tid, "download": 1})

        def upload(account, tid, name, lines, topic="光合作用"):
            return ok(as_(account).post(f"/api/v1/student/tasks/{tid}/handouts", files={"file": (
                name, make_pptx(lines, topic), "application/vnd.openxmlformats-officedocument.presentationml.presentation")}))

        def eval_handout(hid, table):
            with SessionLocal() as db:
                integration.save_handout_evaluation(db, hid, scores(table))

        def teach(account, tid, content, answers=None, finish_eval=None, summary=None):
            c = as_(account)
            sid = ok(c.post(f"/api/v1/student/tasks/{tid}/sessions"))["session_id"]
            for seg in content["segments"]:
                ok(c.post(f"/api/v1/student/sessions/{sid}/segments", data={"text": seg}))
            if answers is None:
                return sid
            ok(c.post(f"/api/v1/student/sessions/{sid}/qa/start"))
            for a in answers:
                ok(c.post(f"/api/v1/student/sessions/{sid}/qa/answer", data={"text": a}))
            if finish_eval:
                with SessionLocal() as db:
                    integration.save_session_evaluation(db, sid, scores(finish_eval))
                    integration.save_session_summaries(db, sid, texts(summary))
            return sid

        def ready(account, tid):
            watch(account, tid, VIDEO_SEC)
            open_doc(account, tid)

        # 學生1（劉同學）：講稿改過一版，完成教學，老師已評分
        ready("s001", photo)
        h1 = upload("s001", photo, "光合作用講稿.pptx", ["植物用陽光做食物", "原料：二氧化碳、水", "產物：葡萄糖、氧氣"])
        eval_handout(h1["handout_id"], HANDOUT_EVAL["v1"])
        h2 = upload("s001", photo, "光合作用講稿.pptx", GOOD["segments"])
        eval_handout(h2["handout_id"], HANDOUT_EVAL["v2"])
        sid = teach("s001", photo, GOOD, GOOD["answers"], EVAL_GOOD, SUMMARY_GOOD)
        ok(as_("t001").post(f"/api/v1/teacher/sessions/{sid}/review", json={"items": [
            {"level_id": lv, "score": s, "comment": c or None} for lv, (s, c) in REVIEW.items()]}))

        # 學生2（徐同學）：教完，等老師評分（2026-12-02 起每個任務只能教一次）
        ready("s002", photo)
        h = upload("s002", photo, "我的講稿.pptx", OK["segments"])
        eval_handout(h["handout_id"], HANDOUT_EVAL["ok"])
        teach("s002", photo, OK, OK["answers"], EVAL_OK, SUMMARY_OK)

        # 學生6（同同學）：完成教學，等老師評分
        ready("s006", photo)
        h = upload("s006", photo, "光合作用.pptx", GOOD["segments"])
        eval_handout(h["handout_id"], HANDOUT_EVAL["v2"])
        teach("s006", photo, GOOD, GOOD["answers"], EVAL_GOOD, SUMMARY_GOOD)

        # 學生3（廖同學）：講解到一半；講稿評分中
        ready("s003", photo)
        upload("s003", photo, "講稿.pptx", OK["segments"])
        teach("s003", photo, OK)

        # 學生4（花同學）：影片看了 45%；學生5（林同學）：還沒開始
        watch("s004", photo, VIDEO_SEC * 0.45)

        # 「研究方法」：林同學已看完全部教材（三部共約 93 分鐘，現場看不完），可以直接上傳教學教材、開始教學；其他人還沒開始
        for m in r_videos:
            watch("s005", research, m["duration_sec"], m["material_id"])
        for m in r_pdfs:
            open_doc("s005", research, m["material_id"])

        # 「植物的構造」：學生1做完，學生2沒做完，期限已過
        watch("s001", plant, p_video["duration_sec"], p_video["material_id"])
        open_doc("s001", plant, p_doc["material_id"])
        h = upload("s001", plant, "植物構造.pptx", ["根吸收水分", "莖運輸養分", "葉進行光合作用"], "植物的構造")
        eval_handout(h["handout_id"], HANDOUT_EVAL["v2"])
        teach("s001", plant, PLANT, PLANT["answers"], EVAL_OK, SUMMARY_PLANT)
        with SessionLocal() as db:
            pt = db.get(Task, plant)
            pt.start_at, pt.end_at = utcnow() - timedelta(days=10), utcnow() - timedelta(days=3)
            db.commit()
        client.cookies.clear()

        with SessionLocal() as db:
            print("展示資料建立完成：", ", ".join(f"{t.task_title}（{t.task_status}）" for t in db.query(Task)))
            print(f"學習教材 {db.query(Material).count()} 份，帳號 {len(users)} 個")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-serve", action="store_true")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--real-ai", action="store_true",
                    help="操作時用真的 AI（讀 .env 的金鑰與模式；資料庫仍是 demo/）。會花額度")
    args = ap.parse_args()

    if DEMO.exists():
        shutil.rmtree(DEMO)
    DEMO.mkdir()
    sys.path.insert(0, str(ROOT / "tools"))
    import make_samples
    make_samples.ensure(DEMO / "samples", DEMO_TOPICS)      # 演示用的講義 PDF（不進 Git）
    os.environ.update(ENV)
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    build()
    if args.no_serve:
        print("啟動：用同樣的設定執行 tools/demo_data.py（不加 --no-serve）")
        return
    # 建資料用 mock（直接切換身分）；給人操作時用正式的本機登入（帳號密碼＋測試身分）
    env = {**os.environ, **ENV, "AUTH_MODE": "local"}
    if args.real_ai:
        env = real_ai_env(env)
    print(f"\n開啟 http://localhost:{args.port}  （登入頁點「測試身分」，或輸入帳號 T001／S001…，密碼是帳號小寫 t001／s001…；按 Ctrl+C 結束）\n")
    subprocess.call([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(args.port)], env=env)


def real_ai_env(env: dict) -> dict:
    """--real-ai（2026-11-27）：操作時改用真的 AI。

    - 讀 .env 的金鑰與 *_MODE（不設 S2L_ENV_FILE＝讀 .env）；資料庫、檔案、紀錄仍用 demo/（環境變數優先於 .env，
      就算 .env 指到 Supabase 也不會寫過去）。
    - 展示資料的評分依據是 mock 寫的範例，真的評分 AI 拿來評分會怪，所以清掉已發布任務的評分依據：
      伺服器啟動時會在背景用真的 AI 重新讀影片、產生評分依據（研究方法三部影片約 3～5 分鐘）。
    - 已經評好的展示紀錄（花同學等人的分數、摘要）仍是範例內容，只有現場新做的才是真的 AI。
    """
    env = {k: v for k, v in env.items()
           if k not in ("S2L_ENV_FILE", "STT_MODE", "LISTENER_MODE", "EVALUATOR_MODE", "TRANSCRIPT_CLEAN_MODE", "MOCK_AI_DELAY_SEC")}
    from app.db import SessionLocal
    from app.models import TaskCriteria
    with SessionLocal() as db:
        n = db.query(TaskCriteria).delete()
        db.commit()
    print(f"\n真的 AI 模式：已清掉 {n} 筆範例評分依據；伺服器啟動後會在背景用真的 AI 重新產生（約 3～5 分鐘，會花額度）。")
    print("用管理者 A001 的「AI 服務監控」確認四個 AI 都是「真的 AI」；老師的任務頁看得到評分依據是否產生好了。")
    print("現場要用的影片在老師的「學習教材」頁看得到「AI 已讀完」後再開始比較保險。")
    return env


if __name__ == "__main__":
    main()
