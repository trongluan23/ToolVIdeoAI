import hashlib
import json
import os
from pathlib import Path

from core.downloader import download
from core.media import check_media, check_space, probe, verify_quality
from utils.common import Cancelled, StudioError, atomic_json, sha256, remember_hash
from utils.config import Limits
from utils.dependencies import require_media_tools


def config_hash(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def copy_atomic(source, destination, token, limits, on_progress):
    temporary = destination.with_suffix(destination.suffix + ".part")
    size = source.stat().st_size
    if size > limits.max_bytes:
        raise StudioError("size_limit", "File vượt giới hạn kích thước.")
    check_space(destination.parent, limits, size)
    done, digest = 0, hashlib.sha256()
    try:
        with source.open("rb") as src, temporary.open("wb") as dst:
            while block := src.read(1024 * 1024):
                token.check()
                done += len(block)
                if done > limits.max_bytes:
                    raise StudioError("size_limit", "File thay đổi và vượt giới hạn kích thước.")
                if done % (64 * 1024 * 1024) < len(block):
                    check_space(destination.parent, limits)
                dst.write(block)
                digest.update(block)
                on_progress({"stage": "copy", "downloaded_bytes": done, "total_bytes": size})
            dst.flush()
            os.fsync(dst.fileno())
        token.check()
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    # Hash computed while copying; callers can reuse it instead of re-reading the file.
    return remember_hash(destination, digest.hexdigest())


def run_job(repo, workspaces, job_id, token, on_progress=lambda event: None, *, _automatic_step=False):
    job = repo.get(job_id)
    config = json.loads(job["config_json"])
    automatic = config.get("automatic", {})
    if automatic.get("enabled") and automatic.get("phase") != "done" and not _automatic_step:
        from core.automatic import run_automatic
        return run_automatic(repo, workspaces, job_id, token, on_progress)
    if job["status"] == "completed":
        raise StudioError("already_completed", "Công việc đã hoàn tất.")
    workspace = workspaces.owned(job_id)
    from storage.translation_settings import initialize_service
    service = initialize_service(workspaces, repo, config.get("translation")) if job["mode"] == "translate" and config.get("next_action") not in ("tts", "export", "region_subtitles", "import_narration") else None
    if service:
        config = repo.use_translation_service(job_id, service)
    limits = Limits(**config["limits"])
    digest = config_hash(config)
    repo.update(job_id, "running", stage="validate", progress=None, error_code=None, error_message=None)
    try:
        if config.get("next_action") == "import_narration":
            from core.import_narration import run_import
            return run_import(repo, workspaces, job_id, config, token, limits, on_progress)
        if config.get("next_action") == "region_subtitles":
            from core.region_subtitles import run_region_subtitles
            return run_region_subtitles(repo, workspaces, job_id, config, token, limits, on_progress)
        if config.get("next_action") == "export":
            from core.video_export import run_export
            return run_export(repo, workspaces, job_id, config, token, limits, on_progress)
        if config.get("next_action") == "tts":
            from core.narration import run_narration
            return run_narration(repo, workspaces, job_id, config, token, limits, on_progress)
        if config.get("translation_only"):
            from core.speech_pipeline import translate_current
            return translate_current(repo, workspaces, job_id, config, token, limits, on_progress)
        if config.get("transcript_parent_job"):
            from core.speech_pipeline import translate_existing
            return translate_existing(repo, workspaces, job_id, config, token, limits, on_progress)
        if _automatic_step:
            raise StudioError("automatic_source", "Luồng tự động không nhập/tải video. Hãy nhập nguồn thủ công trước.")
        require_media_tools()
        token.check()
        check_space(workspace, limits)
        original = Path(job["local_source"]) if job["local_source"] else None
        if original and original.stat().st_size > limits.max_bytes:
            raise StudioError("size_limit", "File vượt giới hạn kích thước.")
        input_digest = sha256(original, token) if original else config_hash({"url": job["source_url"]})
        cached = repo.artifact(job_id, "source")
        source = None
        source_info = {}
        if cached and cached["input_hash"] == input_digest and cached["config_hash"] == digest:
            candidate = Path(cached["path"])
            if candidate.resolve().is_relative_to(workspace) and candidate.is_file() and sha256(candidate, token) == cached["content_hash"]:
                source = candidate
                saved = workspace / "source-metadata.json"
                if saved.exists():
                    source_info = json.loads(saved.read_text(encoding="utf-8"))
        if source is None:
            repo.update(job_id, stage="import" if original else "download", progress=None)
            if original:
                if not original.is_file():
                    raise StudioError("missing_source", "Không tìm thấy file local.")
                data = probe(original, token)
                check_media(data, original, limits)
                suffix = original.suffix.lower()
                if not suffix.isascii() or not suffix[1:].isalnum() or len(suffix) > 12:
                    suffix = ".media"
                source = workspace / ("source" + suffix)
                if copy_atomic(original, source, token, limits, on_progress) != input_digest:
                    raise StudioError("source_changed", "File nguồn thay đổi trong khi nhập; hãy thử lại.")
                source_info = {"origin": "local", "original_name": original.name}
            else:
                # Resume only verified checkpoints. Remove only app-owned partial downloads.
                for partial in workspace.glob("source.*"):
                    if partial.is_file():
                        partial.unlink()
                from storage.download_settings import resolve_download_settings
                dl_opts = resolve_download_settings(workspaces, config.get("download"))
                source_info = download(job["source_url"], workspace, limits, token, on_progress=on_progress, download_options=dl_opts, workspace_root=workspaces.root)
                source = Path(source_info.pop("media_path"))
                if not source.resolve().is_relative_to(workspace):
                    raise StudioError("unsafe_workspace", "Bộ tải trả đường dẫn ngoài workspace.")
            data = probe(source, token)
            check_media(data, source, limits)
            content_digest = sha256(source, token)
            atomic_json(workspace / "source-metadata.json", source_info)
            repo.save_artifact(job_id, "source", source, input_digest, digest, content_digest)
        else:
            data = probe(source, token)
            check_media(data, source, limits)
        repo.update(job_id, stage="verify", progress=None)
        if not original:
            verify_quality(source_info, data)
        if config.get("mode", "download") in ("transcribe", "translate"):
            from core.speech_pipeline import run_speech
            return run_speech(repo, workspaces, job_id, source, config, token, limits, on_progress)
        output_dir = Path(config["output_dir"])
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / f"{job_id}{source.suffix}"
        report = {"schema_version": 1, "job_id": job_id, "source": source_info,
                  "ffprobe": data, "sha256": sha256(source, token),
                  "output_path": str(output), "video_reencoded": False}
        repo.update(job_id, stage="export", progress=None)
        if copy_atomic(source, output, token, limits, on_progress) != report["sha256"]:
            raise StudioError("integrity_failed", "Hash file xuất không khớp media nguồn.")
        # Probe exported file too; no completion is reported on corrupt/partial output.
        exported = probe(output, token)
        check_media(exported, output, limits)
        atomic_json(workspace / "metadata.json", report)
        atomic_json(output.with_suffix(".metadata.json"), report)
        token.check()
        repo.update(job_id, "completed", stage="completed", progress=1.0, output_path=str(output))
        return output
    except (KeyboardInterrupt, Cancelled):
        repo.update(job_id, "cancelled", stage="cancelled", progress=None, error_code="cancelled", error_message="Đã hủy công việc.")
        raise Cancelled() from None
    except Exception as exc:
        code = exc.code if isinstance(exc, StudioError) else "io_error" if isinstance(exc, OSError) else "internal_error"
        message = str(exc) if isinstance(exc, StudioError) else "Không thể hoàn tất công việc; kiểm tra file và quyền ghi/dung lượng đĩa."
        repo.update(job_id, "failed", progress=None, error_code=code, error_message=message)
        raise StudioError(code, message) from None
