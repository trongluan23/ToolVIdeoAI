"""Native PySide6 YouTube SEO assistant dialog (AI generation + free prompt copy)."""
import json
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDialog, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPlainTextEdit, QTabWidget, QVBoxLayout, QWidget,
)

from app.views import button, card, combo, form_box, hbox, label
from core.youtube_seo import (
    build_free_prompt, collect_video_context, format_full_description,
    format_timestamp, load_saved_seo, save_seo_package,
)
from storage.credentials import get_key
from storage.output_paths import output_directory
from storage.seo_settings import CATEGORIES, VIDEO_FORMATS, load_seo_settings, save_seo_settings, validate_seo_settings
from storage.translation_settings import read_service
from utils.common import StudioError, atomic_json
from utils.runtime import ROOT, module_command


class YouTubeSeoDialog(QDialog):
    def __init__(self, repo, workspace, job_id, parent=None):
        super().__init__(parent)
        self.repo, self.workspace, self.job_id = repo, workspace, job_id
        self.context = collect_video_context(repo, workspace, job_id)
        self.saved_options = load_seo_settings(workspace)
        self.package = load_saved_seo(workspace, job_id)
        self.last_txt_path, self.proc, self.proc_out = None, None, b""
        self.options_tmp = workspace.owned(job_id) / ".seo-options.tmp.json"

        self.setWindowTitle("Tạo SEO YouTube · AI Video Studio")
        self.resize(900, 700); self.setMinimumSize(740, 560)
        root = QVBoxLayout(self); root.setContentsMargins(12, 10, 12, 10); root.setSpacing(8)

        dur = format_timestamp(int(self.context["duration"] * 1000)) if self.context.get("duration") else "chưa rõ"
        fmt_txt = "YouTube Shorts (dọc/ngắn)" if self.context["detected_format"] == "shorts" else "Video dài (16:9)"
        text_map = {
            "translation": f"Đã có {self.context['segment_count']} đoạn bản dịch tiếng Việt",
            "partial": f"Đang có {self.context['segment_count']} đoạn dịch tạm (partial)",
            "transcript": f"Chưa dịch — sẽ dùng {self.context['segment_count']} đoạn lời gốc",
            "none": "Chưa có lời thoại — sẽ tạo khung SEO theo tiêu đề video",
        }
        info_card, info_lay = card(f"Video: {self.context['title']}", f"Thời lượng: {dur} · Gợi ý định dạng: {fmt_txt} · {text_map[self.context['text_kind']]}")
        root.addWidget(info_card)

        cfg_card, cfg_lay = card()
        self.format_combo = combo([(t, k) for k, t in VIDEO_FORMATS])
        self.format_combo.setCurrentIndex(max(0, self.format_combo.findData(self.saved_options["video_format"])))
        self.category_combo = combo([(t, k) for k, t in CATEGORIES])
        self.category_combo.setCurrentIndex(max(0, self.category_combo.findData(self.saved_options["category"])))
        self.channel_name = QLineEdit(self.saved_options["channel_name"]); self.channel_name.setPlaceholderText("Ví dụ: Hoạt Hình Tu Tiên VN (tùy chọn)")
        self.tone_input = QLineEdit(self.saved_options["tone"]); self.tone_input.setPlaceholderText("Ví dụ: cuốn hút, tự nhiên, không giật tít quá đà")
        cfg_lay.addLayout(hbox((form_box(("Định dạng", self.format_combo), ("Thể loại", self.category_combo)), 1),
                               (form_box(("Tên kênh", self.channel_name), ("Phong cách", self.tone_input)), 1), spacing=12))
        self.save_defaults_btn = button("Lưu mẫu kênh", self.save_channel_defaults, compact=True)
        cfg_lay.addLayout(hbox((label("Chân mô tả cố định của kênh (tự ghép cuối mô tả):"), 1), self.save_defaults_btn))
        self.footer_edit = QPlainTextEdit(self.saved_options["channel_footer"]); self.footer_edit.setMaximumHeight(60)
        self.footer_edit.setPlaceholderText("Ví dụ: Đăng ký kênh để xem tập mới mỗi ngày!")
        cfg_lay.addWidget(self.footer_edit); root.addWidget(cfg_card)

        self.generate_btn = button("Tạo SEO bằng AI…", self.generate_with_ai, primary=True)
        self.cancel_btn = button("Hủy", self.cancel_generation); self.cancel_btn.hide()
        self.copy_prompt_btn = button("Sao chép Prompt miễn phí (ChatGPT / Gemini web)", self.copy_free_prompt)
        self.open_folder_btn = button("Mở thư mục SEO", self.open_seo_folder, compact=True)
        root.addLayout(hbox(self.generate_btn, self.cancel_btn, self.copy_prompt_btn, None, self.open_folder_btn))

        self.status_label = label("Chọn “Tạo SEO bằng AI…” (dùng key Gemini/OpenAI đã lưu) hoặc “Sao chép Prompt miễn phí” để dán vào web AI.")
        root.addWidget(self.status_label)

        self.tabs = QTabWidget(); root.addWidget(self.tabs, 1)

        def add_tab(name, widgets):
            p = QWidget(); ly = QVBoxLayout(p); ly.setSpacing(8)
            for item in widgets:
                if isinstance(item, tuple): ly.addWidget(item[0], item[1])
                elif isinstance(item, QWidget): ly.addWidget(item)
                else: ly.addLayout(item)
            self.tabs.addTab(p, name)

        self.titles_list = QListWidget()
        self.copy_title_btn = button("Sao chép tiêu đề đang chọn", self.copy_selected_title, primary=True)
        self.copy_all_titles_btn = button("Sao chép tất cả tiêu đề", self.copy_all_titles)
        add_tab("1. Tiêu đề", [(self.titles_list, 1), hbox(self.copy_title_btn, self.copy_all_titles_btn, None)])

        self.desc_edit = QPlainTextEdit(); self.desc_edit.textChanged.connect(self._update_counters)
        self.desc_edit.setPlaceholderText("Mô tả hoàn chỉnh (2 dòng mở đầu + tóm tắt + mốc thời gian + chân mô tả + hashtag).")
        self.desc_counter = label("0 / 5000 ký tự")
        self.save_edits_btn = button("Lưu chỉnh sửa vào file .txt", self.save_manual_edits)
        self.copy_desc_btn = button("Sao chép Mô tả hoàn chỉnh", lambda: self._copy_text(self.desc_edit.toPlainText(), "Đã sao chép Mô tả hoàn chỉnh."), primary=True)
        add_tab("2. Mô tả & Mốc thời gian", [(self.desc_edit, 1), hbox(self.desc_counter, None, self.save_edits_btn, self.copy_desc_btn)])

        self.hashtags_edit = QLineEdit(); self.hashtags_edit.setPlaceholderText("#hoathinh #tutien #reviewphim")
        self.copy_hashtags_btn = button("Sao chép Hashtag", lambda: self._copy_text(self.hashtags_edit.text(), "Đã sao chép Hashtag."))
        self.tags_edit = QPlainTextEdit(); self.tags_edit.setPlaceholderText("từ khóa 1, từ khóa 2, ..."); self.tags_edit.textChanged.connect(self._update_counters)
        self.tags_counter = label("0 / 500 ký tự")
        self.copy_tags_btn = button("Sao chép Tags", lambda: self._copy_text(self.tags_edit.toPlainText(), "Đã sao chép danh sách Tags."), primary=True)
        add_tab("3. Hashtag & Tags", [
            QLabel("Hashtag (3–5 hashtag, đã tự ghép cuối mô tả):"), hbox((self.hashtags_edit, 1), self.copy_hashtags_btn),
            QLabel("Thẻ từ khóa (Tags — dán vào ô Thẻ trong YouTube Studio, giới hạn 500 ký tự):"), (self.tags_edit, 1),
            hbox(self.tags_counter, None, self.copy_tags_btn),
        ])

        self.thumb_list = QListWidget(); self.thumb_list.setMaximumHeight(130)
        self.copy_thumb_btn = button("Sao chép chữ Thumbnail đang chọn", self.copy_selected_thumb)
        self.pinned_edit = QPlainTextEdit(); self.pinned_edit.setMaximumHeight(100)
        self.copy_pinned_btn = button("Sao chép Bình luận ghim", lambda: self._copy_text(self.pinned_edit.toPlainText(), "Đã sao chép Bình luận ghim."), primary=True)
        add_tab("4. Thumbnail & Bình luận", [
            QLabel("Gợi ý chữ ngắn trên Thumbnail (2–5 chữ):"), self.thumb_list, hbox(self.copy_thumb_btn, None),
            QLabel("Bình luận ghim gợi ý (kéo tương tác dưới video):"), self.pinned_edit, hbox(self.copy_pinned_btn, None),
        ])

        if self.package:
            self._populate_package(self.package)
            self.status_label.setText("Đã tải lại kết quả SEO đã tạo trước đó cho video này (không tốn thêm API).")

    def current_options(self):
        return validate_seo_settings({
            "video_format": self.format_combo.currentData(), "category": self.category_combo.currentData(),
            "channel_name": self.channel_name.text(), "tone": self.tone_input.text(), "channel_footer": self.footer_edit.toPlainText(),
        })

    def save_channel_defaults(self):
        try:
            self.saved_options = save_seo_settings(self.workspace, self.current_options())
            if self.package:
                rebuilt = {k: v for k, v in self.package.items() if k != "custom_description"}
                self.desc_edit.setPlainText(format_full_description(rebuilt, self.saved_options["channel_footer"]))
            self.status_label.setText("Đã lưu mẫu kênh mặc định cho các video sau.")
        except Exception as exc:
            QMessageBox.warning(self, "SEO YouTube", str(exc))

    def copy_free_prompt(self):
        try:
            prompt = build_free_prompt(self.context, self.current_options())
            QApplication.clipboard().setText(prompt)
            self.status_label.setText(f"Đã sao chép Prompt SEO miễn phí ({len(prompt):,} ký tự). Dán vào ChatGPT hoặc Gemini web.")
        except Exception as exc:
            QMessageBox.warning(self, "SEO YouTube", str(exc))

    def generate_with_ai(self):
        if self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning: return
        try:
            opts, svc = self.current_options(), read_service(self.workspace)
            if not svc: raise StudioError("missing_service", "Chưa cấu hình dịch vụ AI trong Cài đặt → Dịch thuật.")
            if not get_key(svc["provider"]): raise StudioError("missing_api_key", f"Chưa lưu API key cho {svc['provider']} trong Cài đặt → Dịch thuật.")
            if QMessageBox.question(
                self, "Xác nhận tạo SEO bằng AI",
                f"Gửi tiêu đề và trích đoạn lời thoại tới {svc['provider']} / {svc['model']} để tạo Tiêu đề, Mô tả, Mốc thời gian, Hashtag và Tags YouTube?\n"
                "Chỉ gọi 1 yêu cầu AI và có thể phát sinh phí/quota theo gói dịch vụ của bạn.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            save_seo_settings(self.workspace, opts); atomic_json(self.options_tmp, opts)
            self._set_busy(True); self.status_label.setText(f"Đang tạo SEO YouTube bằng {svc['provider']} / {svc['model']}…")
            self.proc_out, self.proc = b"", QProcess(self); self.proc.setWorkingDirectory(str(ROOT))
            self.proc.readyReadStandardOutput.connect(lambda: setattr(self, "proc_out", self.proc_out + bytes(self.proc.readAllStandardOutput())))
            self.proc.readyReadStandardError.connect(lambda: self.proc.readAllStandardError())
            self.proc.finished.connect(self._on_generate_finished)
            self.proc.errorOccurred.connect(lambda e: (self.options_tmp.unlink(missing_ok=True), self._set_busy(False), self.status_label.setText("Không khởi chạy được worker tạo SEO.")) if e == QProcess.ProcessError.FailedToStart else None)
            program, *args = module_command("workers.seo", "--workspace", self.workspace.root, "--job-id", self.job_id, "--options-file", self.options_tmp)
            self.proc.start(program, args)
        except Exception as exc:
            QMessageBox.warning(self, "SEO YouTube", str(exc))

    def cancel_generation(self):
        if self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.proc.kill(); self.proc.waitForFinished(2000)
        self.options_tmp.unlink(missing_ok=True); self._set_busy(False); self.status_label.setText("Đã hủy tạo SEO.")

    def _on_generate_finished(self, _code, _status):
        if self.proc is not None: self.proc_out += bytes(self.proc.readAllStandardOutput())
        self.options_tmp.unlink(missing_ok=True); self._set_busy(False)
        try: res = json.loads(self.proc_out.decode("utf-8", errors="ignore"))
        except ValueError: return self.status_label.setText("Không đọc được kết quả SEO; kiểm tra mạng hoặc API key.")
        if not res.get("ok"):
            msg = res.get("message") or "Không tạo được nội dung SEO YouTube."
            self.status_label.setText(msg); return QMessageBox.warning(self, "SEO YouTube", msg)
        self.package, self.last_txt_path = res["package"], Path(res["txt_path"])
        self._populate_package(self.package)
        self.status_label.setText(f"Đã tạo SEO bằng {res['provider']} / {res['model']} và lưu tại {self.last_txt_path.name}.")

    def _set_busy(self, busy):
        self.generate_btn.setEnabled(not busy); self.copy_prompt_btn.setEnabled(not busy); self.cancel_btn.setVisible(busy)

    def _populate_package(self, pkg):
        self.titles_list.clear()
        for t in pkg.get("titles") or []: self.titles_list.addItem(f"[{len(t)} ký tự] {t}")
        if self.titles_list.count(): self.titles_list.setCurrentRow(0)
        self.desc_edit.setPlainText(format_full_description(pkg, self.footer_edit.toPlainText()))
        self.hashtags_edit.setText(" ".join(pkg.get("hashtags") or []))
        self.tags_edit.setPlainText(", ".join(pkg.get("tags") or []))
        self.thumb_list.clear()
        for item in pkg.get("thumbnail_texts") or []: self.thumb_list.addItem(item)
        if self.thumb_list.count(): self.thumb_list.setCurrentRow(0)
        self.pinned_edit.setPlainText(pkg.get("pinned_comment") or "")
        self._update_counters()

    def _update_counters(self):
        tlen = len(self.tags_edit.toPlainText().strip())
        self.desc_counter.setText(f"{len(self.desc_edit.toPlainText()):,} / 5,000 ký tự")
        self.tags_counter.setText(f"{tlen} / 500 ký tự" + (" · vượt giới hạn YouTube!" if tlen > 500 else ""))

    def _copy_text(self, text, ok_msg):
        if not (cleaned := (text or "").strip()): return self.status_label.setText("Chưa có nội dung để sao chép.")
        QApplication.clipboard().setText(cleaned); self.status_label.setText(ok_msg)

    def _raw_titles(self):
        return [(txt.split("] ", 1)[1] if "] " in (txt := self.titles_list.item(i).text()) else txt) for i in range(self.titles_list.count())]

    def copy_selected_title(self):
        row, titles = self.titles_list.currentRow(), self._raw_titles()
        self._copy_text(titles[row] if 0 <= row < len(titles) else "", "Đã sao chép tiêu đề đang chọn.")

    def copy_all_titles(self): self._copy_text("\n".join(self._raw_titles()), "Đã sao chép tất cả gợi ý tiêu đề.")
    def copy_selected_thumb(self): self._copy_text(it.text() if (it := self.thumb_list.currentItem()) else "", "Đã sao chép gợi ý chữ Thumbnail.")

    def save_manual_edits(self):
        if not self.package: return self.status_label.setText("Chưa có dữ liệu SEO để lưu.")
        try:
            updated = {**self.package, "custom_description": self.desc_edit.toPlainText().strip(),
                       "hashtags": [h for h in self.hashtags_edit.text().split() if h.startswith("#")],
                       "tags": [t.strip() for t in self.tags_edit.toPlainText().split(",") if t.strip()],
                       "pinned_comment": self.pinned_edit.toPlainText().strip()}
            _, txt_path = save_seo_package(self.repo, self.workspace, self.job_id, updated, self.current_options())
            self.package, self.last_txt_path = updated, txt_path
            self.status_label.setText(f"Đã lưu chỉnh sửa vào {txt_path.name}.")
        except Exception as exc:
            QMessageBox.warning(self, "SEO YouTube", str(exc))

    def open_seo_folder(self):
        folder = self.last_txt_path.parent if (self.last_txt_path and self.last_txt_path.parent.is_dir()) else output_directory({"output_dir": self.context["output_dir"]}, "seo")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def closeEvent(self, event):
        self.cancel_generation(); super().closeEvent(event)
