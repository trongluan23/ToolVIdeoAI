"""One native editing surface: projects | video + transcript | tools."""
from PySide6.QtCore import QObject, QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFontComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QLayout, QMenu, QSizePolicy, QSplitter, QStackedWidget, QTabWidget,
    QToolButton, QVBoxLayout, QWidget,
)


class VideoPoster(QLabel):
    regionChanged, selectionCancelled = Signal(object), Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._smooth_timer = QTimer(self)
        self._smooth_timer.setSingleShot(True); self._smooth_timer.setInterval(70)
        self._smooth_timer.timeout.connect(lambda: self.updateImage(smooth=True))

    def setCropMargins(self, top, bottom):
        self.crop_margins = (top / 100, bottom / 100); self.update()

    def setSelectionMode(self, active, region=None):
        self.selecting, self.selection_region, self.drag_anchor = active, region, None
        self.setCursor(Qt.CursorShape.CrossCursor if active else Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if active: self.setFocus()
        self.update()

    def imageRect(self):
        if not hasattr(self, "original") or self.original.isNull():
            return QRectF()
        size = self.original.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(), size.height())

    def updateRegion(self, point):
        rect = self.imageRect()
        if rect.isEmpty():
            return
        pt = QPointF(min(rect.right(), max(rect.left(), point.x())), min(rect.bottom(), max(rect.top(), point.y())))
        a = self.drag_anchor
        self.selection_region = {
            "x": (min(a.x(), pt.x()) - rect.left()) / rect.width(),
            "y": (min(a.y(), pt.y()) - rect.top()) / rect.height(),
            "w": abs(pt.x() - a.x()) / rect.width(),
            "h": abs(pt.y() - a.y()) / rect.height(),
        }
        self.update()

    def mousePressEvent(self, event):
        if getattr(self, "selecting", False) and event.button() == Qt.MouseButton.LeftButton and self.imageRect().contains(event.position()):
            self.drag_anchor, self.selection_region = event.position(), None; return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if getattr(self, "selecting", False) and getattr(self, "drag_anchor", None) is not None:
            self.updateRegion(event.position()); return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if getattr(self, "selecting", False) and event.button() == Qt.MouseButton.LeftButton and getattr(self, "drag_anchor", None) is not None:
            self.updateRegion(event.position()); self.drag_anchor = None
            if self.selection_region: self.regionChanged.emit(dict(self.selection_region))
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if getattr(self, "selecting", False) and event.key() == Qt.Key.Key_Escape:
            self.setSelectionMode(False); self.selectionCancelled.emit(); return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not getattr(self, "selecting", False):
            return
        rect, p = self.imageRect(), QPainter(self)
        top, bottom = getattr(self, "crop_margins", (0, 0))
        p.setPen(QPen(QColor("#ed9a77"), 2, Qt.PenStyle.DashLine))
        for a, b in ((rect.top(), rect.top() + rect.height() * top), (rect.bottom() - rect.height() * bottom, rect.bottom())):
            if b > a:
                p.fillRect(QRectF(rect.left(), a, rect.width(), b - a), QColor(0, 0, 0, 170))
                edge = b if a == rect.top() else a
                p.drawLine(QPointF(rect.left(), edge), QPointF(rect.right(), edge))
        if (r := getattr(self, "selection_region", None)):
            p.setPen(QPen(QColor("#55D5EF"), 2)); p.setBrush(QColor(30, 180, 220, 45))
            p.drawRect(QRectF(rect.x() + r["x"] * rect.width(), rect.y() + r["y"] * rect.height(), r["w"] * rect.width(), r["h"] * rect.height()))

    def setImage(self, pixmap):
        self.original = pixmap; self._smooth_timer.stop(); self.updateImage(smooth=True)

    def updateImage(self, smooth=True):
        if hasattr(self, "original") and not self.original.isNull() and self.width() > 0 and self.height() > 0:
            mode = Qt.TransformationMode.SmoothTransformation if smooth else Qt.TransformationMode.FastTransformation
            self.setPixmap(self.original.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio, mode))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "original") and not self.original.isNull():
            self.updateImage(smooth=False); self._smooth_timer.start()


class ElidedLabel(QLabel):
    """Keep filenames on one line while preserving the full value in a tooltip."""

    def __init__(self, text=""):
        super().__init__()
        self.full_text = text; self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text):
        if text == self.full_text and self.text():
            return
        self.full_text = text; self.setToolTip(text); self.update_text()

    def update_text(self):
        super().setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideMiddle, max(40, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event); self.update_text()


class WorkspaceNavigation(QObject):
    """Route legacy controller destinations to panes, never replace the video."""
    currentChanged = Signal(int)

    def __init__(self, parent):
        super().__init__(parent)
        self.pages, self.index, self.route = [], 0, None

    def addTab(self, page, name): self.pages.append(page)
    def widget(self, index): return self.pages[index]
    def count(self): return len(self.pages)
    def currentIndex(self): return self.index

    def setCurrentIndex(self, index):
        if self.route: self.route(index)
        if index != self.index:
            self.index = index; self.currentChanged.emit(index)


def time_text(ms):
    seconds = max(0, int(ms)) // 1000
    return f"{seconds // 60:02}:{seconds % 60:02}"


def build_workbench(w):
    from app.timeline import TimelinePanel
    from app.views import Disclosure, button, card, combo, form_box, label, scroll_area, spin

    central = QWidget()
    outer = QVBoxLayout(central); outer.setContentsMargins(10, 8, 10, 6); outer.setSpacing(8)

    # Top Studio Toolbar
    top_bar = QFrame(); top_bar.setObjectName("topBar")
    toolbar = QHBoxLayout(top_bar); toolbar.setContentsMargins(12, 6, 12, 6); toolbar.setSpacing(8)
    brand_badge = QLabel("AV"); brand_badge.setObjectName("brandIcon"); brand_badge.setAlignment(Qt.AlignmentFlag.AlignCenter); brand_badge.setFixedSize(26, 24)
    brand = label("AI Video Studio", "brandTitle"); brand.setWordWrap(False)
    w.header_status_pill = label("Sẵn sàng", "headerPill"); w.header_status_pill.setWordWrap(False)
    for item in (brand_badge, brand, w.header_status_pill): toolbar.addWidget(item)
    toolbar.addStretch()

    def toggle_source():
        w.source_bar.setVisible(not w.source_bar.isVisible())
        if w.source_bar.isVisible(): w.source.setFocus(); w.source.selectAll()

    w.add_video_button = QToolButton(); w.add_video_button.setObjectName("splitButton"); w.add_video_button.setText("+ Thêm video")
    w.add_video_button.setCursor(Qt.CursorShape.PointingHandCursor); w.add_video_button.setToolTip("Chọn file video trên máy hoặc mở menu nhập URL")
    w.add_video_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup); w.add_video_button.clicked.connect(w.choose_source)
    add_menu = QMenu(w.add_video_button)
    add_menu.addAction("Chọn file trên máy…", w.choose_source); add_menu.addAction("Nhập đường dẫn URL…", toggle_source)
    w.add_video_button.setMenu(add_menu)

    w.url_button = button("Nhập URL", toggle_source); w.url_button.setToolTip("Dán đường dẫn YouTube, Bilibili hoặc Douyin")
    w.layout_menu_button = QToolButton(); w.layout_menu_button.setObjectName("menuPill"); w.layout_menu_button.setText("Bố cục")
    w.layout_menu_button.setCursor(Qt.CursorShape.PointingHandCursor); w.layout_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    layout_menu = QMenu(w.layout_menu_button)
    layout_menu.addAction("Ẩn / hiện thư viện", lambda: w.task_pane.setVisible(not w.task_pane.isVisible()))
    layout_menu.addAction("Ẩn / hiện bảng xử lý", lambda: w.tool_pane.setVisible(not w.tool_pane.isVisible()))
    layout_menu.addSeparator(); layout_menu.addAction("Cài đặt…", lambda: w.tabs.setCurrentIndex(4))
    w.layout_menu_button.setMenu(layout_menu)

    w.seo_button = button("SEO YouTube…", w.open_youtube_seo); w.seo_button.setEnabled(False)
    w.seo_button.setToolTip("Tạo tiêu đề, mô tả, mốc thời gian, hashtag & tags chuẩn SEO YouTube (bằng AI hoặc copy prompt miễn phí)")
    w.export_button = button("Xuất video…", w.export_selected, primary=True); w.export_button.setEnabled(False)
    w.export_button.setToolTip("Xuất Bản sửa thành MP4 H.264/AAC. Cần có Bản sửa hợp lệ.")
    for item in (w.add_video_button, w.url_button, w.layout_menu_button, w.seo_button, w.export_button): toolbar.addWidget(item)
    outer.addWidget(top_bar)

    # Inline URL / Source Bar
    w.source_bar = QFrame(); w.source_bar.setObjectName("sourceBar")
    source_row = QHBoxLayout(w.source_bar); source_row.setContentsMargins(10, 6, 10, 6); source_row.setSpacing(8)
    src_lbl = label("Nguồn video", "eyebrow"); src_lbl.setWordWrap(False)
    w.source_login_button = button("Đăng nhập…", w.open_browser_login, compact=True)
    w.source_login_button.setToolTip("Mở trình duyệt trong app để đăng nhập Douyin / Bilibili và tự lưu cookie tải video")
    source_row.addWidget(src_lbl); source_row.addWidget(w.source, 1)
    source_row.addWidget(w.source_login_button); source_row.addWidget(w.analyze_button)
    source_row.addWidget(button("Đóng", w.source_bar.hide, compact=True))
    outer.addWidget(w.source_bar); w.source_bar.hide()

    # Main 3-Pane Workspace
    w.workspace_splitter = QSplitter(Qt.Orientation.Horizontal); w.workspace_splitter.setChildrenCollapsible(False)
    w.task_pane = w.tabs.widget(1); w.task_pane.setObjectName("libraryPane"); w.task_pane.setMinimumWidth(205)
    preview = w.tabs.widget(3); preview.setObjectName("previewPane"); preview.setMinimumWidth(300)
    w.tool_pane = QWidget(); w.tool_pane.setObjectName("toolPane"); w.tool_pane.setMinimumWidth(295)
    tools = QVBoxLayout(w.tool_pane); tools.setContentsMargins(8, 8, 8, 8); tools.setSpacing(8)

    segment_bar = QFrame(); segment_bar.setObjectName("segmentedBar")
    switch = QHBoxLayout(segment_bar); switch.setContentsMargins(3, 3, 3, 3); switch.setSpacing(4)
    w.process_tab, w.settings_tab = button("Xử lý", lambda: w.tabs.setCurrentIndex(0)), button("Cài đặt", lambda: w.tabs.setCurrentIndex(4))
    for ctl in (w.process_tab, w.settings_tab):
        ctl.setObjectName("segmentTab"); ctl.setCheckable(True); switch.addWidget(ctl, 1)
    w.process_tab.setChecked(True); tools.addWidget(segment_bar)

    w.tool_stack = QStackedWidget(); w.tool_stack.addWidget(w.tabs.widget(0)); w.tool_stack.addWidget(w.tabs.widget(4))
    tools.addWidget(w.tool_stack, 1)
    for idx, (pane, stretch) in enumerate(((w.task_pane, 0), (preview, 1), (w.tool_pane, 0))):
        w.workspace_splitter.addWidget(pane); w.workspace_splitter.setStretchFactor(idx, stretch)
    w.workspace_splitter.setSizes([240, 810, 340])

    # Bottom Dock: Timeline & Transcript
    w.center_splitter = QSplitter(Qt.Orientation.Vertical); w.center_splitter.setChildrenCollapsible(False)
    w.edit_dock = QTabWidget(); w.edit_dock.setObjectName("editDock")
    w.timeline = TimelinePanel(); w.edit_dock.addTab(w.timeline, "Timeline"); w.edit_dock.addTab(w.tabs.widget(2), "Lời thoại")
    w.edit_dock.setCurrentIndex(1)
    w.center_splitter.addWidget(w.workspace_splitter); w.center_splitter.addWidget(w.edit_dock)
    w.center_splitter.setSizes([485, 315]); w.center_splitter.setStretchFactor(0, 3); w.center_splitter.setStretchFactor(1, 1)
    outer.addWidget(w.center_splitter, 1)

    w.timeline.canvas.seekRequested.connect(w.seek_video)
    w.timeline.canvas.segmentSelected.connect(w.select_timeline_segment)
    w.timeline.canvas.segmentActivated.connect(w.open_timeline_segment)
    w.timeline.canvas.togglePlayback.connect(w.toggle_playback)
    w.player.positionChanged.connect(w.timeline.set_position)
    w.player.durationChanged.connect(w.timeline.set_duration)
    w.editor.currentCellChanged.connect(lambda row, *_: w.highlight_timeline_segment(row))

    # Saved Task Tools
    w.task_tools = QWidget()
    layout = QVBoxLayout(w.task_tools); layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    layout.setContentsMargins(0, 2, 4, 4); layout.setSpacing(10)
    w.task_context = label("", "sectionTitle"); w.task_context.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    w.task_context.hide(); layout.addWidget(w.task_context)

    wf_card, wf = card()
    eyebrow = label("QUY TRÌNH THỦ CÔNG", "eyebrow"); eyebrow.setWordWrap(False); wf.addWidget(eyebrow)
    w.task_state_label = label("", "statusBadge"); wf.addWidget(w.task_state_label)
    w.work_transcribe = button("1. Nhận diện lời thoại", w.recognize_selected)
    w.work_translate = w.translate_button; w.work_translate.setText("Dịch sang tiếng Việt…")
    w.work_narrate = w.narrate_button; w.work_narrate.setText("Tạo thuyết minh…")
    w.work_continue = button("Tiếp tục task", w.continue_selected, primary=True)
    w.work_stop = w.stop_review_button
    w.work_listen = button("Xem / nghe Bản sửa", lambda: w.listen_narration(w.selected_job()) if w.selected_job() else None, primary=True)
    w.work_listen.setParent(w.task_tools); w.work_listen.hide()
    w.import_voice_button = button("Thêm file thuyết minh…", w.import_narration_selected)
    w.import_voice_button.setToolTip("Ghép WAV, MP3, M4A… từ 00:00. Xử lý trên máy, không cần bản dịch hoặc API key.")
    for ctl in (w.work_transcribe, w.work_translate, w.work_narrate, w.resume_review_button, w.work_continue, w.work_stop, w.import_voice_button, w.review_error):
        ctl.setParent(wf_card); wf.addWidget(ctl)
    layout.addWidget(wf_card)

    # Subtitles Card
    sub_card, sub_body = card()
    w.region_subtitle_tools = Disclosure("Phụ đề tiếng Việt")
    w.region_select_button = button("1. Kéo chọn vùng trên video", w.begin_region_subtitles)
    w.region_subtitle_status = label("Chọn vùng cần làm mờ và đặt phụ đề trên hình video.")
    w.region_subtitle_mask = combo((("Làm mờ", "blur"), ("Phủ đen", "black"), ("Dải đen trên / dưới", "bands")))
    w.region_subtitle_size = spin(24, 96, 44, min_height=30)
    w.region_subtitle_size.setToolTip("Cỡ chữ tối đa; app tự xuống dòng và giảm cỡ trong giới hạn khi cần để vừa vùng.")
    w.region_subtitle_blur = spin(2, 40, 18, min_height=30)
    w.region_subtitle_font = QFontComboBox(); w.region_subtitle_font.setCurrentFont(QFont("Segoe UI"))
    w.subtitle_font_color = "#FFFFFF"
    w.region_subtitle_color = button("#FFFFFF", w.choose_subtitle_color)
    w.subtitle_fields = form_box(("Che chữ gốc", w.region_subtitle_mask), ("Cỡ chữ (1080p)", w.region_subtitle_size),
                                 ("Phông chữ", w.region_subtitle_font), ("Màu chữ", w.region_subtitle_color), ("Mức làm mờ", w.region_subtitle_blur))
    w.region_subtitle_tools.content.addWidget(w.region_select_button)
    w.region_subtitle_tools.content.addWidget(w.region_subtitle_status)
    w.region_subtitle_tools.content.addLayout(w.subtitle_fields)

    w.subtitle_bands = QWidget(); bl = QVBoxLayout(w.subtitle_bands); bl.setContentsMargins(0, 0, 0, 0); bl.setSpacing(6)
    w.region_band_top, w.region_band_bottom = spin(0, 40, 6, " %", 30), spin(8, 40, 10, " %", 30)
    bl.addLayout(form_box(("Dải đen trên", w.region_band_top), ("Dải đen dưới", w.region_band_bottom)))
    bl.addWidget(label("Giữ khung hình · phụ đề trong dải dưới.")); w.subtitle_bands.hide()
    w.region_subtitle_tools.content.addWidget(w.subtitle_bands)

    w.subtitle_crop_tools = Disclosure("Cắt hình thật · nâng cao")
    w.region_crop_top, w.region_crop_bottom = spin(0, 40, 0, " %", 30), spin(0, 40, 0, " %", 30)
    for ctl in (w.region_crop_top, w.region_crop_bottom): ctl.valueChanged.connect(w.update_subtitle_effect_controls)
    w.subtitle_crop_tools.content.addLayout(form_box(("Cắt trên", w.region_crop_top), ("Cắt dưới", w.region_crop_bottom)))
    w.subtitle_crop_tools.content.addWidget(label("Cắt khỏi khung hình, giảm chiều cao video. Đường nét đứt hiện khi chọn vùng phụ đề."))
    w.region_subtitle_tools.content.addWidget(w.subtitle_crop_tools)
    w.region_subtitle_mask.currentIndexChanged.connect(w.update_subtitle_effect_controls)
    w.region_subtitle_apply = button("2. Áp dụng phụ đề", w.apply_region_subtitles, primary=True)
    w.region_subtitle_remove = button("Khôi phục hình gốc", lambda: w.apply_region_subtitles(remove=True))
    w.region_subtitle_remove.setToolTip("Bỏ phụ đề thêm, vùng che và crop; giữ âm thanh đã trộn.")
    w.region_subtitle_cancel = button("Hủy chọn vùng", w.cancel_region_selection)
    for ctl in (w.region_subtitle_remove, w.region_subtitle_cancel): w.region_subtitle_tools.content.addWidget(ctl)
    sub_body.addWidget(w.region_subtitle_tools); layout.addWidget(sub_card)

    # Advanced Actions Card
    adv_card, adv_body = card()
    w.task_advanced = Disclosure("Thao tác khác")
    w.recognize_again_button = button("Nhận diện lại lời gốc…", w.recognize_selected)
    w.retranslate_button = button("Dịch lại toàn bộ lời thoại…", w.retranslate_selected)
    w.retranslate_button.setToolTip("Dịch mới từ lời gốc hiện tại, sao lưu bản dịch cũ; cần xác nhận API cloud.")
    w.work_remix = button("Trộn lại âm thanh · không tạo giọng", w.remix_selected); w.work_remix.hide()
    w.audio_qa_label = label("", "qaBadge"); w.audio_qa_label.hide()
    for ctl in (w.recognize_again_button, w.retranslate_button, w.work_remix, w.audio_qa_label, button("Mở thư mục kết quả", w.open_folder)):
        w.task_advanced.content.addWidget(ctl)
    adv_body.addWidget(w.task_advanced); layout.addWidget(adv_card); layout.addStretch(1)

    # Pinned Automatic Pipeline Card
    w.automatic_controls = QFrame(); w.automatic_controls.setObjectName("accentCard")
    auto_lay = QVBoxLayout(w.automatic_controls); auto_lay.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    auto_lay.setContentsMargins(10, 6, 10, 6); auto_lay.setSpacing(4)
    auto_title = label("XỬ LÝ TỰ ĐỘNG", "eyebrowAccent"); auto_title.setWordWrap(False)
    w.automatic_subtitles.setParent(w.automatic_controls)
    w.automatic_start = button("Xử lý tự động…", w.automatic_selected, primary=True); w.automatic_start.setMinimumHeight(30); w.automatic_start.setEnabled(False)
    w.automatic_continue = button("Tiếp tục xử lý tự động", w.resume_automatic, primary=True); w.automatic_continue.setMinimumHeight(30); w.automatic_continue.hide()
    w.automatic_hint = label("Nhập/tải video trước, sau đó bấm Xử lý tự động. Xuất video thủ công."); w.automatic_hint.setMinimumHeight(30)
    for ctl in (auto_title, w.automatic_subtitles, w.automatic_start, w.automatic_continue, w.automatic_hint): auto_lay.addWidget(ctl)

    w.task_tools_scroll = scroll_area(w.task_tools)
    p0 = w.tabs.widget(0).layout()
    p0.insertWidget(0, w.automatic_controls); p0.insertWidget(1, w.task_tools_scroll, 1)
    p0.insertWidget(2, w.metadata_section); p0.insertWidget(3, w.region_subtitle_apply)
    w.region_subtitle_apply.hide(); w.task_tools.hide(); w.task_tools_scroll.hide()
    w.region_subtitle_tools.header.toggled.connect(lambda expanded: w.region_subtitle_apply.setVisible(expanded and not w.draft_active))
    for lbl in (w.review_label, w.preview_caption): lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    w.review_label.hide(); w.settings_caption.hide(); w.tabs.widget(4).layout().setContentsMargins(4, 4, 4, 4)

    # Settings Navigation
    w.settings_navigation = combo([(w.settings_sections.tabText(i), i) for i in range(w.settings_sections.count())])
    w.settings_sections.tabBar().hide(); w.tabs.widget(4).layout().insertWidget(2, w.settings_navigation)
    w.settings_navigation.currentIndexChanged.connect(w.settings_sections.setCurrentIndex)
    w.settings_sections.currentChanged.connect(w.settings_navigation.setCurrentIndex)
    for form in w.tabs.widget(4).findChildren(QFormLayout): form.setRowWrapPolicy(form.RowWrapPolicy.WrapAllRows)
    for text in w.tabs.widget(4).findChildren(QLabel):
        text.setMinimumWidth(0); text.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred); text.setWordWrap(True)

    def route(index):
        if index in (0, 4):
            w.tool_pane.show(); w.tool_stack.setCurrentIndex(1 if index == 4 else 0)
            w.process_tab.setChecked(index == 0); w.settings_tab.setChecked(index == 4)
        elif index == 2: w.edit_dock.setCurrentIndex(1); w.editor.setFocus()
        elif index == 3: w.video.setFocus()

    w.tabs.route = route; w.setCentralWidget(central); w.workbench_ready = True
    w.source.textChanged.connect(w.source_changed); w.jobs.itemSelectionChanged.connect(w.workspace_selection_changed)
    w.editor.cellClicked.connect(w.seek_segment)
