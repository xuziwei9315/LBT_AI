"""ER 的限定值與 Bloom 常數。

資料庫存的值以 ER 為準（部分是中文）；程式內一律透過這裡的常數使用，
之後若 ER 改成英文代碼，只需要改這個檔案。
"""


class Role:
    TEACHER = "teacher"
    STUDENT = "student"
    ADMIN = "admin"


class UserStatus:
    ACTIVE = "啟用"
    DISABLED = "停用"


class MaterialType:
    """ER 的限定值。2026-11-22 起學習教材只用 VIDEO（YouTube 連結）與 PDF；PPT、WORD 保留給 ER 對照與舊資料。"""
    VIDEO = "影片"
    PPT = "ppt"
    PDF = "pdf"
    WORD = "word"


class TaskStatus:
    DRAFT = "草稿"
    PUBLISHED = "已發布"
    ENDED = "已結束"


class SessionStatus:
    TEACHING = "教學中"
    QA_DONE = "問答完成"
    EVALUATED = "已評分"
    SUMMARIZED = "已摘要"

    FINISHED = (EVALUATED, SUMMARIZED)      # AI 評量已產生


class Difficulty:
    """session_qa.difficulty：0 淺、1 中、2 深"""
    LABELS = {0: "淺", 1: "中", 2: "深"}


# Bloom 六指標（ER 19_bloom_levels：寫在程式內）
BLOOM_LEVELS: dict[int, str] = {1: "記憶", 2: "理解", 3: "應用", 4: "分析", 5: "評鑑", 6: "創造"}
TEACHING_LEVELS = (1, 2, 3, 4, 5, 6)     # 教學評量分數
HANDOUT_LEVELS = (1, 2, 4)               # 文字內容分數（教學教材只評記憶、理解、分析）
MAX_SCORE = 2                            # 資料庫存 0/1/2，畫面顯示 0/0.5/1


# 學習教材可上傳的檔案 → ER material_type（影片改用 YouTube 連結，不上傳檔案）
MATERIAL_EXTS = {
    ".pdf": MaterialType.PDF,
}
# 教學教材副檔名 → ER handout_type
HANDOUT_EXTS = {
    ".pdf": "pdf",
    ".ppt": "ppt", ".pptx": "ppt",
    ".doc": "word", ".docx": "word",
}
