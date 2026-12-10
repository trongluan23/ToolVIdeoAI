"""Native PySide6 YouTube SEO assistant dialog (AI generation + free prompt copy)."""
import json
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
    QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from core.youtube_seo import (
    build_free_prompt,
    collect_video_context,
    format_full_description,
    format_timestamp,
    load_saved_seo,
    save_seo_package,
)
from storage.credentials import get_key
from storage.output_paths import output_directory
from storage.seo_settings import (
    CATEGORIES,
    VIDEO_FORMATS,
    load_seo_settings,
    save_seo_settings,
    validate_seo_settings,
)
from storage.translation_settings import read_service
from utils.common import StudioError, atomic_json
from workers.qt_jobs import ROOT


class YouTubeSeoDialog(QDialog):
    """Generate, edit and copy YouTube Title, Description, Chapters, Hashtags and Tags."""

    def __init__(self, repo, workspace, job_id, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.workspace = workspace
        self.job_id = job_id
        self.context = collect_video_context(repo, workspace, job_id)
        self.saved_options = load_seo_settings(workspace)
        self.package = load_saved_seo(workspace, job_id)
        self.last_txt_path = None
        self.proc = None
        self.proc_out = b""
        self.options_tmp = workspace.owned(job_id) / ".seo-options.tmp.json"

        self.setWindowTitle("Tạo SEO YouTube · AI Video Studio")
        self.resize(920, 720)
        self.setMinimumSize(760, 580)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Video context summary banner
        info_card = QFrame()
        info_card.setObjectName("card")
        info_lay = QVBoxLayout(info_card)
        info_lay.setContentsMargins(12, 10, 12, 10)
        info_lay.setSpacing(4)
        dur = format_timestamp(int(self.context["duration"] * 1000)) if self.context.get("duration") else "chưa rõ"
        fmt_txt = "YouTube Shorts (dọc/ngắn)" if self.context["detected_format"] == "shorts" else "Video dài (16:9)"
        text_status = {
            "translation": f"Đã có {self.context['segment_count']} đoạn bản dịch tiếng Việt",
            "partial": f"Đang có {self.context['segment_count']} đoạn dịch tạm (partial)",
            "transcript": f"Chưa dịch — sẽ dùng {self.context['segment_count']} đoạn lời gốc",
            "none": "Chưa có lời thoại — sẽ tạo khung SEO theo tiêu đề video",
        }[self.context["text_kind"]]
        title_lbl = QLabel(f"Video: {self.context['title']}")
        title_lbl.setObjectName("sectionTitle")
        title_lbl.setWordWrap(True)
        meta_lbl = QLabel(f"Thời lượng: {dur} · Gợi ý định dạng: {fmt_txt} · {text_status}")
        meta_lbl.setObjectName("muted")
        meta_lbl.setWordWrap(True)
        info_lay.addWidget(title_lbl)
        info_lay.addWidget(meta_lbl)
        root.addWidget(info_card)

        # Channel & SEO configuration
        cfg_card = QFrame()
        cfg_card.setObjectName("card")
        cfg_lay = QVBoxLayout(cfg_card)
        cfg_lay.setContentsMargins(12, 10, 12, 10)
        cfg_lay.setSpacing(8)

        row_top = QHBoxLayout()
        row_top.setSpacing(12)
        left_form = QFormLayout()
        left_form.setSpacing(6)
        right_form = QFormLayout()
        right_form.setSpacing(6)

        self.format_combo = QComboBox()
        for key, text in VIDEO_FORMATS:
            self.format_combo.addItem(text, key)
        self.format_combo.setCurrentIndex(max(0, self.format_combo.findData(self.saved_options["video_format"])))

        self.category_combo = QComboBox()
        for key, text in CATEGORIES:
            self.category_combo.addItem(text, key)
        self.category_combo.setCurrentIndex(max(0, self.category_combo.findData(self.saved_options["category"])))

        self.channel_name = QLineEdit(self.saved_options["channel_name"])
        self.channel_name.setPlaceholderText("Ví dụ: Hoạt Hình Tu Tiên VN (tùy chọn)")
        self.tone_input = QLineEdit(self.saved_options["tone"])
        self.tone_input.setPlaceholderText("Ví dụ: cuốn hút, tự nhiên, không giật tít quá đà")

        left_form.addRow("Định dạng", self.format_combo)
        left_form.addRow("Thể loại", self.category_combo)
        right_form.addRow("Tên kênh", self.channel_name)
        right_form.addRow("Phong cách", self.tone_input)
        row_top.addLayout(left_form, 1)
        row_top.addLayout(right_form, 1)
        cfg_lay.addLayout(row_top)

        footer_row = QHBoxLayout()
        footer_row.setSpacing(8)
        footer_lbl = QLabel("Chân mô tả cố định của kênh (tự ghép vào cuối mô tả):")
        footer_lbl.setObjectName("muted")
        self.save_defaults_btn = QPushButton("Lưu mẫu kênh")
        self.save_defaults_btn.setObjectName("compactButton")
        self.save_defaults_btn.clicked.connect(self.save_channel_defaults)
        footer_row.addWidget(footer_lbl, 1)
        footer_row.addWidget(self.save_defaults_btn)
        cfg_lay.addLayout(footer_row)

        self.footer_edit = QPlainTextEdit(self.saved_options["channel_footer"])
        self.footer_edit.setPlaceholderText("Ví dụ: Đăng ký kênh để xem tập mới mỗi ngày!\nLưu ý: Nội dung được biên dịch & lồng tiếng...")
        self.footer_edit.setMaximumHeight(64)
        cfg_lay.addWidget(self.footer_edit)
        root.addWidget(cfg_card)

        # Primary action row
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.generate_btn = QPushButton("Tạo SEO bằng AI…")
        self.generate_btn.setObjectName("primary")
        self.generate_btn.clicked.connect(self.generate_with_ai)
        self.cancel_btn = QPushButton("Hủy")
        self.cancel_btn.clicked.connect(self.cancel_generation)
        self.cancel_btn.hide()
        self.copy_prompt_btn = QPushButton("Sao chép Prompt miễn phí (ChatGPT / Gemini web)")
        self.copy_prompt_btn.clicked.connect(self.copy_free_prompt)
        self.open_folder_btn = QPushButton("Mở thư mục SEO")
        self.open_folder_btn.clicked.connect(self.open_seo_folder)
        actions.addWidget(self.generate_btn)
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.copy_prompt_btn)
        actions.addStretch()
        actions.addWidget(self.open_folder_btn)
        root.addLayout(actions)

        self.status_label = QLabel("Chọn “Tạo SEO bằng AI…” (dùng key Gemini/OpenAI đã lưu) hoặc “Sao chép Prompt miễn phí” để dán vào web AI.")
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        # Result tabs
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # Tab 1: Titles
        t_page = QWidget()
        t_lay = QVBoxLayout(t_page)
        t_lay.setSpacing(8)
        self.titles_list = QListWidget()
        t_lay.addWidget(self.titles_list, 1)
        t_btns = QHBoxLayout()
        self.copy_title_btn = QPushButton("Sao chép tiêu đề đang chọn")
        self.copy_title_btn.setObjectName("primary")
        self.copy_title_btn.clicked.connect(self.copy_selected_title)
        self.copy_all_titles_btn = QPushButton("Sao chép tất cả tiêu đề")
        self.copy_all_titles_btn.clicked.connect(self.copy_all_titles)
        t_btns.addWidget(self.copy_title_btn)
        t_btns.addWidget(self.copy_all_titles_btn)
        t_btns.addStretch()
        t_lay.addLayout(t_btns)
        self.tabs.addTab(t_page, "1. Tiêu đề")

        # Tab 2: Full Description + Chapters
        d_page = QWidget()
        d_lay = QVBoxLayout(d_page)
        d_lay.setSpacing(8)
        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setPlaceholderText("Mô tả hoàn chỉnh (2 dòng mở đầu + tóm tắt + mốc thời gian + chân mô tả + hashtag) sẽ hiện ở đây.")
        self.desc_edit.textChanged.connect(self._update_counters)
        d_lay.addWidget(self.desc_edit, 1)
        d_btns = QHBoxLayout()
        self.desc_counter = QLabel("0 / 5000 ký tự")
        self.desc_counter.setObjectName("muted")
        self.copy_desc_btn = QPushButton("Sao chép Mô tả hoàn chỉnh")
        self.copy_desc_btn.setObjectName("primary")
        self.copy_desc_btn.clicked.connect(lambda: self._copy_text(self.desc_edit.toPlainText(), "Đã sao chép Mô tả hoàn chỉnh."))
        self.save_edits_btn = QPushButton("Lưu chỉnh sửa vào file .txt")
        self.save_edits_btn.clicked.connect(self.save_manual_edits)
        d_btns.addWidget(self.desc_counter)
        d_btns.addStretch()
        d_btns.addWidget(self.save_edits_btn)
        d_btns.addWidget(self.copy_desc_btn)
        d_lay.addLayout(d_btns)
        self.tabs.addTab(d_page, "2. Mô tả & Mốc thời gian")

        # Tab 3: Hashtags & Tags
        h_page = QWidget()
        h_lay = QVBoxLayout(h_page)
        h_lay.setSpacing(8)
        h_lay.addWidget(QLabel("Hashtag (3–5 hashtag, đã tự ghép cuối mô tả):"))
        h_row = QHBoxLayout()
        self.hashtags_edit = QLineEdit()
        self.hashtags_edit.setPlaceholderText("#hoathinh #tutien #reviewphim")
        self.copy_hashtags_btn = QPushButton("Sao chép Hashtag")
        self.copy_hashtags_btn.clicked.connect(lambda: self._copy_text(self.hashtags_edit.text(), "Đã sao chép Hashtag."))
        h_row.addWidget(self.hashtags_edit, 1)
        h_row.addWidget(self.copy_hashtags_btn)
        h_lay.addLayout(h_row)

        h_lay.addWidget(QLabel("Thẻ từ khóa (Tags — dán vào ô Thẻ trong YouTube Studio, giới hạn 500 ký tự):"))
        self.tags_edit = QPlainTextEdit()
        self.tags_edit.setPlaceholderText("từ khóa 1, từ khóa 2, ...")
        self.tags_edit.textChanged.connect(self._update_counters)
        h_lay.addWidget(self.tags_edit, 1)
        tg_row = QHBoxLayout()
        self.tags_counter = QLabel("0 / 500 ký tự")
        self.tags_counter.setObjectName("muted")
        self.copy_tags_btn = QPushButton("Sao chép Tags")
        self.copy_tags_btn.setObjectName("primary")
        self.copy_tags_btn.clicked.connect(lambda: self._copy_text(self.tags_edit.toPlainText(), "Đã sao chép danh sách Tags."))
        tg_row.addWidget(self.tags_counter)
        tg_row.addStretch()
        tg_row.addWidget(self.copy_tags_btn)
        h_lay.addLayout(tg_row)
        self.tabs.addTab(h_page, "3. Hashtag & Tags")

        # Tab 4: Thumbnail & Pinned comment
        x_page = QWidget()
        x_lay = QVBoxLayout(x_page)
        x_lay.setSpacing(8)
        x_lay.addWidget(QLabel("Gợi ý chữ ngắn trên Thumbnail (2–5 chữ):"))
        self.thumb_list = QListWidget()
        self.thumb_list.setMaximumHeight(130)
        x_lay.addWidget(self.thumb_list)
        tb_row = QHBoxLayout()
        self.copy_thumb_btn = QPushButton("Sao chép chữ Thumbnail đang chọn")
        self.copy_thumb_btn.clicked.connect(self.copy_selected_thumb)
        tb_row.addWidget(self.copy_thumb_btn)
        tb_row.addStretch()
        x_lay.addLayout(tb_row)

        x_lay.addWidget(QLabel("Bình luận ghim gợi ý (kéo tương tác dưới video):"))
        self.pinned_edit = QPlainTextEdit()
        self.pinned_edit.setMaximumHeight(100)
        x_lay.addWidget(self.pinned_edit)
        pn_row = QHBoxLayout()
        self.copy_pinned_btn = QPushButton("Sao chép Bình luận ghim")
        self.copy_pinned_btn.setObjectName("primary")
        self.copy_pinned_btn.clicked.connect(lambda: self._copy_text(self.pinned_edit.toPlainText(), "Đã sao chép Bình luận ghim."))
        pn_row.addWidget(self.copy_pinned_btn)
        pn_row.addStretch()
        x_lay.addLayout(pn_row)
        x_lay.addStretch(1)
        self.tabs.addTab(x_page, "4. Thumbnail & Bình luận")

        if self.package:
            self._populate_package(self.package)
            self.status_label.setText("Đã tải lại kết quả SEO đã tạo trước đó cho video này (không tốn thêm API).")

    def current_options(self):
        return validate_seo_settings({
            "video_format": self.format_combo.currentData(),
            "category": self.category_combo.currentData(),
            "channel_name": self.channel_name.text(),
            "tone": self.tone_input.text(),
            "channel_footer": self.footer_edit.toPlainText(),
        })

    def save_channel_defaults(self):
        try:
            self.saved_options = save_seo_settings(self.workspace, self.current_options())
            if self.package:
                rebuilt = dict(self.package)
                rebuilt.pop("custom_description", None)
                self.desc_edit.setPlainText(format_full_description(rebuilt, self.saved_options["channel_footer"]))
            self.status_label.setText("Đã lưu mẫu kênh mặc định cho các video sau.")
        except Exception as exc:
            QMessageBox.warning(self, "SEO YouTube", str(exc))

    def copy_free_prompt(self):
        try:
            opts = self.current_options()
            prompt = build_free_prompt(self.context, opts)
            QApplication.clipboard().setText(prompt)
            self.status_label.setText(f"Đã sao chép Prompt SEO miễn phí ({len(prompt):,} ký tự). Bạn chỉ cần dán vào ChatGPT hoặc Gemini web.")
        except Exception as exc:
            QMessageBox.warning(self, "SEO YouTube", str(exc))

    def generate_with_ai(self):
        if self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning:
            return
        try:
            opts = self.current_options()
            service = read_service(self.workspace)
            if not service:
                raise StudioError("missing_service", "Chưa cấu hình dịch vụ AI trong Cài đặt → Dịch thuật.")
            if not get_key(service["provider"]):
                raise StudioError("missing_api_key", f"Chưa lưu API key cho {service['provider']} trong Cài đặt → Dịch thuật.")
            if QMessageBox.question(
                self, "Xác nhận tạo SEO bằng AI",
                f"Gửi tiêu đề và trích đoạn lời thoại tới {service['provider']} / {service['model']} để tạo Tiêu đề, Mô tả, Mốc thời gian, Hashtag và Tags YouTube?\n"
                "Thao tác này chỉ gọi 1 yêu cầu AI và có thể phát sinh phí/quota theo gói dịch vụ của bạn.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            save_seo_settings(self.workspace, opts)
            atomic_json(self.options_tmp, opts)
            self._set_busy(True)
            self.status_label.setText(f"Đang tạo SEO YouTube bằng {service['provider']} / {service['model']}…")
            self.proc_out = b""
            self.proc = QProcess(self)
            self.proc.setWorkingDirectory(str(ROOT))
            self.proc.readyReadStandardOutput.connect(lambda: setattr(self, "proc_out", self.proc_out + bytes(self.proc.readAllStandardOutput())))
            self.proc.readyReadStandardError.connect(lambda: self.proc.readAllStandardError())
            self.proc.finished.connect(self._on_generate_finished)
            self.proc.errorOccurred.connect(self._on_generate_error)
            self.proc.start(
                sys.executable,
                ["-m", "workers.seo", "--workspace", str(self.workspace.root),
                 "--job-id", self.job_id, "--options-file", str(self.options_tmp)],
            )
        except Exception as exc:
            QMessageBox.warning(self, "SEO YouTube", str(exc))

    def cancel_generation(self):
        if self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(2000)
        self.options_tmp.unlink(missing_ok=True)
        self._set_busy(False)
        self.status_label.setText("Đã hủy tạo SEO.")

    def _on_generate_error(self, err):
        if err == QProcess.ProcessError.FailedToStart:
            self.options_tmp.unlink(missing_ok=True)
            self._set_busy(False)
            self.status_label.setText("Không khởi chạy được worker tạo SEO.")

    def _on_generate_finished(self, code, _status):
        if self.proc is not None:
            self.proc_out += bytes(self.proc.readAllStandardOutput())
        self.options_tmp.unlink(missing_ok=True)
        self._set_busy(False)
        try:
            res = json.loads(self.proc_out.decode("utf-8", errors="ignore"))
        except ValueError:
            self.status_label.setText("Không đọc được kết quả SEO; kiểm tra mạng hoặc API key.")
            return
        if not res.get("ok"):
            msg = res.get("message") or "Không tạo được nội dung SEO YouTube."
            self.status_label.setText(msg)
            QMessageBox.warning(self, "SEO YouTube", msg)
            return
        self.package = res["package"]
        self.last_txt_path = Path(res["txt_path"])
        self._populate_package(self.package)
        self.status_label.setText(f"Đã tạo SEO bằng {res['provider']} / {res['model']} và lưu tại {self.last_txt_path.name}.")

    def _set_busy(self, busy):
        self.generate_btn.setEnabled(not busy)
        self.copy_prompt_btn.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)

    def _populate_package(self, pkg):
        self.titles_list.clear()
        for title in pkg.get("titles") or []:
            self.titles_list.addItem(f"[{len(title)} ký tự] {title}")
        if self.titles_list.count():
            self.titles_list.setCurrentRow(0)
        footer = self.footer_edit.toPlainText()
        self.desc_edit.setPlainText(format_full_description(pkg, footer))
        self.hashtags_edit.setText(" ".join(pkg.get("hashtags") or []))
        self.tags_edit.setPlainText(", ".join(pkg.get("tags") or []))
        self.thumb_list.clear()
        for item in pkg.get("thumbnail_texts") or []:
            self.thumb_list.addItem(item)
        if self.thumb_list.count():
            self.thumb_list.setCurrentRow(0)
        self.pinned_edit.setPlainText(pkg.get("pinned_comment") or "")
        self._update_counters()

    def _update_counters(self):
        dlen = len(self.desc_edit.toPlainText())
        tlen = len(self.tags_edit.toPlainText().strip())
        self.desc_counter.setText(f"{dlen:,} / 5,000 ký tự")
        self.tags_counter.setText(f"{tlen} / 500 ký tự" + (" · vượt giới hạn YouTube!" if tlen > 500 else ""))

    def _copy_text(self, text, ok_msg):
        cleaned = (text or "").strip()
        if not cleaned:
            self.status_label.setText("Chưa có nội dung để sao chép.")
            return
        QApplication.clipboard().setText(cleaned)
        self.status_label.setText(ok_msg)

    def _raw_titles(self):
        out = []
        for i in range(self.titles_list.count()):
            txt = self.titles_list.item(i).text()
            if "] " in txt:
                txt = txt.split("] ", 1)[1]
            out.append(txt)
        return out

    def copy_selected_title(self):
        row = self.titles_list.currentRow()
        titles = self._raw_titles()
        if 0 <= row < len(titles):
            self._copy_text(titles[row], "Đã sao chép tiêu đề đang chọn.")
        else:
            self.status_label.setText("Chưa có tiêu đề để sao chép.")

    def copy_all_titles(self):
        self._copy_text("\n".join(self._raw_titles()), "Đã sao chép tất cả gợi ý tiêu đề.")

    def copy_selected_thumb(self):
        item = self.thumb_list.currentItem()
        self._copy_text(item.text() if item else "", "Đã sao chép gợi ý chữ Thumbnail.")

    def save_manual_edits(self):
        if not self.package:
            self.status_label.setText("Chưa có dữ liệu SEO để lưu.")
            return
        try:
            opts = self.current_options()
            updated = dict(self.package)
            updated["custom_description"] = self.desc_edit.toPlainText().strip()
            updated["hashtags"] = [h for h in self.hashtags_edit.text().split() if h.startswith("#")]
            updated["tags"] = [t.strip() for t in self.tags_edit.toPlainText().split(",") if t.strip()]
            updated["pinned_comment"] = self.pinned_edit.toPlainText().strip()
            _, txt_path = save_seo_package(self.repo, self.workspace, self.job_id, updated, opts)
            self.package = updated
            self.last_txt_path = txt_path
            self.status_label.setText(f"Đã lưu chỉnh sửa vào {txt_path.name}.")
        except Exception as exc:
            QMessageBox.warning(self, "SEO YouTube", str(exc))

    def open_seo_folder(self):
        if self.last_txt_path and self.last_txt_path.parent.is_dir():
            folder = self.last_txt_path.parent
        else:
            folder = output_directory({"output_dir": self.context["output_dir"]}, "seo")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def closeEvent(self, event):
        self.cancel_generation()
        super().closeEvent(event)
