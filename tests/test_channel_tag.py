import json
import os
import subprocess
from dataclasses import asdict
from pathlib import Path

import pytest

from core.channel_tag import (
    load_channel_tag_defaults,
    prepare_channel_tag,
    render_tag_png,
    save_channel_tag_defaults,
    tag_pixel_geometry,
    validate_channel_tag,
    validate_tag_region,
)
from core.import_narration import preview_reference
from core.media import probe
from core.pipeline import run_job
from core.region_subtitles import prepare_region_subtitles
from core.segments import Segment
from storage.repository import Repository
from storage.workspace import Workspace
from utils.common import CancellationToken, StudioError, atomic_json, sha256
from utils.config import Limits


def _make_sample_video(path):
    subprocess.run([
        "ffmpeg", "-v", "error", "-y",
        "-f", "lavfi", "-i", "color=c=#1e40af:s=640x360:d=1.5:r=25",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(path),
    ], check=True)


def test_channel_tag_validation_geometry_and_png(tmp_path):
    assert validate_tag_region({"x": 0.02, "y": 0.03, "w": 0.22, "h": 0.08})["w"] == 0.22
    with pytest.raises(StudioError) as err:
        validate_tag_region({"x": 0.02, "y": 0.03, "w": 0.02, "h": 0.08})
    assert err.value.code == "tag_region"

    with pytest.raises(StudioError) as err2:
        validate_channel_tag({"enabled": True, "text": "", "region": {"x": 0.02, "y": 0.03, "w": 0.2, "h": 0.08}})
    assert err2.value.code == "tag_text"

    tag = validate_channel_tag({
        "enabled": True, "text": "@KênhTuTiênVN",
        "region": {"x": 0.04, "y": 0.05, "w": 0.28, "h": 0.10},
        "font_name": "Segoe UI", "font_size": 36, "font_color": "#FFD400",
        "opacity": 85, "bg_mode": "pill",
    })
    x, y, w, h = tag_pixel_geometry(tag, 640, 360)
    assert x % 2 == 0 and y % 2 == 0 and w % 2 == 0 and h % 2 == 0 and w > 100 and h > 20

    # Cropping away top 40% removes a top-corner tag cleanly with error
    with pytest.raises(StudioError) as crop_err:
        tag_pixel_geometry(tag, 640, 360, crop_top_px=144, kept_height=216)
    assert crop_err.value.code == "tag_crop"

    png = render_tag_png(tag, tmp_path / "tag.png", w, h, 360)
    assert png.is_file()
    from PIL import Image
    im = Image.open(png)
    assert im.size == (w, h) and im.mode == "RGBA"
    assert im.getchannel("A").getbbox() is not None

    # Workspace defaults round-trip
    ws = Workspace(tmp_path / ".studio")
    saved = save_channel_tag_defaults(ws, tag)
    loaded = load_channel_tag_defaults(ws)
    assert loaded["text"] == "@KênhTuTiênVN" and loaded["region"] == saved["region"] and loaded["enabled"] is False


def test_channel_tag_renders_standalone_and_combined_with_subtitles(tmp_path):
    src = tmp_path / "sample.mp4"
    _make_sample_video(src)
    ws = Workspace(tmp_path / ".studio")
    repo = Repository(ws.root / "studio.db")
    try:
        job_id, job_dir = ws.create()
        cfg = {"mode": "download", "output_dir": str(tmp_path / "out"), "limits": asdict(Limits()), "rights_confirmed": True}
        repo.create(job_id, None, str(src), cfg, job_dir)
        token = CancellationToken()
        run_job(repo, ws, job_id, token)

        # 1. Standalone tagname WITHOUT any translation!
        tag = {
            "enabled": True, "text": "@MyChannel",
            "region": {"x": 0.05, "y": 0.05, "w": 0.30, "h": 0.14},
            "font_name": "Segoe UI", "font_size": 36, "font_color": "#FFFFFF",
            "opacity": 90, "bg_mode": "pill",
        }
        prepare_channel_tag(repo, ws, job_id, tag)
        preview_path = run_job(repo, ws, job_id, token)
        assert Path(preview_path).is_file()
        info = probe(preview_path, token)
        v = next(s for s in info["streams"] if s.get("codec_type") == "video")
        assert v["width"] == 640 and v["height"] == 360
        # Valid preview_reference works even without translation!
        ref = preview_reference(repo, job_id)
        prev_art = repo.artifact(job_id, "preview")
        assert ref is not None and prev_art is not None and prev_art["input_hash"] == ref["content_hash"]

        # Verify pixels inside the drawn tag region actually changed compared to pure blue source
        frame = tmp_path / "frame.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(preview_path), "-frames:v", "1", str(frame)], check=True)
        from PIL import Image
        im = Image.open(frame).convert("RGB")
        # Sample inside top-left pill (x~90, y~35) vs bottom-right untouched area (x~550, y~300)
        pill_box = im.crop((40, 22, 210, 62))
        clean_box = im.crop((500, 280, 600, 340))
        assert pill_box.tobytes() != clean_box.tobytes()

        # 2. Combined subtitles + blur-background tagname in a single pass
        tr_path = job_dir / "translation.json"
        atomic_json(tr_path, {"segments": [asdict(Segment("s1", 100, 1200, "你好", "Xin chào kênh!"))]})
        repo.save_artifact(job_id, "translation", tr_path, "in", "cfg", sha256(tr_path))
        prepare_region_subtitles(repo, ws, job_id, {"x": 0.1, "y": 0.72, "w": 0.8, "h": 0.22}, enabled=True, font_size=36, mask_mode="black")
        run_job(repo, ws, job_id, token)
        tag_blur = {**tag, "bg_mode": "blur", "text": "@BlurTag"}
        prepare_channel_tag(repo, ws, job_id, tag_blur)
        combined_path = run_job(repo, ws, job_id, token)
        assert Path(combined_path).is_file()
        rep = json.loads((job_dir / "region-subtitles" / "report.json").read_text(encoding="utf-8"))
        assert rep["enabled"] is True and rep["channel_tag"]["enabled"] is True and rep["channel_tag"]["text"] == "@BlurTag"
    finally:
        repo.close()


def test_channel_tag_gui_drag_and_defaults(tmp_path, monkeypatch, qt_app):
    from PySide6.QtCore import QCoreApplication, QEvent
    from app.desktop import StudioWindow

    src = tmp_path / "gui_sample.mp4"
    _make_sample_video(src)
    w = StudioWindow(tmp_path / ".studio")
    monkeypatch.setattr(w, "error", lambda exc: pytest.fail(f"Unexpected UI error: {type(exc).__name__}: {exc}"))
    try:
        jid, jdir = w.workspace.create()
        cfg = w.build_config(); cfg["mode"] = "download"
        w.repo.create(jid, None, str(src), cfg, jdir)
        w.repo.save_artifact(jid, "source", src, "in", "cfg", sha256(src))
        w.repo.update(jid, "running")
        w.repo.update(jid, "completed", stage="completed", progress=1.0, output_path=str(src))
        w.refresh_jobs()
        w.jobs.selectRow(0)
        w.workspace_selection_changed()

        assert w.channel_tag_tools.isEnabled()
        assert not w.tag_apply_button.isEnabled()
        w.tag_text.setText("@DemoStudio")
        w.begin_channel_tag()
        assert w.selection_target == "tag" and w.video_poster.selecting is True
        w.region_subtitle_selected({"x": 0.65, "y": 0.05, "w": 0.30, "h": 0.10})
        assert w.tag_apply_button.isEnabled()
        assert w.tag_selected_region["x"] == 0.65

        w.save_channel_tag_default()
        saved = load_channel_tag_defaults(w.workspace)
        assert saved["text"] == "@DemoStudio" and saved["region"]["x"] == 0.65
    finally:
        w.close()
        w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qt_app.processEvents()
