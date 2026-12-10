import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
pytest.importorskip("PySide6")
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest, QSignalSpy
from PySide6.QtWidgets import QApplication
from app.timeline import TimelinePanel


@pytest.fixture
def panel(qt_app):
    app = qt_app
    panel = TimelinePanel()
    panel.resize(900, 240)
    panel.show()
    QTest.qWait(10)
    panel.set_duration(10000)
    panel.canvas.set_data("video.mp4", [
        {"id": "s1", "start_ms": 1000, "end_ms": 3000, "source_text": "one", "translated_text": "mot"},
        {"id": "s2", "start_ms": 5000, "end_ms": 7000, "source_text": "two", "translated_text": ""},
    ], {"s1": 2500})
    yield panel
    panel.close()
    from PySide6.QtCore import QCoreApplication, QEvent
    panel.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def test_timeline_click_and_keyboard_seek_to_real_timestamps(panel):
    canvas = panel.canvas
    seek, selected = QSignalSpy(canvas.seekRequested), QSignalSpy(canvas.segmentSelected)
    point = canvas.clip_rect(5000, 7000, 1).center().toPoint()
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=point)
    assert selected.at(0) == [1]
    assert abs(seek.at(0)[0] - 6000) < 30
    QTest.keyClick(canvas, Qt.Key.Key_Right)
    assert abs(seek.at(1)[0] - 7000) < 30
    QTest.keyClick(canvas, Qt.Key.Key_End)
    assert seek.at(2) == [10000]
    QTest.keyClick(canvas, Qt.Key.Key_Right)
    assert seek.at(3) == [10000]
    QTest.keyClick(canvas, Qt.Key.Key_Home)
    assert seek.at(4) == [0]


def test_timeline_double_click_opens_exact_segment_and_no_fake_voice(panel):
    canvas = panel.canvas
    activated = QSignalSpy(canvas.segmentActivated)
    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=canvas.clip_rect(1000, 3000, 1).center().toPoint())
    assert activated.at(0) == [0]
    # The second segment has no generated audio and must not be selectable on A1.
    assert canvas.row_at(canvas.clip_rect(5000, 7000, 2).center()) is None
    assert canvas.row_at(canvas.clip_rect(1000, 2500, 2).center()) == 0
    # No waveform/audio clips are inferred simply from translated text.
    canvas.set_data("other.mp4", [], {})
    assert not canvas.voices and not canvas.rows


def test_zoom_preserves_timestamp_coordinates_and_exposes_scroll(panel):
    canvas = panel.canvas
    initial = canvas.width()
    panel.zoom.setValue(8)
    QTest.qWait(10)
    assert canvas.width() >= initial * 7
    assert panel.scroll.horizontalScrollBar().maximum() > 0
    assert abs(canvas.ms(canvas.x(6789)) - 6789) <= 1
    panel.set_position(9000)
    assert panel.clock.text() == "00:09.000"
    assert panel.scroll.horizontalScrollBar().value() > 0
    panel.zoom.setValue(1)
    QTest.qWait(10)
    assert panel.scroll.horizontalScrollBar().maximum() == 0
    assert panel.zoom_value.text() == "1×"


def test_timeline_drag_scrub_and_zoom_label(panel):
    canvas = panel.canvas
    seek = QSignalSpy(canvas.seekRequested)
    start = QPoint(round(canvas.x(2000)), canvas.TOP + 15)
    end = QPoint(round(canvas.x(8000)), canvas.TOP + 15)
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas, end)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
    assert seek.count() >= 2
    assert abs(seek.at(seek.count() - 1)[0] - 8000) < 50
    panel.zoom.setValue(4)
    assert panel.zoom_value.text() == "4×"
