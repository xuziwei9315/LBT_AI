"""產生「示範教材」：每個主題都有老師上傳的學習教材與學生上傳的教學教材，給手動測試與演示用。

執行：.\\.venv\\Scripts\\python.exe tools/make_samples.py          （只補缺少的檔案）
      .\\.venv\\Scripts\\python.exe tools/make_samples.py --force  （全部重做）

- 學習教材（老師）：PDF 講義。影片改用 YouTube 連結（2026-11-22 決議），連結列在 示範教材/README.md 與 tools/demo_data.py
- 教學教材（學生）：Word／PPT（python-docx／python-pptx），部分主題多一份 PDF
- PDF 用 headless Edge 列印 HTML
- 輸出到 示範教材/<主題>/老師上傳_學習教材、學生上傳_教學教材
- 2026-12-02：示範教材資料夾只留「超簡單加法」（IN_REPO）；其他主題只給演示資料用，由 tools/demo_data.py 呼叫 ensure() 產生到 demo/samples/（不進 Git）
"""
import argparse
import asyncio
import base64
import html
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import websockets
from docx import Document
from pptx import Presentation

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "示範教材"
IN_REPO = ("超簡單加法",)        # 留在 示範教材/ 的主題
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
TEACHER, STUDENT = "老師上傳_學習教材", "學生上傳_教學教材"

# 每個主題：影片投影片、老師講義（格式各不同，四種上傳格式都測得到）、學生講稿與簡報
TOPICS = {
    # 2026-11-27：比「簡單加法」更小。評分依據是照講義產生的，講義越短，學生要講的越少（約 3、4 句）
    "超簡單加法": {
        "color": "#0891b2",
        "sub": "測試用的超簡單教材 · 只有三個算式、一個規則、一個例子",
        "teacher_doc": ("pdf", "超簡單加法講義", [
            ("一、三個算式", "1 ＋ 1 ＝ 2\n2 ＋ 2 ＝ 4\n3 ＋ 3 ＝ 6"),
            ("二、一個規則", "前後交換，答案不變：2 ＋ 3 ＝ 3 ＋ 2 ＝ 5。"),
            ("三、一個例子", "左手 1 顆蘋果、右手 1 顆蘋果，合起來是 2 顆，所以 1 ＋ 1 ＝ 2。"),
        ]),
        "student": [
            ("三個算式", "1＋1＝2、2＋2＝4、3＋3＝6。"),
            ("交換", "前後交換答案一樣，2＋3 和 3＋2 都是 5。"),
            ("例子", "左手 1 顆蘋果、右手 1 顆，合起來 2 顆，所以 1＋1＝2。"),
        ],
    },
    # 2026-11-27：最簡單的主題，給「講給 AI 聽」快速測試用。只有一份 PDF（沒有影片，開啟就解鎖），內容只有基本加法
    "簡單加法": {
        "color": "#4f46e5",
        "sub": "測試用的簡單教材 · 只有一份講義，開啟就完成",
        "teacher_doc": ("pdf", "簡單加法講義", [
            ("一、加法是什麼", "加法是把兩堆東西合在一起，算總共有幾個。「＋」念作「加」，「＝」念作「等於」。\n例如：左手 1 顆蘋果、右手 1 顆蘋果，合起來是 2 顆，所以 1 ＋ 1 ＝ 2。"),
            ("二、從 1＋1 開始", "1 ＋ 1 ＝ 2\n2 ＋ 2 ＝ 4\n3 ＋ 3 ＝ 6\n4 ＋ 4 ＝ 8\n5 ＋ 5 ＝ 10\n兩個一樣的數相加，答案是那個數的兩倍。"),
            ("三、加法的規則", "交換律：前後交換，答案不變，例如 2 ＋ 3 ＝ 3 ＋ 2 ＝ 5。\n加 0 不變：任何數加 0 還是自己，例如 4 ＋ 0 ＝ 4。\n連加：1 ＋ 1 ＋ 1 ＝ 3，先把前兩個合起來，再加下一個。"),
            ("四、常見錯誤", "把＋看成×：2 ＋ 2 ＝ 4 剛好和 2 × 2 一樣，但 3 ＋ 3 ＝ 6、3 × 3 ＝ 9 就不一樣。\n數數時漏數或多數：可以用手指或畫圈圈檢查。"),
            ("五、想一想", "1 ＋ 1 為什麼等於 2？用生活中的例子說明。\n已經知道 5 ＋ 5 ＝ 10，那 5 ＋ 6 等於多少？為什麼？"),
        ]),
        "student": [
            ("加法是什麼", "加法就是把東西合起來數。1 顆糖加 1 顆糖，總共 2 顆，所以 1＋1＝2。"),
            ("兩個一樣的數相加", "2＋2＝4、3＋3＝6、4＋4＝8，答案都是那個數的兩倍。"),
            ("兩個規則", "前後交換答案一樣，2＋3 和 3＋2 都是 5。任何數加 0 都不變，例如 4＋0＝4。"),
        ],
    },
    "光合作用": {
        "color": "#2e7d4f",
        "teacher_doc": ("pdf", "光合作用講義", [
            ("一、定義", "光合作用是植物、藻類等生物利用光能，把二氧化碳和水轉換成葡萄糖，並釋放氧氣的過程。它是地球上大多數生物能量的來源。\n反應式：6CO₂ ＋ 6H₂O →（光、葉綠素）→ C₆H₁₂O₆ ＋ 6O₂"),
            ("二、進行的位置", "光合作用在葉綠體中進行。葉綠體含有葉綠素，能吸收紅光與藍光、反射綠光，所以葉子看起來是綠色的。"),
            ("三、兩個階段", "光反應在類囊體進行，需要光，產生 ATP、NADPH 與氧氣（氧氣來自水的分解）。\n暗反應（卡爾文循環）在基質進行，利用光反應的能量把二氧化碳固定成葡萄糖。"),
            ("四、影響速率的因素", "光照強度、二氧化碳濃度、溫度。光越強、二氧化碳越多，速率越快，但到一定程度後不再增加；溫度太高或太低都會降低酵素活性。"),
            ("五、想一想", "1. 為什麼說光合作用是「能量轉換」？\n2. 植物放在完全黑暗的地方會怎樣？\n3. 光合作用和呼吸作用有什麼關係？"),
        ]),
        "student": [
            ("我知道的光合作用", "光合作用就像植物自己在「做飯」：陽光是爐火，二氧化碳和水是食材，做出來的是葡萄糖，順便放出氧氣。"),
            ("原料和產物", "二氧化碳從葉子的氣孔進來，水從根吸收上來。產物是葡萄糖和氧氣。反應式是 6CO₂ ＋ 6H₂O → C₆H₁₂O₆ ＋ 6O₂。"),
            ("在哪裡、分兩步", "在葉綠體裡進行。第一步光反應在類囊體，把光能變成化學能，水被分解放出氧氣；第二步暗反應在基質，用這些能量把二氧化碳變成葡萄糖。"),
            ("為什麼重要", "我們吸的氧氣、吃的食物，源頭幾乎都是光合作用。例如窗邊的盆栽長得比房間角落的好，就是因為光線比較充足。"),
        ],
    },
    "細胞呼吸": {
        "color": "#c2410c",
        "teacher_doc": ("pdf", "細胞呼吸講義", [
            ("細胞呼吸", "國中自然 · 學習投影片"),
            ("定義", "細胞分解葡萄糖等養分，釋放能量的過程\n能量用來運動、生長、維持體溫"),
            ("有氧呼吸", "需要氧氣，在粒線體進行\nC₆H₁₂O₆ + 6O₂ → 6CO₂ + 6H₂O + 大量能量"),
            ("無氧呼吸（發酵）", "沒有氧氣時進行，能量較少\n酵母菌：產生酒精與二氧化碳（做麵包、釀酒）\n劇烈運動的肌肉：產生乳酸（肌肉痠痛）"),
            ("與光合作用的關係", "光合作用的產物（葡萄糖、氧氣）是呼吸作用的原料\n呼吸作用的產物（二氧化碳、水）是光合作用的原料"),
            ("想一想", "植物晚上會進行光合作用嗎？會進行呼吸作用嗎？\n為什麼運動後呼吸會變快？"),
        ]),
        "student": [
            ("細胞呼吸是什麼", "細胞呼吸不是「用鼻子呼吸」，而是細胞把葡萄糖拆開、拿出裡面的能量。就像汽車燒汽油才能跑，我們的細胞要「燒」葡萄糖才有力氣。"),
            ("有氧和無氧", "有氧氣時在粒線體進行，產生很多能量，最後變成二氧化碳和水。沒有氧氣時能量比較少，酵母菌會產生酒精和二氧化碳，所以麵包會膨脹；我們跑太快時肌肉會產生乳酸，所以會痠。"),
            ("和光合作用剛好相反", "光合作用把二氧化碳和水做成葡萄糖，把能量存起來；細胞呼吸把葡萄糖分解回二氧化碳和水，把能量放出來。植物白天兩個都做，晚上只做呼吸作用。"),
        ],
    },
    "植物的構造": {
        "color": "#15803d",
        "teacher_doc": ("pdf", "植物的構造講義", [
            ("一、根", "根負責吸收水分和礦物質，並把植物固定在土壤中。根尖附近有許多根毛，可以大幅增加吸收的表面積。有些植物的根還能儲存養分，例如蘿蔔、地瓜。"),
            ("二、莖", "莖負責支持植物，並在根和葉之間運輸物質。維管束中的木質部把水和礦物質由下往上運送；韌皮部把葉子製造的養分運送到全身。"),
            ("三、葉", "葉是進行光合作用的主要器官。葉的表皮上有氣孔，由兩個保衛細胞控制開關，讓二氧化碳進入、氧氣和水蒸氣離開。水從氣孔散失的過程稱為蒸散作用，可以幫助水分往上運送。"),
            ("四、想一想", "1. 把芹菜插在紅色墨水裡，哪個部位會先變紅？為什麼？\n2. 大熱天中午，氣孔可能會關閉，這對植物有什麼好處和壞處？"),
        ]),
        "student": [
            ("植物也有分工", "植物和人一樣有不同器官，各自負責不同工作：根負責吸收和固定，莖負責運輸和支持，葉負責製造養分。"),
            ("根和莖", "根毛讓根能吸更多水。水從根進來後，經過莖裡的木質部往上送到葉子；葉子做好的養分，再經過韌皮部送到其他地方。就像水管和送貨的路分開走。"),
            ("葉和氣孔", "葉子表面有很多小洞叫氣孔，保衛細胞會控制它打開或關上。打開時二氧化碳可以進來做光合作用，但水也會跑出去，這叫蒸散作用。"),
        ],
        "student_pdf": True,     # 這個主題的學生講稿多給一份 PDF（教學教材三種格式都測得到）
    },
    "生態系": {
        "color": "#0e7490",
        "teacher_doc": ("pdf", "生態系講義", [
            ("一、生態系的組成", "生態系包含一個區域內所有的生物，以及它們周圍的非生物環境（陽光、水、空氣、土壤、溫度）。生物依取得養分的方式分成生產者、消費者與分解者。"),
            ("二、生產者、消費者、分解者", "生產者：能自己製造養分，例如綠色植物、藻類。\n消費者：直接或間接以生產者為食，例如兔子、老鷹。\n分解者：分解生物的遺體和排遺，例如細菌、真菌。"),
            ("三、食物鏈與食物網", "「誰被誰吃」的關係稱為食物鏈，例如：草 → 蚱蜢 → 青蛙 → 蛇。一個生態系中有許多食物鏈互相交錯，形成食物網。食物網越複雜，生態系通常越穩定。"),
            ("四、能量流動與物質循環", "能量來自太陽，沿著食物鏈單向流動，每往上一個階層大約只剩下 10%，所以高階消費者的數量通常較少。物質（如碳、水）則在生物與環境之間不斷循環。"),
            ("五、想一想", "1. 如果蛇全部消失，青蛙和蚱蜢的數量會怎麼變？\n2. 為什麼說能量是「流動」，物質是「循環」？"),
        ]),
        "student": [
            ("生態系是什麼", "生態系就是一個地方的所有生物，加上陽光、水、土壤這些環境，互相影響形成的整體。例如一座池塘就是一個生態系。"),
            ("三種角色", "植物是生產者，自己做養分；吃植物或吃動物的是消費者；細菌和真菌是分解者，把死掉的生物分解回土壤，讓植物可以再利用。"),
            ("能量和物質", "能量從太陽來，順著食物鏈一層一層傳，每一層大概只剩十分之一，所以老鷹比兔子少很多。物質不會用完，會一直循環，例如二氧化碳被植物吸收，再被動物呼出來。"),
        ],
    },
}

PDF_CSS = """body{font-family:"Microsoft JhengHei",sans-serif;margin:48px 56px;color:#1d2330;line-height:1.8}
h1{color:%(c)s;font-size:28px;margin:0 0 4px}.sub{color:#667;margin:0 0 24px}
h2{font-size:19px;border-left:5px solid %(c)s;padding-left:10px;margin-top:28px}p{white-space:pre-line}"""



def pdf_html(title: str, sub: str, sections, color: str) -> str:
    body = "".join(f"<h2>{html.escape(h)}</h2><p>{html.escape(t)}</p>" for h, t in sections)
    return (f'<!doctype html><html><head><meta charset="utf-8"><style>{PDF_CSS % {"c": color}}</style></head>'
            f'<body><h1>{html.escape(title)}</h1><p class="sub">{html.escape(sub)}</p>{body}</body></html>')


def write_docx(path: Path, title: str, sections) -> None:
    d = Document()
    d.add_heading(title, 0)
    for h, t in sections:
        d.add_heading(h, 1)
        for line in t.split("\n"):
            d.add_paragraph(line)
    d.save(path)


def write_pptx(path: Path, slides) -> None:
    p = Presentation()
    for i, (title, body) in enumerate(slides):
        s = p.slides.add_slide(p.slide_layouts[0 if i == 0 else 1])
        s.shapes.title.text = title
        s.placeholders[1].text = body
    p.save(path)


class Edge:
    def __init__(self):
        self.profile = tempfile.mkdtemp(prefix="s2l-edge-")
        self.port = 9351

    async def __aenter__(self):
        self.proc = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--disable-extensions",
                                      f"--remote-debugging-port={self.port}", "--no-first-run",
                                      f"--user-data-dir={self.profile}", "about:blank"])
        for _ in range(100):
            try:
                url = next(t["webSocketDebuggerUrl"] for t in httpx.get(f"http://127.0.0.1:{self.port}/json/list").json()
                           if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        self.ws = await websockets.connect(url, max_size=300_000_000)
        self.n = 0
        await self.call("Page.enable")
        return self

    async def __aexit__(self, *exc):
        await self.ws.close()
        self.proc.terminate()

    async def call(self, method, timeout=30, **params):
        self.n += 1
        my = self.n
        await self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), timeout))
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg["result"]

    async def pdf(self, page_html: str, path: Path) -> None:
        await self.call("Page.navigate", url="data:text/html;charset=utf-8;base64," + base64.b64encode(page_html.encode()).decode())
        await asyncio.sleep(1.2)
        r = await self.call("Page.printToPDF", printBackground=True, paperWidth=8.27, paperHeight=11.69,
                            marginTop=0, marginBottom=0, marginLeft=0, marginRight=0)
        path.write_bytes(base64.b64decode(r["data"]))


async def build(force: bool, out: Path = OUT, topics=IN_REPO) -> None:
    need = lambda p: force or not p.exists()  # noqa: E731
    async with Edge() as edge:
        for topic in topics:
            spec = TOPICS[topic]
            t_dir, s_dir = out / topic / TEACHER, out / topic / STUDENT
            t_dir.mkdir(parents=True, exist_ok=True)
            s_dir.mkdir(parents=True, exist_ok=True)
            color = spec["color"]

            kind, title, content = spec["teacher_doc"]
            doc = t_dir / f"{title}.{ {'pdf': 'pdf', 'word': 'docx', 'ppt': 'pptx'}[kind] }"
            if need(doc):
                if kind == "pdf":
                    await edge.pdf(pdf_html(title, spec.get("sub", f"國中自然 · {topic} · 看完影片後閱讀"), content, color), doc)
                elif kind == "word":
                    write_docx(doc, title, content)
                else:
                    write_pptx(doc, content)

            script = s_dir / f"{topic}講稿.docx"
            if need(script) and not (out == OUT and topic == "超簡單加法"):   # 2026-12-02 刪掉，只留簡報
                write_docx(script, f"{topic}：我的教學講稿", spec["student"])
            deck = s_dir / f"{topic}簡報.pptx"
            if need(deck):
                write_pptx(deck, [(topic, "我的教學簡報")] + spec["student"])
            if spec.get("student_pdf"):
                pdf = s_dir / f"{topic}講稿.pdf"
                if need(pdf):
                    await edge.pdf(pdf_html(f"{topic}：我的教學講稿", "學生自製", spec["student"], color), pdf)
            print(f"{topic}：完成")


def ensure(out: Path, topics) -> None:
    """演示資料用：缺少的主題檔案產生到 out（例如 demo/samples），已經有的不重做。"""
    if all((out / t / TEACHER).is_dir() for t in topics):
        return
    asyncio.run(build(False, out, topics))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="全部重做（預設只補缺少的檔案）")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(build(args.force))
