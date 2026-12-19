"""Safe, app-owned preview cleanup and permanent task deletion (Qt-independent)."""
import json
import shutil
import time
from pathlib import Path

from utils.common import StudioError


def _unlink_retry(path):
    for attempt in range(4):
        try:
            path.unlink()
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.08 * (attempt + 1))


def _rmtree_retry(path):
    for attempt in range(4):
        try:
            shutil.rmtree(path)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.08 * (attempt + 1))


def format_bytes(num):
    size = max(0, int(num))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.2f} {unit}" if unit == "GB" else f"{size:.1f} {unit}" if unit == "MB" else f"{int(size)} {unit}"
        size /= 1024.0
    return f"{size:.2f} GB"


def _file_size(path):
    try:
        return path.stat().st_size if path.is_file() and not path.is_symlink() else 0
    except OSError:
        return 0


def _dir_size(path):
    total = 0
    if not path.is_dir():
        return 0
    for item in path.rglob("*"):
        total += _file_size(item)
    return total


def _output_root(job):
    cfg = json.loads(job["config_json"])
    out = cfg.get("output_dir")
    return Path(out).resolve() if out else None


def _preview_dir(job):
    out = _output_root(job)
    return (out / "previews").resolve() if out else None


def _is_safe_preview_file(path, job_id, allowed_roots):
    try:
        if not path.is_file() or path.is_symlink():
            return False
        resolved = path.resolve()
        if not any(resolved.is_relative_to(r) for r in allowed_roots if r):
            return False
        name = resolved.name.lower()
        return name.endswith(".preview.mkv") or name == "preview.mkv" or (resolved.parent.name == "region-subtitles" and name.endswith(".mkv"))
    except OSError:
        return False


def valid_exported_render(repo, job_id):
    from core.import_narration import preview_reference
    render, ref = repo.artifact(job_id, "render"), preview_reference(repo, job_id)
    if render and ref and render["input_hash"] == ref["content_hash"] and Path(render["path"]).is_file():
        return render
    return None


def preview_files_for_job(repo, workspace, job_id):
    """Return app-owned preview MKV files belonging strictly to job_id (never source or exported MP4)."""
    job = repo.get(job_id)
    if not job:
        return []
    roots = []
    try:
        jdir = workspace.owned(job_id)
        roots.append(jdir)
    except StudioError:
        jdir = None
    out_root = _output_root(job)
    pdir = _preview_dir(job)
    if pdir and pdir.is_dir():
        roots.append(pdir)
    if out_root and out_root.is_dir():
        roots.append(out_root)
    found = {}
    art = repo.artifact(job_id, "preview")
    if art:
        p = Path(art["path"])
        if _is_safe_preview_file(p, job_id, roots):
            found[str(p.resolve())] = p.resolve()
    for scan_dir in (pdir, out_root):
        if scan_dir and scan_dir.is_dir():
            for p in scan_dir.glob(f"{job_id}*.preview.mkv"):
                if _is_safe_preview_file(p, job_id, roots):
                    found[str(p.resolve())] = p.resolve()
    if jdir:
        for rel in ("region-subtitles/*.mkv", "srt-narration/preview.mkv", "timeline-narration/preview.mkv", "external-narration/*/preview.mkv"):
            for p in jdir.glob(rel):
                if _is_safe_preview_file(p, job_id, roots):
                    found[str(p.resolve())] = p.resolve()
    return sorted(found.values())


def delete_job_previews(repo, workspace, job_id):
    """Delete preview MKV files for one idle job; preserves source, transcripts, AI33 audio, and exported MP4."""
    job = repo.get(job_id)
    if not job:
        raise StudioError("job_missing", "Không tìm thấy task.")
    if job["status"] in ("running", "queued"):
        raise StudioError("job_busy", "Tạm dừng công việc trước khi xóa file preview.")
    files = preview_files_for_job(repo, workspace, job_id)
    freed, deleted = 0, 0
    for p in files:
        sz = _file_size(p)
        try:
            _unlink_retry(p)
            freed += sz
            deleted += 1
        except OSError as exc:
            raise StudioError("cleanup_failed", f"Không thể xóa file preview đang được mở: {p.name}") from exc
    with repo.db:
        repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage='preview'", (job_id,))
    return {"deleted": deleted, "freed_bytes": freed, "has_export": bool(valid_exported_render(repo, job_id))}


def prune_job_previews(repo, workspace, job_id, *, keep=None):
    """Best-effort removal of superseded preview MKV files for job_id, keeping `keep` if specified.
    Files locked by a player are queued and retried on the next startup."""
    keep_resolved = Path(keep).resolve() if keep else None
    freed, deleted, failed = 0, 0, []
    for p in preview_files_for_job(repo, workspace, job_id):
        if keep_resolved and p.resolve() == keep_resolved:
            continue
        sz = _file_size(p)
        try:
            _unlink_retry(p)
            freed += sz
            deleted += 1
        except OSError:
            failed.append(p)
    if failed:
        queue_pending_delete(workspace, failed)
    return {"deleted": deleted, "freed_bytes": freed, "failed": len(failed)}


def _pending_path(workspace):
    return workspace.root / "pending-deletes.json"


def queue_pending_delete(workspace, paths):
    from utils.common import atomic_json
    path = _pending_path(workspace)
    try:
        current = set(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else set()
    except (ValueError, OSError):
        current = set()
    current |= {str(Path(p).resolve()) for p in paths}
    atomic_json(path, sorted(current))


def retry_pending_deletes(repo, workspace):
    """Delete previously locked superseded previews, unless an artifact now references them."""
    from utils.common import atomic_json
    path = _pending_path(workspace)
    if not path.is_file():
        return 0
    try:
        pending = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        pending = []
    referenced = {str(Path(r[0]).resolve()) for r in repo.db.execute("SELECT path FROM artifacts")}
    freed, left = 0, []
    for item in pending:
        p = Path(item)
        name = p.name.lower()
        if item in referenced or not (name.endswith(".preview.mkv") or name.endswith(".mkv")) or not p.is_file():
            continue
        sz = _file_size(p)
        try:
            _unlink_retry(p)
            freed += sz
        except OSError:
            left.append(item)
    if left:
        atomic_json(path, left)
    else:
        path.unlink(missing_ok=True)
    return freed


def scan_cleanable_previews(repo, workspace, *, include_unexported=False):
    """Find preview files safe to remove: exported jobs' previews + stale/orphan previews (never running/queued jobs)."""
    jobs = repo.list()
    active_paths = set()
    preview_dirs = set()
    to_delete = {}
    cleaned_job_ids = set()

    for job in jobs:
        jid = job["id"]
        pdir = _preview_dir(job)
        if pdir and pdir.is_dir():
            preview_dirs.add(pdir)
        out_root = _output_root(job)
        if out_root and out_root.is_dir():
            preview_dirs.add(out_root)
        art = repo.artifact(jid, "preview")
        art_resolved = None
        if art and Path(art["path"]).is_file():
            art_resolved = Path(art["path"]).resolve()
        busy = job["status"] in ("running", "queued")
        has_export = bool(valid_exported_render(repo, jid))
        if busy or (not has_export and not include_unexported):
            if art_resolved:
                active_paths.add(str(art_resolved))
        else:
            for p in preview_files_for_job(repo, workspace, jid):
                to_delete[str(p)] = p
            if art_resolved:
                cleaned_job_ids.add(jid)

    # Also include stale/orphan *.preview.mkv files in known output/previews folders
    # (e.g., superseded previews from earlier subtitle passes or deleted jobs), excluding active/busy jobs.
    busy_ids = {j["id"] for j in jobs if j["status"] in ("running", "queued")}
    for pdir in preview_dirs:
        for p in pdir.glob("*.preview.mkv"):
            if not p.is_file() or p.is_symlink():
                continue
            rp = p.resolve()
            if str(rp) in active_paths or any(rp.name.startswith(bid) for bid in busy_ids):
                continue
            to_delete[str(rp)] = rp

    files = sorted(to_delete.values())
    total_bytes = sum(_file_size(p) for p in files)
    return {"files": files, "count": len(files), "total_bytes": total_bytes, "job_ids": sorted(cleaned_job_ids)}


def cleanup_previews(repo, workspace, *, include_unexported=False):
    plan = scan_cleanable_previews(repo, workspace, include_unexported=include_unexported)
    freed, deleted, failed = 0, 0, []
    for p in plan["files"]:
        sz = _file_size(p)
        try:
            _unlink_retry(p)
            freed += sz
            deleted += 1
        except OSError:
            failed.append(p.name)
    if plan["job_ids"]:
        with repo.db:
            for jid in plan["job_ids"]:
                art = repo.artifact(jid, "preview")
                if art and not Path(art["path"]).is_file():
                    repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage='preview'", (jid,))
    return {"deleted": deleted, "freed_bytes": freed, "failed": failed}


def scan_cleanable_temp(repo, workspace):
    """Find redundant intermediate temp files in idle jobs (OCR proxy AVIs, duplicate mix WAVs,
    duplicate workspace preview.mkv). Never touches source.mp4, transcripts, AI33 narration-cache, or exported MP4s."""
    files = {}
    for job in repo.list():
        jid = job["id"]
        if job["status"] in ("running", "queued"):
            continue
        try:
            jdir = workspace.owned(jid)
        except StudioError:
            continue
        # 1. Completed OCR proxy AVIs & duplicate auto-repair/automatic OCR strips
        has_transcript = (jdir / "transcript.json").is_file() or (jdir / "ocr-report.json").is_file()
        for avi in jdir.rglob("subtitle-strip*.avi"):
            if not avi.is_file() or avi.is_symlink():
                continue
            parent = avi.parent
            if has_transcript or (parent / "frames-cache.json").is_file() or "auto-repair" in avi.parts or "automatic-ocr" in avi.parts:
                files[str(avi.resolve())] = avi.resolve()
                marker = parent / "proxy.json"
                if marker.is_file() and not marker.is_symlink():
                    files[str(marker.resolve())] = marker.resolve()
        # 2. Duplicate workspace preview.mkv when active preview is elsewhere (or already exported)
        prev_art = repo.artifact(jid, "preview")
        active_prev = Path(prev_art["path"]).resolve() if prev_art and Path(prev_art["path"]).is_file() else None
        for rel in ("srt-narration/preview.mkv", "timeline-narration/preview.mkv", "external-narration/*/preview.mkv"):
            for p in jdir.glob(rel):
                if p.is_file() and not p.is_symlink() and p.resolve() != active_prev:
                    files[str(p.resolve())] = p.resolve()
        # 3. Duplicate mix/*/dubbed_audio.wav when dubbed_audio artifact already lives in output/audio/
        dub_art = repo.artifact(jid, "dubbed_audio")
        active_dub = Path(dub_art["path"]).resolve() if dub_art and Path(dub_art["path"]).is_file() else None
        mix_dir = jdir / "mix"
        if mix_dir.is_dir():
            for p in mix_dir.rglob("*.wav"):
                if p.is_file() and not p.is_symlink() and p.resolve() != active_dub:
                    files[str(p.resolve())] = p.resolve()
        # 4. Raw AI33 downloads already decoded into a verified narration.wav
        for raw in jdir.glob("narration-cache/*/audio.bin"):
            if (raw.parent / "narration.wav").is_file() and not raw.is_symlink():
                files[str(raw.resolve())] = raw.resolve()
        # 5. Media copies inside text-only safety snapshots
        for hist in ("translation-history", "recognition-history"):
            for p in jdir.glob(f"{hist}/*/*"):
                if p.is_file() and not p.is_symlink() and p.suffix.lower() in (".wav", ".mkv", ".mp4", ".flac"):
                    files[str(p.resolve())] = p.resolve()
        # 6. Decoded/copied inputs of local narration imports (only the aligned timeline is used)
        ext_art = repo.artifact(jid, "external_voice")
        active_ext = Path(ext_art["path"]).resolve().parent if ext_art else None
        for p in jdir.glob("external-narration/*/*"):
            if not p.is_file() or p.is_symlink():
                continue
            if p.parent.resolve() != active_ext or p.name == "decoded.wav" or p.name.startswith("input."):
                if p.name != "report.json" or p.parent.resolve() != active_ext:
                    files[str(p.resolve())] = p.resolve()
        # 7. Demucs input copy (stems are the cached result)
        bg_input = jdir / "narration-background" / "input.wav"
        if bg_input.is_file() and not bg_input.is_symlink():
            files[str(bg_input.resolve())] = bg_input.resolve()
        # 8. 48 kHz original WAV once transcription is done (re-extracted in seconds when needed)
        cfg = json.loads(job["config_json"])
        original = jdir / "original_audio.wav"
        if original.is_file() and repo.artifact(jid, "transcript") and not cfg.get("separate_vocals"):
            files[str(original.resolve())] = original.resolve()
        remix_original = jdir / "original-mix" / "original.wav"
        if remix_original.is_file() and repo.artifact(jid, "dubbed_audio"):
            files[str(remix_original.resolve())] = remix_original.resolve()
        # 9. Duplicate voice copies in the output folder (the `tts` artifact lives in the workspace)
        out_root = _output_root(job)
        if out_root and (out_root / "audio").is_dir():
            for pat in (f"{jid}.timeline.wav", f"{jid}.imported-*.wav"):
                for p in (out_root / "audio").glob(pat):
                    if p.is_file() and not p.is_symlink():
                        files[str(p.resolve())] = p.resolve()
    ordered = sorted(files.values())
    return {"files": ordered, "count": len(ordered), "total_bytes": sum(_file_size(p) for p in ordered)}


def cleanup_temp_caches(repo, workspace):
    plan = scan_cleanable_temp(repo, workspace)
    freed, deleted = 0, 0
    for p in plan["files"]:
        sz = _file_size(p)
        try:
            _unlink_retry(p)
            freed += sz
            deleted += 1
        except OSError:
            pass
    return {"deleted": deleted, "freed_bytes": freed}


def startup_sweep(repo, workspace):
    """Run once at launch (no job is running yet): retry locked deletes, drop orphan job folders,
    orphan output files of deleted jobs, stale partial writes and redundant temp caches.
    Never touches sources, exported videos, AI33 narration cache or translation caches."""
    import re
    freed = retry_pending_deletes(repo, workspace)
    jobs = repo.list()
    known = {j["id"] for j in jobs}
    busy = {j["id"] for j in jobs if j["status"] in ("running", "queued")}
    hex_id = re.compile(r"^[0-9a-f]{32}$")
    jobs_root = workspace.root / "jobs"
    if jobs_root.is_dir():
        for d in jobs_root.iterdir():
            owner = d / ".owner"
            if (d.is_dir() and not d.is_symlink() and hex_id.match(d.name) and d.name not in known
                    and owner.is_file() and owner.read_text(errors="replace").strip() == d.name):
                size = _dir_size(d)
                try:
                    _rmtree_retry(d)
                    freed += size
                except OSError:
                    pass
    roots = {r for r in (_output_root(j) for j in jobs) if r and r.is_dir()}
    cutoff = time.time() - 3600
    for root in roots:
        for sub in ("transcripts", "audio", "previews", "seo"):
            folder = root / sub
            if not folder.is_dir():
                continue
            for p in folder.iterdir():
                prefix = p.name.split(".", 1)[0]
                if p.is_file() and not p.is_symlink() and hex_id.match(prefix) and prefix not in known:
                    size = _file_size(p)
                    try:
                        _unlink_retry(p)
                        freed += size
                    except OSError:
                        pass
        for p in list(root.rglob("*.part*")):
            prefix = p.name.split(".", 1)[0]
            try:
                stale = p.is_file() and not p.is_symlink() and p.stat().st_mtime < cutoff and prefix not in busy
            except OSError:
                stale = False
            if stale and (hex_id.match(prefix) or p.name.startswith("studio-export-")) and (".part." in p.name or p.name.endswith(".part")):
                size = _file_size(p)
                try:
                    _unlink_retry(p)
                    freed += size
                except OSError:
                    pass
    freed += cleanup_temp_caches(repo, workspace)["freed_bytes"]
    return {"freed_bytes": freed}


def estimate_job_storage(repo, workspace, job_id):
    """Estimate app-owned bytes (workspace + previews) that delete_job will free."""
    total = sum(_file_size(p) for p in preview_files_for_job(repo, workspace, job_id))
    try:
        total += _dir_size(workspace.owned(job_id))
    except StudioError:
        pass
    return total


def delete_job(repo, workspace, job_id):
    """Permanently delete an idle job, its app-owned workspace, and its preview files.
    NEVER deletes the user's original local video or exported MP4 files."""
    job = repo.get(job_id)
    if not job:
        raise StudioError("job_missing", "Không tìm thấy task để xóa.")
    if job["status"] in ("running", "queued"):
        raise StudioError("job_busy", "Tạm dừng công việc trước khi xóa task.")
    for other in repo.list():
        if other["id"] != job_id and other["status"] in ("running", "queued"):
            if json.loads(other["config_json"]).get("transcript_parent_job") == job_id:
                raise StudioError("job_busy", "Task con đang chạy dùng dữ liệu từ task này; dừng trước khi xóa.")

    freed = 0
    for p in preview_files_for_job(repo, workspace, job_id):
        sz = _file_size(p)
        try:
            _unlink_retry(p)
            freed += sz
        except OSError as exc:
            raise StudioError("cleanup_failed", f"Không thể xóa file preview đang mở: {p.name}") from exc

    cfg = json.loads(job["config_json"])
    if cfg.get("output_dir"):
        out_root = Path(cfg["output_dir"]).resolve()
        render_art = repo.artifact(job_id, "render")
        protected = {Path(render_art["path"]).resolve()} if render_art and Path(render_art["path"]).is_file() else set()
        if job.get("local_source") and Path(job["local_source"]).exists():
            protected.add(Path(job["local_source"]).resolve())
        for sub, pat in (("transcripts", f"{job_id}.*"), ("audio", f"{job_id}.*"), ("seo", f"{job_id}.*"), ("", f"{job_id}.*")):
            folder = out_root / sub if sub else out_root
            if not folder.is_dir():
                continue
            for p in folder.glob(pat):
                if p.is_file() and not p.is_symlink() and p.resolve() not in protected:
                    sz = _file_size(p)
                    try:
                        _unlink_retry(p)
                        freed += sz
                    except OSError:
                        pass

    try:
        jdir = workspace.owned(job_id)
    except StudioError:
        jdir = None
    if jdir and jdir.is_dir():
        freed += _dir_size(jdir)
        try:
            _rmtree_retry(jdir)
        except OSError as exc:
            raise StudioError("cleanup_failed", "Không thể xóa thư mục dữ liệu của task vì có file đang mở; đóng file rồi thử lại.") from exc

    with repo.db:
        repo.db.execute("DELETE FROM artifacts WHERE job_id=?", (job_id,))
        repo.db.execute("DELETE FROM archived_jobs WHERE job_id=?", (job_id,))
        repo.db.execute("DELETE FROM task_names WHERE job_id=?", (job_id,))
        repo.db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
    return {"freed_bytes": freed}
