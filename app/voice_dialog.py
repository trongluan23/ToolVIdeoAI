"""Pick the voice service (AI33 or VieNeu) and voice each time a narration is generated."""
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                               QLineEdit, QRadioButton, QVBoxLayout, QWidget)

from storage.narration_settings import VIENEU_VOICES, validate_settings

DEVICES = (("Tự động · GPU nếu có, không thì CPU", "auto"), ("GPU (CUDA) · lỗi thì chuyển CPU", "cuda"), ("Chỉ CPU", "cpu"))


class VoiceProviderDialog(QDialog):
    def __init__(self, parent, voices, provider, *, has_ai33_key, allow_download=False, title="Chọn giọng đọc"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Dùng dịch vụ nào để sinh giọng cho task này?"))

        self.ai33 = QRadioButton("AI33 · cloud, gửi một SRT, tính credits")
        self.vieneu = QRadioButton("VieNeu TTS · chạy trên máy này, miễn phí")
        group = QButtonGroup(self); group.addButton(self.ai33); group.addButton(self.vieneu)

        ai33 = voices.get("ai33") or {}
        self.ai33_box = QWidget(); form = QFormLayout(self.ai33_box); form.setContentsMargins(24, 0, 0, 0)
        self.ai33_voice = QLineEdit(ai33.get("voice_id", "")); self.ai33_voice.setPlaceholderText("Voice ID từ AI33, vd provider:voice-id")
        form.addRow("Voice ID", self.ai33_voice)
        self.ai33_note = QLabel("" if has_ai33_key else "Chưa lưu API key AI33: lưu trong Cài đặt → Giọng đọc trước khi chọn AI33.")
        self.ai33_note.setWordWrap(True); self.ai33_note.setVisible(not has_ai33_key)
        form.addRow(self.ai33_note)

        vieneu = voices.get("vieneu") or {}
        self.vieneu_box = QWidget(); form = QFormLayout(self.vieneu_box); form.setContentsMargins(24, 0, 0, 0)
        self.vieneu_voice = QComboBox(); self.vieneu_voice.setEditable(True); self.vieneu_voice.addItems(VIENEU_VOICES)
        self.vieneu_voice.setCurrentText(vieneu.get("voice_id", VIENEU_VOICES[0]))
        self.vieneu_device = QComboBox()
        for text, value in DEVICES:
            self.vieneu_device.addItem(text, value)
        self.vieneu_device.setCurrentIndex(max(0, self.vieneu_device.findData(vieneu.get("device", "auto"))))
        self.vieneu_download = QCheckBox("Cho phép tải model VieNeu nếu máy chưa có (khoảng 1 GB)")
        self.vieneu_download.setChecked(allow_download)
        form.addRow("Giọng", self.vieneu_voice); form.addRow("Thiết bị", self.vieneu_device); form.addRow(self.vieneu_download)

        layout.addWidget(self.ai33); layout.addWidget(self.ai33_box)
        layout.addWidget(self.vieneu); layout.addWidget(self.vieneu_box)
        self.error = QLabel(""); self.error.setWordWrap(True); self.error.hide(); layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Tiếp tục")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.ai33.toggled.connect(self._update); self.vieneu.toggled.connect(self._update)
        (self.vieneu if provider == "vieneu" else self.ai33).setChecked(True)
        self._update()

    def _update(self):
        local = self.vieneu.isChecked()
        self.ai33_box.setEnabled(not local); self.vieneu_box.setEnabled(local)

    def provider(self):
        return "vieneu" if self.vieneu.isChecked() else "ai33"

    def settings(self):
        if self.provider() == "vieneu":
            return validate_settings({"provider": "vieneu", "voice_id": self.vieneu_voice.currentText(), "device": self.vieneu_device.currentData()})
        return validate_settings({"provider": "ai33", "voice_id": self.ai33_voice.text(), "speed": 1.0})

    def other_voices(self):
        """Valid voice of the provider not chosen, so it is remembered for next time."""
        try:
            if self.provider() == "vieneu":
                return [validate_settings({"provider": "ai33", "voice_id": self.ai33_voice.text(), "speed": 1.0})]
            return [validate_settings({"provider": "vieneu", "voice_id": self.vieneu_voice.currentText(), "device": self.vieneu_device.currentData()})]
        except Exception:
            return []

    def allow_download(self):
        return self.provider() == "vieneu" and self.vieneu_download.isChecked()

    def accept(self):
        try:
            self.settings()
        except Exception as exc:
            self.error.setText(str(exc)); self.error.show()
            return
        super().accept()
