from fastapi import HTTPException


class ApiError(HTTPException):
    """統一的錯誤格式：{"detail": {"code": "...", "message": "給使用者看的中文訊息"}}"""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(status, {"code": code, "message": message})


def not_found(what: str) -> ApiError:
    return ApiError(404, "NOT_FOUND", f"找不到{what}")


def file_or_404(path, what: str):
    """上傳的檔案只存在上傳的那台電腦（資料庫是共用的 Supabase，docs/10 的 A15）。換一台電腦開系統時，
    資料庫有這筆紀錄但檔案不在，原本會變成 500「系統發生錯誤」；改成說明原因（2026-11-30）。"""
    if not path.is_file():
        import logging
        logging.getLogger("app").warning("檔案不在這台電腦：%s（%s）", path, what)
        raise ApiError(404, "FILE_MISSING",
                       f"這份{what}的檔案不在這台電腦上（可能是在另一台電腦上傳的）。"
                       "請老師在這台電腦重新上傳，或把原本的檔案複製到伺服器的 storage 資料夾")
    return path
