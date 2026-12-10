"""Render native Qt widgets offscreen and run a real local import through QProcess."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from app.desktop import StudioWindow, STYLE
from utils.common import atomic_json


def main():
    directory = ROOT / ".studio" / "gui-smoke"
    directory.mkdir(parents=True, exist_ok=True)
    source = ROOT / ".studio" / "smoke" / "mẫu tự tạo 中文.mp4"
    if not source.exists():
        import subprocess
        subprocess.run([sys.executable, str(ROOT / "scripts" / "smoke.py")], check=True)
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = StudioWindow(directory / ("state-" + uuid.uuid4().hex))
    window.source.setText(str(source))
    window.output.setText(str(directory / "output"))
    window.rights.setChecked(True)
    window.mode.setCurrentIndex(0)
    window.show()
    QTest.qWait(1000)
    window.grab().save(str(directory / "project.png"))
    window.enqueue()
    end = time.monotonic() + 30
    while window.queue.active and time.monotonic() < end:
        QTest.qWait(50)
    if window.queue.active:
        window.queue.cancel_all()
        raise RuntimeError("GUI import timed out")
    job = window.repo.list()[0]
    assert job["status"] == "completed", job
    window.refresh_jobs()
    window.jobs.selectRow(0)
    QTest.qWait(50)
    window.grab().save(str(directory / "queue.png"))
    window.tabs.setCurrentIndex(4)
    QTest.qWait(50)
    window.grab().save(str(directory / "settings.png"))
    window.settings_sections.setCurrentIndex(3)
    QTest.qWait(50)
    window.grab().save(str(directory / "settings-ai33.png"))
    window.background_section.setExpanded(True)
    QTest.qWait(50)
    window.settings_sections.widget(3).ensureWidgetVisible(window.background_gain)
    QTest.qWait(50)
    window.grab().save(str(directory / "settings-ai33-mix.png"))
    window.background_section.setExpanded(False)
    window.settings_sections.setCurrentIndex(0)
    # Layout checks at the supported minimum size, using an isolated test job.
    window.resize(880, 650)
    window.tabs.setCurrentIndex(0)
    window.source.setText("")
    window.source.setText(str(source))
    window.mode.setCurrentIndex(2)
    QTest.qWait(50)
    assert window.start_button.isVisible()
    assert window.rect().contains(window.start_button.mapTo(window, window.start_button.rect().bottomRight()))
    window.grab().save(str(directory / "project-compact.png"))
    from core.segments import Segment
    from core.incremental_translation import checkpoint_signature
    from core.pipeline import config_hash
    from dataclasses import asdict
    fixture_id, fixture_dir = window.workspace.create()
    config = window.build_config()
    window.repo.create(fixture_id, None, "Mẫu kiểm thử giao diện.mp4", config, fixture_dir)
    window.repo.update(fixture_id, "running", stage="translation")
    window.repo.update(fixture_id, "failed", error_code="provider_quota", error_message="HTTP 429")
    rows = [asdict(Segment(f"s{i}", i * 2000, i * 2000 + 1900, "你好，这是界面测试。", "Xin chào, đây là mẫu kiểm thử giao diện." if i < 4 else "")) for i in range(12)]
    source_hash = config_hash([{k:s[k] for k in ("id","start_ms","end_ms","source_text")} for s in rows])
    atomic_json(fixture_dir / "transcript.json", {"segments":rows})
    atomic_json(fixture_dir / "translation.partial.json", {"translation_config_hash": checkpoint_signature(config["translation"],source_hash),
                "source_hash":source_hash,"completed_segments": 4, "segments": rows})
    window.refresh_jobs()
    window.jobs.selectRow(0)
    window.perform_job_action()
    QTest.qWait(50)
    assert window.resume_review_button.isVisible()
    assert window.stop_review_button.isHidden()
    assert window.save_review_button.isHidden()
    window.grab().save(str(directory / "editor-compact.png"))
    window.tabs.setCurrentIndex(1)
    QTest.qWait(50)
    window.grab().save(str(directory / "queue-compact.png"))
    window.open_job_settings()
    QTest.qWait(50)
    window.grab().save(str(directory / "settings-job-compact.png"))
    # A local audio/video fixture checks auto attachment without calling AI33.
    from core.audio import extract_audio
    from core.timeline_narration import make_preview
    from utils.common import CancellationToken, sha256
    from utils.config import Limits
    revised_id, revised_dir = window.workspace.create()
    revised_config = window.build_config()
    revised_config.update(mode="translate", next_action="tts", tts_mode="timeline")
    window.repo.create(revised_id, None, str(source), revised_config, revised_dir)
    window.repo.update(revised_id, "running")
    translation = revised_dir / "translation.json"
    atomic_json(translation, {"segments": [asdict(Segment("s1", 100, 1900, "界面测试", "Mẫu kiểm thử Bản sửa, không phải giọng AI thật."))]})
    digest = sha256(translation)
    window.repo.save_artifact(revised_id, "translation", translation, "fixture", "fixture", digest)
    fixture_audio = revised_dir / "fixture.wav"
    extract_audio(source, fixture_audio, CancellationToken(), Limits(min_free_bytes=1))
    from workers.process import run_process
    from core.audio_mix import mix_audio
    from storage.narration_settings import validate_mix
    fixture_48k = revised_dir / "voice48.wav"
    run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(fixture_audio), "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(fixture_48k)], CancellationToken())
    mixed, audio_qa = mix_audio(fixture_48k, None, validate_mix({}), revised_dir, CancellationToken(), Limits(min_free_bytes=1))
    revised_file = revised_dir / "preview.mkv"
    make_preview(source, mixed, revised_file, CancellationToken(), Limits(min_free_bytes=1))
    window.repo.save_artifact(revised_id, "dubbed_audio", mixed, digest, "fixture", sha256(mixed))
    atomic_json(revised_dir / "narration-timeline.json", {"audio_qa": audio_qa, "synchronized_to_video": True,
                "input_hash": digest, "segments": [{"id": "s1", "actual_end_ms": 1900}]})
    window.repo.save_artifact(revised_id, "preview", revised_file, digest, "fixture", sha256(revised_file))
    window.repo.update(revised_id, "completed")
    window.resize(1440, 900)
    window.tabs.setCurrentIndex(0)
    window.refresh_jobs()
    window.task_action(revised_id, "open")
    QTest.qWait(500)
    assert window.preview_variant.currentData() == "revised"
    assert window.work_listen.isHidden()  # No duplicate playback action in the tools pane.
    assert window.audio_qa_label.text()  # Audio details are inside the collapsed advanced group.
    window.grab().save(str(directory / "workbench-revised.png"))
    window.edit_dock.setCurrentIndex(0)
    QTest.qWait(50)
    assert window.timeline.canvas.voices == {"s1": 1900}
    assert window.timeline.canvas.duration > 0
    window.grab().save(str(directory / "editor-timeline.png"))
    window.resize(880, 650)
    QTest.qWait(50)
    window.grab().save(str(directory / "timeline-compact.png"))
    window.resize(1440,900)
    window.tabs.setCurrentIndex(0)
    window.region_subtitle_tools.setExpanded(True)
    window.subtitle_crop_tools.setExpanded(True)
    window.region_subtitle_mask.setCurrentIndex(window.region_subtitle_mask.findData("bands"))
    window.region_band_top.setValue(8)
    window.region_band_bottom.setValue(15)
    QTest.qWait(50)
    window.grab().save(str(directory / "caption-options.png"))
    atomic_json(directory / "result.json", {"job_id": job["id"], "status": job["status"], "output": job["output_path"],
                                             "tabs": window.tabs.count(), "render": "Qt offscreen", "real_media_import": True,
                                             "minimum_size": "880x650", "editor_data": "synthetic test fixture; no provider calls"})
    window.close()
    from PySide6.QtCore import QCoreApplication, QEvent
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    print("GUI smoke passed: .studio/gui-smoke/result.json")


if __name__ == "__main__":
    main()
