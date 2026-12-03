"""檔案處理：PPT／Word 轉 PDF、讀取 MP4 長度、從教學教材擷取文字。"""
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

# ---------- 檔名 ----------

def safe_filename(name: str, fallback: str = "file") -> str:
    """保留中英文與數字，去掉路徑與特殊字元。"""
    stem = Path(name).name
    cleaned = re.sub(r"[^\w.\-]+", "_", stem, flags=re.UNICODE).strip("._")
    # 存檔用的名字縮短（Windows 路徑上限 260 字）；副檔名一定保留。完整名稱另外存在標題
    p = Path(cleaned)
    suffix = p.suffix[:10] if p.suffix else ""
    base = (p.stem if suffix else cleaned)[:50].rstrip("._")
    return (base + suffix) if base else (fallback + suffix)


def title_from_filename(name: str) -> str:
    return Path(name).stem.strip()[:100] or "未命名"


# ---------- LibreOffice 轉 PDF ----------

_SOFFICE_CANDIDATES = [
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    "/usr/bin/soffice",
    "/usr/lib/libreoffice/program/soffice",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
]


def find_soffice(configured: str | None) -> str | None:
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which("soffice") or next((c for c in _SOFFICE_CANDIDATES if Path(c).is_file()), None)


def convert_to_pdf(soffice: str, source: Path, dest: Path) -> None:
    """用 LibreOffice 把 PPT／Word 轉成 PDF，存到 dest。"""
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(source)],
            check=True, capture_output=True, timeout=300,
        )
        out = Path(tmp) / (source.stem + ".pdf")
        if not out.is_file():
            raise RuntimeError("LibreOffice 沒有產生 PDF")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(out), dest)


# ---------- 擷取文字（教學教材） ----------

def extract_text(path: Path, soffice: str | None) -> str | None:
    """從 PDF／PPTX／DOCX 擷取文字。舊格式（.ppt／.doc）需要 LibreOffice 先轉 PDF。讀不到回傳 None。"""
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            return _clean(_pdf_text(path))
        if ext == ".pptx":
            return _clean(_pptx_text(path))
        if ext == ".docx":
            return _clean(_docx_text(path))
        if ext in (".ppt", ".doc") and soffice:
            with tempfile.TemporaryDirectory() as tmp:
                pdf = Path(tmp) / "x.pdf"
                convert_to_pdf(soffice, path, pdf)
                return _clean(_pdf_text(pdf))
    except Exception:  # 損毀或加密的檔案
        log.warning("擷取文字失敗：%s", path.name, exc_info=True)
    return None


def _clean(text: str) -> str | None:
    # 看不見的控制字元（例如 \x00）拿掉：PDF 常夾帶，PostgreSQL（Supabase）的文字欄位不接受 \x00，
    # 整筆教學教材會存不進去（2026-11-30 學生上傳期刊論文 PDF 時遇到；SQLite 會接受，所以測試沒抓到）。換行與 tab 保留
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text or None


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader
    return "\n\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)


def _pptx_text(path: Path) -> str:
    from pptx import Presentation
    slides = []
    for i, slide in enumerate(Presentation(str(path)).slides, 1):
        lines = [f"[第 {i} 頁]"]
        for shape in slide.shapes:
            if shape.has_text_frame:
                lines.extend(p.text for p in shape.text_frame.paragraphs if p.text.strip())
        slides.append("\n".join(lines))
    return "\n\n".join(slides)


def _docx_text(path: Path) -> str:
    from docx import Document
    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts)
