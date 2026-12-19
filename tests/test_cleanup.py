import json
from pathlib import Path
import pytest

from storage.cleanup import (
    cleanup_previews,
    delete_job,
    delete_job_previews,
    format_bytes,
    preview_files_for_job,
    scan_cleanable_previews,
    valid_exported_render,
)
from utils.common import StudioError, atomic_json, sha256


def _seed_job(repo, workspace, tmp_path, name, *, status="completed", with_preview=True, with_stale=False, with_export=False):
    jid, jdir = workspace.create()
    local_src = tmp_path / f"{name}_orig.mp4"
    local_src.write_bytes(b"original-user-video-" + name.encode())
    src = jdir / "source.mp4"
    src.write_bytes(b"workspace-source-" + name.encode())
    tr = jdir / "translation.json"
    atomic_json(tr, {"segments": [{"id": "s1", "start_ms": 0, "end_ms": 1000, "source_text": "你好", "translated_text": "Xin chào"}]})
    out_dir = tmp_path / "output"
    pdir = out_dir / "previews"
    pdir.mkdir(parents=True, exist_ok=True)
    cfg = {"mode": "translate", "output_dir": str(out_dir)}
    repo.create(jid, None, str(local_src), cfg, jdir)
    tr_hash = sha256(tr)
    repo.save_artifact(jid, "source", src, "in", "cfg", sha256(src))
    repo.save_artifact(jid, "translation", tr, "in", "cfg", tr_hash)
    prev = None
    if with_preview:
        prev = pdir / f"{jid}.captions-11111111.preview.mkv"
        prev.write_bytes(b"P" * 4096)
        repo.save_artifact(jid, "preview", prev, tr_hash, "cfg", sha256(prev))
    stale = None
    if with_stale:
        stale = pdir / f"{jid}.captions-00000000.preview.mkv"
        stale.write_bytes(b"S" * 2048)
    exported = None
    if with_export:
        exported = tmp_path / f"{name}_exported.mp4"
        exported.write_bytes(b"E" * 3072)
        repo.save_artifact(jid, "render", exported, tr_hash, "cfg", sha256(exported))
    if status != "queued":
        repo.update(jid, "running")
        if status != "running":
            repo.update(jid, status)
    return {"id": jid, "dir": jdir, "local_src": local_src, "preview": prev, "stale": stale, "export": exported}


def test_cleanup_exported_previews_keeps_unexported_running_and_exported_mp4(tmp_path):
    from storage.repository import Repository
    from storage.workspace import Workspace

    ws = Workspace(tmp_path / ".studio")
    repo = Repository(ws.root / "studio.db")
    try:
        a = _seed_job(repo, ws, tmp_path, "exported", with_preview=True, with_stale=True, with_export=True)
        b = _seed_job(repo, ws, tmp_path, "unexported", with_preview=True, with_export=False)
        c = _seed_job(repo, ws, tmp_path, "running", status="running", with_preview=True, with_export=True)

        plan = scan_cleanable_previews(repo, ws, include_unexported=False)
        assert plan["count"] == 2  # Job A active + stale preview only
        assert plan["total_bytes"] == 4096 + 2048

        res = cleanup_previews(repo, ws, include_unexported=False)
        assert res["deleted"] == 2 and res["freed_bytes"] == 4096 + 2048
        assert not a["preview"].exists() and not a["stale"].exists()
        assert a["export"].exists()  # Exported MP4 untouched!
        assert valid_exported_render(repo, a["id"]) is not None
        assert repo.artifact(a["id"], "preview") is None
        assert b["preview"].exists()  # Unexported job's preview untouched!
        assert c["preview"].exists()  # Running job's preview untouched!

        # Opt-in full cleanup removes unexported job B's preview, still skips running job C.
        res_all = cleanup_previews(repo, ws, include_unexported=True)
        assert res_all["deleted"] == 1 and res_all["freed_bytes"] == 4096
        assert not b["preview"].exists()
        assert c["preview"].exists()
    finally:
        repo.close()


def test_delete_job_removes_workspace_and_previews_but_keeps_user_files(tmp_path):
    from storage.repository import Repository
    from storage.workspace import Workspace

    ws = Workspace(tmp_path / ".studio")
    repo = Repository(ws.root / "studio.db")
    try:
        a = _seed_job(repo, ws, tmp_path, "done", with_preview=True, with_stale=True, with_export=True)
        running = _seed_job(repo, ws, tmp_path, "busy", status="running", with_preview=True)
        repo.rename(a["id"], "My Video")
        repo.archive(a["id"], True)

        with pytest.raises(StudioError) as exc:
            delete_job(repo, ws, running["id"])
        assert exc.value.code == "job_busy"
        assert running["dir"].is_dir()

        res = delete_job(repo, ws, a["id"])
        assert res["freed_bytes"] > 6000
        with pytest.raises(StudioError) as missing:
            repo.get(a["id"])
        assert missing.value.code == "job_not_found"
        assert a["id"] not in repo.archived_ids()
        assert a["id"] not in repo.task_names()
        assert not a["dir"].exists()
        assert not a["preview"].exists() and not a["stale"].exists()
        # User's original local video and exported MP4 must NEVER be deleted!
        assert a["local_src"].exists()
        assert a["export"].exists()
        assert format_bytes(1024 * 1024 * 1024) == "1.00 GB"
    finally:
        repo.close()


def test_gui_revised_plays_from_exported_mp4_after_preview_cleanup_and_deletes_task(tmp_path, qt_app, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent
    from app.desktop import StudioWindow

    win = StudioWindow(tmp_path / ".studio")
    try:
        exported_job = _seed_job(win.repo, win.workspace, tmp_path, "exp", with_preview=True, with_export=True)
        unexported_job = _seed_job(win.repo, win.workspace, tmp_path, "unexp", with_preview=True, with_export=False)
        win.refresh_jobs()

        # Delete preview for exported job -> Bản sửa MUST still be enabled and point to exported MP4!
        delete_job_previews(win.repo, win.workspace, exported_job["id"])
        assert win.valid_revised_preview(exported_job["id"]) is None
        assert win.playable_revised_media(exported_job["id"])["path"] == str(exported_job["export"])

        for r in range(win.jobs.rowCount()):
            if win.jobs.item(r, 0).data(256) == exported_job["id"]:
                win.jobs.selectRow(r)
                break
        win.workspace_selection_changed()
        assert win.preview_variant.model().item(1).isEnabled() is True
        assert win.export_button.isEnabled() is False

        # Delete preview for unexported job -> Bản sửa is disabled!
        delete_job_previews(win.repo, win.workspace, unexported_job["id"])
        for r in range(win.jobs.rowCount()):
            if win.jobs.item(r, 0).data(256) == unexported_job["id"]:
                win.jobs.selectRow(r)
                break
        win.workspace_selection_changed()
        assert win.preview_variant.model().item(1).isEnabled() is False

        # Select exported job so it is ACTIVE in the player, then delete it (exercises release_player_if_using hit=True!)
        for r in range(win.jobs.rowCount()):
            if win.jobs.item(r, 0).data(256) == exported_job["id"]:
                win.jobs.selectRow(r)
                break
        win.workspace_selection_changed()
        assert win.workspace_job == exported_job["id"]
        monkeypatch.setattr(win, "_confirm", lambda *a: True)
        win.delete_job_action(exported_job["id"])
        with pytest.raises(StudioError):
            win.repo.get(exported_job["id"])
        assert win.jobs.rowCount() == 1
        assert exported_job["export"].exists()
        assert exported_job["local_src"].exists()
        # Also exercise clean_job_preview while active in player (no NameError / crash)
        win.clean_job_preview(unexported_job["id"])
    finally:
        win.close(); win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete); qt_app.processEvents()


def test_cleanup_temp_caches_and_delete_job_remove_all_duplicate_outputs(tmp_path):
    from storage.cleanup import cleanup_temp_caches, scan_cleanable_temp
    from storage.repository import Repository
    from storage.workspace import Workspace

    ws = Workspace(tmp_path / ".studio")
    repo = Repository(ws.root / "studio.db")
    try:
        j = _seed_job(repo, ws, tmp_path, "bloated", with_preview=True, with_export=True)
        jdir = j["dir"]
        # Seed duplicate OCR proxy AVI, duplicate mix WAV, duplicate srt-narration/preview.mkv, and output duplicates
        ocr_sub = jdir / "ocr-frames" / "abc123"
        ocr_sub.mkdir(parents=True)
        avi = ocr_sub / "subtitle-strip.avi"; avi.write_bytes(b"A" * 5000)
        atomic_json(ocr_sub / "frames-cache.json", {"100": None})
        mix_sub = jdir / "mix" / "hash1"
        mix_sub.mkdir(parents=True)
        dup_wav = mix_sub / "dubbed_audio.wav"; dup_wav.write_bytes(b"W" * 3000)
        srt_sub = jdir / "srt-narration"
        srt_sub.mkdir(parents=True)
        dup_prev = srt_sub / "preview.mkv"; dup_prev.write_bytes(b"M" * 4000)
        # Paid AI33 cache must NEVER be touched by temp cleanup!
        ai33_dir = jdir / "narration-cache" / "paid1"
        ai33_dir.mkdir(parents=True)
        paid_wav = ai33_dir / "voice.mp3"; paid_wav.write_bytes(b"V" * 1000)

        out_root = tmp_path / "output"
        (out_root / "audio").mkdir(parents=True, exist_ok=True)
        out_dub = out_root / "audio" / f"{j['id']}.dubbed_audio.wav"; out_dub.write_bytes(b"D" * 2000)
        repo.save_artifact(j["id"], "dubbed_audio", out_dub, "in", "cfg", sha256(out_dub))
        out_copy = out_root / f"{j['id']}.mp4"; out_copy.write_bytes(b"C" * 2500)

        plan = scan_cleanable_temp(repo, ws)
        assert plan["count"] == 3 and plan["total_bytes"] == 5000 + 3000 + 4000
        res = cleanup_temp_caches(repo, ws)
        assert res["deleted"] == 3 and res["freed_bytes"] == 12000
        assert not avi.exists() and not dup_wav.exists() and not dup_prev.exists()
        assert paid_wav.exists() and out_dub.exists() and j["export"].exists()

        # Deleting the job also cleans output/audio/<id>.* and output/<id>.mp4, never touching exported MP4 or local_source!
        delete_job(repo, ws, j["id"])
        assert not out_dub.exists() and not out_copy.exists()
        assert j["export"].exists() and j["local_src"].exists()
    finally:
        repo.close()


def test_startup_sweep_removes_junk_and_keeps_user_media(tmp_path):
    from storage.repository import Repository
    from storage.workspace import Workspace
    from storage.cleanup import startup_sweep, queue_pending_delete
    workspace = Workspace(tmp_path / "studio")
    repo = Repository(workspace.root / "studio.db")
    jid, jdir = workspace.create()
    out = tmp_path / "output"
    (out / "audio").mkdir(parents=True); (out / "videos").mkdir(parents=True)
    src = jdir / "source.mp4"; src.write_bytes(b"S" * 100)
    repo.create(jid, None, None, {"mode": "translate", "output_dir": str(out)}, jdir)
    repo.save_artifact(jid, "source", src, "in", "cfg", sha256(src))
    repo.update(jid, "running"); repo.update(jid, "completed")
    cache = jdir / "narration-cache" / "abc"; cache.mkdir(parents=True)
    (cache / "narration.wav").write_bytes(b"W" * 10); (cache / "audio.bin").write_bytes(b"B" * 10)
    hist = jdir / "translation-history" / "h1"; hist.mkdir(parents=True)
    (hist / "translation.json").write_text("{}"); (hist / "preview.mkv").write_bytes(b"M" * 10)
    dup = out / "audio" / f"{jid}.timeline.wav"; dup.write_bytes(b"T" * 10)
    exported = out / "videos" / "my video.mp4"; exported.write_bytes(b"V" * 10)
    orphan_id, orphan_dir = workspace.create()          # Folder without a DB row.
    orphan_out = out / "audio" / f"{'f' * 32}.dubbed_audio.wav"; orphan_out.write_bytes(b"O" * 10)
    locked = out / f"{jid}.captions-1.preview.mkv"; locked.write_bytes(b"L" * 10)
    queue_pending_delete(workspace, [locked])
    freed = startup_sweep(repo, workspace)["freed_bytes"]
    assert freed > 0
    assert not (cache / "audio.bin").exists() and (cache / "narration.wav").exists()
    assert not (hist / "preview.mkv").exists() and (hist / "translation.json").exists()
    assert not dup.exists() and not orphan_dir.exists() and not orphan_out.exists() and not locked.exists()
    assert src.exists() and exported.exists()
    repo.close()


def test_hash_cache_reuses_large_files_and_detects_changes(tmp_path):
    import os
    from utils import common
    big = tmp_path / "big.bin"
    big.write_bytes(b"a" * (9 * 1024 * 1024))
    first = common.sha256(big)
    assert any(k[0] == os.path.normcase(os.path.abspath(big)) for k in common._HASH_CACHE)
    assert common.sha256(big) == first
    big.write_bytes(b"b" * (9 * 1024 * 1024 + 1))
    assert common.sha256(big) != first
