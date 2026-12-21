"""Ask before downloading a speech model, then show real download progress."""
import json

from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from core.stt_models import OFFERED, is_model
from utils.runtime import ROOT, module_command


def choose_model(parent):
    """Return ("download", name), ("folder", path) or None."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("Cần model nhận diện lời thoại")
    box.setText("Máy này chưa có model nhận diện lời thoại. Tải về một lần, sau đó nhận diện chạy ngay trên máy.")
    box.setInformativeText("\n".join(f"• {name} (~{size / 1e9:.1f} GB): {note}" for name, (note, size) in OFFERED.items())
                           + "\n\nModel được tải từ Hugging Face. Video của bạn không được gửi đi.")
    buttons = {box.addButton(f"Tải {name}", QMessageBox.ButtonRole.AcceptRole): ("download", name) for name in OFFERED}
    box.setDefaultButton(next(iter(buttons)))
    folder = box.addButton("Chọn thư mục có sẵn…", QMessageBox.ButtonRole.ActionRole)
    box.addButton("Hủy", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is folder:
        path = QFileDialog.getExistingDirectory(parent, "Thư mục model faster-whisper")
        if path and not is_model(path):
            QMessageBox.warning(parent, "Model nhận diện", "Thư mục này thiếu model.bin, config.json hoặc tokenizer.json.")
            return None
        return ("folder", path) if path else None
    return buttons.get(box.clickedButton())


class ModelDownload(QProgressDialog):
    def __init__(self, name, workspace_root, parent=None):
        super().__init__(f"Đang kết nối để tải model {name}…", "Hủy tải", 0, 0, parent)
        self.setWindowTitle("Tải model nhận diện")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumDuration(0); self.setMinimumWidth(420)
        self.setAutoClose(False); self.setAutoReset(False)
        self.name, self.path, self.message, self.buffer = name, None, "", b""
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.readyReadStandardError.connect(lambda: self.process.readAllStandardError())
        self.process.finished.connect(self.finish)
        self.process.errorOccurred.connect(lambda e: self.finish() if e == QProcess.ProcessError.FailedToStart else None)
        program, *args = module_command("workers.model_download", name, "--workspace", workspace_root)
        self.process.start(program, args)

    def read(self):
        self.buffer += bytes(self.process.readAllStandardOutput())
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            self.path = event.get("path", self.path)
            self.message = event.get("error", self.message)
            if event.get("total"):
                self.setMaximum(1000)
                self.setValue(int(event["downloaded"] * 1000 / event["total"]))
                self.setLabelText(f"Đang tải model {self.name}: {event['downloaded'] / 1e6:,.0f} / {event['total'] / 1e6:,.0f} MB")

    def finish(self, *_):
        self.read()
        self.accept() if self.path else self.reject()

    def run(self):
        """Return the model folder, or None when cancelled; raise the worker's message on failure."""
        self.exec()
        cancelled = self.wasCanceled()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill(); self.process.waitForFinished(5000)
        if self.path or cancelled:
            return self.path
        from utils.common import StudioError
        raise StudioError("model_download", self.message or "Không tải được model nhận diện. Hãy thử lại.")
