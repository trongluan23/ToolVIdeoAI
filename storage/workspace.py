import os
import uuid
from pathlib import Path

from utils.common import StudioError


class Workspace:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def create(self):
        job_id = uuid.uuid4().hex
        path = self.root / "jobs" / job_id
        path.mkdir(parents=True)
        (path / ".owner").write_text(job_id, encoding="ascii")
        return job_id, path

    def owned(self, job_id):
        if len(job_id) != 32 or any(c not in "0123456789abcdef" for c in job_id):
            raise StudioError("unsafe_workspace", "ID workspace không hợp lệ.")
        path = (self.root / "jobs" / job_id).resolve()
        if not path.is_relative_to(self.root) or not (path / ".owner").is_file() or (path / ".owner").read_text() != job_id:
            raise StudioError("unsafe_workspace", "Workspace không thuộc ứng dụng.")
        return path

    def lock(self):
        return WorkspaceLock(self.root / "active.lock")


class WorkspaceLock:
    """OS lock released on process exit; never infer a live job was interrupted."""
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.stream = self.path.open("a+b")
        self.stream.seek(0)
        if self.path.stat().st_size == 0:
            self.stream.write(b"0")
            self.stream.flush()
        self.stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise StudioError("workspace_busy", "Ứng dụng khác đang sử dụng workspace này.") from None
        return self

    def __exit__(self, *args):
        self.stream.close()
