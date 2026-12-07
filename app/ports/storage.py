from pathlib import Path
from typing import BinaryIO, Protocol


class FileStorage(Protocol):
    """檔案儲存。開發用本機資料夾，整合時可換成雲端儲存。

    key 是相對路徑字串（例如 "materials/12/lecture.mp4"），資料庫只存 key。
    """

    def save_stream(self, key: str, src: BinaryIO, max_bytes: int) -> int:
        """分段寫入，回傳位元組數；超過 max_bytes 時刪除已寫入的部分並丟出 ValueError。"""
        ...

    def local_path(self, key: str) -> Path: ...

    def sync(self, key: str) -> None:
        """直接寫了 local_path(key) 之後呼叫（雲端儲存在這時上傳；本機儲存不用做事）。"""
        ...

    def exists(self, key: str) -> bool: ...

    def delete(self, key: str) -> None: ...
