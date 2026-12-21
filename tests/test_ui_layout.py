"""Layout and responsiveness checks for the editor window (offscreen, no cloud calls)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import shutil
import time
from dataclasses import asdict

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QEvent, QPoint
from PySide6.QtTest import QTest


@pytest.fixture
def window(tmp_path, qt_app):
    from app.desktop import StudioWindow
    w = StudioWindow(tmp_path / "studio")
    w.error = lambda exc: pytest.fail(f"Unexpected UI error: {exc}")
    yield w
    w.close(); w.deleteLater(); QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete); qt_app.processEvents()


def make_job(w, media, translated):
    from core.segments import Segment
    from utils.common import atomic_json, sha256
    jid, folder = w.workspace.create(); cfg = w.build_config(); cfg["mode"] = "translate" if translated else "download"
    w.repo.create(jid, None, str(media), cfg, folder)
    src = folder / "source.mp4"; shutil.copy2(media, src); w.repo.save_artifact(jid, "source", src, "input", "config", sha256(src))
    if translated:
        rows = [asdict(Segment(f"s{i}", i * 500, i * 500 + 400, "原文", "Xin chào")) for i in range(3)]
        atomic_json(folder / "transcript.json", {"segments": rows})
        t = folder / "translation.json"; atomic_json(t, {"segments": rows})
        w.repo.save_artifact(jid, "translation", t, "input", "config", sha256(t))
    w.repo.update(jid, "running"); w.repo.update(jid, "completed")
    return jid


def select(w, jid):
    for r in range(w.jobs.rowCount()):
        if w.jobs.item(r, 0).data(256) == jid: w.jobs.selectRow(r); break
    QTest.qWait(50)


@pytest.mark.parametrize("size", [(1366, 768), (1920, 1080)])
def test_step_action_is_visible_without_scrolling(window, media, size):
    jid = make_job(window, media, translated=True)
    window.resize(*size); window.show(); window.refresh_jobs(); select(window, jid)
    window.show_step(2); QTest.qWait(50)
    target = window.work_narrate
    assert target.isVisible()
    viewport = window.task_tools_scroll.viewport()
    bottom = target.mapTo(viewport, QPoint(0, target.height()))
    assert 0 <= bottom.y() <= viewport.height(), "primary action of the open step is below the fold"
    assert window.task_tools_scroll.horizontalScrollBar().isHidden() or not window.task_tools_scroll.horizontalScrollBar().isVisible()
    assert window.step_title_label.text().startswith("Bước 3/5")


def test_transcript_dock_shrinks_without_text_and_grows_back(window, media):
    plain, translated = make_job(window, media, False), make_job(window, media, True)
    window.resize(1366, 768); window.show(); window.refresh_jobs()
    select(window, plain); small = window.center_splitter.sizes()[1]
    select(window, translated); large = window.center_splitter.sizes()[1]
    assert small < 160 < large


def test_export_button_explains_why_it_is_disabled(window, media):
    jid = make_job(window, media, translated=True)
    window.show(); window.refresh_jobs(); select(window, jid)
    assert not window.export_button.isEnabled()
    assert "Bản sửa" in window.export_button.toolTip()


def test_one_task_change_does_not_rebuild_library(window, media, tmp_path):
    ids = [make_job(window, media, False) for _ in range(30)]
    window.show(); window.refresh_jobs()
    widgets = [window.jobs.cellWidget(r, 4) for r in range(window.jobs.rowCount())]
    window.repo.update(ids[5], stage="stt")
    start = time.perf_counter(); window.refresh_jobs(); elapsed = time.perf_counter() - start
    assert [window.jobs.cellWidget(r, 4) for r in range(window.jobs.rowCount())] == widgets
    assert elapsed < 0.1
    # Each row also carries its creation time so files with the same name are told apart.
    assert " · " in window.jobs.item(0, 1).text().split("\n", 1)[1]


def test_row_menu_is_built_when_opened(window, media):
    jid = make_job(window, media, False)
    window.show(); window.refresh_jobs()
    from PySide6.QtWidgets import QToolButton
    menu = window.jobs.cellWidget(0, 4).findChild(QToolButton).menu()
    assert not menu.actions()
    menu.aboutToShow.emit()
    texts = [a.text() for a in menu.actions() if a.text()]
    assert "Xem video gốc" in texts and "Đổi tên task…" in texts
