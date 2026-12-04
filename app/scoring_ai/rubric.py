"""評分基準一：Bloom 層級定義（取自評分 AI 同學 scoring_ai/app/rubric.py）。

同學原本用檔案路徑載入管理後台的 bloom.py；這裡把那份 bloom.py 原樣複製到同一個資料夾（app/scoring_ai/bloom.py），
直接 import。要調整 Bloom 內容，只改 bloom.py。其餘內容與同學的程式相同。
"""
from .bloom import BLOOM_LEVELS, rubric_as_dict  # noqa: F401

# 教學評六個層級；講義只評記憶、理解、分析（對應 handout_eval_items CHECK IN (1, 2, 4)）
TEACHING_LEVEL_IDS: tuple[int, ...] = tuple(lv.order for lv in BLOOM_LEVELS)
HANDOUT_LEVEL_IDS: tuple[int, ...] = (1, 2, 4)

# 分數定義（evaluation_items / handout_eval_items 皆為 0 / 1 / 2，固定不隨資料調整）
SCORE_RUBRIC: dict[int, str] = {
    0: "未達成：沒有展現此層級的表現，或核心概念有嚴重錯誤。",
    1: "部分達成：有展現此層級的表現，但缺少主要要求中的重要部分，或有核心概念錯誤。",
    2: "達成：正確地展現此層級的表現，大致做到本任務評分依據的主要要求（次要細節小遺漏不影響）。",
}

_BY_ORDER = {lv.order: lv for lv in BLOOM_LEVELS}


def level_name(level_id: int) -> str:
    return _BY_ORDER[level_id].name


def render_bloom_definitions(level_ids: tuple[int, ...] = TEACHING_LEVEL_IDS) -> str:
    """把 Bloom 定義（含次類別與舉例）轉成給 AI 讀的文字。"""
    parts = []
    for lid in level_ids:
        lv = _BY_ORDER[lid]
        subs = "\n".join(
            f"    - {s.code} {s.name} {s.name_en}：{s.definition}（例：{s.example}）"
            for s in lv.subcategories
        )
        parts.append(
            f'  <level id="{lv.order}" name="{lv.name}" en="{lv.name_en}">\n'
            f"    定義：{lv.definition}\n"
            f"    次類別：\n{subs}\n"
            f"  </level>"
        )
    return "<bloom_levels>\n" + "\n".join(parts) + "\n</bloom_levels>"


def render_score_rubric() -> str:
    return "<score_rubric>\n" + "\n".join(
        f"  {score} 分 = {desc}" for score, desc in SCORE_RUBRIC.items()
    ) + "\n</score_rubric>"
