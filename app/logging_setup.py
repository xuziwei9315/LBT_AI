"""錯誤紀錄：同時輸出到終端機與 logs/app.log（每檔 5 MB、保留 10 份）。

實驗當天出問題時，到 logs/app.log 查發生了什麼（圖五「系統錯誤紀錄」、缺漏檢查 #12）。
"""
import logging
from logging.handlers import RotatingFileHandler

from app.config import get_settings

FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def setup_logging() -> None:
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    log_dir = get_settings().log_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(log_dir / "app.log", maxBytes=5 * 1024 * 1024, backupCount=10, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(FORMAT))
    file_handler.setLevel(logging.INFO)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(FORMAT))
    root.setLevel(logging.INFO)
    root.addHandler(file_handler)
    root.addHandler(console)
