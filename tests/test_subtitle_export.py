import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
from dataclasses import asdict

import pysubs2
import pytest

from core.segments import Segment
from core.subtitle_export import export_srt
from tests.test_gui import window  # noqa: F401  (shared window fixture)
from utils.common import StudioError, atomic_json, sha256

ROWS = [asdict(Segment("s1", 100, 1900, "你好", "Xin chào\n\ncác bạn")), asdict(Segment("s2", 1500, 3000, "再见", "")),
        asdict(Segment("s3", 3661001, 3662000, "谢谢", "Cảm ơn"))]


def test_export_keeps_times_and_reports_skipped(tmp_path):
    path = tmp_path / "Phụ đề" / "bản dịch.srt"
    assert export_srt(ROWS, "translation", path) == (2, 1)
    assert path.read_text(encoding="utf-8") == ("1\n00:00:00,100 --> 00:00:01,900\nXin chào các bạn\n\n"
                                                "2\n01:01:01,001 --> 01:01:02,000\nCảm ơn\n")
    assert export_srt(ROWS, "source", path) == (3, 0)  # overlapping cues are valid in a subtitle file
    assert [(e.start, e.end, e.text) for e in pysubs2.load(str(path))] == [(100, 1900, "你好"), (1500, 3000, "再见"), (3661001, 3662000, "谢谢")]


def test_export_without_text_keeps_existing_file(tmp_path):
    path = tmp_path / "a.srt"; path.write_text("cũ", encoding="utf-8")
    with pytest.raises(StudioError) as caught:
        export_srt([ROWS[1]], "translation", path)
    assert caught.value.code == "srt_empty" and path.read_text(encoding="utf-8") == "cũ"


def open_job(window, media, mode="translate"):
    jid, folder = window.workspace.create(); cfg = window.build_config(); cfg["mode"] = mode
    window.repo.create(jid, None, str(media), cfg, folder)
    kind = "translation" if mode == "translate" else "transcript"
    rows = ROWS if mode == "translate" else [{**r, "translated_text": ""} for r in ROWS]
    text = folder / f"{kind}.json"; atomic_json(text, {"segments": rows})
    window.repo.save_artifact(jid, kind, text, "input", "config", sha256(text))
    window.repo.update(jid, "running"); window.repo.update(jid, "completed")
    window.show(); window.refresh_jobs()
    assert window.review_job == jid
    window.srt_menu.aboutToShow.emit()


def test_gui_exports_translation_with_unsaved_edit(window, media, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    open_job(window, media)
    window.editor.item(1, 3).setText("Tạm biệt")
    offered = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda parent, title, default, filt: (offered.append(default) or str(tmp_path / "ra"), filt))
    assert window.srt_step_button.menu() is window.srt_button.menu()
    window.srt_actions["translation"].trigger()
    assert offered[0].endswith("_ban_dich.srt")
    assert [e.text for e in pysubs2.load(str(tmp_path / "ra.srt"))] == ["Xin chào các bạn", "Tạm biệt", "Cảm ơn"]
    assert "3 câu" in window.statusBar().currentMessage()

    before = (tmp_path / "ra.srt").read_bytes()
    monkeypatch.setattr(window, "_confirm", lambda *a: False)  # suffix added later must not overwrite silently
    window.srt_actions["source"].trigger()
    assert (tmp_path / "ra.srt").read_bytes() == before
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: ("", ""))
    window.srt_actions["source"].trigger()
    assert (tmp_path / "ra.srt").read_bytes() == before


def test_menu_offers_only_available_tracks(window, media):
    window.srt_menu.aboutToShow.emit()
    assert not any(a.isEnabled() for a in window.srt_actions.values())
    open_job(window, media, "transcribe")
    assert not window.srt_actions["translation"].isEnabled() and window.srt_actions["source"].isEnabled()


@pytest.mark.parametrize("next_action", ["tts", None])
def test_export_after_ai33_failure_matches_what_ai33_receives(window, media, tmp_path, monkeypatch, next_action):
    from PySide6.QtWidgets import QFileDialog
    from core.srt import build_srt
    rows = [ROWS[0], {**ROWS[1], "start_ms": 1900, "translated_text": "Tạm biệt"}, ROWS[2]]
    jid, folder = window.workspace.create(); cfg = window.build_config(); cfg["mode"] = "translate"
    if next_action: cfg["next_action"] = next_action
    window.repo.create(jid, None, str(media), cfg, folder)
    atomic_json(folder / "transcript.json", {"segments": [{**r, "translated_text": ""} for r in rows]})
    text = folder / "translation.json"; atomic_json(text, {"segments": rows})
    window.repo.save_artifact(jid, "translation", text, "input", "config", sha256(text))
    window.repo.update(jid, "running"); window.repo.update(jid, "failed", error_code="tts_http", error_message="AI33 lỗi")
    monkeypatch.setattr("storage.credentials.get_key", lambda *a: pytest.fail("Export must not need an API key"))
    window.show(); window.refresh_jobs(); window.srt_menu.aboutToShow.emit()
    path = tmp_path / "giong.srt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    assert window.srt_actions["translation"].isEnabled()
    window.srt_actions["translation"].trigger()
    assert path.read_text(encoding="utf-8") == build_srt(rows)
    assert window.repo.get(jid)["status"] == "failed"
