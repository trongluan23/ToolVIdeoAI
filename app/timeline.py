"""Read-only media timeline. All clips represent saved segment timestamps."""
import math, time
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget


def timecode(ms):
    seconds, millis = divmod(max(0, int(ms)), 1000)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes:02}:{seconds:02}.{millis:03}"


class TimelineCanvas(QWidget):
    seekRequested, segmentSelected, segmentActivated, togglePlayback = Signal(int), Signal(int), Signal(int), Signal()
    LEFT, TOP, HEIGHT = 108, 28, 42
    TRACKS = (("V1", "Video", "#2563eb", "#ffffff"), ("S1", "Lời thoại", "#7c3aed", "#f8fafc"), ("A1", "Giọng đọc", "#0d9488", "#ffffff"))

    def __init__(self):
        super().__init__()
        self.duration = self.position = self.selected = 0
        self.rows, self.voices, self.name, self.external_voice = [], {}, "", None
        self.zoom, self.viewport_width, self.hovered_row, self.scrubbing = 1, 600, None, False
        self._bg_cache, self._bg_key, self._last_playhead_x = None, None, -1
        self.setMinimumHeight(158)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Timeline video. Mũi tên để tua, Enter để mở lời thoại, Space để phát.")
        self.default_tooltip = "Bấm hoặc kéo để tua · bấm đoạn để chọn · bấm đúp mở lời thoại · mũi tên tua 1 giây"
        self.setToolTip(self.default_tooltip)

    def end(self):
        return max(1, self.duration, max((r["end_ms"] for r in self.rows), default=0))

    def x(self, ms):
        return self.LEFT + ms / self.end() * max(1, self.width() - self.LEFT - 20)

    def ms(self, x):
        return max(0, min(self.end(), round((x - self.LEFT) / max(1, self.width() - self.LEFT - 20) * self.end())))

    def set_data(self, name, rows, voices, external_voice=None):
        self.name, self.rows, self.voices, self.external_voice = name, rows, voices, external_voice
        self.selected = min(self.selected, max(0, len(rows) - 1))
        self.hovered_row = None
        self.update()

    def resize_width(self, width=None, zoom=None):
        if width is not None:
            self.viewport_width = width
        if zoom is not None:
            self.zoom = zoom
        target = max(300, self.viewport_width * self.zoom)
        if self.width() != target:
            self.setFixedWidth(target)
        self.update()

    def clip_rect(self, start, end, track):
        return QRectF(self.x(start), self.TOP + track * self.HEIGHT + 7, max(2, self.x(end) - self.x(start) - 2), self.HEIGHT - 14)

    def _paint_static(self, p, visible):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(visible, QColor("#f8fafc"))
        p.fillRect(visible.left(), 0, visible.width(), self.TOP, QColor("#f1f5fb"))
        p.setPen(QColor("#cbd5e1"))
        p.drawLine(visible.left(), self.TOP - 1, visible.right() + 1, self.TOP - 1)
        badge_font, label_font = QFont(p.font()), QFont(p.font())
        badge_font.setPointSize(8); badge_font.setBold(True); label_font.setPointSize(9)

        for track, (code, title, accent, lane_bg) in enumerate(self.TRACKS):
            y = self.TOP + track * self.HEIGHT
            p.fillRect(visible.left(), y, visible.width(), self.HEIGHT - 1, QColor(lane_bg))
            p.setPen(QColor("#e2e8f0")); p.drawLine(visible.left(), y + self.HEIGHT - 1, visible.right() + 1, y + self.HEIGHT - 1)
            if visible.left() < self.LEFT:
                p.fillRect(0, y, self.LEFT, self.HEIGHT - 1, QColor("#f8fafc"))
                badge = QRectF(10, y + (self.HEIGHT - 20) / 2, 26, 20)
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(accent)); p.drawRoundedRect(badge, 5, 5)
                p.setFont(badge_font); p.setPen(QColor("#ffffff")); p.drawText(badge, Qt.AlignmentFlag.AlignCenter, code)
                p.setFont(label_font); p.setPen(QColor("#1e293b"))
                p.drawText(QRectF(42, y, self.LEFT - 48, self.HEIGHT), Qt.AlignmentFlag.AlignVCenter, title)
        if visible.left() <= self.LEFT <= visible.right() + 1:
            p.setPen(QColor("#cbd5e1")); p.drawLine(self.LEFT - 1, 0, self.LEFT - 1, self.TOP + 3 * self.HEIGHT)

        per_tick = self.end() / max(1, (self.width() - self.LEFT - 20) / 92)
        mag = 10 ** math.floor(math.log10(max(1, per_tick)))
        step = next(n * mag for n in (1, 2, 5, 10) if n * mag >= per_tick)
        first = max(0, int(self.ms(max(self.LEFT, visible.left())) // step) * step)
        p.setFont(QFont("Consolas", 8))
        for ms in range(int(first), self.end() + 1, int(step)):
            x = self.x(ms)
            if x > visible.right() + 90:
                break
            p.setPen(QColor("#e2e8f0")); p.drawLine(QPointF(x, self.TOP), QPointF(x, self.TOP + 3 * self.HEIGHT))
            p.setPen(QColor("#94a3b8")); p.drawLine(QPointF(x, self.TOP - 7), QPointF(x, self.TOP - 1))
            text_x = min(x + 4, self.width() - 56)
            if text_x >= self.LEFT:
                p.setPen(QColor("#475569"))
                p.drawText(QRectF(text_x, 3, 56, 20), Qt.AlignmentFlag.AlignVCenter, timecode(ms)[:-1] if step < 1000 else timecode(ms)[:-4])
        p.setFont(label_font)

        def clip(start, end, track, title, fill, border=None, selected=False, hovered=False):
            rect = self.clip_rect(start, end, track)
            if not rect.intersects(QRectF(visible)):
                return
            base = QColor(fill).darker(108) if hovered and not selected else QColor(fill)
            p.setBrush(base)
            p.setPen(QPen(QColor("#0f172a") if selected else QColor(border or base.darker(115)), 2.0 if selected else 1.0))
            p.drawRoundedRect(rect, 6, 6)
            if rect.width() > 20:
                p.save(); p.setClipRect(rect.adjusted(6, 0, -4, 0)); p.setPen(QColor("#ffffff"))
                p.drawText(rect.adjusted(8, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter,
                           p.fontMetrics().elidedText(title.replace("\n", " "), Qt.TextElideMode.ElideRight, max(0, int(rect.width() - 12))))
                p.restore()

        if self.name and self.duration:
            clip(0, self.duration, 0, self.name, "#3b82f6", "#2563eb")
        vis_start = self.ms(max(self.LEFT, visible.left() - 4))
        vis_end = self.ms(visible.right() + 4)
        for i, row in enumerate(self.rows):
            if row["end_ms"] < vis_start:
                continue
            if row["start_ms"] > vis_end:
                break
            translated = bool(row.get("translated_text"))
            clip(row["start_ms"], row["end_ms"], 1, row.get("translated_text") or row["source_text"],
                 "#8b5cf6" if translated else "#64748b", "#7c3aed" if translated else "#475569", i == self.selected, i == self.hovered_row)
            if row["id"] in self.voices:
                clip(row["start_ms"], self.voices[row["id"]], 2, row.get("translated_text", ""), "#14b8a6", "#0d9488", i == self.selected, i == self.hovered_row)
        if self.external_voice:
            clip(0, self.external_voice[0], 2, self.external_voice[1], "#14b8a6", "#0d9488")
        p.setPen(QColor("#94a3b8"))
        for missing, track, hint in ((not self.rows, 1, "Nhận diện lời thoại để hiển thị các đoạn"),
                                     (not self.voices and not self.external_voice, 2, "Chưa có giọng đọc theo đoạn")):
            if missing:
                p.drawText(QRectF(self.LEFT + 14, self.TOP + track * self.HEIGHT, max(100, self.width() - self.LEFT - 20), self.HEIGHT),
                           Qt.AlignmentFlag.AlignVCenter, hint)

    def paintEvent(self, event):
        p = QPainter(self)
        visible = event.rect()
        if self.width() <= 8192 and self.width() > 0 and self.height() > 0:
            key = (self.width(), self.height(), self.duration, self.name, id(self.rows), len(self.rows),
                   id(self.voices), len(self.voices), self.external_voice, self.selected, self.hovered_row)
            if self._bg_key != key or self._bg_cache is None:
                dpr = self.devicePixelRatioF()
                pix = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
                pix.setDevicePixelRatio(dpr)
                bp = QPainter(pix)
                try:
                    self._paint_static(bp, self.rect())
                finally:
                    bp.end()
                self._bg_cache, self._bg_key = pix, key
            p.drawPixmap(0, 0, self._bg_cache)
        else:
            self._bg_cache, self._bg_key = None, None
            self._paint_static(p, visible)

        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x = self.x(self.position)
        self._last_playhead_x = round(x)
        p.setPen(QPen(QColor("#f97316"), 2.0)); p.drawLine(QPointF(x, 22), QPointF(x, self.height()))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor("#f97316"))
        p.drawPolygon(QPolygonF([QPointF(x - 6, 15), QPointF(x + 6, 15), QPointF(x, 24)]))

    def row_at(self, point):
        if point.x() < self.LEFT or not self.TOP + self.HEIGHT <= point.y() < self.TOP + 3 * self.HEIGHT:
            return None
        ms, track = self.ms(point.x()), int((point.y() - self.TOP) // self.HEIGHT)
        return next((i for i, r in enumerate(self.rows) if r["start_ms"] <= ms <
                     (self.voices.get(r["id"], r["start_ms"]) if track == 2 else r["end_ms"])), None)

    def _seek(self, x_pos):
        self.position = min(self.duration or self.end(), self.ms(x_pos))
        self.seekRequested.emit(self.position)
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or event.position().x() < self.LEFT:
            return
        self.setFocus(); self.scrubbing = True
        row = self.row_at(event.position())
        if row is not None:
            self.selected = row; self.segmentSelected.emit(row)
        self._seek(event.position().x())

    def mouseMoveEvent(self, event):
        if self.scrubbing and (event.buttons() & Qt.MouseButton.LeftButton):
            return self._seek(max(self.LEFT, event.position().x()))
        row = self.row_at(event.position())
        if row != self.hovered_row:
            self.hovered_row = row
            self.setCursor(Qt.CursorShape.PointingHandCursor if row is not None else Qt.CursorShape.ArrowCursor)
            self.setToolTip(f"{timecode(self.rows[row]['start_ms'])} → {timecode(self.rows[row]['end_ms'])}\n{self.rows[row].get('translated_text') or self.rows[row].get('source_text', '')}" if row is not None else self.default_tooltip)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.scrubbing:
            self.scrubbing = False; return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        if self.hovered_row is not None:
            self.hovered_row = None; self.setCursor(Qt.CursorShape.ArrowCursor); self.update()
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and (row := self.row_at(event.position())) is not None:
            self.segmentActivated.emit(row)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
            pos = 0 if key == Qt.Key.Key_Home else self.end() if key == Qt.Key.Key_End else self.position + (-1000 if key == Qt.Key.Key_Left else 1000)
            self.position = max(0, min(self.duration or self.end(), pos))
            self.seekRequested.emit(self.position); self.update()
        elif key == Qt.Key.Key_Space:
            self.togglePlayback.emit()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.rows:
            self.segmentActivated.emit(self.selected)
        else:
            super().keyPressEvent(event)


class TimelinePanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(190)
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(0)
        bar = QHBoxLayout(); bar.setContentsMargins(10, 4, 10, 4); bar.setSpacing(8)
        self.clock = QLabel("00:00.000"); self.clock.setObjectName("timecode")
        zoom_title = QLabel("Thu phóng"); zoom_title.setObjectName("muted")
        self.zoom = QSlider(Qt.Orientation.Horizontal); self.zoom.setRange(1, 32); self.zoom.setMaximumWidth(120); self.zoom.setAccessibleName("Thu phóng timeline")
        self.zoom_value = QLabel("1×"); self.zoom_value.setObjectName("timecode"); self.zoom_value.setMinimumWidth(24)
        fit = QPushButton("Vừa khung"); fit.setObjectName("compactButton"); fit.setCursor(Qt.CursorShape.PointingHandCursor); fit.clicked.connect(lambda: self.zoom.setValue(1))
        bar.addWidget(self.clock); bar.addStretch()
        for item in (zoom_title, self.zoom, self.zoom_value, fit): bar.addWidget(item)
        layout.addLayout(bar)
        self.canvas, self.scroll = TimelineCanvas(), QScrollArea()
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame); self.scroll.setWidgetResizable(False); self.scroll.setWidget(self.canvas)
        self.scroll.viewport().installEventFilter(self)
        layout.addWidget(self.scroll, 1)
        self.zoom.valueChanged.connect(lambda v: (self.zoom_value.setText(f"{v}×"), self.canvas.resize_width(zoom=v)))

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Type.Resize:
            self.canvas.resize_width(max(300, event.size().width()))
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event); self.canvas.resize_width(max(300, self.scroll.viewport().width()))

    def showEvent(self, event):
        super().showEvent(event); self.canvas.update()

    def set_position(self, position):
        self.canvas.position = position
        now_t = time.monotonic()
        if position == 0 or now_t - getattr(self, "_last_clock_t", 0.0) >= 0.1:
            self._last_clock_t = now_t
            self.clock.setText(timecode(position))
        if self.isVisible():
            new_x = round(self.canvas.x(position))
            old_x = self.canvas._last_playhead_x
            if new_x != old_x:
                if old_x >= 0:
                    self.canvas.update(QRect(max(0, old_x - 10), 0, 20, self.canvas.height()))
                self.canvas.update(QRect(max(0, new_x - 10), 0, 20, self.canvas.height()))
            if self.canvas.zoom > 1 and new_x != old_x:
                self.scroll.ensureVisible(new_x, 0, 60, 0)

    def set_duration(self, duration):
        self.canvas.duration = max(0, duration)
        if self.isVisible():
            self.canvas.update()
