"""Native Qt layouts. Controllers and job processing remain in desktop.py."""
import importlib.metadata, json
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QAction, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStyle,
    QStyledItemDelegate, QTabWidget, QTableWidget, QToolButton, QVBoxLayout, QWidget,
)
from providers.translation import DEFAULT_MODELS

STATUS_ROLE = Qt.ItemDataRole.UserRole + 1
STATUS_COLORS = {"revised": "#4fd1a5", "completed": "#4fd1a5", "running": "#58a6ff", "attention": "#f5c15d", "error": "#f08080", "default": "#8fa0b8"}


class TaskRowDelegate(QStyledItemDelegate):
    """Render each video task row with clear visual hierarchy and a status dot."""

    def paint(self, p, option, index):
        p.save(); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(4, 3, -2, -3)
        selected, hovered = bool(option.state & QStyle.StateFlag.State_Selected), bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            p.setPen(QPen(QColor("#3d6aa3"), 1)); p.setBrush(QColor("#203047")); p.drawRoundedRect(QRectF(rect), 6, 6)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor("#58a6ff"))
            p.drawRoundedRect(QRectF(rect.left() + 1, rect.top() + 8, 3, max(8, rect.height() - 16)), 1.5, 1.5)
        elif hovered:
            p.setPen(QPen(QColor("#2a3548"), 1)); p.setBrush(QColor("#1b2230")); p.drawRoundedRect(QRectF(rect), 6, 6)
        parts = str(index.data(Qt.ItemDataRole.DisplayRole) or "").split("\n", 1)
        title, subtitle = parts[0], (parts[1] if len(parts) > 1 else "")
        tone = str(index.data(STATUS_ROLE) or "default")
        dot = QColor(STATUS_COLORS.get(tone, STATUS_COLORS["default"]))
        tf, sf = QFont(option.font), QFont(option.font)
        tf.setWeight(QFont.Weight.DemiBold); sf.setPointSize(max(8, option.font.pointSize() - 1))
        left, width = rect.left() + 11, max(20, rect.width() - 18)
        p.setFont(tf); p.setPen(QColor("#f1f5fc") if selected else QColor("#dce5f2"))
        p.drawText(QRectF(left, rect.top() + 6, width, 20), Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, width))
        if subtitle:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(dot); p.drawEllipse(QRectF(left, rect.top() + 33, 7, 7))
            p.setFont(sf); p.setPen(dot if tone in ("running", "error", "attention", "revised") else QColor("#92a2b8"))
            p.drawText(QRectF(left + 12, rect.top() + 27, max(16, width - 13), 18), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(subtitle, Qt.TextElideMode.ElideRight, max(16, width - 13)))
        p.restore()

    def sizeHint(self, option, index):
        return QSize(180, 56)


def button(text, callback, primary=False, compact=False):
    b = QPushButton(text); b.clicked.connect(callback); b.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary: b.setObjectName("primary")
    elif compact: b.setObjectName("compactButton")
    return b


def label(text, name="muted"):
    lbl = QLabel(text); lbl.setObjectName(name); lbl.setWordWrap(True)
    return lbl


def combo(items, index=0):
    box = QComboBox()
    for item in items:
        box.addItem(*item) if isinstance(item, tuple) else box.addItem(item)
    if index: box.setCurrentIndex(index)
    return box


def spin(low, high, value, suffix="", min_height=0):
    box = QSpinBox(); box.setRange(low, high); box.setValue(value)
    if suffix: box.setSuffix(suffix)
    if min_height: box.setMinimumHeight(min_height)
    return box


def form_box(*rows):
    form = QFormLayout(); form.setSpacing(6)
    for row in rows:
        form.addRow(*row) if isinstance(row, tuple) else form.addRow(row)
    return form


def hbox(*items, spacing=6):
    row = QHBoxLayout(); row.setSpacing(spacing)
    for item in items:
        if item is None: row.addStretch()
        elif isinstance(item, tuple): row.addWidget(item[0], item[1])
        else: row.addWidget(item)
    return row


def card(title="", description="", object_name="card"):
    frame = QFrame(); frame.setObjectName(object_name)
    layout = QVBoxLayout(frame); layout.setContentsMargins(12, 11, 12, 11); layout.setSpacing(8)
    if title: layout.addWidget(label(title, "sectionTitle"))
    if description: layout.addWidget(label(description))
    return frame, layout


class Disclosure(QWidget):
    def __init__(self, title, expanded=False):
        super().__init__()
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(4)
        self.header = QToolButton(); self.header.setText(title); self.header.setCheckable(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor); self.header.setObjectName("disclosure")
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.body = QWidget(); self.body.setObjectName("disclosureBody")
        self.content = QVBoxLayout(self.body); self.content.setContentsMargins(8, 6, 4, 6); self.content.setSpacing(8)
        layout.addWidget(self.header); layout.addWidget(self.body)
        self.header.toggled.connect(self.setExpanded); self.setExpanded(expanded)

    def setExpanded(self, expanded):
        self.header.setChecked(expanded)
        self.header.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.body.setVisible(expanded)


def scroll_area(content):
    s = QScrollArea(); s.setWidgetResizable(True); s.setFrameShape(QFrame.Shape.NoFrame); s.setMinimumHeight(36); s.setWidget(content)
    return s


class TextCombo(QComboBox):
    def __init__(self):
        super().__init__(); self.setEditable(True)
    def text(self): return self.currentText()
    def setText(self, text): self.setCurrentText(text)


def build_project(w):
    from workers.qt_jobs import ROOT
    page, content = QWidget(), QWidget()
    root, layout = QVBoxLayout(page), QVBoxLayout(content)
    root.setContentsMargins(4, 4, 4, 4); root.setSpacing(6)
    layout.setContentsMargins(0, 0, 4, 4); layout.setSpacing(10)

    w.source_card, body = card("1. Chọn video", "Dán đường dẫn video hoặc chọn một file trên máy.")
    w.source = QLineEdit(); w.source.setPlaceholderText("URL YouTube, Bilibili, Douyin hoặc file video…")
    w.analyze_button = button("Kiểm tra URL", w.analyze)
    body.addLayout(hbox((w.source, 1), button("Chọn file…", w.choose_source), w.analyze_button))
    w.metadata_section = Disclosure("Thông tin video")
    w.metadata = QPlainTextEdit(); w.metadata.setReadOnly(True); w.metadata.setMaximumHeight(120)
    w.metadata.setPlaceholderText("Thông tin sẽ xuất hiện sau khi kiểm tra URL.")
    w.metadata_section.content.addWidget(w.metadata); body.addWidget(w.metadata_section); w.metadata_section.hide()
    w.source.textChanged.connect(lambda _: w.metadata_section.hide())
    layout.addWidget(w.source_card); w.source_card.hide()

    w.mode_card, body = card("Xử lý video mới")
    w.mode = combo((("Chỉ tải / nhập video gốc", "download"), ("Lấy lời thoại gốc", "transcribe"), ("Nhận diện và dịch lời thoại", "translate")))
    body.addWidget(w.mode)
    w.automatic_subtitles = combo((("Phụ đề: tự chọn vùng từ OCR", "auto"), ("Phụ đề: dải đen dưới", "bands"), ("Không chèn phụ đề", "off")))
    w.automatic_subtitles.hide()
    w.translation_enabled = QCheckBox(w); w.translation_enabled.hide(); w.translation_enabled.toggled.connect(w.toggle_translation)
    w.mode_hint = label(""); body.addWidget(w.mode_hint)
    w.translation_options = QWidget()
    opt = QVBoxLayout(w.translation_options); opt.setContentsMargins(0, 0, 0, 0); opt.setSpacing(6)
    w.target = QLineEdit("vi"); w.target.setMaximumWidth(80); w.target.setToolTip("Mã ngôn ngữ: vi = tiếng Việt, en = tiếng Anh, zh = tiếng Trung")
    opt.addLayout(hbox(QLabel("Dịch sang"), w.target, None))
    w.translation_summary = label(""); opt.addWidget(w.translation_summary)
    opt.addWidget(button("Thiết lập dịch…", lambda: w.tabs.setCurrentIndex(4), compact=True))
    body.addWidget(w.translation_options); layout.addWidget(w.mode_card)

    w.output_card, body = card("Thư mục kết quả")
    w.output = QLineEdit(str((ROOT / "output").resolve()))
    body.addLayout(hbox((w.output, 1), button("Chọn…", w.choose_output, compact=True)))
    body.addWidget(label("Tự chia: transcripts · audio · videos · previews.")); layout.addWidget(w.output_card)

    w.project_advanced = Disclosure("Tùy chọn bổ sung")
    w.language = QLineEdit(); w.language.setPlaceholderText("Tự nhận diện; nhập zh nếu cố định tiếng Trung")
    w.separate = QCheckBox("Tách giọng với Demucs (cần cài thêm)")
    w.project_advanced.content.addLayout(form_box(("Ngôn ngữ nguồn", w.language), w.separate))
    layout.addWidget(w.project_advanced); layout.addStretch()

    w.project_scroll = scroll_area(content); root.addWidget(w.project_scroll, 1)
    w.rights = QCheckBox("Tôi có quyền sử dụng video")
    w.cloud = QCheckBox("Đồng ý gửi cloud và chi phí")
    w.cloud.setToolTip("Một lần bấm dịch đến hết; tự chia nhóm, chờ khi bị giới hạn tần suất. Kết quả được lưu liên tục.")
    w.start_button = button("Bắt đầu", w.enqueue, primary=True); w.start_button.setMinimumHeight(34)
    for item in (w.rights, w.cloud, w.start_button): root.addWidget(item)
    w.mode.currentIndexChanged.connect(w.update_translation_controls)
    w.tabs.addTab(page, "Tạo dự án")


def build_jobs(w):
    page = QWidget(); layout = QVBoxLayout(page); layout.setContentsMargins(10, 10, 10, 10); layout.setSpacing(8)
    w.job_count_badge = label("0", "countBadge"); w.job_count_badge.setWordWrap(False); w.job_count_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addLayout(hbox((label("Thư viện video", "sectionTitle"), 1), w.job_count_badge))
    w.job_filter = combo((("Tất cả", "all"), ("Đang xử lý", "active"), ("Cần xử lý", "attention"), ("Đã hoàn tất", "done"), ("Đã lưu trữ", "archived")))
    w.job_filter.currentIndexChanged.connect(w.refresh_jobs); layout.addWidget(w.job_filter)

    w.jobs = QTableWidget(0, 5); w.jobs.setObjectName("libraryTable")
    w.jobs.setHorizontalHeaderLabels(["Mã", "Video", "Công việc", "Trạng thái", "Thao tác"])
    for col in (0, 2, 3): w.jobs.setColumnHidden(col, True)
    w.jobs.horizontalHeader().hide(); w.jobs.verticalHeader().hide(); w.jobs.verticalHeader().setDefaultSectionSize(58)
    w.jobs.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows); w.jobs.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    w.jobs.setShowGrid(False); w.jobs.setWordWrap(False); w.jobs.setFrameShape(QFrame.Shape.NoFrame); w.jobs.setMouseTracking(True)
    w.jobs.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel); w.jobs.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    w.jobs.setItemDelegateForColumn(1, TaskRowDelegate(w.jobs))
    w.jobs.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    for col, width in ((0, 90), (3, 175), (4, 34)): w.jobs.setColumnWidth(col, width)
    w.jobs.itemSelectionChanged.connect(w.show_details); w.jobs.itemDoubleClicked.connect(lambda *_: w.perform_job_action())
    layout.addWidget(w.jobs, 1)

    w.library_empty = label("Chưa có video nào.\nBấm “+ Thêm video” hoặc “Nhập URL” ở thanh trên.", "emptyHint")
    w.library_empty.setAlignment(Qt.AlignmentFlag.AlignCenter); layout.addWidget(w.library_empty)
    w.progress = QProgressBar(); w.progress.setRange(0, 1); w.progress.setValue(0); w.progress.setMinimumHeight(20); layout.addWidget(w.progress)
    w.job_summary = label("Chọn một công việc để xem kết quả hoặc thao tác tiếp."); w.job_summary.hide(); layout.addWidget(w.job_summary)

    w.jobs_primary, w.jobs_cancel = button("Mở kết quả", w.perform_job_action, primary=True), button("Tạm dừng", w.cancel_selected)
    w.jobs_more = QToolButton(); w.jobs_more.setText("Tác vụ khác"); w.jobs_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(w.jobs_more)
    w.job_retry_action = menu.addAction("Thử lại / tiếp tục", w.retry_selected)
    w.job_settings_action = menu.addAction("Cài đặt cho công việc này…", w.open_job_settings)
    menu.addSeparator()
    w.job_preview_action = menu.addAction("Xem video gốc", w.preview_selected)
    w.job_folder_action = menu.addAction("Mở thư mục kết quả", w.open_folder)
    menu.addAction("Sao chép mã công việc", w.copy_job_id)
    w.jobs_more.setMenu(menu)
    for ctl in (w.jobs_primary, w.jobs_cancel, w.jobs_more): ctl.hide()
    layout.addLayout(hbox(w.jobs_primary, w.jobs_cancel, None, w.jobs_more))

    w.job_details_section = Disclosure("Thông tin video")
    w.details = QPlainTextEdit(); w.details.setReadOnly(True); w.details.setMaximumHeight(110)
    w.job_details_section.content.addWidget(w.details); layout.addWidget(w.job_details_section)
    w.tabs.addTab(page, "Công việc")


def job_actions(w, job, archived=False):
    container = QWidget(); container.setStyleSheet("background: transparent;")
    row = QHBoxLayout(container); row.setContentsMargins(0, 6, 2, 6); row.setAlignment(Qt.AlignmentFlag.AlignCenter)
    job_id = job["id"]
    has_text = any((w.workspace.owned(job_id) / n).is_file() for n in ("transcript.json", "translation.partial.json"))
    stopped = job["status"] in ("failed", "cancelled", "interrupted")
    queued = job_id == w.queue.active or job_id in w.queue.pending
    more = QToolButton(); more.setText("..."); more.setToolTip("Thao tác trên task này"); more.setFixedSize(28, 28)
    more.setCursor(Qt.CursorShape.PointingHandCursor); more.setObjectName("taskMenu")
    more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(more)
    add = lambda text, name: menu.addAction(text, lambda: w.task_action(job_id, name))
    if queued: add("Tạm dừng", "stop")
    elif stopped: add("Tiếp tục / thử lại", "retry")
    if job["mode"] == "transcribe" and has_text and job["status"] in ("completed", "awaiting_review"): add("Dịch lời thoại trên task này…", "translate")
    if job["mode"] == "translate" and stopped and not queued: add("Giới hạn nhóm dịch…", "settings")
    if job["mode"] == "translate" and job["status"] in ("completed", "awaiting_review"): add("Tạo giọng thuyết minh AI33…", "narrate")
    if w.repo.artifact(job_id, "tts"): add("Nghe thuyết minh", "listen")
    if stopped and json.loads(job["config_json"]).get("next_action") == "tts": add("Khôi phục mã xử lý AI33…", "recover_tts")
    if w.repo.artifact(job_id, "source"): add("Xem video gốc", "preview")
    for text, name in (("Mở thư mục", "folder"), ("Đổi tên task…", "rename"), ("Chi tiết", "details")): add(text, name)
    if not queued and job["status"] not in ("queued", "running"):
        menu.addSeparator()
        add("Khôi phục vào danh sách" if archived else "Lưu trữ · ẩn khỏi danh sách", "restore" if archived else "archive")
    more.setMenu(menu); row.addWidget(more)
    return container


def build_editor(w):
    page = QWidget(); layout = QVBoxLayout(page); layout.setContentsMargins(10, 6, 10, 6); layout.setSpacing(6)
    w.review_label = label("Mở kết quả từ danh sách công việc.", "sectionTitle"); w.review_label.setMinimumWidth(0)
    w.review_hint = label("Chưa mở kết quả.")
    w.editor_search = QLineEdit(); w.editor_search.setPlaceholderText("Tìm lời thoại…"); w.editor_search.setClearButtonEnabled(True); w.editor_search.setMaximumWidth(210)
    w.editor_search.textChanged.connect(w.filter_editor_rows)
    w.editor_display = QToolButton(); w.editor_display.setText("Cột hiển thị"); w.editor_display.setObjectName("menuPill")
    w.editor_display.setCursor(Qt.CursorShape.PointingHandCursor); w.editor_display.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(w.editor_display)
    show = QAction("Hiện bản dịch", menu); show.setCheckable(True); show.setChecked(True)
    w.show_translation = QCheckBox(w); w.show_translation.setChecked(True); w.show_translation.hide()
    show.toggled.connect(w.show_translation.setChecked); w.show_translation.toggled.connect(show.setChecked)
    w.show_translation.toggled.connect(lambda v: w.editor.setColumnHidden(3, not v))
    menu.addAction(show); w.editor_display.setMenu(menu)
    layout.addLayout(hbox((w.review_label, 1), (w.review_hint, 1), w.editor_search, w.editor_display, spacing=8))

    w.review_progress = QProgressBar(); w.review_progress.setRange(0, 100); w.review_progress.setMaximumHeight(6); w.review_progress.setTextVisible(False); w.review_progress.hide()
    w.review_error = label("", "warning"); w.review_error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); w.review_error.hide()
    layout.addWidget(w.review_progress); layout.addWidget(w.review_error)

    w.resume_review_button = button("Tiếp tục dịch phần còn lại", w.resume_review, primary=True); w.resume_review_button.setEnabled(False)
    w.stop_review_button = button("Tạm dừng · giữ kết quả", w.stop_review); w.stop_review_button.setEnabled(False)
    w.translate_button = button("Dịch lời thoại này…", w.translate_review, primary=True); w.translate_button.setEnabled(False)
    w.narrate_button = button("Tạo giọng AI33…", w.narrate_review, primary=True)
    for ctl in (w.resume_review_button, w.stop_review_button, w.translate_button, w.narrate_button): ctl.hide()
    layout.addLayout(hbox(w.resume_review_button, w.stop_review_button, w.translate_button, None, w.narrate_button))

    w.editor = QTableWidget(0, 4); w.editor.setObjectName("transcriptTable")
    w.editor.setHorizontalHeaderLabels(["ID", "Thời gian", "Lời gốc", "Bản dịch"])
    w.editor.setColumnHidden(0, True); w.editor.setColumnWidth(1, 114)
    w.editor.setShowGrid(False); w.editor.setAlternatingRowColors(True); w.editor.setWordWrap(True)
    w.editor.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel); w.editor.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    w.editor.verticalHeader().hide(); w.editor.verticalHeader().setDefaultSectionSize(52)
    w.editor.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    w.editor.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectItems)
    for col in (2, 3): w.editor.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
    layout.addWidget(w.editor, 1)

    w.editor_note = label("Chọn công việc để xem hoặc sửa lời thoại.")
    w.save_review_button = button("Lưu thay đổi", lambda: w.save_translation(False))
    w.approve_review_button = button("Duyệt lời thoại", lambda: w.save_translation(True), primary=True)
    w.save_review_button.hide(); w.approve_review_button.hide()
    layout.addLayout(hbox((w.editor_note, 1), w.save_review_button, w.approve_review_button, spacing=8))
    w.tabs.addTab(page, "Lời thoại & bản dịch")


def settings_page(tabs, name):
    content = QWidget(); layout = QVBoxLayout(content); layout.setContentsMargins(2, 6, 6, 8); layout.setSpacing(10)
    tabs.addTab(scroll_area(content), name)
    return layout


def build_settings(w):
    from core.ocr_subtitles import available
    page = QWidget(); root = QVBoxLayout(page); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(8)
    w.settings_heading = label("Cài đặt dùng chung", "sectionTitle")
    w.settings_caption = label("Mọi công việc dùng cùng provider, model và API key đã lưu. Thay đổi không tự chạy dịch.")
    w.settings_sections = QTabWidget(); w.settings_sections.setObjectName("settingsSections")
    root.addWidget(w.settings_heading); root.addWidget(w.settings_caption); root.addWidget(w.settings_sections, 1)

    # 1. Translation settings
    tr = settings_page(w.settings_sections, "Dịch thuật")
    frame, body = card("Dịch vụ dịch dùng chung", "Provider/model áp dụng chung; API key lưu trong Windows Credential Manager.")
    w.provider = combo(["openai", "gemini"]); w.provider.currentTextChanged.connect(w.provider_changed)
    w.translation_model = TextCombo(); w.translation_model.setText(DEFAULT_MODELS["openai"])
    w.translation_model.currentTextChanged.connect(lambda _: w.update_translation_controls())
    w.models_button = button("Tải DS", w.fetch_models, compact=True); w.models_button.setToolTip("Lấy danh sách model bằng API key đã lưu")
    w.api_key = QLineEdit(); w.api_key.setEchoMode(QLineEdit.EchoMode.Password); w.api_key.setPlaceholderText("Nhập key mới nếu cần đổi")
    w.approximate_translation = QCheckBox("Cho phép dịch gần nghĩa khi lời gốc chưa rõ"); w.approximate_translation.setChecked(True)
    w.approximate_translation.setToolTip("Suy luận cách hiểu hợp lý từ ngữ cảnh, đánh dấu câu gần nghĩa để duyệt. Nếu hoàn toàn không có căn cứ, vẫn báo không rõ; không tự bịa tên hoặc sự kiện.")
    body.addLayout(form_box(("Dịch vụ", w.provider), ("Model", hbox((w.translation_model, 1), w.models_button)),
                            ("API key", hbox((w.api_key, 1), button("Lưu key", w.save_api_key, compact=True))), w.approximate_translation))
    w.model_note = label("Có thể dùng model mặc định hoặc tải danh sách bằng key đã lưu. Hạn mức phụ thuộc tài khoản.")
    body.addWidget(w.model_note); tr.addWidget(frame)

    frame, body = card("Tốc độ và độ dài mỗi nhóm", "Nhóm nhỏ giúp theo dõi kết quả sớm hơn. Nhóm nhỏ không làm tăng quota dịch vụ.")
    w.batch_size, w.max_words, w.max_chars, w.output_tokens = spin(1, 50, 5), spin(1, 4000, 300), spin(16, 16000, 2000), spin(512, 32768, 4096)
    body.addLayout(hbox(QLabel("Số đoạn"), w.batch_size, QLabel("Số từ"), w.max_words, None, spacing=8))
    adv = Disclosure("Giới hạn nâng cao")
    adv.content.addLayout(form_box(("Ký tự mỗi nhóm", w.max_chars), ("Token đầu ra tối đa", w.output_tokens)))
    body.addWidget(adv); tr.addWidget(frame)

    glossary_section = Disclosure("Từ điển thuật ngữ (glossary)")
    w.glossary = QPlainTextEdit("{}"); w.glossary.setPlaceholderText('{"怪谈": "chuyện kỳ bí"}'); w.glossary.setMaximumHeight(130)
    glossary_section.content.addWidget(label("Nhập JSON ánh xạ từ gốc sang cách dịch muốn dùng."))
    glossary_section.content.addWidget(w.glossary); tr.addWidget(glossary_section); tr.addStretch()

    w.job_settings_box, body = card("Áp dụng cho công việc đã chọn", object_name="accentCard")
    w.job_settings_label = label(""); body.addWidget(w.job_settings_label)
    w.apply_job_model_button = button("Áp dụng model", w.change_job_model)
    w.apply_job_limits_button = button("Áp dụng giới hạn", w.apply_translation_limits, primary=True)
    for ctl in (w.apply_job_model_button, w.apply_job_limits_button, button("Đóng cài đặt công việc", w.close_job_settings)): body.addWidget(ctl)
    w.job_settings_box.hide(); root.insertWidget(2, w.job_settings_box)

    # 2. STT settings
    stt = settings_page(w.settings_sections, "Nhận diện giọng nói")
    frame, body = card("Nhận diện trên máy", "Dùng model đã tải trên máy. Chỉ tải thêm khi bạn cho phép.")
    body.addWidget(label("Video tiếng Trung cần ưu tiên large-v3-turbo/large-v3 và đặt ngôn ngữ nguồn zh. Tiny chỉ phù hợp chạy thử; hãy duyệt Lời gốc trước khi dịch."))
    w.stt_model = QLineEdit("small"); w.stt_model.setPlaceholderText("Tên model hoặc đường dẫn model local")
    w.device = combo(["cpu", "cuda", "auto"])
    w.model_consent = QCheckBox("Cho phép tải model nếu chưa có")
    w.ocr_recognition = QCheckBox("Đối chiếu phụ đề Trung trên video (OCR local)"); w.ocr_recognition.setChecked(available())
    w.ocr_recognition.setToolTip("Đọc chữ ở dải dưới qua nhiều khung hình để sửa STT trước khi dịch. Không gửi video lên cloud. Bỏ chọn khi video không có phụ đề Trung.")
    body.addLayout(form_box(("Model", w.stt_model), ("Thiết bị", w.device), w.model_consent, w.ocr_recognition))
    stt.addWidget(frame); stt.addStretch()

    # 3. Advanced settings
    tech = settings_page(w.settings_sections, "Nâng cao")
    dl_card, dl_body = card("Tải video (Douyin / Bilibili / YouTube)", "Đăng nhập ngay trong app để tự lưu cookie tải Douyin và Bilibili chất lượng cao. Không lưu cookie vào DB/log.")
    w.cookie_source = combo((
        ("Không dùng cookie", "none"),
        ("Trình duyệt trong app (khuyên dùng)", "app"),
        ("File cookies.txt (Netscape)", "file"),
        ("Trình duyệt Firefox", "firefox"),
        ("Trình duyệt Edge", "edge"),
        ("Trình duyệt Chrome", "chrome"),
        ("Trình duyệt Brave", "brave"),
    ))
    w.cookie_file = QLineEdit(); w.cookie_file.setPlaceholderText("Đường dẫn file cookies.txt (định dạng Netscape)…")
    w.cookie_file_button = button("Chọn…", w.choose_cookie_file, compact=True)
    dl_body.addLayout(form_box(("Nguồn cookie", w.cookie_source), ("File cookie", hbox((w.cookie_file, 1), w.cookie_file_button))))
    w.browser_login_button = button("Đăng nhập trong app…", w.open_browser_login, primary=True)
    w.browser_login_button.setToolTip("Mở trình duyệt tích hợp để đăng nhập Douyin / Bilibili / YouTube và lưu cookie tải video")
    w.clear_app_cookies_button = button("Xóa phiên", w.clear_browser_session, compact=True)
    dl_body.addLayout(hbox((w.browser_login_button, 1), w.clear_app_cookies_button))
    w.app_cookie_status = label("Chưa lưu phiên trình duyệt trong app.")
    dl_body.addWidget(w.app_cookie_status)
    def update_cookie_controls():
        use_file = w.cookie_source.currentData() == "file"
        w.cookie_file.setEnabled(use_file); w.cookie_file_button.setEnabled(use_file)
    w.cookie_source.currentIndexChanged.connect(update_cookie_controls); update_cookie_controls()
    tech.addWidget(dl_card)

    frame, body = card("Thời gian chờ"); w.timeout = QLineEdit("1800")
    body.addLayout(form_box(("Thời gian chờ tối đa (giây)", w.timeout))); tech.addWidget(frame)
    env_card, env_body = card("Phiên bản thư viện")
    versions = []
    for pkg in ("PySide6", "yt-dlp", "faster-whisper", "openai", "google-genai"):
        try: versions.append(f"{pkg}: {importlib.metadata.version(pkg)}")
        except importlib.metadata.PackageNotFoundError: versions.append(f"{pkg}: chưa cài")
    w.environment = label(" · ".join(versions)); env_body.addWidget(w.environment); tech.addWidget(env_card); tech.addStretch()

    # 4. Narration settings
    nar = settings_page(w.settings_sections, "Giọng đọc")
    frame, body = card("Thuyết minh AI33 / OpenSpeaker", "Gửi một file SRT gồm toàn bộ bản dịch. AI33 tự căn câu theo timestamp và gắn vào Bản sửa.")
    w.tts_voice = QLineEdit(); w.tts_voice.setPlaceholderText("Voice ID từ AI33, vd provider:voice-id")
    w.tts_speed = QDoubleSpinBox(); w.tts_speed.setRange(0.5, 1.5); w.tts_speed.setSingleStep(0.05); w.tts_speed.setValue(1.0); w.tts_speed.setEnabled(False)
    w.tts_speed.setToolTip("SRT luôn dùng tốc độ 1.0. AI33 tự tăng tốc câu dài theo khoảng thời gian; rút gọn lời để tránh đọc quá nhanh.")
    w.tts_key = QLineEdit(); w.tts_key.setEchoMode(QLineEdit.EchoMode.Password); w.tts_key.setPlaceholderText("API key AI33 riêng")
    body.addLayout(form_box(("Voice ID", w.tts_voice), ("Tốc độ", w.tts_speed), ("API key", hbox((w.tts_key, 1), button("Lưu key", w.save_tts_key, compact=True)))))
    body.addWidget(button("Mở thư viện giọng AI33", w.open_voice_library))

    w.background_section = Disclosure("Nhạc nền và âm lượng")
    w.keep_background = QCheckBox("Giữ âm thanh video"); w.keep_background.setChecked(True)
    w.background_source = combo((("Âm thanh gốc · nhỏ cố định", "original"), ("Nhạc tách (Demucs)", "demucs")))
    w.background_source.setMinimumContentsLength(12); w.background_source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    w.background_ducking = QCheckBox("Giảm âm nền khi có thuyết minh"); w.background_ducking.setChecked(True)
    w.ducking_strength = combo((("Nhẹ · giữ 8%", "light"), ("Vừa · giữ 2,5%", "medium"), ("Mạnh · giữ 0,6%", "strong")), index=1)
    w.background_gain = spin(0, 100, 100, suffix=" %")
    w.background_device = combo(["cpu", "cuda", "auto"])
    w.background_model_consent = QCheckBox("Cho phép tải model tách nhạc lần này")
    w.background_section.content.addLayout(form_box(
        w.keep_background, ("Nguồn âm thanh", w.background_source), ("Âm lượng nền trước giảm", w.background_gain),
        w.background_ducking, ("Mức giảm âm gốc", w.ducking_strength), ("Thiết bị tách nhạc", w.background_device), w.background_model_consent,
    ))
    w.background_section.content.addWidget(label("Âm thanh gốc giữ mức nhỏ cố định suốt video, kể cả khi không có thoại. Mức Nhẹ/Vừa/Mạnh nhân với âm lượng nền đã chọn."))

    def update_mix_controls():
        demucs = w.background_source.currentData() == "demucs"
        for ctl in (w.background_device, w.background_model_consent, w.background_ducking): ctl.setEnabled(demucs)
        w.background_ducking.setVisible(demucs); w.ducking_strength.setEnabled(not demucs)
        if not demucs: w.background_ducking.setChecked(True)

    w.background_source.currentIndexChanged.connect(update_mix_controls); update_mix_controls()
    body.addWidget(w.background_section); body.addWidget(button("Lưu giọng đọc", w.save_tts_settings, primary=True))
    body.addWidget(label("Chỉ gửi bản dịch lên AI33 khi bạn bấm Tạo giọng và xác nhận chi phí. Dừng ở ứng dụng giữ mã xử lý; không đảm bảo dừng tính credits trên máy chủ."))
    nar.addWidget(frame); nar.addStretch()

    w.save_settings_button = button("Lưu cài đặt", w.store_settings, primary=True)
    root.addLayout(hbox((label("API key lưu trong Credential Manager."), 1), w.save_settings_button, spacing=8))
    w.settings_sections.currentChanged.connect(lambda i: w.save_settings_button.setVisible(i != 3 and not getattr(w, "settings_job_id", None)))
    w.tabs.addTab(page, "Cài đặt")
