import json, os, sys
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QProcess, QTimer, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication, QColorDialog, QComboBox, QFileDialog, QHBoxLayout, QInputDialog,
    QLabel, QMainWindow, QMessageBox, QPushButton, QSizePolicy, QSlider,
    QStackedWidget, QStyle, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.timeline import timecode
from core.segments import validate_segments
from core.speech_pipeline import save_review
from providers.translation import APPROXIMATION_WARNING, DEFAULT_MODELS
from storage.credentials import save_key
from storage.download_settings import app_cookie_summary, clear_app_cookies, load_download_settings, save_download_settings
from storage.repository import Repository
from storage.translation_settings import initialize_service, read_service, save_service, synchronize_jobs
from storage.workspace import Workspace
from utils.common import StudioError, atomic_json
from utils.config import Limits
from utils.validation import extract_url, normalize_source_url, validate_url
from workers.qt_jobs import JobQueue, ROOT

STATUS = {"queued": "Đang chờ", "running": "Đang xử lý", "awaiting_review": "Chờ duyệt",
          "completed": "Hoàn tất", "failed": "Lỗi", "cancelled": "Đã hủy", "interrupted": "Gián đoạn"}
STAGES = {
    "queued": "Đang chờ", "validate": "Kiểm tra", "import": "Nhập file", "download": "Tải video",
    "copy": "Sao chép", "verify": "Xác minh", "export": "Xuất file", "completed": "Hoàn tất",
    "original_audio": "Trích xuất audio gốc", "audio": "Chuẩn bị audio STT", "transcript": "Nhận diện lời thoại",
    "stt": "Nhận diện lời thoại", "translation": "Dịch lời thoại", "translate": "Dịch lời thoại",
    "review": "Chờ duyệt", "separation": "Tách giọng Demucs", "cancelled": "Đã hủy",
    "tts": "Tạo giọng theo timeline", "preview": "Ghép Bản sửa", "mixing": "Trộn / chuẩn hóa âm lượng",
    "render": "Xuất video MP4", "region_subtitles": "Xử lý vùng và chèn phụ đề Việt",
    "import_narration": "Ghép file thuyết minh", "ocr": "Đối chiếu phụ đề gốc trên hình", "automatic": "Xử lý tự động",
}
STOPPED_STATES = ("failed", "cancelled", "interrupted")


def readonly_item(text):
    item = QTableWidgetItem(str(text))
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item


def button(text, callback):
    b = QPushButton(text); b.clicked.connect(callback)
    return b


def ensure_fonts():
    if "Segoe UI" not in QFontDatabase.families():
        font_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for filename in ("segoeui.ttf", "seguisb.ttf", "msyh.ttc"):
            if (font_dir / filename).exists():
                QFontDatabase.addApplicationFont(str(font_dir / filename))
    QApplication.instance().setFont(QFont("Segoe UI", 10))


class StudioWindow(QMainWindow):
    def __init__(self, root=Path(".studio")):
        super().__init__()
        ensure_fonts()
        self.workspace = Workspace(root)
        with self.workspace.lock():
            self.repo = Repository(self.workspace.root / "studio.db")
            self.repo.recover()
            initialize_service(self.workspace, self.repo)
            synchronize_jobs(self.repo, read_service(self.workspace))
        self.queue = JobQueue(self.repo, self.workspace, self)
        self.queue.changed.connect(self.refresh_jobs)
        self.queue.event.connect(self.on_event)
        self.queue.idle.connect(self.on_idle)
        self.closing = self.close_in_progress = self.showing_error = self.window_closed = False
        self.workbench_ready = self.draft_active = self.updating_source = self.preview_audio_mode = False
        self.review_job = self.review_stamp = self.workspace_job = None
        self.review_rows, self.recovery_attempted, self.preview_duration = [], set(), 0
        self.setWindowTitle("AI Video Studio · Trình biên tập")
        self.resize(1440, 900); self.setMinimumSize(880, 650)

        from app.workbench import WorkspaceNavigation, build_workbench
        self.tabs = WorkspaceNavigation(self)
        self.build_project(); self.build_jobs(); self.build_editor(); self.build_preview(); self.build_settings()
        build_workbench(self)
        self.tabs.currentChanged.connect(lambda i: self.close_job_settings() if i != 4 and getattr(self, "settings_job_id", None) else None)
        self.statusBar().showMessage("Sẵn sàng · Thêm video hoặc chọn từ thư viện")
        self.timer = QTimer(self); self.timer.setInterval(1000); self.timer.timeout.connect(self.refresh_jobs); self.timer.start()
        self.load_settings()
        if (self.workspace.root / "narration-settings.json").exists():
            try:
                from storage.narration_settings import load_mix, load_settings as load_tts
                tts, mix = load_tts(self.workspace), load_mix(self.workspace)
                self.tts_voice.setText(tts["voice_id"]); self.tts_speed.setValue(1.0)
                self.keep_background.setChecked(mix["enabled"])
                self.background_source.setCurrentIndex(self.background_source.findData(mix["source"]))
                self.background_gain.setValue(round(mix["gain"] * 100))
                self.background_ducking.setChecked(mix["ducking"])
                self.ducking_strength.setCurrentIndex(self.ducking_strength.findData(mix["ducking_strength"]))
                self.background_device.setCurrentText(mix["device"])
            except (StudioError, ValueError, OSError):
                self.statusBar().showMessage("Kiểm tra lại cấu hình giọng đọc AI33.")
        self.set_translation_service_fields(read_service(self.workspace))
        self.update_translation_controls()
        self.refresh_jobs()

    def _busy(self, job_id): return job_id == self.queue.active or job_id in self.queue.pending
    def _proc_running(self, name): p = getattr(self, name, None); return p is not None and p.state() != QProcess.ProcessState.NotRunning
    def _repolish(self, w): w.style().unpolish(w); w.style().polish(w)
    def _confirm(self, title, text): return QMessageBox.question(self, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
    def build_project(self): from app.views import build_project; build_project(self)
    def build_jobs(self): from app.views import build_jobs; build_jobs(self)
    def build_editor(self): from app.views import build_editor; build_editor(self)
    def build_settings(self): from app.views import build_settings; build_settings(self)

    def toggle_translation(self, enabled):
        if enabled: self.mode.setCurrentIndex(self.mode.findData("translate"))
        elif self.mode.currentData() == "translate": self.mode.setCurrentIndex(self.mode.findData("transcribe"))

    def update_translation_controls(self):
        mode = self.mode.currentData(); enabled = mode == "translate"
        self.translation_enabled.blockSignals(True); self.translation_enabled.setChecked(enabled); self.translation_enabled.blockSignals(False)
        self.target.setEnabled(enabled); self.cloud.setEnabled(enabled)
        self.cloud.setVisible(enabled); self.translation_options.setVisible(enabled)
        if hasattr(self, "provider"):
            service = read_service(self.workspace)
            self.translation_summary.setText(f"Dùng chung: {service['provider']} · {service['model']}" if service else "Chưa lưu dịch vụ dùng chung")
        self.start_button.setText("Bắt đầu dịch" if enabled else "Nhận diện lời thoại" if mode == "transcribe" else "Tải / nhập video")
        if not enabled: self.cloud.setChecked(False)
        self.mode_hint.setText("Sẽ nhận diện rồi dịch. Cần API key và đồng ý chi phí cloud." if enabled else
                               "Chỉ tạo lời thoại gốc, không tạo bản dịch. Bật dịch nếu bạn cần tiếng Việt." if mode == "transcribe" else
                               "Chỉ tải/nhập video, không nhận diện hoặc dịch lời thoại.")
        if self.workbench_ready and self.workspace_job and not self.draft_active: self.cloud.hide()

    def build_preview(self):
        from app.workbench import ElidedLabel, VideoPoster
        page = QWidget(); layout = QVBoxLayout(page); layout.setContentsMargins(10, 8, 10, 8); layout.setSpacing(8)
        self.preview_caption = ElidedLabel("Video xem trước"); self.preview_caption.setObjectName("viewerTitle")
        self.preview_variant = QComboBox(); self.preview_variant.setObjectName("variantSelect")
        self.preview_variant.addItem("Bản gốc", "original"); self.preview_variant.addItem("Bản sửa", "revised")
        self.preview_variant.model().item(1).setEnabled(False); self.preview_variant.currentIndexChanged.connect(self.preview_variant_changed)
        hdr = QHBoxLayout(); hdr.setSpacing(8); hdr.addWidget(self.preview_caption, 1); hdr.addWidget(self.preview_variant)
        layout.addLayout(hdr)

        self.video = QVideoWidget(); self.video.setMinimumHeight(160)
        self.preview_placeholder = QLabel("Thêm video để bắt đầu\nChọn file trên máy hoặc bấm “Nhập URL” ở thanh trên")
        self.preview_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter); self.preview_placeholder.setObjectName("videoPlaceholder")
        self.video_poster = VideoPoster()
        self.video_poster.regionChanged.connect(self.region_subtitle_selected); self.video_poster.selectionCancelled.connect(self.cancel_region_selection)
        self.video_poster.setAlignment(Qt.AlignmentFlag.AlignCenter); self.video_poster.setMinimumSize(1, 1)
        self.video_poster.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.preview_stack = QStackedWidget(); self.preview_stack.setObjectName("videoStage")
        for w in (self.preview_placeholder, self.video, self.video_poster): self.preview_stack.addWidget(w)
        layout.addWidget(self.preview_stack, 1)

        self.player, self.audio_output = QMediaPlayer(self), QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output); self.player.setVideoOutput(self.video)
        self.player.errorOccurred.connect(lambda *_: self.statusBar().showMessage("Không phát được video: " + self.player.errorString()))
        self.player.playbackStateChanged.connect(self.playback_state_changed)
        self.player.durationChanged.connect(self.preview_duration_changed); self.player.positionChanged.connect(self.video_position_changed)

        self.play_button = button("Phát", self.toggle_playback); self.play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        stop_btn = button("", self.player.stop); stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        stop_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaStop))
        stop_btn.setToolTip("Dừng phát"); stop_btn.setAccessibleName("Dừng phát")
        self.video_seek = QSlider(Qt.Orientation.Horizontal); self.video_seek.setCursor(Qt.CursorShape.PointingHandCursor); self.video_seek.setRange(0, 0)
        self.video_seek.sliderMoved.connect(self.player.setPosition)
        self.video_seek.sliderReleased.connect(lambda: self.seek_video(self.video_seek.value()))
        self.video_time = QLabel("00:00 / 00:00"); self.video_time.setObjectName("timecode")
        row = QHBoxLayout(); row.setSpacing(8)
        row.addWidget(self.play_button); row.addWidget(stop_btn); row.addWidget(self.video_seek, 1); row.addWidget(self.video_time)
        layout.addLayout(row); self.tabs.addTab(page, "Xem video")

    def toggle_playback(self):
        self.player.pause() if self.player.playbackState() == self.player.PlaybackState.PlayingState else self.play_video()

    def playback_state_changed(self, state):
        playing = state == self.player.PlaybackState.PlayingState
        self.play_button.setText("Tạm dừng" if playing else "Phát")
        self.play_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause if playing else QStyle.StandardPixmap.SP_MediaPlay))

    def preview_duration_changed(self, duration):
        if duration > 0:
            self.preview_duration = duration; self.video_seek.setRange(0, duration)
            if self.workbench_ready: self.timeline.set_duration(duration)
            self.video_position_changed(self.player.position())

    def probe_preview_duration(self, path):
        if (old := getattr(self, "duration_process", None)) is not None: old.kill()
        process, url = QProcess(self), QUrl.fromLocalFile(str(path))
        self.duration_process = process
        def finished(code, _):
            if self.duration_process is process:
                if code == 0 and self.player.source() == url and not self.window_closed:
                    try:
                        dur = float(json.loads(bytes(process.readAllStandardOutput()))["format"]["duration"])
                        if 0 < dur <= Limits().max_duration: self.preview_duration_changed(round(dur * 1000))
                    except (ValueError, KeyError, OverflowError): pass
                self.duration_process = None
            process.deleteLater()
        def failed(err):
            if err == QProcess.ProcessError.FailedToStart:
                if self.duration_process is process: self.duration_process = None
                process.deleteLater()
        process.finished.connect(finished); process.errorOccurred.connect(failed)
        process.readyReadStandardError.connect(lambda: process.readAllStandardError())
        process.start("ffprobe", ["-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries", "format=duration", "-of", "json", str(path)])
        QTimer.singleShot(10000, lambda: process.kill() if self.duration_process is process and process.state() != QProcess.ProcessState.NotRunning else None)

    def select_timeline_segment(self, row):
        if 0 <= row < self.editor.rowCount():
            self.editor.setCurrentCell(row, 3); self.editor.scrollToItem(self.editor.item(row, 3))

    def open_timeline_segment(self, row):
        self.edit_dock.setCurrentIndex(1); self.select_timeline_segment(row); self.editor.setFocus()

    def filter_editor_rows(self, query=""):
        needle = (query or "").strip().lower()
        for i in range(self.editor.rowCount()):
            matched = not needle or any(self.editor.item(i, c) and needle in self.editor.item(i, c).text().lower() for c in (1, 2, 3))
            self.editor.setRowHidden(i, not matched)

    def highlight_timeline_segment(self, row):
        if self.workbench_ready and row >= 0 and self.timeline.canvas.selected != row:
            self.timeline.canvas.selected = row
            if self.timeline.isVisible(): self.timeline.canvas.update()

    def refresh_timeline(self):
        if not self.workbench_ready: return
        rows = self.review_rows if self.workspace_job and self.review_job == self.workspace_job else []
        voices, external_voice = {}, None
        if self.workspace_job and self.valid_revised_preview(self.workspace_job):
            path = self.workspace.owned(self.workspace_job) / "narration-timeline.json"
            try:
                stamp = (str(path), path.stat().st_mtime_ns)
                if stamp != getattr(self, "timeline_report_stamp", None):
                    self.timeline_report, self.timeline_report_stamp = json.loads(path.read_text(encoding="utf-8")), stamp
                report = self.timeline_report
                from core.import_narration import preview_reference
                translation = preview_reference(self.repo, self.workspace_job)
                if translation and report.get("input_hash") == translation["content_hash"]:
                    if report.get("input_format") == "local_audio":
                        external_voice = (min(report["voice_duration_ms"], report["duration_samples"] / 48), report["voice_file"])
                    elif report.get("synchronized_to_video"):
                        key = "requested_end_ms" if report.get("timing_source") == "provider_srt" else "actual_end_ms"
                        voices = {s["id"]: s[key] for s in report.get("segments", [])}
            except (OSError, ValueError, KeyError, TypeError): pass
        name = self.preview_caption.full_text if self.player.source().isLocalFile() else ""
        sig = (name, id(rows), len(rows), self.review_stamp, tuple(voices.items()), external_voice)
        if sig != getattr(self, "timeline_data_signature", None):
            self.timeline_data_signature = sig; self.timeline.canvas.set_data(name, rows, voices, external_voice)

    def choose_source(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn video", "", "Video (*.mp4 *.mkv *.mov *.webm *.avi);;Tất cả (*)")
        if path: self.source.setText(path)

    def source_changed(self, text):
        if self.updating_source or not self.workbench_ready: return
        try: self.save_pending_review()
        except Exception as exc:
            if self.workspace_job:
                prev = self.repo.get(self.workspace_job)
                self.updating_source = True; self.source.setText(prev["local_source"] or prev["source_url"]); self.updating_source = False
            return self.error(exc)
        self.draft_active = bool(text.strip())
        self.video_poster.setSelectionMode(False)
        self.subtitle_selected_region = self.subtitle_region_job = self.preview_fingerprint = self.workspace_job = self.timeline_data_signature = None
        self.review_job, self.review_rows, self.review_stamp, self.preview_audio_mode, self.preview_duration = None, [], None, False, 0
        self.preview_variant.blockSignals(True); self.preview_variant.setCurrentIndex(0)
        self.preview_variant.model().item(1).setEnabled(False); self.preview_variant.blockSignals(False)
        self.export_button.setEnabled(False); self.seo_button.setEnabled(False); self.timeline.canvas.set_data("", [], {})
        self.video_seek.setRange(0, 0); self.timeline.set_duration(0); self.timeline.set_position(0)
        self.editor.setRowCount(0)
        if hasattr(self, "editor_search"): self.editor_search.clear()
        for ctl in (self.resume_review_button, self.stop_review_button, self.translate_button, self.narrate_button,
                    self.save_review_button, self.approve_review_button, self.review_error, self.review_progress):
            ctl.hide()
        self.preview_caption.setText("Video mới"); self.review_label.setText("Video mới · chưa có lời thoại")
        self.review_hint.setText("Chọn bước xử lý ở bên phải. Video được mở trước, chưa tạo task hoặc gọi AI.")
        self.jobs.clearSelection(); self.jobs.setCurrentCell(-1, -1); self.set_draft_controls(True)
        if not text.strip():
            self.player.stop(); self.player.setSource(QUrl())
            self.preview_stack.setCurrentWidget(self.preview_placeholder); self.preview_placeholder.setText("Thêm video để bắt đầu")
        QTimer.singleShot(200, lambda: self.preview_draft(text) if not self.window_closed and text == self.source.text() and self.draft_active else None)

    def set_draft_controls(self, draft):
        if draft:
            self.automatic_start.show(); self.automatic_start.setEnabled(False)
            self.automatic_continue.hide(); self.automatic_subtitles.hide()
            self.automatic_hint.setText("Bước 1: Tải / nhập video. Bước 2: Xử lý tự động. Xuất video thủ công.")
        self.task_tools.setVisible(not draft); self.task_tools_scroll.setVisible(not draft)
        self.region_subtitle_apply.setVisible(not draft and self.region_subtitle_tools.header.isChecked())
        self.project_scroll.setVisible(draft)
        for w in (self.mode_card, self.output_card, self.project_advanced, self.rights, self.start_button): w.setVisible(draft)
        self.cloud.setVisible(draft and self.mode.currentData() == "translate")

    def preview_draft(self, source):
        if source and Path(source).is_file(): self.load_center_video(Path(source))
        else:
            self.player.stop(); self.player.setSource(QUrl()); self.preview_stack.setCurrentWidget(self.preview_placeholder)
            self.preview_placeholder.setText("Video URL sẽ xuất hiện sau khi tải xong." if extract_url(source) else "Thêm video để bắt đầu")

    def load_center_video(self, path):
        path = Path(path).resolve(); self.preview_caption.setText(path.name)
        url = QUrl.fromLocalFile(str(path))
        if self.player.source() == url: return
        self.player.pause(); self.preview_duration = 0
        self.video_seek.setRange(0, 0); self.timeline.set_duration(0); self.timeline.set_position(0)
        self.player.setSource(url); self.probe_preview_duration(path); self.refresh_timeline(); self.request_poster(path)

    def request_poster(self, path, position=0):
        if self.closing or self.window_closed: return
        if self._proc_running("poster_process"): self.poster_process.kill()
        process = QProcess(self); self.poster_process = process
        self.video_poster.clear()
        if hasattr(self.video_poster, "original"): del self.video_poster.original
        self.video_poster.setText("Đang mở video…"); self.preview_stack.setCurrentWidget(self.video_poster)
        def finished(code, _):
            if self.poster_process == process:
                px = QPixmap()
                if code == 0 and px.loadFromData(bytes(process.readAllStandardOutput()), "PNG"): self.video_poster.setImage(px)
                else: self.video_poster.setText("Không đọc được ảnh xem trước. Bấm Phát để thử mở video.")
                self.poster_process = None
            process.deleteLater()
        def failed(err):
            if err == QProcess.ProcessError.FailedToStart and self.poster_process == process:
                self.video_poster.setText("Cần FFmpeg để đọc ảnh xem trước. Có thể thử nút Phát.")
                self.poster_process = None; process.deleteLater()
        process.finished.connect(finished); process.errorOccurred.connect(failed)
        process.readyReadStandardError.connect(lambda: process.readAllStandardError())
        process.start("ffmpeg", ["-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-ss", str(position / 1000), "-i", str(path),
                                 "-frames:v", "1", "-vf", "scale=960:540:force_original_aspect_ratio=decrease", "-f", "image2pipe", "-c:v", "png", "pipe:1"])
        QTimer.singleShot(10000, lambda: process.kill() if self.poster_process == process and process.state() != QProcess.ProcessState.NotRunning else None)

    def play_video(self):
        if getattr(self.video_poster, "selecting", False): self.cancel_region_selection()
        if not self.preview_audio_mode: self.preview_stack.setCurrentWidget(self.video)
        self.player.play()

    def video_position_changed(self, position):
        from app.workbench import time_text
        if not self.video_seek.isSliderDown(): self.video_seek.setValue(position)
        self.video_time.setText(time_text(position) + " / " + time_text(self.preview_duration))

    def seek_segment(self, row, column):
        if row < len(self.review_rows):
            if self.preview_audio_mode and self.workspace_job:
                art = self.repo.artifact(self.workspace_job, "source")
                if art and Path(art["path"]).is_file():
                    self.preview_audio_mode = False; self.load_center_video(art["path"])
            self.seek_video(self.review_rows[row]["start_ms"])

    def seek_video(self, position):
        self.player.setPosition(position)
        if self.player.source().isLocalFile() and self.player.playbackState() != self.player.PlaybackState.PlayingState:
            self.request_poster(self.player.source().toLocalFile(), position)

    def workspace_selection_changed(self):
        if not self.workbench_ready or (self.selected_job() and not self.jobs.selectedItems()): return
        if self.draft_active:
            if not self.jobs.selectedItems(): return
            self.draft_active = False
        job_id = self.selected_job()
        if not job_id:
            if self.workspace_job:
                self.updating_source = True; self.source.clear(); self.updating_source = False; self.source_changed("")
            return
        job, changed = self.repo.get(job_id), self.workspace_job != job_id
        if changed:
            try: self.save_pending_review()
            except Exception as exc:
                self.error(exc)
                for r in range(self.jobs.rowCount()):
                    if self.jobs.item(r, 0).data(Qt.ItemDataRole.UserRole) == self.workspace_job:
                        self.jobs.blockSignals(True); self.jobs.selectRow(r); self.jobs.blockSignals(False); break
                return
        cfg = json.loads(job["config_json"])
        if changed:
            self.preview_audio_mode = False; self.video_poster.setSelectionMode(False)
            plan = cfg.get("region_subtitles", {})
            self.subtitle_selected_region, self.subtitle_region_job = plan.get("region"), job_id
            self.set_subtitle_style(plan or cfg.get("automatic", {}).get("subtitle_style") or cfg.get("subtitle_style", {}))
            if cfg.get("automatic"):
                self.automatic_subtitles.setCurrentIndex(self.automatic_subtitles.findData(cfg["automatic"].get("subtitles", "auto")))
            self.region_subtitle_blur.setValue(plan.get("blur", 18))
            self.region_subtitle_mask.setCurrentIndex(self.region_subtitle_mask.findData(plan.get("mask_mode", "blur")))
            self.region_crop_top.setValue(plan.get("crop_top", 0)); self.region_crop_bottom.setValue(plan.get("crop_bottom", 0))
            self.region_band_top.setValue(plan.get("band_top", 6)); self.region_band_bottom.setValue(plan.get("band_bottom", 10))
            self.update_subtitle_effect_controls()
            self.region_subtitle_status.setText("Chỉnh độ cao hai dải đen; phụ đề sẽ nằm trong dải dưới." if plan.get("mask_mode") == "bands" else "Đã lưu vùng phụ đề. Có thể kéo chọn lại." if plan.get("region") else "Chọn vùng cần che và đặt phụ đề trên hình video.")
        self.workspace_job = job_id; self.set_draft_controls(False)
        name = self.repo.task_names().get(job_id) or Path(job["local_source"] or job["source_url"]).name
        if self.task_context.text() != name: self.task_context.setText(name)
        state_text = self.task_status(job); state_tone = self.task_tone(job, state_text)
        if self.task_state_label.text() != state_text: self.task_state_label.setText(state_text)
        if self.task_state_label.property("tone") != state_tone:
            self.task_state_label.setProperty("tone", state_tone); self._repolish(self.task_state_label)
        expected_source = job["local_source"] or job["source_url"] or ""
        if self.source.text() != expected_source:
            self.updating_source = True; self.source.setText(expected_source); self.updating_source = False

        busy = self._busy(job_id) or job["status"] == "running"
        src_art, tr_art, stt_art = (self.repo.artifact(job_id, k) for k in ("source", "translation", "transcript"))
        has_src, has_tr, has_text = bool(src_art), bool(tr_art), (self.workspace.owned(job_id) / "transcript.json").is_file()
        self.import_voice_button.setEnabled(not busy and has_src)
        self.region_subtitle_tools.setEnabled(not busy and has_src)
        self.region_select_button.setEnabled(has_tr); self.region_subtitle_remove.setEnabled(has_tr)
        self.region_subtitle_apply.setEnabled(self.region_subtitle_tools.isEnabled() and has_tr and
                                              (self.region_subtitle_mask.currentData() == "bands" or bool(getattr(self, "subtitle_selected_region", None))))
        done_or_stopped = ("completed", "awaiting_review", *STOPPED_STATES)
        self.work_transcribe.setEnabled(not busy and job["status"] in done_or_stopped and has_src)
        self.work_transcribe.setText("1. Nhận diện lời thoại" if job["mode"] == "download" else "Nhận diện lại lời gốc…")
        self.work_translate.setEnabled(not busy and job["mode"] == "transcribe" and has_text and job["status"] in ("completed", "awaiting_review"))
        self.work_narrate.setEnabled(not busy and job["mode"] == "translate" and job["status"] in ("completed", "awaiting_review") and has_tr)
        self.work_transcribe.setVisible(self.work_transcribe.isEnabled() and job["mode"] == "download")
        self.recognize_again_button.setEnabled(self.work_transcribe.isEnabled()); self.recognize_again_button.setVisible(job["mode"] != "download")
        self.retranslate_button.setVisible(job["mode"] == "translate")
        self.retranslate_button.setEnabled(not busy and has_text and bool(stt_art) and job["status"] in done_or_stopped)
        self.work_translate.setVisible(self.work_translate.isEnabled())
        self.work_continue.setVisible(not busy and job["mode"] != "translate" and job["status"] in (*STOPPED_STATES, "queued"))
        self.work_stop.setVisible(busy); self.work_stop.setEnabled(busy)

        auto = cfg.get("automatic", {}); auto_pending = bool(auto.get("enabled") and auto.get("phase") != "done")
        self.automatic_continue.setVisible(auto_pending and not busy); self.automatic_continue.setEnabled(not busy)
        self.automatic_start.setEnabled(not busy and has_src); self.automatic_start.setVisible(not auto_pending)
        self.automatic_subtitles.setVisible(not busy)
        self.automatic_hint.setText("Nhận diện + OCR → dịch → AI33 → ghép âm → phụ đề. Xuất video thủ công." if not busy else "Đang xử lý; nút tự động sẽ dùng được khi task dừng hoặc hoàn tất.")

        path = Path(src_art["path"]) if src_art else Path(job["local_source"] or "")
        preview = self.valid_revised_preview(job_id)
        self.export_button.setEnabled(bool(preview) and not busy)
        self.seo_button.setEnabled(bool(job_id) and not busy)
        self.preview_variant.model().item(1).setEnabled(bool(preview))
        fp = (job_id, preview["content_hash"] if preview else None)
        if fp != getattr(self, "preview_fingerprint", None):
            self.preview_variant.blockSignals(True); self.preview_variant.setCurrentIndex(1 if preview else 0)
            self.preview_variant.blockSignals(False); self.preview_fingerprint = fp
        self.work_listen.hide(); self.work_remix.setVisible(bool(preview) and not busy)
        style_name = "" if preview else "primary"
        if self.work_narrate.objectName() != style_name:
            self.work_narrate.setObjectName(style_name); self._repolish(self.work_narrate)
        self.work_narrate.setText("Tạo lại thuyết minh…" if preview else "Tạo thuyết minh…")
        self.region_subtitle_remove.setVisible(bool(cfg.get("region_subtitles", {}).get("enabled")))
        self.region_subtitle_cancel.setVisible(getattr(self.video_poster, "selecting", False))
        self.show_audio_qa(job_id)
        if preview and self.preview_variant.currentData() == "revised": path = Path(preview["path"])
        if path.is_file() and not self.preview_audio_mode:
            self.load_center_video(path)
            self.preview_caption.setText(name + (" · thuyết minh theo timeline" if preview and self.preview_variant.currentData() == "revised" else ""))
        elif changed:
            self.player.stop(); self.player.setSource(QUrl())
            self.preview_stack.setCurrentWidget(self.preview_placeholder); self.preview_placeholder.setText("Video sẽ hiện khi tải/nhập xong.")
        if changed:
            self.review_rows, self.review_stamp = [], None; self.editor.setRowCount(0)
            if hasattr(self, "editor_search"): self.editor_search.clear()
            self.review_job = job_id if job["mode"] != "download" else None
            self.review_label.setText(name)
            self.review_hint.setText("Chưa có lời thoại. Chọn Nhận diện ở bên phải." if not has_text else "Đang mở lời thoại…")
            for ctl in (self.resume_review_button, self.stop_review_button, self.translate_button, self.narrate_button,
                        self.review_error, self.review_progress, self.save_review_button, self.approve_review_button):
                ctl.hide()
            if job["mode"] != "download": self.load_review(job_id, incremental=True)
        self.refresh_timeline()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.workbench_ready:
            compact = self.width() < 1100
            if compact != getattr(self, "compact_workspace", False):
                self.task_pane.setVisible(not compact); self.compact_workspace = compact

    def continue_selected(self): self.retry_selected()

    def valid_revised_preview(self, job_id):
        from core.import_narration import preview_reference
        preview, ref = self.repo.artifact(job_id, "preview"), preview_reference(self.repo, job_id)
        return preview if preview and ref and preview["input_hash"] == ref["content_hash"] and Path(preview["path"]).is_file() else None

    def show_audio_qa(self, job_id):
        art = self.repo.artifact(job_id, "dubbed_audio"); self.audio_qa_label.hide()
        path = self.workspace.owned(job_id) / "narration-timeline.json"
        if not art or not path.is_file(): return
        try:
            stamp = (job_id, path.stat().st_mtime_ns, art["content_hash"])
            if stamp != getattr(self, "audio_qa_stamp", None):
                self.audio_qa_data, self.audio_qa_stamp = json.loads(path.read_text(encoding="utf-8")).get("audio_qa", {}), stamp
            qa = self.audio_qa_data
            if qa.get("output_hash") != art["content_hash"] or qa.get("clipped_samples") != 0: return
            note = ("\nÂm gốc nhỏ cố định suốt video." if qa.get("background_level_mode") == "constant"
                    else "\nGiữ âm thanh gốc · bản trộn cũ, có thể trộn lại để giữ nhỏ cố định." if qa.get("background_mixed") and qa.get("background_source") == "original"
                    else "\nCó nhạc nền; cần nghe kiểm tra giọng còn sót." if qa.get("background_mixed") else "\nChỉ giọng thuyết minh.")
            self.audio_qa_label.setText("Âm thanh đã kiểm tra · không clipping" + note)
            self.audio_qa_label.setToolTip(f"LUFS: {qa.get('integrated_lufs')} · True peak: {qa.get('true_peak_dbtp')} dBTP · 48 kHz stereo")
            self.audio_qa_label.show()
        except (OSError, ValueError): pass

    def preview_variant_changed(self):
        if not self.workbench_ready or not self.workspace_job: return
        if getattr(self.video_poster, "selecting", False): self.cancel_region_selection()
        try: self.save_pending_review()
        except Exception as exc: return self.error(exc)
        pos = self.player.position(); self.preview_audio_mode = False
        self.workspace_selection_changed(); self.seek_video(pos)

    def save_pending_review(self):
        if not self.review_job or not self.review_rows or self.editor.rowCount() != len(self.review_rows): return
        try: job = self.repo.get(self.review_job)
        except StudioError as exc:
            if exc.code != "job_not_found": raise
            self.review_job, self.review_rows, self.review_stamp = None, [], None; self.editor.setRowCount(0); return
        stopped_tts = json.loads(job["config_json"]).get("next_action") in ("tts", "region_subtitles") and job["status"] in STOPPED_STATES
        if job["status"] != "awaiting_review" and not stopped_tts and not (job["status"] == "completed" and job["mode"] in ("translate", "transcribe")):
            return
        rows = [{**s, "translated_text": self.editor.item(i, 3).text(),
                 "source_text": self.editor.item(i, 2).text() if job["mode"] == "transcribe" else s["source_text"]} for i, s in enumerate(self.review_rows)]
        if any((a["source_text"], a["translated_text"]) != (b["source_text"], b["translated_text"]) for a, b in zip(rows, self.review_rows)):
            save_review(self.repo, self.workspace, self.review_job, rows); self.review_rows = rows
            self.statusBar().showMessage("Đã lưu chỉnh sửa trước khi chuyển task.")

    def automatic_selected(self):
        job_id = self.selected_job()
        if not job_id or self._busy(job_id): return
        try:
            self.save_pending_review()
            from core.automatic import automatic_settings, prepare_existing
            from storage.credentials import get_key
            from utils.subtitle_style import resolve_font
            settings = automatic_settings({"voice_id": self.tts_voice.text(), "speed": 1.0}, self.current_mix_settings(),
                                          self.automatic_subtitles.currentData(), self.current_subtitle_style())
            current = self.build_config(); translation = current["translation"]; translation.update(read_service(self.workspace))
            if settings["subtitles"] != "off": resolve_font(settings["subtitle_style"]["font_name"])
            if not get_key(translation["provider"]) or not get_key("ai33"):
                raise StudioError("missing_api_key", "Lưu key dịch và AI33 trước khi chạy tự động.")
            sub_note = {"auto": "Tự chọn vùng phụ đề từ OCR; thiếu bằng chứng dùng dải đen dưới. ",
                        "bands": "Chèn phụ đề trong dải đen dưới. ", "off": "Không chèn phụ đề. "}[settings["subtitles"]]
            if not self._confirm("Xử lý tự động",
                f"Nhận diện + OCR → dịch → tạo giọng AI33 → ghép âm → chèn phụ đề trên cùng task. Dùng lại kết quả còn hợp lệ.\n"
                f"Nếu cần, dịch qua {translation['provider']} / {translation['model']}, tạo SRT bằng giọng AI33 {settings['tts']['voice_id']}; có thể dùng quota/credits.\n"
                f"{sub_note}Ước lượng kiểu/cỡ chữ theo phụ đề gốc; thiếu mẫu rõ sẽ dùng định dạng bạn chọn. Dừng ở Bản sửa. Nhập/tải và xuất MP4 do bạn thực hiện thủ công."):
                return
            settings["consent"] = True; current["stt"]["ocr"] = True
            prepare_existing(self.repo, self.workspace, job_id, settings, translation, stt=current["stt"])
            self.queue.enqueue(job_id); self.refresh_jobs()
        except Exception as exc: self.error(exc)

    def resume_automatic(self, job_id=None):
        job_id = job_id or self.selected_job()
        if not job_id or self._busy(job_id): return
        try:
            self.save_pending_review()
            job = self.repo.get(job_id); config = json.loads(job["config_json"]); auto = config.get("automatic", {})
            if not auto.get("enabled") or auto.get("phase") == "done": return
            translation = self.repo.artifact(job_id, "translation")
            if translation and config.get("narration_translation_hash") and config["narration_translation_hash"] != translation["content_hash"] and auto.get("approved_translation_hash") != translation["content_hash"]:
                if not self._confirm("Xác nhận SRT đã sửa", "Bản dịch đã đổi. Tiếp tục tự động sẽ gửi SRT mới để tạo giọng AI33 và có thể trừ credits lần nữa. Tiếp tục?"):
                    return
                auto["approved_translation_hash"] = translation["content_hash"]; auto["phase"] = "narration"; config.pop("next_action", None)
            auto["subtitle_style"] = self.current_subtitle_style()
            if auto.get("phase") == "subtitles": config.pop("next_action", None)
            with self.repo.db: self.repo.db.execute("UPDATE jobs SET config_json=? WHERE id=?", (json.dumps(config), job_id))
            self.queue.enqueue(job_id); self.refresh_jobs()
        except Exception as exc: self.error(exc)

    def retranslate_selected(self):
        job_id = self.selected_job()
        if not job_id or self._busy(job_id): return
        try:
            self.save_pending_review(); self.load_review(job_id)
            if self.review_job == job_id: self.translate_review(restart=True)
        except Exception as exc: self.error(exc)

    def recognize_selected(self):
        job_id = self.selected_job()
        if not job_id or self._busy(job_id): return
        try:
            self.save_pending_review(); config = self.build_config()
            if self.repo.get(job_id)["mode"] != "download" and not self._confirm("Nhận diện lại lời gốc",
                "Nhận diện lại bằng model STT đang chọn trên cùng task?\n"
                "Bản dịch/giọng/Bản sửa hiện có sẽ được sao lưu. Khi lời gốc mới xong, cần dịch và tạo giọng lại nếu muốn thay bản cũ.\n"
                "Bước nhận diện chạy local, không gọi API dịch hoặc AI33."):
                return
            self.repo.prepare_recognition(job_id, config["stt"], config["separate_vocals"])
            self.queue.enqueue(job_id); self.refresh_jobs()
        except Exception as exc: self.error(exc)

    def choose_output(self):
        if (path := QFileDialog.getExistingDirectory(self, "Thư mục xuất", self.output.text())): self.output.setText(path)

    def error(self, exc):
        text = str(exc) if isinstance(exc, StudioError) else "Không thực hiện được. Kiểm tra cấu hình, đường dẫn và quyền ghi."
        if isinstance(exc, StudioError) and exc.code == "translation_uncertain":
            self.focus_uncertain_translation(getattr(exc, "job_id", None))
        if self.showing_error or self.closing or self.window_closed:
            return self.statusBar().showMessage(text)
        self.showing_error = True
        try: QMessageBox.warning(self, "AI Video Studio", text)
        finally: self.showing_error = False

    def focus_uncertain_translation(self, job_id=None):
        from core.narration import uncertain_translation_rows
        if not (job_id := job_id or self.review_job or self.selected_job()): return
        self.load_review(job_id)
        if (uncertain := uncertain_translation_rows(self.review_rows)):
            self.task_advanced.setExpanded(True); self.tabs.setCurrentIndex(2); self.editor.setColumnHidden(3, False)
            self.editor.setCurrentCell(uncertain[0], 3); self.editor.scrollToItem(self.editor.item(uncertain[0], 3))
            self.editor.setFocus(); self.seek_segment(uncertain[0], 3)

    def build_config(self):
        glossary = json.loads(self.glossary.toPlainText())
        if not isinstance(glossary, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in glossary.items()):
            raise StudioError("invalid_glossary", "Glossary cần JSON ánh xạ chuỗi sang chuỗi.")
        if not self.output.text().strip(): raise StudioError("output_required", "Chọn thư mục xuất.")
        return {
            "mode": self.mode.currentData(), "limits": asdict(Limits(timeout=int(self.timeout.text()))),
            "output_dir": str(Path(self.output.text()).resolve()), "rights_confirmed": self.rights.isChecked(),
            "cloud_consent": self.cloud.isChecked(), "separate_vocals": self.separate.isChecked(),
            "stt": {"model": self.stt_model.text().strip(), "device": self.device.currentText(),
                    "language": self.language.text().strip(), "allow_model_download": self.model_consent.isChecked(),
                    "ocr": self.ocr_recognition.isChecked()},
            "translation": {"provider": self.provider.currentText(), "model": self.translation_model.text().strip(),
                            "target": self.target.text().strip(), "glossary": glossary,
                            "batch_size": self.batch_size.value(), "max_words": self.max_words.value(),
                            "max_chars": self.max_chars.value(), "max_output_tokens": self.output_tokens.value(),
                            "quality_policy": "faithful-context-v2",
                            "uncertainty_mode": "approximate" if self.approximate_translation.isChecked() else "strict"},
            "subtitle_style": self.current_subtitle_style(),
        }

    def enqueue(self):
        try:
            config = self.build_config(); config["translation"].update(read_service(self.workspace))
            if not config["rights_confirmed"]: raise StudioError("rights_required", "Cần xác nhận quyền sử dụng nội dung trước khi xử lý.")
            if config["mode"] == "translate" and not config["cloud_consent"] and not config.get("automatic", {}).get("enabled"):
                raise StudioError("cloud_consent", "Cần chọn đồng ý gửi transcript lên cloud và chi phí trước khi dịch.")
            source, url, local = self.source.text().strip(), None, None
            if (extracted := extract_url(source)): url = validate_url(normalize_source_url(extracted), resolve=False)
            else:
                local = Path(source).resolve()
                if not source or not local.is_file(): raise StudioError("missing_source", "Chọn file video tồn tại hoặc URL HTTPS được hỗ trợ.")
            for existing in self.repo.list():
                if (existing["source_url"] == url if url else existing["local_source"] == str(local)) and self._busy(existing["id"]):
                    self.job_filter.setCurrentIndex(self.job_filter.findData("all")); self.refresh_jobs()
                    self.task_action(existing["id"], "details"); self.tabs.setCurrentIndex(1)
                    return self.statusBar().showMessage("Video này đã có task đang xử lý; không tạo task trùng.")
            job, directory = self.workspace.create()
            self.repo.create(job, url, str(local) if local else None, config, directory)
            self.draft_active = False; self.queue.enqueue(job); self.tabs.setCurrentIndex(1); self.refresh_jobs()
        except Exception as exc: self.error(exc)

    def selected_job(self):
        row = self.jobs.currentRow()
        return None if row < 0 or self.jobs.item(row, 0) is None else self.jobs.item(row, 0).data(Qt.ItemDataRole.UserRole)

    def refresh_jobs(self):
        if self.closing or self.window_closed or self.showing_error: return
        selected, jobs = self.selected_job(), self.repo.list()
        if self.review_job and self.review_job not in {j["id"] for j in jobs}:
            self.review_job, self.review_rows, self.review_stamp = None, [], None; self.editor.setRowCount(0)
        group, archived, names = self.job_filter.currentData(), self.repo.archived_ids(), self.repo.task_names()
        jobs = [j for j in jobs if (j["id"] in archived) == (group == "archived")]
        states = {"active": {"queued", "running"}, "attention": {*STOPPED_STATES, "awaiting_review"}, "done": {"completed"}}
        if group in states: jobs = [j for j in jobs if j["status"] in states[group]]
        if selected not in {j["id"] for j in jobs}: selected = None
        if hasattr(self, "job_count_badge"): self.job_count_badge.setText(str(len(jobs)))
        if hasattr(self, "library_empty"): self.library_empty.setVisible(not jobs)
        sig = (group, tuple((j["id"], j["updated_at"], j["status"], j["mode"], j["stage"], names.get(j["id"])) for j in jobs), self.queue.active, tuple(self.queue.pending))
        if sig != getattr(self, "jobs_signature", None):
            from app.views import STATUS_ROLE, job_actions
            scroll = self.jobs.verticalScrollBar().value()
            self.jobs.setUpdatesEnabled(False); self.jobs.blockSignals(True)
            try:
                self.jobs.clearSelection(); self.jobs.setCurrentCell(-1, -1); self.jobs.setRowCount(len(jobs))
                for i, job in enumerate(jobs):
                    first = readonly_item(job["id"][:10]); first.setData(Qt.ItemDataRole.UserRole, job["id"]); self.jobs.setItem(i, 0, first)
                    source = job["local_source"] or job["source_url"]
                    name = names.get(job["id"]) or (Path(source).name if job["local_source"] else source)
                    status = self.task_status(job)
                    item = readonly_item(name + "\n" + status); item.setData(STATUS_ROLE, self.task_tone(job, status))
                    item.setToolTip(f"{source}\nTrạng thái: {status}\nMã: {job['id']}\nTạo: {job['created_at']}"); self.jobs.setItem(i, 1, item)
                    st_item = readonly_item(status); st_item.setToolTip(job["error_message"] or status); self.jobs.setItem(i, 3, st_item)
                    self.jobs.setCellWidget(i, 4, job_actions(self, job, group == "archived"))
                    if job["id"] == selected: self.jobs.selectRow(i)
            finally:
                self.jobs.blockSignals(False); self.jobs.setUpdatesEnabled(True)
            self.jobs.verticalScrollBar().setValue(scroll); self.jobs_signature = sig
        if not selected and jobs and not self.draft_active:
            self.jobs.selectRow(0); selected = jobs[0]["id"]
        self.show_details(); self.workspace_selection_changed()
        if self.review_job:
            review = self.repo.get(self.review_job); self.update_review_controls(review)
            if review["status"] not in ("awaiting_review", "completed") or (self.review_stamp and self.review_stamp[0].endswith("translation.partial.json")):
                self.load_review(self.review_job, incremental=True)
        analyzing, recovering = self._proc_running("analysis"), self._proc_running("recovery")
        self.analyze_button.setEnabled(not self.queue.active and not analyzing and not recovering)
        self.start_button.setEnabled(not analyzing and not recovering)
        if self.queue.active:
            stage_text = STAGES.get(self.repo.get(self.queue.active)["stage"], self.repo.get(self.queue.active)["stage"])
            if self.progress.maximum() != 100: self.progress.setRange(0, 0)
            self.statusBar().showMessage(stage_text + " · " + self.queue.active[:10])
            if hasattr(self, "header_status_pill"): self._set_header_pill(f"Đang xử lý · {stage_text}", "running")
        else:
            self.progress.setRange(0, 1); self.progress.setValue(0); self.progress.setFormat("Hàng đợi đang nghỉ")
            if hasattr(self, "header_status_pill"): self._set_header_pill(f"Sẵn sàng · {len(jobs)} video" if jobs else "Sẵn sàng", "idle")
        self.progress.setVisible(bool(self.queue.active))
        desired = 1000 if (self.queue.active or self.queue.pending or analyzing or recovering) else 2500
        if self.timer.interval() != desired: self.timer.setInterval(desired)
        self.refresh_timeline()

    def _set_header_pill(self, text, state):
        if self.header_status_pill.text() != text: self.header_status_pill.setText(text)
        if self.header_status_pill.property("state") != state:
            self.header_status_pill.setProperty("state", state); self._repolish(self.header_status_pill)

    def task_tone(self, job, status_text=""):
        st = job["status"]
        if job["id"] == self.queue.active or st == "running": return "running"
        if st in STOPPED_STATES or job["error_code"]: return "error"
        if st in ("awaiting_review", "queued"): return "attention"
        if st == "completed": return "revised" if ("Bản sửa" in status_text or "Đã xuất" in status_text) else "completed"
        return "default"

    def task_status(self, job):
        state, config = job["status"], json.loads(job["config_json"])
        auto, nxt = config.get("automatic", {}), config.get("next_action")
        if auto.get("enabled") and auto.get("phase") == "done" and state == "completed" and nxt != "export":
            return "Bản sửa · xử lý tự động xong"
        if auto.get("enabled") and auto.get("phase") != "done":
            if state in ("queued", "running", "completed"):
                from core.automatic import PHASE_LABELS
                return "Tự động · " + PHASE_LABELS.get(auto.get("phase"), "Đang xử lý")
            if state == "awaiting_review": return "Tự động · cần kiểm tra lời dịch"
        if nxt == "import_narration":
            if state == "completed": return "Bản sửa · thuyết minh từ file"
            if state in ("running", "queued"): return STAGES.get(job["stage"], "Ghép file thuyết minh")
        if nxt == "region_subtitles":
            if state == "completed": return "Bản sửa · có phụ đề Việt" if config["region_subtitles"]["enabled"] else "Bản sửa · đã bỏ phụ đề thêm"
            if state in ("queued", "running"): return "Đang xử lý phụ đề Việt"
        if nxt == "export":
            if state == "completed": return "Đã xuất video"
            if state == "running": return STAGES.get(job["stage"], "Đang xuất video")
        if state == "running" and config.get("tts_remix_only"): return STAGES.get(job["stage"], "Trộn lại âm thanh")
        if nxt == "tts":
            if state == "completed": return "Có Bản sửa" if config.get("tts_mode") in ("timeline", "srt") else "Có thuyết minh"
            if state == "running": return STAGES[job["stage"]] if job["stage"] in ("preview", "mixing", "separation") else "Đang tạo giọng AI33"
        if state == "completed": return "Đã dịch" if job["mode"] == "translate" else "Có lời thoại" if job["mode"] == "transcribe" else "Đã tải"
        if state == "awaiting_review": return "Chờ duyệt bản dịch" if job["mode"] == "translate" else "Có lời thoại"
        if state == "running": return STAGES.get(job["stage"], "Đang xử lý")
        if job["error_code"] == "provider_quota": return "Dừng · hết hạn mức"
        if job["error_code"] == "provider_auth": return "Dừng · kiểm tra key"
        return {"queued": "Đang chờ", "failed": "Đã dừng · có lỗi", "cancelled": "Đã dừng", "interrupted": "Chưa hoàn tất"}.get(state, state)

    def task_action(self, job_id, action):
        for r in range(self.jobs.rowCount()):
            if self.jobs.item(r, 0).data(Qt.ItemDataRole.UserRole) == job_id:
                self.jobs.selectRow(r); break
        else: return
        try:
            if action == "rename":
                current = self.repo.task_names().get(job_id, self.jobs.item(self.jobs.currentRow(), 1).text().splitlines()[0])
                name, ok = QInputDialog.getText(self, "Đổi tên task", "Tên dễ nhận biết:", text=current)
                if ok: self.repo.rename(job_id, name); self.refresh_jobs()
            elif action in ("archive", "restore"):
                if self._busy(job_id): raise StudioError("job_busy", "Tạm dừng công việc trước khi lưu trữ.")
                self.repo.archive(job_id, action == "archive"); self.refresh_jobs()
            elif action == "narrate": self.narrate_job(job_id)
            elif action == "listen": self.listen_narration(job_id)
            elif action == "recover_tts":
                remote, ok = QInputDialog.getText(self, "Khôi phục xử lý AI33", "Mã tác vụ AI33 của đúng kịch bản/giọng này (không phải mã task trong ứng dụng):")
                if ok:
                    from core.narration import recover_remote_id
                    recover_remote_id(self.repo, self.workspace, job_id, remote)
                    self.statusBar().showMessage("Đã lưu mã xử lý. Bấm Tiếp tục để kiểm tra và tải audio; chưa gọi tạo mới.")
            elif action == "translate": self.open_review(); self.translate_review()
            elif action == "details": self.job_details_section.setExpanded(True)
            else: {"open": self.perform_job_action, "stop": self.cancel_selected, "retry": self.retry_selected,
                   "settings": self.open_job_settings, "preview": self.preview_selected, "folder": self.open_folder}[action]()
        except Exception as exc: self.error(exc)

    def show_details(self):
        job_id = self.selected_job()
        if job_id:
            job = self.repo.get(job_id)
            details = f"ID: {job_id}\n{STATUS.get(job['status'], job['status'])} · {STAGES.get(job['stage'], job['stage'])}\n" + (
                f"{job['error_code']}: {job['error_message']}" if job["error_code"] else (job["output_path"] or job["workspace_path"]))
            if self.details.toPlainText() != details: self.details.setPlainText(details)
            queued = self._busy(job_id); stopped = job["status"] in STOPPED_STATES
            has_rows = any((self.workspace.owned(job_id) / n).is_file() for n in ("transcript.json", "translation.json", "translation.partial.json"))
            self.jobs_primary.setText("Xem và tiếp tục" if has_rows and stopped else "Mở kết quả" if has_rows else "Thử lại" if stopped else "Mở thư mục" if job["status"] == "completed" else "Xem chi tiết")
            self.jobs_primary.setEnabled(True); self.jobs_cancel.setEnabled(queued)
            self.job_retry_action.setVisible(stopped and not queued); self.job_settings_action.setVisible(job["mode"] == "translate" and not queued)
            art = self.repo.artifact(job_id, "source")
            self.job_preview_action.setEnabled(bool(art and Path(art["path"]).is_file()))
            summary = "Đã chạm giới hạn dịch của nhà cung cấp. Kết quả đã lưu; có thể tiếp tục khi hạn mức phục hồi." if job["error_code"] == "provider_quota" else (job["error_message"] or "")
            self.job_summary.setText(f"{STATUS.get(job['status'], job['status'])} · {STAGES.get(job['stage'], job['stage'])}" + ("\n" + summary if summary else ""))
        else:
            if self.details.toPlainText(): self.details.clear()
            self.job_summary.setText("Chưa có công việc trong danh sách này."); self.jobs_primary.setEnabled(False); self.jobs_cancel.hide()
        self.jobs_more.setEnabled(bool(job_id))

    def perform_job_action(self):
        if not (job_id := self.selected_job()): return
        job = self.repo.get(job_id)
        if any((self.workspace.owned(job_id) / n).is_file() for n in ("transcript.json", "translation.json", "translation.partial.json")): self.open_review()
        elif job["status"] in STOPPED_STATES: self.retry_selected()
        elif job["status"] == "completed": self.open_folder()
        else: self.job_details_section.setExpanded(True)

    def open_job_settings(self):
        if getattr(self, "settings_job_id", None): self.close_job_settings()
        self.settings_job_id = self.selected_job()
        if not self.settings_job_id: return
        config = json.loads(self.repo.get(self.settings_job_id)["config_json"]).get("translation", {})
        self.default_translation_fields = self.translation_fields()
        self.set_translation_fields(config); self.set_translation_service_fields(read_service(self.workspace))
        self.provider.setEnabled(False); self.translation_model.setEnabled(False)
        self.settings_heading.setText("Cài đặt cho công việc " + self.settings_job_id[:10])
        self.settings_caption.setText("Provider/model dùng chung cho mọi công việc. Ở đây chỉ áp dụng giới hạn riêng cho công việc đã chọn.")
        for i in (1, 2, 3): self.settings_sections.setTabVisible(i, False)
        self.settings_navigation.setEnabled(False); self.save_settings_button.hide()
        self.job_settings_label.setText(f"Công việc {self.settings_job_id[:10]} · {config.get('provider', '')} · {config.get('model', '')}\nChỉ áp dụng khi bấm nút bên dưới; không tự chạy dịch.")
        self.job_settings_box.show(); self.apply_job_model_button.hide()
        self.settings_sections.setCurrentIndex(0); self.tabs.setCurrentIndex(4)

    def close_job_settings(self):
        self.settings_job_id = None; self.job_settings_box.hide()
        self.settings_heading.setText("Cài đặt dùng chung")
        self.settings_caption.setText("Mọi công việc dùng cùng provider, model và API key đã lưu. Thay đổi không tự chạy dịch.")
        for i in (1, 2, 3): self.settings_sections.setTabVisible(i, True)
        self.settings_navigation.setEnabled(True); self.save_settings_button.show()
        self.provider.setEnabled(True); self.translation_model.setEnabled(True)
        if hasattr(self, "default_translation_fields"): self.set_translation_fields(self.default_translation_fields)

    def translation_fields(self):
        return {"provider": self.provider.currentText(), "model": self.translation_model.text(), "batch_size": self.batch_size.value(),
                "max_words": self.max_words.value(), "max_chars": self.max_chars.value(), "max_output_tokens": self.output_tokens.value()}

    def set_translation_fields(self, config):
        self.provider.setCurrentText(config.get("provider", "openai"))
        self.translation_model.setText(config.get("model", DEFAULT_MODELS[self.provider.currentText()]))
        for key, w, default in (("batch_size", self.batch_size, 5), ("max_words", self.max_words, 300),
                                ("max_chars", self.max_chars, 2000), ("max_output_tokens", self.output_tokens, 4096)):
            w.setValue(config.get(key, default))

    def set_translation_service_fields(self, service):
        self.provider.setCurrentText(service["provider"]); self.translation_model.setText(service["model"])

    def store_shared_service(self):
        if self.queue.active or any(j["status"] == "running" for j in self.repo.list()):
            raise StudioError("job_busy", "Tạm dừng công việc đang chạy trước khi đổi dịch vụ dùng chung.")
        with self.workspace.lock():
            synchronize_jobs(self.repo, save_service(self.workspace, {"provider": self.provider.currentText(), "model": self.translation_model.text()}))
        self.update_translation_controls()

    def copy_job_id(self):
        if (job := self.selected_job()): QApplication.clipboard().setText(job)

    def on_event(self, job, event):
        stage = STAGES.get(event.get("stage"), event.get("stage", "Đang xử lý"))
        if event.get("message"): self.statusBar().showMessage(event["message"])
        total = event.get("total_segments") or event.get("total_bytes") or event.get("total_chunks") or event.get("total_batches") or event.get("duration_ms") or event.get("total")
        done = event.get("completed_segments", event.get("downloaded_bytes", event.get("completed_chunks", event.get("completed_batches", event.get("processed_ms", event.get("completed"))))))
        if event.get("stage") == "translate" and total and done is not None and not event.get("message"):
            self.statusBar().showMessage(f"Đang dịch {done}/{total} đoạn.")
        if total and done is not None:
            self.progress.setRange(0, 100); self.progress.setValue(min(100, int(done / total * 100)))
            self.progress.setFormat(f"Chờ provider {event['retry_after_seconds']} giây · %p%" if event.get("retry_after_seconds") is not None else stage + " · %p% (công đoạn hiện tại)")
        else: self.progress.setRange(0, 0)
        if event.get("error_code"): self.details.setPlainText(event.get("message", "Lỗi xử lý"))
        if event.get("partial_path") and (self.review_job == job or (self.selected_job() == job and self.tabs.currentIndex() == 1)):
            self.load_review(job, incremental=True)

    def cancel_selected(self):
        if (job := self.selected_job() or self.queue.active): self.queue.cancel(job)

    def retry_selected(self):
        if not (job := self.selected_job()): return
        row = self.repo.get(job); auto = json.loads(row["config_json"]).get("automatic", {})
        if auto.get("enabled") and auto.get("phase") != "done": return self.resume_automatic(job)
        if row["status"] == "awaiting_review": self.open_review()
        elif row["status"] in (*STOPPED_STATES, "queued"): self.queue.enqueue(job)

    def change_job_model(self):
        try:
            self.store_shared_service(); self.refresh_jobs()
            self.statusBar().showMessage("Đã lưu provider/model dùng chung cho mọi công việc; chưa gọi dịch.")
        except Exception as exc: self.error(exc)

    def apply_translation_limits(self):
        job_id = getattr(self, "settings_job_id", None) or self.selected_job()
        try:
            if not job_id: raise StudioError("job_not_found", "Chọn job trong Hàng đợi trước khi áp dụng giới hạn.")
            if self._busy(job_id): raise StudioError("job_busy", "Hủy job khỏi hàng đợi trước khi đổi giới hạn.")
            self.repo.change_translation_limits(job_id, {"batch_size": self.batch_size.value(), "max_words": self.max_words.value(),
                                                         "max_chars": self.max_chars.value(), "max_output_tokens": self.output_tokens.value()})
            self.statusBar().showMessage("Đã áp dụng giới hạn. Bấm Thử lại để tiếp tục các đoạn chưa dịch; phần đã dịch được giữ lại.")
        except Exception as exc: self.error(exc)

    def fetch_models(self):
        self.catalog_provider, self.catalog, self.catalog_output = self.provider.currentText(), QProcess(self), b""
        self.catalog.setWorkingDirectory(str(ROOT))
        self.catalog.readyReadStandardOutput.connect(lambda: setattr(self, "catalog_output", self.catalog_output + bytes(self.catalog.readAllStandardOutput())))
        self.catalog.readyReadStandardError.connect(lambda: self.catalog.readAllStandardError())
        self.catalog.finished.connect(self.models_finished)
        self.catalog.errorOccurred.connect(lambda e: self.models_button.setEnabled(True) if e == QProcess.ProcessError.FailedToStart else None)
        self.models_button.setEnabled(False); self.model_note.setText("Đang lấy danh sách model bằng key đã lưu; không gọi dịch…")
        self.catalog.start(sys.executable, [str(ROOT / "scripts" / "check_provider.py"), "--provider", self.catalog_provider,
                                            "--list-models", "--report", str(self.workspace.root / "provider-catalog.json")])

    def provider_changed(self, provider):
        self.translation_model.clear(); self.translation_model.addItem(DEFAULT_MODELS[provider])
        self.model_note.setText("Bấm Lấy danh sách model để đọc metadata bằng key của provider đang chọn. Quyền chạy/quota có thể khác.")

    def models_finished(self, code, status):
        self.catalog_output += bytes(self.catalog.readAllStandardOutput()); self.models_button.setEnabled(True)
        try:
            res = json.loads(self.catalog_output)
            if res.get("ok") and self.catalog_provider == self.provider.currentText():
                cur = self.translation_model.text(); self.translation_model.clear()
                self.translation_model.addItems(res.get("available_models", [])); self.translation_model.setText(cur)
                self.model_note.setText("Đã tải danh sách metadata. Quyền chạy/quota có thể khác. Gemini 2.5 Flash cũ có thể trả 404 khi gọi dịch; chọn model hiện hành.")
            elif not res.get("ok"): self.model_note.setText(res.get("message", "Không lấy được danh sách model."))
        except ValueError: self.model_note.setText("Không đọc được danh sách model; kiểm tra key và mạng.")
        if self.closing: QTimer.singleShot(0, self.close)

    def open_review(self):
        try:
            if not (job_id := self.selected_job()): return
            self.recovery_attempted.discard(job_id); self.load_review(job_id); self.tabs.setCurrentIndex(2)
        except Exception as exc: self.error(exc)

    def update_review_controls(self, job):
        queued, config = self._busy(job["id"]), json.loads(job["config_json"])
        nxt, remixing = config.get("next_action"), config.get("tts_remix_only", False)
        editable = not queued and (job["status"] == "awaiting_review" or (job["status"] == "completed" and job["mode"] in ("translate", "transcribe")) or (nxt in ("tts", "region_subtitles") and job["status"] in STOPPED_STATES))
        triggers = QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.EditKeyPressed | QTableWidget.EditTrigger.AnyKeyPressed
        self.editor.setEditTriggers(triggers if editable else QTableWidget.EditTrigger.NoEditTriggers)
        can_resume = job["mode"] == "translate" and job["status"] in STOPPED_STATES and not queued
        self.resume_review_button.setEnabled(can_resume); self.resume_review_button.setVisible(can_resume)
        self.resume_review_button.setText("Tiếp tục ghép file thuyết minh" if nxt == "import_narration" else "Tiếp tục chèn phụ đề" if nxt == "region_subtitles" else "Xuất lại video" if nxt == "export" else "Tiếp tục trộn âm thanh" if remixing else "Tiếp tục tạo giọng AI33" if nxt == "tts" else "Tiếp tục dịch phần còn lại")
        self.narrate_button.setVisible(job["mode"] == "translate" and job["status"] in ("awaiting_review", "completed") and not queued)
        self.stop_review_button.setEnabled(queued); self.stop_review_button.setVisible(queued)
        if queued:
            msg = ("Đang ghép file thuyết minh trên máy; không gọi AI33." if nxt == "import_narration" else "Đang làm mờ và chèn phụ đề trên máy, không gọi AI." if nxt == "region_subtitles"
                   else "Đang xuất video trên máy, không gọi AI33." if nxt == "export" else "Đang trộn âm thanh trên máy, không gọi AI33." if remixing
                   else "Đang xử lý giọng đọc AI33. Mã xử lý được lưu để tiếp tục; dừng trong ứng dụng không đảm bảo dừng tính credits." if nxt == "tts"
                   else "Đang tiếp tục job này; các đoạn đã dịch được giữ nguyên. Có thể dừng và tiếp tục sau.")
            self.review_error.setText(msg)
        elif job["error_code"]:
            text = "Đã chạm hạn mức dịch. Bản dịch đã được lưu. Chờ hạn mức phục hồi rồi bấm Tiếp tục dịch phần còn lại." if job["error_code"] == "provider_quota" else f"Đã dừng · {job['error_code']}: {job['error_message']}"
            self.review_error.setText(text); self.review_error.setToolTip(f"{job['error_code']}: {job['error_message']}")
        elif job["status"] in ("cancelled", "interrupted"):
            self.review_error.setText("Đã dừng chèn phụ đề; Bản sửa trước vẫn được giữ. Có thể tiếp tục trên máy." if nxt == "region_subtitles" else "Đã dừng. Bấm Tiếp tục tạo giọng AI33 để dùng lại mã xử lý đã lưu." if nxt == "tts" else "Job đã dừng. Bấm Tiếp tục dịch phần còn lại để tiếp tục từ kết quả đã lưu.")
        else: self.review_error.clear()
        self.review_error.setVisible(bool(self.review_error.text()))

    def resume_review(self):
        if not self.review_job: return
        try:
            job = self.repo.get(self.review_job); config = json.loads(job["config_json"]); auto = config.get("automatic", {})
            if auto.get("enabled") and auto.get("phase") != "done": return self.resume_automatic(self.review_job)
            if self._busy(job["id"]): return
            if job["mode"] != "translate" or job["status"] not in STOPPED_STATES:
                raise StudioError("resume_state", "Job này chưa ở trạng thái có thể tiếp tục.")
            nxt = config.get("next_action")
            if nxt not in ("import_narration", "region_subtitles", "export") and not config.get("tts_consent" if nxt == "tts" else "cloud_consent"):
                raise StudioError("cloud_consent", "Job chưa có xác nhận gửi cloud/chi phí. Tạo yêu cầu dịch và xác nhận trước khi chạy.")
            if nxt == "region_subtitles":
                from core.region_subtitles import prepare_region_subtitles
                plan = config["region_subtitles"]
                prepare_region_subtitles(self.repo, self.workspace, self.review_job, plan["region"], enabled=plan["enabled"], font_size=plan["font_size"],
                    font_name=plan.get("font_name", "Segoe UI"), font_color=plan.get("font_color", "#FFFFFF"), blur=plan["blur"],
                    mask_mode=plan.get("mask_mode", "blur"), crop_top=plan.get("crop_top", 0), crop_bottom=plan.get("crop_bottom", 0),
                    band_top=plan.get("band_top", 6), band_bottom=plan.get("band_bottom", 10))
            self.queue.enqueue(self.review_job); self.update_review_controls(self.repo.get(self.review_job))
            self.statusBar().showMessage("Đã yêu cầu tiếp tục chèn phụ đề local." if nxt == "region_subtitles" else "Đã yêu cầu tiếp tục tạo giọng từ checkpoint AI33." if nxt == "tts" else "Đã yêu cầu tiếp tục job; chỉ dịch các đoạn còn thiếu.")
        except Exception as exc: self.error(exc)

    def stop_review(self):
        if (job := self.review_job or self.selected_job()):
            self.queue.cancel(job); self.statusBar().showMessage("Đang dừng; giữ nguyên bản dịch và checkpoint để tiếp tục sau.")

    def load_review(self, job_id, incremental=False):
        try:
            job = self.repo.get(job_id); self.update_review_controls(job)
            if job["mode"] == "download": raise StudioError("review_state", "Công việc chưa có transcript/bản dịch để mở.")
            config, directory = json.loads(job["config_json"]), self.workspace.owned(job_id)
            live = job["status"] not in ("awaiting_review", "completed") and config.get("next_action") not in ("tts", "export", "region_subtitles", "import_narration")
            path = directory / ("translation.json" if config["mode"] == "translate" else "transcript.json")
            if live and config["mode"] == "translate":
                path = directory / "translation.partial.json"
                if not path.exists() and (directory / "transcript.json").is_file() and (directory / "translation-batches").is_dir() and job["status"] != "running":
                    self.recover_old_translation(job_id)
                if not path.exists(): path = directory / "transcript.json"
            if not path.is_file():
                if incremental: return
                raise StudioError("review_state", "Chưa có lời thoại để hiển thị; đang chờ công đoạn nhận diện.")
            stamp = (str(path), path.stat().st_mtime_ns, job["status"])
            if incremental and self.review_job == job_id and self.review_stamp == stamp: return
            data = json.loads(path.read_text(encoding="utf-8"))
            if path.name == "translation.partial.json":
                from core.incremental_translation import checkpoint_signature
                from core.pipeline import config_hash
                src_path, source_hash, matched = directory / "transcript.json", data.get("source_hash"), True
                if src_path.is_file():
                    source_hash = config_hash([{k: s[k] for k in ("id", "start_ms", "end_ms", "source_text")} for s in json.loads(src_path.read_text(encoding="utf-8"))["segments"]])
                    matched = source_hash == data.get("source_hash")
                if not matched or data.get("translation_config_hash") != checkpoint_signature(config.get("translation", {}), source_hash):
                    path = src_path
                    if not path.exists(): return
                    data, stamp = json.loads(path.read_text(encoding="utf-8")), (str(path), path.stat().st_mtime_ns, job["status"])
            prev_rows = self.review_rows if self.review_job == job_id else []
            self.review_rows, self.review_job, self.review_stamp = validate_segments(data["segments"]), job_id, stamp
            editable = job["status"] == "awaiting_review" or ((job["status"] == "completed" and job["mode"] in ("translate", "transcribe") or config.get("next_action") in ("tts", "region_subtitles") and job["status"] in STOPPED_STATES) and not self._busy(job_id))
            for btn in (self.save_review_button, self.approve_review_button): btn.setEnabled(editable); btn.setVisible(editable)
            self.approve_review_button.setText("Duyệt bản dịch" if job["mode"] == "translate" else "Duyệt lời gốc")
            self.editor_note.setText("Có thể sửa ô Lời gốc trước khi dịch. Bấm timestamp để nghe đối chiếu, rồi Lưu/Duyệt." if editable and job["mode"] == "transcribe" else "Sửa trực tiếp ô bản dịch, sau đó lưu hoặc duyệt." if editable else "Bản dịch được giữ nguyên khi tạo giọng." if config.get("next_action") == "tts" else "Kết quả được lưu tự động trong quá trình dịch.")
            has_tr = any(s["translated_text"].strip() for s in self.review_rows)
            completed = data.get("completed_segments", sum(bool(s["translated_text"].strip()) for s in self.review_rows))
            prefix = "Đã dừng" if job["status"] in STOPPED_STATES else "Đang dịch"
            hint = (f"{prefix} · Đã dịch {completed}/{len(self.review_rows)} đoạn · Còn {len(self.review_rows) - completed} đoạn. Kết quả đã được lưu." if live and job["mode"] == "translate"
                    else "Bấm thời gian để nghe đối chiếu · Nhấp đúp vào bản dịch để sửa." if has_tr
                    else "Chưa có bản dịch: công việc này chỉ nhận diện lời thoại. Bấm ‘Dịch lời thoại này…’ để dịch mà không chạy STT lại." if job["mode"] == "transcribe"
                    else "Chưa có đoạn bản dịch. Kiểm tra kết quả và lỗi của công việc.")
            approx = sum(APPROXIMATION_WARNING in r.get("warnings", []) for r in self.review_rows)
            uncertain = sum(any(w != APPROXIMATION_WARNING for w in r.get("warnings", [])) for r in self.review_rows)
            if approx: hint += f" · {approx} câu dịch gần nghĩa, hiển thị màu vàng để kiểm tra."
            if data.get("ocr"): hint += f" · OCR đã đối chiếu {data['ocr'].get('matched_rows', 0)} đoạn, sửa {len(data['ocr'].get('changes', []))} nhóm câu."
            if uncertain or data.get("warnings"): hint += f" · Cần duyệt lời gốc: {uncertain} đoạn có cảnh báo. " + " ".join(data.get("warnings", []))
            self.review_hint.setText(hint)
            self.translate_button.setEnabled(bool(self.review_rows) and not live)
            self.translate_button.setVisible(bool(self.review_rows) and not live and job["mode"] == "transcribe")
            source = job["local_source"] or job["source_url"] or job_id[:10]
            name = self.repo.task_names().get(job_id) or (Path(source).name if job["local_source"] else "Lời thoại & bản dịch")
            self.review_label.setText(f"{name} · {len(self.review_rows)} đoạn")
            self.review_label.setToolTip(f"{job_id}\n{source}\n" + "\n".join(data.get("warnings", [])))
            self.review_progress.setVisible(job["mode"] == "translate" and completed < len(self.review_rows))
            self.review_progress.setRange(0, max(1, len(self.review_rows))); self.review_progress.setValue(completed)

            time_font, time_color = QFont("Consolas", 9), QColor("#8ea0b8")
            self.editor.setUpdatesEnabled(False)
            try:
                self.editor.setRowCount(len(self.review_rows))
                for i, row in enumerate(self.review_rows):
                    if i < len(prev_rows) and row == prev_rows[i] and incremental and self.editor.item(i, 3) is not None:
                        for col, allow in ((3, editable), (2, editable and job["mode"] == "transcribe")):
                            fl = self.editor.item(i, col).flags()
                            self.editor.item(i, col).setFlags(fl | Qt.ItemFlag.ItemIsEditable if allow else fl & ~Qt.ItemFlag.ItemIsEditable)
                        continue
                    for col, val in enumerate((row["id"], f"{timecode(row['start_ms'])}\n{timecode(row['end_ms'])}", row["source_text"])):
                        cell = readonly_item(val)
                        if col == 1: cell.setFont(time_font); cell.setForeground(time_color)
                        self.editor.setItem(i, col, cell)
                    if editable and job["mode"] == "transcribe":
                        self.editor.item(i, 2).setFlags(self.editor.item(i, 2).flags() | Qt.ItemFlag.ItemIsEditable)
                    if row.get("warnings"): self.editor.item(i, 2).setToolTip("\n".join(row["warnings"]))
                    tr_cell = QTableWidgetItem(row["translated_text"]) if editable else readonly_item(row["translated_text"])
                    tr_cell.setToolTip("\n".join(row.get("warnings", [])))
                    if APPROXIMATION_WARNING in row.get("warnings", []): tr_cell.setForeground(QColor("#f4c269"))
                    self.editor.setItem(i, 3, tr_cell)
                if not incremental or not prev_rows: self.editor.resizeRowsToContents()
                if hasattr(self, "editor_search") and self.editor_search.text().strip(): self.filter_editor_rows(self.editor_search.text())
            finally: self.editor.setUpdatesEnabled(True)
            self.refresh_timeline()
        except Exception as exc:
            if not incremental: self.error(exc)

    def recover_old_translation(self, job_id):
        if job_id in self.recovery_attempted or self.queue.active or self.queue.pending or self._proc_running("recovery"): return
        self.recovery_job, self.recovery_output, self.recovery = job_id, b"", QProcess(self)
        self.recovery_attempted.add(job_id); self.recovery.setWorkingDirectory(str(ROOT))
        self.recovery.readyReadStandardOutput.connect(lambda: setattr(self, "recovery_output", self.recovery_output + bytes(self.recovery.readAllStandardOutput())))
        self.recovery.readyReadStandardError.connect(lambda: self.recovery.readAllStandardError())
        self.recovery.finished.connect(self.recovery_finished)
        self.recovery.start(sys.executable, [str(ROOT / "scripts" / "recover_translation.py"), job_id, "--workspace", str(self.workspace.root)])
        self.statusBar().showMessage("Đang khôi phục bản dịch cũ từ cache trong nền; không gọi AI…")

    def recovery_finished(self, code, status):
        self.recovery_output += bytes(self.recovery.readAllStandardOutput())
        if code == 0:
            if self.review_job == self.recovery_job: self.load_review(self.recovery_job, incremental=True)
            self.statusBar().showMessage("Đã khôi phục cache bản dịch; có thể tiếp tục các đoạn chưa dịch.")
        else: self.statusBar().showMessage("Chưa khôi phục được cache cũ. Có thể chọn Thử lại để kiểm tra checkpoint.")
        if self.closing: QTimer.singleShot(0, self.close)

    def translate_review(self, *, restart=False):
        if not self.review_job: return
        try:
            parent = self.repo.get(self.review_job)
            if self._busy(self.review_job) or (parent["mode"] == "translate" and not restart): return
            allowed = ("completed", "awaiting_review", *STOPPED_STATES) if restart else ("completed", "awaiting_review")
            if parent["status"] not in allowed: raise StudioError("review_state", "Cần transcript đã xử lý xong để dịch.")
            self.save_pending_review(); settings = self.build_config(); settings["translation"].update(read_service(self.workspace))
            notice = "Dịch lại toàn bộ từ lời gốc hiện tại, không nhận diện âm thanh lại. Bản dịch cũ được sao lưu; giọng/Bản sửa cần tạo lại.\n" if restart else ""
            if not self._confirm("Dịch lại qua cloud" if restart else "Dịch transcript qua cloud",
                notice + f"Gửi lời thoại và glossary tới {settings['translation']['provider']} / {settings['translation']['model']} để dịch?\n"
                "Có thể phát sinh phí. App tự dịch đến hết, chia nhỏ khi quá giới hạn và chờ khi bị giới hạn tần suất. Transcript gốc được giữ nguyên."):
                return
            from core.speech_pipeline import prepare_translation
            from storage.credentials import get_key
            if not get_key(settings["translation"]["provider"]):
                raise StudioError("missing_api_key", "Chưa lưu API key. Mở Cài đặt → lưu key của provider dịch rồi thử lại.")
            prepare_translation(self.repo, self.workspace, self.review_job, settings["translation"], restart=restart)
            self.queue.enqueue(self.review_job); self.refresh_jobs(); self.tabs.setCurrentIndex(1)
            self.statusBar().showMessage("Tiếp tục dịch trên task hiện tại; giữ nguyên lời thoại và mã task.")
        except Exception as exc: self.error(exc)

    def save_translation(self, approve):
        if not self.review_job: return
        try:
            job = self.repo.get(self.review_job)
            rows = [{**s, "translated_text": self.editor.item(i, 3).text(),
                     "source_text": self.editor.item(i, 2).text() if job["mode"] == "transcribe" else s["source_text"]} for i, s in enumerate(self.review_rows)]
            output = save_review(self.repo, self.workspace, self.review_job, rows, approve=approve); self.review_rows = rows
            self.statusBar().showMessage("Đã duyệt và lưu: " + str(output) if approve else "Đã lưu bản sửa")
            self.refresh_jobs()
            if approve: self.tabs.setCurrentIndex(1)
        except Exception as exc: self.error(exc)

    def open_voice_library(self): QDesktopServices.openUrl(QUrl("https://openspeaker.ai/app"))

    def save_tts_key(self):
        try:
            save_key("ai33", self.tts_key.text()); self.tts_key.clear()
            self.statusBar().showMessage("Đã lưu key AI33 vào Windows Credential Manager; chưa tạo giọng.")
        except Exception as exc: self.error(exc)

    def save_tts_settings(self):
        try:
            from storage.narration_settings import save_settings
            save_settings(self.workspace, {"voice_id": self.tts_voice.text(), "speed": 1.0, "mix": self.current_mix_settings()})
            self.statusBar().showMessage("Đã lưu giọng AI33 dùng chung. Chọn task có bản dịch → Khác → Tạo giọng.")
        except Exception as exc: self.error(exc)

    def current_mix_settings(self):
        return {"enabled": self.keep_background.isChecked(), "source": self.background_source.currentData(),
                "gain": self.background_gain.value() / 100, "ducking_strength": self.ducking_strength.currentData(),
                "ducking": self.background_ducking.isChecked(), "device": self.background_device.currentText(),
                "allow_model_download": self.background_model_consent.isChecked()}

    def export_selected(self):
        job_id = self.selected_job()
        if not job_id or self._busy(job_id): return
        try:
            self.save_pending_review()
            if not self.valid_revised_preview(job_id):
                raise StudioError("export_preview", "Cần tạo giọng/trộn lại để có Bản sửa hợp lệ trước khi xuất.")
            from core.video_export import prepare_export
            from storage.output_paths import output_directory
            job = self.repo.get(job_id); config = json.loads(job["config_json"])
            name = Path(job["local_source"] or job_id).stem[:100] + "_thuyet_minh.mp4"
            path, _ = QFileDialog.getSaveFileName(self, "Xuất video MP4 · thư mục video riêng", str(output_directory(config, "videos") / name), "Video MP4 (*.mp4)")
            if not path: return
            if not Path(path).suffix: path += ".mp4"
            prepare_export(self.repo, self.workspace, job_id, path, overwrite=True)
            self.queue.enqueue(job_id); self.refresh_jobs(); self.tabs.setCurrentIndex(0)
        except Exception as exc: self.error(exc)

    def begin_region_subtitles(self):
        if not (job_id := self.selected_job()): return
        try:
            self.save_pending_review()
            if self._busy(job_id): raise StudioError("job_busy", "Chờ công việc hiện tại hoàn tất trước khi chọn vùng.")
            from core.narration import translation_input
            translation_input(self.repo, self.workspace, job_id)
            source = self.repo.artifact(job_id, "source")
            path = Path(source["path"]) if source else Path(self.repo.get(job_id)["local_source"] or "")
            if not path.is_file(): raise StudioError("subtitle_source", "Cần video nguồn local để chọn vùng.")
            pos = self.player.position(); self.player.pause(); self.preview_variant.setCurrentIndex(0)
            self.preview_audio_mode = False; self.load_center_video(path); self.player.setPosition(pos)
            self.subtitle_region_job = job_id
            self.video_poster.setSelectionMode(True, getattr(self, "subtitle_selected_region", None))
            self.update_subtitle_effect_controls(); self.region_subtitle_tools.setExpanded(True)
            self.region_subtitle_status.setText("Kéo chuột trên hình video để chọn vùng. Có thể kéo lại; Esc để hủy.")
            self.request_poster(path, pos)
        except Exception as exc: self.error(exc)

    def current_subtitle_style(self):
        from utils.subtitle_style import validate_style
        return validate_style({"font_size": self.region_subtitle_size.value(), "font_name": self.region_subtitle_font.currentFont().family(), "font_color": self.subtitle_font_color})

    def set_subtitle_style(self, style):
        from utils.subtitle_style import resolve_font, validate_style
        style = validate_style(style)
        if style["font_name"] not in QFontDatabase.families():
            QFontDatabase.addApplicationFont(str(resolve_font(style["font_name"])[0]))
        self.region_subtitle_size.setValue(style["font_size"]); self.region_subtitle_font.setCurrentFont(QFont(style["font_name"]))
        self.subtitle_font_color = style["font_color"]; self.region_subtitle_color.setText(style["font_color"])
        self.region_subtitle_color.setStyleSheet(f"border-left: 14px solid {style['font_color']}; padding-left: 8px; text-align: left;")

    def choose_subtitle_color(self):
        if (color := QColorDialog.getColor(QColor(self.subtitle_font_color), self, "Màu phụ đề")).isValid():
            self.set_subtitle_style({**self.current_subtitle_style(), "font_color": color.name()})

    def region_subtitle_selected(self, region):
        if self.subtitle_region_job != self.workspace_job: return
        try:
            from core.region_subtitles import validate_region
            self.subtitle_selected_region = validate_region(region)
            self.region_subtitle_status.setText(f"Vùng đã chọn: rộng {region['w']:.0%}, cao {region['h']:.0%}. Bấm bước 2 để xem kết quả trên Bản sửa.")
            self.region_subtitle_apply.setEnabled(True)
        except StudioError as exc:
            self.subtitle_selected_region = None; self.region_subtitle_apply.setEnabled(False); self.region_subtitle_status.setText(str(exc))

    def cancel_region_selection(self):
        self.video_poster.setSelectionMode(False); self.region_subtitle_status.setText("Đã thoát chọn vùng. Bản sửa chưa thay đổi.")

    def apply_region_subtitles(self, remove=False):
        if not (job_id := self.selected_job()): return
        try:
            self.save_pending_review()
            if not remove and self.region_subtitle_mask.currentData() != "bands" and getattr(self, "subtitle_region_job", None) != job_id:
                raise StudioError("subtitle_region", "Chọn vùng trên đúng video đang mở.")
            from core.region_subtitles import prepare_region_subtitles
            prepare_region_subtitles(self.repo, self.workspace, job_id, getattr(self, "subtitle_selected_region", None), enabled=not remove,
                **self.current_subtitle_style(), blur=self.region_subtitle_blur.value(), mask_mode=self.region_subtitle_mask.currentData(),
                crop_top=self.region_crop_top.value(), crop_bottom=self.region_crop_bottom.value(),
                band_top=self.region_band_top.value(), band_bottom=self.region_band_bottom.value())
            if remove: self.region_crop_top.setValue(0); self.region_crop_bottom.setValue(0)
            self.video_poster.setSelectionMode(False); self.player.stop(); self.preview_variant.setCurrentIndex(0)
            self.queue.enqueue(job_id); self.refresh_jobs()
        except Exception as exc: self.error(exc)

    def update_subtitle_effect_controls(self, *_):
        bands = self.region_subtitle_mask.currentData() == "bands"
        self.region_subtitle_blur.setEnabled(self.region_subtitle_mask.currentData() == "blur")
        self.region_subtitle_blur.setVisible(not bands); self.subtitle_fields.labelForField(self.region_subtitle_blur).setVisible(not bands)
        self.subtitle_bands.setVisible(bands); self.subtitle_crop_tools.setVisible(not bands); self.region_select_button.setVisible(not bands)
        self.region_subtitle_apply.setText("Áp dụng dải đen và phụ đề" if bands else "2. Áp dụng phụ đề")
        self.region_subtitle_apply.setEnabled(self.region_subtitle_tools.isEnabled() and bool(self.workspace_job and self.repo.artifact(self.workspace_job, "translation")) and (bands or bool(getattr(self, "subtitle_selected_region", None))))
        if bands:
            if getattr(self.video_poster, "selecting", False): self.cancel_region_selection()
            self.region_subtitle_status.setText("Chỉnh độ cao hai dải đen; phụ đề sẽ nằm trong dải dưới.")
        elif not getattr(self.video_poster, "selecting", False):
            self.region_subtitle_status.setText("Đã có vùng phụ đề; có thể kéo chọn lại." if getattr(self, "subtitle_selected_region", None) else "Kéo chọn vùng che chữ và đặt phụ đề trên video.")
        self.video_poster.setCropMargins(self.region_crop_top.value(), self.region_crop_bottom.value())

    def remix_selected(self):
        if not (job_id := self.selected_job()): return
        try:
            self.save_pending_review()
            from core.remix import prepare_remix
            prepare_remix(self.repo, self.workspace, job_id, self.current_mix_settings())
            if self.workspace_job == job_id: self.player.stop(); self.preview_variant.setCurrentIndex(0)
            self.queue.enqueue(job_id); self.refresh_jobs(); self.tabs.setCurrentIndex(0)
        except Exception as exc: self.error(exc)

    def narrate_review(self):
        if self.review_job: self.narrate_job(self.review_job)

    def import_narration_selected(self):
        job_id = self.selected_job()
        if not job_id or self._busy(job_id): return
        try:
            self.save_pending_review()
            path, _ = QFileDialog.getOpenFileName(self, "Chọn file thuyết minh có sẵn", "", "Âm thanh (*.wav *.mp3 *.m4a *.aac *.flac *.ogg *.wma *.opus);;Tất cả (*)")
            if not path: return
            from core.import_narration import prepare_import
            mix = {**self.current_mix_settings(), "source": "original", "allow_model_download": False}
            prepare_import(self.repo, self.workspace, job_id, path, mix)
            self.queue.enqueue(job_id); self.tabs.setCurrentIndex(0); self.refresh_jobs()
            self.statusBar().showMessage("Ghép file từ 00:00; giữ nhịp có sẵn, không gọi AI33.")
        except Exception as exc: self.error(exc)

    def narrate_job(self, job_id):
        try:
            if self._busy(job_id): return
            from core.narration import prepare_narration, translation_input
            from core.srt import build_srt
            from storage.credentials import get_key
            from storage.narration_settings import load_mix, load_settings
            if self.review_job == job_id: self.save_pending_review()
            translation_input(self.repo, self.workspace, job_id)
            if not (self.workspace.root / "narration-settings.json").exists():
                self.tabs.setCurrentIndex(4); self.settings_sections.setCurrentIndex(3)
                raise StudioError("tts_voice", "Nhập Voice ID, lưu giọng đọc và key AI33 trước khi tạo thuyết minh.")
            settings, mix = load_settings(self.workspace), load_mix(self.workspace)
            mix["allow_model_download"] = self.background_model_consent.isChecked()
            if not get_key("ai33"):
                self.tabs.setCurrentIndex(4); self.settings_sections.setCurrentIndex(3)
                raise StudioError("missing_api_key", "Lưu API key AI33 trong tab Giọng đọc trước khi tạo thuyết minh.")
            rows = json.loads((self.workspace.owned(job_id) / "translation.json").read_text(encoding="utf-8"))["segments"]
            srt = build_srt(rows)
            approx = sum(APPROXIMATION_WARNING in r.get("warnings", []) for r in rows)
            approx_note = f"Có {approx} câu dịch gần nghĩa theo ngữ cảnh; cần kiểm tra nội dung trước khi tạo giọng.\n" if approx else ""
            bg_note = (f"Giữ âm thanh gốc nhỏ cố định suốt video (mức {mix['ducking_strength']}); không cần Demucs.\n" if mix["enabled"] and mix["source"] == "original"
                       else f"Giữ nhạc tách {mix['gain']:.0%}; có thể sót giọng, cần nghe kiểm tra.\n" if mix["enabled"] else "Bản sửa chỉ dùng thuyết minh.\n")
            if not self._confirm("Tạo thuyết minh AI33",
                approx_note + f"Gửi một SRT {len(srt):,} ký tự gồm {len(rows)} đoạn tới AI33/OpenSpeaker?\nGiọng: {settings['voice_id']} · Tốc độ SRT: 1.0\n"
                "Tối đa một yêu cầu tạo giọng cho toàn file; SRT/giọng không đổi sẽ dùng cache. Có thể phát sinh credits.\n"
                "AI33 tự căn theo timestamp và tăng tốc câu dài. Sửa một câu cũng cần tạo lại toàn SRT; không dùng cache từng câu cũ.\n"
                "Theo tài liệu AI33, SRT tính cả timestamp và có hệ số 1.2× so với văn bản thường.\n" + bg_note +
                "Dừng trong ứng dụng không đảm bảo dừng tính phí trên AI33. Tiếp tục dùng lại mã xử lý đã lưu."):
                return
            prepare_narration(self.repo, self.workspace, job_id, settings, mix=mix)
            self.queue.enqueue(job_id); self.refresh_jobs(); self.tabs.setCurrentIndex(1)
            self.statusBar().showMessage("Đang tạo thuyết minh AI33 trên cùng task.")
        except Exception as exc: self.error(exc)

    def listen_narration(self, job_id):
        if self.valid_revised_preview(job_id):
            self.preview_audio_mode = False; self.preview_variant.setCurrentIndex(1); self.workspace_selection_changed(); self.play_video(); return
        art = self.repo.artifact(job_id, "tts")
        if art and Path(art["path"]).is_file():
            self.preview_audio_mode = True; self.preview_caption.setText("Đang nghe thuyết minh AI33 · chưa đồng bộ video")
            self.player.setSource(QUrl.fromLocalFile(art["path"])); self.tabs.setCurrentIndex(3); self.player.play()

    def preview_selected(self):
        if (job := self.selected_job()) and (art := self.repo.artifact(job, "source")) and Path(art["path"]).is_file():
            self.preview_audio_mode = False; self.load_center_video(art["path"]); self.tabs.setCurrentIndex(3); self.play_video()

    def open_folder(self):
        if (job_id := self.selected_job()):
            job = self.repo.get(job_id)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(job["output_path"]).parent if job["output_path"] else self.workspace.owned(job_id))))

    def save_api_key(self):
        try:
            save_key(self.provider.currentText(), self.api_key.text()); self.api_key.clear()
            self.statusBar().showMessage("Đã lưu API key vào Windows Credential Manager")
        except Exception as exc: self.error(exc)

    def choose_cookie_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file cookies.txt (Netscape)", self.cookie_file.text(), "Cookie (*.txt);;Tất cả (*)")
        if path:
            self.cookie_file.setText(path)
            self.cookie_source.setCurrentIndex(self.cookie_source.findData("file"))

    def open_youtube_seo(self):
        job_id = self.selected_job()
        if not job_id or self._busy(job_id):
            return
        try:
            self.save_pending_review()
            from app.seo_dialog import YouTubeSeoDialog
            dialog = YouTubeSeoDialog(self.repo, self.workspace, job_id, parent=self)
            dialog.exec()
        except Exception as exc:
            self.error(exc)

    def open_browser_login(self):
        try:
            from app.browser_login import BrowserLoginDialog
            raw = self.source.text().lower()
            initial = ("https://www.bilibili.com/" if ("bilibili" in raw or "b23.tv" in raw or "bili2233" in raw)
                       else "https://www.youtube.com/" if ("youtube" in raw or "youtu.be" in raw)
                       else "https://www.douyin.com/")
            dialog = BrowserLoginDialog(self.workspace, initial_url=initial, parent=self)
            if dialog.exec() and dialog.saved:
                self.cookie_source.setCurrentIndex(self.cookie_source.findData("app"))
                save_download_settings(self.workspace, {"cookie_source": "app", "cookie_file": ""})
                self.refresh_app_cookie_status()
                self.statusBar().showMessage("Đã lưu phiên trình duyệt trong app; sẵn sàng tải URL Douyin / Bilibili.")
        except ImportError:
            self.error(StudioError("missing_webengine", "Thiếu PySide6 QtWebEngine. Hãy dùng tùy chọn File cookies.txt hoặc Firefox."))
        except Exception as exc:
            self.error(exc)

    def clear_browser_session(self):
        if not self._confirm("Xóa phiên đăng nhập", "Xóa cookie đã lưu từ trình duyệt trong app?"):
            return
        clear_app_cookies(self.workspace)
        if self.cookie_source.currentData() == "app":
            self.cookie_source.setCurrentIndex(self.cookie_source.findData("none"))
            save_download_settings(self.workspace, {"cookie_source": "none", "cookie_file": ""})
        self.refresh_app_cookie_status()
        self.statusBar().showMessage("Đã xóa phiên đăng nhập trong app.")

    def refresh_app_cookie_status(self):
        if not hasattr(self, "app_cookie_status"): return
        from app.browser_login import format_session_status
        summary = app_cookie_summary(self.workspace)
        self.app_cookie_status.setText("Phiên trong app: " + format_session_status(summary) if summary["exists"] else "Chưa lưu phiên trình duyệt trong app.")
        self.clear_app_cookies_button.setEnabled(summary["exists"])

    def current_download_settings(self):
        return {"cookie_source": self.cookie_source.currentData(), "cookie_file": self.cookie_file.text().strip()}

    def store_settings(self):
        try:
            settings = self.build_config(); self.store_shared_service()
            save_download_settings(self.workspace, self.current_download_settings())
            self.refresh_app_cookie_status()
            settings.pop("cloud_consent", None); settings.pop("rights_confirmed", None)
            settings["stt"]["allow_model_download"] = False
            if settings.get("automatic"): settings["automatic"]["consent"] = False
            atomic_json(self.workspace.root / "settings.json", settings); self.statusBar().showMessage("Đã lưu cài đặt")
        except Exception as exc: self.error(exc)

    def load_settings(self):
        dl = load_download_settings(self.workspace)
        if (idx := self.cookie_source.findData(dl["cookie_source"])) >= 0: self.cookie_source.setCurrentIndex(idx)
        self.cookie_file.setText(dl["cookie_file"])
        self.refresh_app_cookie_status()
        path = self.workspace.root / "settings.json"
        if not path.exists(): return
        try:
            from core.ocr_subtitles import available
            s = json.loads(path.read_text(encoding="utf-8"))
            stt, tr = s.get("stt", {}), s.get("translation", {})
            self.approximate_translation.setChecked(tr.get("uncertainty_mode", "approximate") == "approximate")
            self.stt_model.setText(stt.get("model", "small")); self.device.setCurrentText(stt.get("device", "cpu"))
            self.ocr_recognition.setChecked(stt.get("ocr", available())); self.language.setText(stt.get("language", ""))
            self.set_translation_fields(tr); self.target.setText(tr.get("target", "vi"))
            self.glossary.setPlainText(json.dumps(tr.get("glossary", {}), ensure_ascii=False, indent=2))
            self.output.setText(s.get("output_dir", self.output.text())); self.timeout.setText(str(s.get("limits", {}).get("timeout", 1800)))
            self.set_subtitle_style(s.get("subtitle_style", {}))
            self.automatic_subtitles.setCurrentIndex(self.automatic_subtitles.findData(s.get("automatic", {}).get("subtitles", "auto")))
            if (idx := self.mode.findData("download")) >= 0: self.mode.setCurrentIndex(idx)
            self.set_translation_service_fields(read_service(self.workspace))
        except (ValueError, TypeError, AttributeError):
            self.statusBar().showMessage("Không đọc được cài đặt; đang dùng mặc định.")

    def analyze(self):
        self.metadata_section.show(); self.metadata_section.setExpanded(True)
        try:
            if not self.rights.isChecked(): raise StudioError("rights_required", "Cần xác nhận quyền sử dụng trước khi phân tích.")
            raw = self.source.text().strip()
            url = validate_url(normalize_source_url(extract_url(raw) or raw), resolve=False)
            self.analysis, self.analysis_cancel = QProcess(self), self.workspace.root / "analysis-cancel.request"
            self.analysis_cancel.unlink(missing_ok=True); self.analysis.setWorkingDirectory(str(ROOT))
            self.analysis_output, self.analysis_error = b"", b""
            self.analysis.readyReadStandardOutput.connect(self.read_analysis)
            self.analysis.readyReadStandardError.connect(lambda: setattr(self, "analysis_error", self.analysis_error + bytes(self.analysis.readAllStandardError())))
            self.analysis.finished.connect(self.analysis_finished)
            self.analysis.errorOccurred.connect(lambda e: self.metadata.setPlainText("Không khởi động được tiến trình phân tích") if e == QProcess.ProcessError.FailedToStart else None)
            self.analyze_button.setEnabled(False); self.metadata.setPlainText("Đang đọc metadata từ nền tảng…")
            self.analysis.start(sys.executable, ["-m", "app.cli", "--workspace", str(self.workspace.root),
                                                 "--cancel-file", str(self.analysis_cancel), "analyze", url, "--confirm-rights", "--timeout", "90"])
        except Exception as exc: self.error(exc)

    def read_analysis(self): self.analysis_output += bytes(self.analysis.readAllStandardOutput())

    def analysis_finished(self, code, status):
        self.analysis_cancel.unlink(missing_ok=True); self.read_analysis(); self.analysis_error += bytes(self.analysis.readAllStandardError())
        if code == 0:
            try: self.metadata.setPlainText(json.dumps(json.loads(self.analysis_output), ensure_ascii=False, indent=2))
            except ValueError: self.metadata.setPlainText("Metadata không hợp lệ.")
        else:
            try: self.metadata.setPlainText(json.loads(self.analysis_error.splitlines()[-1]).get("message", "Không phân tích được URL"))
            except (ValueError, IndexError): self.metadata.setPlainText("Không phân tích được URL. Kiểm tra mạng và quyền truy cập.")
        self.analyze_button.setEnabled(not self.queue.active)
        if self.closing: QTimer.singleShot(0, self.close)

    def on_idle(self):
        if self.closing: QTimer.singleShot(0, self.close)

    def force_shutdown(self):
        if self.window_closed or not self.closing: return
        if self.queue.active and self.queue.process.state() == QProcess.ProcessState.NotRunning:
            self.queue.finished(1, QProcess.ExitStatus.CrashExit)
        self.shutdown_killers = getattr(self, "shutdown_killers", [])
        for process in [self.queue.process] + [getattr(self, n, None) for n in ("analysis", "catalog", "recovery")]:
            if process is None or process.state() == QProcess.ProcessState.NotRunning: continue
            if os.name == "nt" and (pid := int(process.processId())):
                killer = QProcess(self); self.shutdown_killers.append(killer)
                killer.finished.connect(lambda *_: QTimer.singleShot(0, self.close))
                killer.start("taskkill", ["/PID", str(pid), "/T", "/F"])
            else: process.kill()
        QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.window_closed: return event.accept()
        if self.close_in_progress: return event.ignore()
        self.close_in_progress = True
        try:
            if not self.closing:
                self.timer.stop()
                try: self.save_pending_review()
                except Exception as exc:
                    self.error(exc); self.timer.start(); return event.ignore()
            for name in ("poster_process", "duration_process"):
                if self._proc_running(name): getattr(self, name).kill(); getattr(self, name).waitForFinished(1000)
            procs = [getattr(self, n, None) for n in ("analysis", "catalog", "recovery")]
            if self.queue.active or any(p is not None and p.state() != QProcess.ProcessState.NotRunning for p in procs):
                event.ignore()
                if not self.closing:
                    self.closing = True; self.queue.begin_shutdown()
                    if hasattr(self, "analysis_cancel"): self.analysis_cancel.write_text("cancel", encoding="ascii")
                    if os.name != "nt":
                        for p in procs:
                            if p is not None and p.state() != QProcess.ProcessState.NotRunning: p.terminate()
                    self.statusBar().showMessage("Đang dừng tiến trình và đóng ứng dụng…")
                    QTimer.singleShot(6000, self.force_shutdown); QTimer.singleShot(0, self.close)
                return
            self.timer.stop(); self.window_closed = True
            self.player.stop(); self.player.setSource(QUrl()); self.player.setVideoOutput(None); self.player.setAudioOutput(None)
            self.repo.close(); event.accept()
        finally: self.close_in_progress = False


STYLE = """
QMainWindow, QWidget { background: #11151d; color: #dfe7f3; font-family: 'Segoe UI'; font-size: 12px; }
QFrame#topBar, QFrame#sourceBar { background: #171d28; border: 1px solid #263143; border-radius: 8px; }
QFrame#topBar QLabel, QFrame#sourceBar QLabel, QWidget#libraryPane QLabel, QWidget#previewPane QLabel, QWidget#toolPane QLabel, QFrame#card QLabel, QFrame#card QCheckBox, QFrame#accentCard QLabel, QFrame#accentCard QCheckBox, QWidget#disclosureBody { background: transparent; }
QFrame#topBar QLabel#brandIcon { background: #2f6feb; color: #ffffff; font-size: 11px; font-weight: 700; border-radius: 6px; }
QLabel#brandTitle { font-size: 14px; font-weight: 700; color: #f0f5fd; padding: 0 2px; }
QFrame#topBar QLabel#headerPill { background: #1e2736; color: #9bb0cb; border: 1px solid #2e3b50; border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 600; }
QFrame#topBar QLabel#headerPill[state="running"] { background: #18314d; color: #7cc0ff; border-color: #36699e; }
QWidget#libraryPane, QWidget#previewPane, QWidget#toolPane { background: #171d28; border: 1px solid #263143; border-radius: 8px; }
QLabel#viewerTitle { font-size: 13px; font-weight: 600; color: #edf3fc; }
QStackedWidget#videoStage { background: #0b0e14; border: 1px solid #202838; border-radius: 6px; }
QLabel#videoPlaceholder { background: #0b0e14; color: #8b9bb3; font-size: 13px; border-radius: 6px; }
QFrame#segmentedBar { background: #10141c; border: 1px solid #253042; border-radius: 7px; }
QPushButton#segmentTab { background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 6px 10px; color: #93a4bc; font-weight: 600; }
QPushButton#segmentTab:hover { color: #e6eef9; background: #1b2332; }
QPushButton#segmentTab:checked { background: #273954; border-color: #4672ad; color: #f4f8ff; }
QFrame#card { background: #1c2331; border: 1px solid #2b374b; border-radius: 7px; }
QFrame#accentCard { background: #192436; border: 1px solid #324c70; border-radius: 7px; }
QLabel#title { font-size: 20px; font-weight: 600; color: #eef4fc; padding-bottom: 6px; }
QLabel#subtitle { color: #9eb0c8; padding-bottom: 10px; }
QLabel#sectionTitle { font-size: 13px; font-weight: 600; color: #eef4fc; }
QLabel#muted { color: #94a4bc; font-size: 11.5px; }
QLabel#emptyHint { color: #7f90a8; font-size: 11.5px; padding: 18px 8px; }
QLabel#eyebrow { color: #7f91ab; font-size: 10.5px; font-weight: 700; letter-spacing: 0.5px; padding: 2px 0; }
QLabel#eyebrowAccent { color: #75b7ff; font-size: 10.5px; font-weight: 700; letter-spacing: 0.6px; }
QLabel#timecode { color: #f5a65b; font-family: 'Consolas'; font-size: 12px; font-weight: 600; }
QWidget#libraryPane QLabel#countBadge { background: #222c3d; color: #b8c9e0; border: 1px solid #324158; border-radius: 9px; padding: 1px 8px; font-size: 11px; font-weight: 600; min-width: 18px; }
QWidget#toolPane QLabel#statusBadge { background: #141a24; color: #c2d0e4; border: 1px solid #2c394d; border-radius: 6px; padding: 5px 9px; font-weight: 600; }
QWidget#toolPane QLabel#statusBadge[tone="revised"], QWidget#toolPane QLabel#statusBadge[tone="completed"] { background: #142c27; color: #63ddb5; border-color: #255a4e; }
QWidget#toolPane QLabel#statusBadge[tone="running"] { background: #152b45; color: #7cc0ff; border-color: #2f5e94; }
QWidget#toolPane QLabel#statusBadge[tone="attention"] { background: #2f2719; color: #f6c96e; border-color: #5e4b25; }
QWidget#toolPane QLabel#statusBadge[tone="error"] { background: #331d21; color: #f59494; border-color: #6b353c; }
QWidget#toolPane QLabel#qaBadge { background: #142a25; color: #74d9b8; border: 1px solid #234f44; border-radius: 5px; padding: 7px 9px; font-size: 11px; }
QWidget#toolPane QLabel#warning, QLabel#warning { color: #f4d08c; background: #2f261c; border: 1px solid #59462a; border-radius: 6px; padding: 8px 10px; }
QTabWidget#editDock::pane { background: #171d28; border: 1px solid #263143; border-radius: 8px; top: -1px; }
QTabWidget#settingsSections::pane { border: 0; background: transparent; }
QTabBar::tab { padding: 7px 16px; margin-right: 4px; background: #131822; color: #8d9db5; border: 1px solid transparent; border-top-left-radius: 6px; border-top-right-radius: 6px; border-bottom: 2px solid transparent; font-weight: 600; }
QTabBar::tab:hover { color: #dce6f5; background: #1c2432; }
QTabBar::tab:selected { color: #f4f8ff; background: #171d28; border-color: #263143; border-bottom: 2px solid #4ea1ff; }
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #10141c; color: #e4ecf8; border: 1px solid #2c384c; border-radius: 6px; padding: 6px 8px; selection-background-color: #2c5282; }
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover { border-color: #3e506b; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #4ea1ff; }
QComboBox QAbstractItemView { background: #18202e; color: #e4ecf8; border: 1px solid #35455e; selection-background-color: #2a4972; outline: 0; padding: 4px; }
QPushButton, QToolButton { background: #222b3b; color: #e4ecf8; border: 1px solid #334259; border-radius: 6px; padding: 7px 12px; font-weight: 500; }
QPushButton:hover, QToolButton:hover { background: #2c384d; border-color: #465a78; }
QPushButton:pressed, QToolButton:pressed { background: #1b2330; }
QPushButton:checked, QToolButton:checked { background: #273e5c; border-color: #548bd4; }
QPushButton:disabled, QToolButton:disabled { background: #1a202c; border-color: #263042; color: #5e6f86; }
QPushButton#compactButton { padding: 5px 10px; }
QPushButton#primary { background: #2d66be; border: 1px solid #4883db; color: #ffffff; font-weight: 600; padding: 7px 14px; }
QPushButton#primary:hover { background: #3875d4; border-color: #5e97eb; }
QPushButton#primary:pressed { background: #2454a1; }
QPushButton#primary:disabled { background: #1d2c40; border-color: #293d57; color: #667b96; }
QPushButton:focus, QToolButton:focus { border: 1px solid #58b8ff; }
QToolButton#splitButton { padding: 7px 28px 7px 12px; font-weight: 600; }
QToolButton#splitButton::menu-button { width: 22px; border-left: 1px solid #384963; border-top-right-radius: 6px; border-bottom-right-radius: 6px; }
QToolButton#splitButton::menu-button:hover { background: #34445e; }
QToolButton#menuPill { padding: 7px 22px 7px 12px; }
QToolButton#menuPill::menu-indicator { subcontrol-origin: padding; subcontrol-position: right center; right: 7px; }
QToolButton#disclosure { background: transparent; border: 0; border-radius: 5px; color: #c2d1e6; font-weight: 600; padding: 6px 4px; text-align: left; }
QToolButton#disclosure:hover { background: #232c3d; color: #eef4fc; }
QToolButton#taskMenu { background: transparent; border: 1px solid transparent; border-radius: 5px; color: #93a6c0; font-size: 14px; font-weight: 700; padding: 0; }
QToolButton#taskMenu:hover { background: #29364a; border-color: #3c4f6b; color: #f0f5fd; }
QToolButton#taskMenu::menu-indicator { image: none; width: 0; }
QSlider::groove:horizontal, QSlider::add-page:horizontal { height: 6px; background: #232d3d; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #4ea1ff; border-radius: 3px; }
QSlider::handle:horizontal { background: #e8f1ff; border: 2px solid #4ea1ff; width: 12px; height: 12px; margin: -5px 0; border-radius: 7px; }
QSlider::handle:horizontal:hover { background: #ffffff; border-color: #7cc0ff; }
QCheckBox { spacing: 7px; padding: 3px 0; color: #d7e2f0; }
QTableWidget#libraryTable { background: transparent; border: 0; outline: 0; selection-background-color: transparent; }
QTableWidget#libraryTable::item, QTableWidget#libraryTable::item:selected { background: transparent; border: 0; padding: 0; }
QTableWidget#transcriptTable { background: #10141c; alternate-background-color: #151b26; border: 1px solid #263143; border-radius: 6px; selection-background-color: #243b59; selection-color: #f4f8ff; outline: 0; }
QTableWidget#transcriptTable::item { padding: 7px 9px; border-bottom: 1px solid #1e2636; }
QHeaderView::section { background: #1b2332; color: #a9bad1; font-weight: 600; padding: 7px 9px; border: 0; border-bottom: 1px solid #2b374b; }
QMenu { background: #192231; color: #e4ecf8; border: 1px solid #364761; border-radius: 7px; padding: 5px; }
QMenu::item { padding: 7px 18px; border-radius: 4px; }
QMenu::item:selected { background: #2a4a73; color: #ffffff; }
QMenu::separator { height: 1px; background: #2b384d; margin: 4px 8px; }
QToolTip { background: #1d2738; color: #eef4fc; border: 1px solid #3c506e; border-radius: 5px; padding: 5px 8px; }
QSplitter::handle { background: transparent; width: 6px; height: 6px; }
QSplitter::handle:hover { background: #386196; border-radius: 3px; }
QScrollArea { border: 0; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px 0; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 0 2px; }
QScrollBar::handle { background: #36445a; min-height: 28px; min-width: 28px; border-radius: 4px; }
QScrollBar::handle:hover { background: #4c607e; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { width: 0; height: 0; background: none; }
QStatusBar { background: #11151d; color: #8495ad; font-size: 11px; border-top: 1px solid #1e2636; }
QProgressBar { background: #10141c; color: #dce7f5; border: 1px solid #2b394f; border-radius: 5px; text-align: center; font-size: 11px; font-weight: 600; }
QProgressBar::chunk { background: #2f81d9; border-radius: 4px; }
"""


def main(workspace=Path(".studio")):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("AI Video Studio"); app.setStyle("Fusion"); app.setStyleSheet(STYLE)
    try: window = StudioWindow(workspace)
    except Exception as exc:
        QMessageBox.critical(None, "Không mở được AI Video Studio", str(exc) if isinstance(exc, StudioError) else "Kiểm tra workspace và dependency.")
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
