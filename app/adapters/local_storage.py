import shutil
from pathlib import Path
from typing import BinaryIO

_CHUNK = 1024 * 1024


class LocalStorage:
    """開發用：檔案存在本機 storage/ 資料夾。"""

    def __init__(self, root: Path):
        self.root = root.resolve()

    def local_path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"invalid storage key: {key}")
        return path

    def save_stream(self, key: str, src: BinaryIO, max_bytes: int) -> int:
        path = self.local_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        total = 0
        try:
            with open(path, "wb") as out:
                while chunk := src.read(_CHUNK):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError("檔案太大")
                    out.write(chunk)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return total

    def sync(self, key: str) -> None:
        """直接寫了 local_path(key) 後呼叫；本機儲存不用做事（雲端儲存會在這時上傳）。"""

    def exists(self, key: str) -> bool:
        return self.local_path(key).is_file()

    def delete(self, key: str) -> None:
        path = self.local_path(key)
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
