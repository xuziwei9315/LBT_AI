"""修訂版布魯姆認知歷程向度（Bloom 評分規準）

這是系統中唯一的一份 Bloom 規則，刻意寫死在程式碼，不存進資料庫，
任何角色（包含管理者與 AI）都無法透過系統修改。要變更內容只能改這個檔案並重新部署。

資料使用 frozen dataclass + tuple，程式執行中也無法被改動。

出處：類別定義與名稱譯自 Krathwohl (2002), Table 3；
      次類別定義依 Anderson & Krathwohl (2001)；
      舉例改自葉連祺、林淑萍 (2003)。
"""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Subcategory:
    code: str        # 例："2.3"
    name: str        # 中文名稱
    name_en: str     # 英文名稱
    definition: str
    example: str


@dataclass(frozen=True)
class Level:
    order: int       # 1–6，由低階到高階
    key: str         # 程式用代號
    name: str
    name_en: str
    definition: str
    definition_en: str
    subcategories: tuple


BLOOM_LEVELS = (
    Level(1, "remember", "記憶", "Remember",
          "從長期記憶中提取相關知識",
          "Retrieving relevant knowledge from long-term memory.",
          (
              Subcategory("1.1", "再認", "Recognizing",
                          "在長期記憶中找出與所呈現材料一致的知識",
                          "從下列選項中，指出哪天是中秋節"),
              Subcategory("1.2", "回憶", "Recalling",
                          "從長期記憶中提取相關知識",
                          "說出哪天是中秋節"),
          )),
    Level(2, "understand", "理解", "Understand",
          "確定教學訊息的意義，包括口語、書面與圖像形式的溝通",
          "Determining the meaning of instructional messages, including oral, written, and graphic communication.",
          (
              Subcategory("2.1", "詮釋", "Interpreting",
                          "把一種表徵形式（如數字）轉換成另一種（如文字）",
                          "畫出日蝕的成因"),
              Subcategory("2.2", "舉例", "Exemplifying",
                          "找出某概念或原則的具體例子",
                          "舉出端午節的重要活動"),
              Subcategory("2.3", "分類", "Classifying",
                          "判定某事物屬於某一類別（如概念或原則）",
                          "請問中秋節是屬於那一國的節慶"),
              Subcategory("2.4", "摘要", "Summarizing",
                          "抽取出一般性主題或要點",
                          "摘要提出「正氣歌」的文章大意"),
              Subcategory("2.5", "推論", "Inferring",
                          "從所呈現的資訊中得出合乎邏輯的結論",
                          "依資料推斷端午節也是中國傳統節慶"),
              Subcategory("2.6", "比較", "Comparing",
                          "找出兩個觀念、物件等之間的對應關係",
                          "比較中秋節和端午節的異同"),
              Subcategory("2.7", "解釋", "Explaining",
                          "建構一個系統的因果模式",
                          "解釋颳風形成的原因"),
          )),
    Level(3, "apply", "應用", "Apply",
          "在特定情境中執行或使用某一程序",
          "Carrying out or using a procedure in a given situation.",
          (
              Subcategory("3.1", "執行", "Executing",
                          "將程序應用於熟悉的任務",
                          "解一元二次方程式"),
              Subcategory("3.2", "實行", "Implementing",
                          "將程序應用於不熟悉的任務",
                          "應用至雜貨站購物的經驗於超市購物"),
          )),
    Level(4, "analyze", "分析", "Analyze",
          "將材料分解為組成部分，並找出各部分彼此之間、以及與整體結構或目的之間的關係",
          "Breaking material into its constituent parts and detecting how the parts relate to one another "
          "and to an overall structure or purpose.",
          (
              Subcategory("4.1", "區辨", "Differentiating",
                          "區分材料中相關與不相關、重要與不重要的部分",
                          "分辨直角三角形和正三角形的不同"),
              Subcategory("4.2", "組織", "Organizing",
                          "判斷各元素如何在一個結構中配合或發揮作用",
                          "整理有關屈原的傳說，說明屈原的為人"),
              Subcategory("4.3", "歸因", "Attributing",
                          "判斷材料背後隱含的觀點、偏見、價值或意圖",
                          "說明司馬遷寫作史記的用意"),
          )),
    Level(5, "evaluate", "評鑑", "Evaluate",
          "依據規準與標準做出判斷",
          "Making judgments based on criteria and standards.",
          (
              Subcategory("5.1", "檢查", "Checking",
                          "偵測程序或成品內部的不一致或謬誤，判斷其是否具內部一致性，並在程序執行中偵測其成效",
                          "閱讀一份化學實驗報告，檢查其結論是否與實驗結果相符"),
              Subcategory("5.2", "評論", "Critiquing",
                          "偵測成品與外部規準的不一致，判斷其是否具外部一致性，以及某程序對特定問題是否適切",
                          "評論大禹和鯀的治水方法"),
          )),
    Level(6, "create", "創造", "Create",
          "將元素組合成新穎且連貫的整體，或製作出原創的成品",
          "Putting elements together to form a novel, coherent whole or make an original product.",
          (
              Subcategory("6.1", "產生", "Generating",
                          "根據規準提出多種可能的假設",
                          "若漸近所得稅取代等級所得稅，會有什麼情況發生"),
              Subcategory("6.2", "計畫", "Planning",
                          "設計完成某任務的程序",
                          "學生能想出一個計算平頭截體的金字塔容積的方案"),
              Subcategory("6.3", "製作", "Producing",
                          "發明一個產品",
                          "創作歌曲和樂曲"),
          )),
)

SOURCE = ("類別定義與名稱譯自 Krathwohl (2002), Table 3；次類別定義依 Anderson & Krathwohl (2001)；"
          "舉例改自葉連祺、林淑萍 (2003)。")

LEVEL_KEYS = tuple(lv.key for lv in BLOOM_LEVELS)


def get_level(key):
    """依代號取得層級，找不到回傳 None。"""
    return next((lv for lv in BLOOM_LEVELS if lv.key == key), None)


def rubric_as_dict():
    """轉成可回傳給前端的 JSON 結構（每次都產生新的副本，改副本不影響原始規則）。"""
    return {
        "levels": [asdict(lv) for lv in BLOOM_LEVELS],
        "source": SOURCE,
    }
