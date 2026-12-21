import json
from collections import deque

from PySide6.QtCore import QObject, QProcess, QTimer, Signal
from utils.common import StudioError
from utils.runtime import ROOT, module_command


class JobQueue(QObject):
    changed = Signal()
    event = Signal(str, dict)
    idle = Signal()

    def __init__(self, repository, workspace, parent=None):
        super().__init__(parent)
        self.repo, self.workspace = repository, workspace
        self.pending = deque()
        self.active = None
        self.shutting_down = False
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.readyReadStandardError.connect(self.read_events)
        self.process.readyReadStandardOutput.connect(lambda: self.process.readAllStandardOutput())
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.buffer = b""
        self.cancel_path = None

    def enqueue(self, job_id):
        if self.shutting_down:
            raise StudioError("app_closing", "Ứng dụng đang đóng; mở lại trước khi xử lý.")
        if job_id == self.active or job_id in self.pending:
            return
        self.pending.append(job_id)
        self.changed.emit()
        if not self.active:
            self.start_next()

    def start_next(self):
        if self.shutting_down or not self.pending:
            self.idle.emit()
            return
        self.active = self.pending.popleft()
        self.cancel_path = self.workspace.owned(self.active) / "cancel.request"
        self.cancel_path.unlink(missing_ok=True)
        self.buffer = b""
        program, *args = module_command("app.cli", "--workspace", self.workspace.root, "--cancel-file", self.cancel_path,
                                        "--keep-queue", "resume", self.active, "--confirm-rights")
        self.process.start(program, args)
        self.changed.emit()

    def read_events(self):
        self.buffer += bytes(self.process.readAllStandardError())
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            try:
                data = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            self.event.emit(self.active or "", data)
        self.changed.emit()

    def failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.finished(1, QProcess.ExitStatus.CrashExit)

    def finished(self, code, status):
        if self.active is None:
            return
        self.read_events()
        try:
            job = self.repo.get(self.active)
        except StudioError as exc:
            if exc.code != "job_not_found":
                raise
            job = None
        if job and job["status"] in ("running", "queued", "interrupted"):
            if job["status"] != "running":
                self.repo.update(self.active, "running")
            self.repo.update(self.active, "failed", error_code="worker_exit", error_message="Tiến trình kết thúc trước khi hoàn tất. Có thể thử lại từ checkpoint.")
        self.cancel_path.unlink(missing_ok=True)
        self.active = None
        self.changed.emit()
        QTimer.singleShot(0, self.start_next)

    def cancel(self, job_id):
        if job_id == self.active:
            try:
                self.cancel_path.write_text("cancel", encoding="ascii")
            except FileNotFoundError:
                pass  # A reset removed the task; shutdown still stops its process.
        elif job_id in self.pending:
            self.pending.remove(job_id)
            try:
                self.repo.update(job_id, "cancelled", stage="cancelled")
            except StudioError as exc:
                if exc.code != "job_not_found":
                    raise
            self.changed.emit()

    def cancel_all(self):
        for job_id in list(self.pending):
            self.cancel(job_id)
        if self.active:
            self.cancel(self.active)

    def begin_shutdown(self):
        self.shutting_down = True
        self.cancel_all()
