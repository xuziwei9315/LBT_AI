"""評分 AI 讀過學習教材（影片）後整理的重點（2026-11-26）。

為什麼：長影片和 PDF 一起交給評分 AI 產生評分依據時，Gemini 會一直回 503（請求太大，見 docs/10 的 A15）。
改成老師加入影片時就在背景讓評分 AI 逐段讀（每段最多 CHUNK_SEC 秒），整理成文字重點存起來；
發布任務時把重點交給評分 AI 產生評分依據，同一份教材不用每次發布都重看。

存在儲存空間 materials/{id}/ai_notes.json（不進資料庫；ER 沒有欄位，Supabase 的資料表也不能改）。
刪除教材時整個資料夾一起刪。更換影片連結後 source 不同，舊重點自動作廢。
"""
import json
import math
import threading
import time
from datetime import datetime, timezone

from app.domain import MaterialType
from app.models import Material

CHUNK_SEC = 900          # 每段 15 分鐘：2026-11-26 實測 46 分鐘影片整部讀一直 503，切成 15 分鐘一段都讀得到
_ONE_PIECE_MAX = 1080    # 18 分鐘以內不切（17.5 分鐘整部讀實測可以）

_running: set[int] = set()
_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def lock(material_id: int) -> threading.Lock:
    """同一份教材同時只讀一次（背景讀取與發布時補讀不重複花費）。"""
    with _locks_guard:
        return _locks.setdefault(material_id, threading.Lock())


def plan(duration_sec: int | None) -> list[tuple[int, int] | None]:
    """影片要分幾段讀。None 表示整部一次讀（不指定片段）。"""
    d = int(duration_sec or 0)
    if d <= _ONE_PIECE_MAX:
        return [None]
    n = math.ceil(d / CHUNK_SEC)
    step = math.ceil(d / n)
    return [(i * step, min(d, (i + 1) * step)) for i in range(n)]


def _key(material_id: int) -> str:
    return f"materials/{material_id}/ai_notes.json"


def load(m: Material) -> dict | None:
    """讀取存好的重點；連結換過（source 不同）視為沒有。"""
    path = _container().storage().local_path(_key(m.material_id))
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("source") == m.material_file_url else None


def save(m: Material, parts: list[dict], complete: bool) -> None:
    path = _container().storage().local_path(_key(m.material_id))
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"source": m.material_file_url, "duration_sec": m.duration_sec, "complete": complete, "parts": parts,
            "updated_at": datetime.now(timezone.utc).isoformat()}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    # Windows：別的程式（防毒掃描、同時有人在讀狀態）開著檔案時，換檔名會「存取被拒」。
    # 2026-11-27 演示 --real-ai 實際遇到，研究方法的評分依據因此停住；稍等再試即可
    for i in range(20):
        try:
            tmp.replace(path)
            break
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.1 * (i + 1))
    _container().storage().sync(_key(m.material_id))


def ready(m: Material) -> dict | None:
    d = load(m)
    return d if d and d.get("complete") else None


def as_text(data: dict) -> str:
    out = []
    for p in data["parts"]:
        if p.get("end") is not None:
            out.append(f"【{_t(p['start'])}～{_t(p['end'])}】\n{p['notes']}")
        else:
            out.append(p["notes"])
    return "\n\n".join(out)


def _t(sec: int) -> str:
    return f"{int(sec) // 60:02d}:{int(sec) % 60:02d}"


def mark_running(material_id: int, running: bool) -> None:
    (_running.add if running else _running.discard)(material_id)


def status(m: Material) -> dict | None:
    """老師教材頁顯示：評分 AI 讀這份教材的狀態。不是影片、或評分 AI 不需要預先讀（mock）時回傳 None。
    ready 已讀完｜reading 讀取中｜retrying 暫時失敗、稍後自動再試｜failed 失敗｜none 還沒讀"""
    if m.material_type != MaterialType.VIDEO or _container().material_reader() is None:
        return None
    from app.modules import recovery
    d = load(m)
    if d and d.get("complete"):
        return {"status": "ready", "parts": len(d["parts"]), "updated_at": d.get("updated_at")}
    err = recovery.last_error("material", m.material_id)
    done = len(d["parts"]) if d else 0
    total = len(plan(m.duration_sec))
    if m.material_id in _running:
        return {"status": "reading", "done": done, "total": total}
    if err:
        return {"status": "retrying" if err["retrying"] else "failed", "error": err, "done": done, "total": total}
    return {"status": "none", "done": done, "total": total}


def _container():
    from app import container        # 放在函式內：container 會 import 評分 AI 的接法，接法又用到這個檔案
    return container
