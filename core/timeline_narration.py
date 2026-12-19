"""Shared timeline helpers: source lookup, slot plan, preview mux and publishing."""
import json
import math
import os
import wave
from pathlib import Path

from core.media import probe, check_space
from core.pipeline import config_hash, copy_atomic
from core.narration import translation_input, speech_audio
from core.segments import validate_segments
from storage.narration_settings import validate_settings
from storage.narration_settings import validate_mix
from utils.common import StudioError, atomic_json, sha256
from workers.process import run_process

RATE = 48000


class LazyAI33:
    def __init__(self):
        self.client = None

    def __getattr__(self, name):
        if self.client is None:
            from storage.credentials import get_key
            from providers.ai33 import AI33
            key = get_key("ai33")
            if not key:
                raise StudioError("missing_api_key", "Lưu key AI33 trong Cài đặt → Giọng đọc.")
            self.client = AI33(key)
        return getattr(self.client, name)


def source_video(repo, workspace, job_id, token):
    job = repo.get(job_id)
    source = repo.artifact(job_id, "source")
    if source:
        path = Path(source["path"]).resolve()
        if not path.is_relative_to(workspace.owned(job_id)) or not path.is_file() or sha256(path, token) != source["content_hash"]:
            raise StudioError("timeline_source", "Checkpoint video nguồn bị thiếu hoặc thay đổi.")
        return path
    local = Path(job["local_source"] or "")
    if local.is_file():
        return local.resolve()
    parent = json.loads(job["config_json"]).get("transcript_parent_job")
    if parent:
        return source_video(repo, workspace, parent, token)
    raise StudioError("timeline_source", "Cần video nguồn local hợp lệ để tạo bản sửa theo timeline.")


def timeline_plan(rows, duration):
    duration_samples = round(duration * RATE)
    plan = []
    for i, row in enumerate(rows):
        start = row["start_ms"] * 48
        end = min(row["end_ms"] * 48, duration_samples)
        if i + 1 < len(rows):
            end = min(end, rows[i + 1]["start_ms"] * 48)
        if start >= duration_samples or end <= start:
            raise StudioError("timeline_conflict", f"Đoạn {row['id']} không có khoảng thời gian riêng hợp lệ trong video. Sửa timestamp trước khi tạo giọng.")
        plan.append({"id": row["id"], "start_sample": start, "budget_samples": end - start,
                     "start_ms": row["start_ms"], "end_ms": end / 48})
    return plan, duration_samples


def frame_count(path):
    with wave.open(str(path), "rb") as stream:
        if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (RATE, 1, 2):
            raise StudioError("timeline_audio", "Audio đoạn cần PCM 48 kHz mono 16 bit.")
        return stream.getnframes()


def make_preview(source, audio, destination, token, limits):
    temporary = destination.with_suffix(".part.mkv")
    check_space(destination.parent, limits, source.stat().st_size + audio.stat().st_size + 65536)
    try:
        # One media clock: video and aligned speech are muxed into the same file.
        # Original speech is excluded, avoiding two narrators playing together.
        run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(source),
                     "-protocol_whitelist", "file,pipe", "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                     "-map_metadata", "0", "-c:v", "copy", "-c:a", "flac", "-sample_fmt", "s16", "-compression_level", "1", "-fs", str(limits.max_bytes + 1), str(temporary)], token, timeout=limits.timeout)
        original, revised = probe(source, token), probe(temporary, token)
        first = next(s for s in original["streams"] if s.get("codec_type") == "video")
        second = next(s for s in revised["streams"] if s.get("codec_type") == "video")
        if any(first.get(k) != second.get(k) for k in ("codec_name", "width", "height", "avg_frame_rate")):
            raise StudioError("preview_quality", "Bản sửa không giữ thông số video gốc.")
        if abs(float(original["format"]["duration"]) - float(revised["format"]["duration"])) > 0.1:
            raise StudioError("preview_duration", "Bản sửa bị lệch thời lượng; không dùng file có thể bị cắt.")
        if temporary.stat().st_size > limits.max_bytes:
            raise StudioError("size_limit", "Bản xem trước vượt giới hạn dung lượng.")
        token.check()
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _publish(source, destination, token, limits, progress):
    """Move within a volume (no extra write/read); fall back to a hashed atomic copy."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(source, destination)
        return sha256(destination, token)
    except OSError:
        digest = copy_atomic(source, destination, token, limits, progress)
        source.unlink(missing_ok=True)
        return digest


def finish_timeline(repo, workspace, job_id, config, token, limits, progress, rows, source, settings, mix, report, aligned, clips, background):
    """Mix and publish both legacy segment TTS and provider-aligned SRT audio."""
    from core.audio_mix import mix_audio
    directory = workspace.owned(job_id)
    folder = aligned.parent
    report_path = directory / "narration-timeline.json"
    path, _ = translation_input(repo, workspace, job_id)
    digest = report["input_hash"]
    total_samples = frame_count(aligned)
    progress({"stage": "tts", "completed_segments": len(rows), "total_segments": len(rows)})
    repo.update(job_id, stage="mixing", progress=None)
    progress({"stage": "mixing"})
    mixed, mix_qa = mix_audio(aligned, background, mix, folder, token, limits)
    repo.update(job_id, stage="preview", progress=None)
    preview = folder / "preview.mkv"
    progress({"stage": "preview"})
    make_preview(source, mixed, preview, token, limits)
    # Recheck before publishing: editing a translation cannot attach an old voice.
    if sha256(path, token) != digest or sha256(source, token) != report["source_hash"]:
        raise StudioError("tts_translation", "Bản dịch đã thay đổi khi tạo giọng; không gắn bản sửa cũ.")
    from storage.output_paths import output_directory
    output = output_directory(config,"audio")
    preview_output = output_directory(config,"previews") / f"{job_id}.preview.mkv"
    dubbed_output = output / f"{job_id}.dubbed_audio.wav"
    # The aligned voice stays in the workspace as the `tts` artifact; no duplicate copy in output.
    (output / f"{job_id}.timeline.wav").unlink(missing_ok=True)
    hashes = {dubbed_output: _publish(mixed, dubbed_output, token, limits, progress),
              preview_output: _publish(preview, preview_output, token, limits, progress)}
    import shutil
    mix_root = workspace.owned(job_id) / "mix"
    if mix_root.is_dir():
        for old_mix in mix_root.iterdir():
            if old_mix.is_dir():
                shutil.rmtree(old_mix, ignore_errors=True)
    report.update(synchronized_to_video=True, current_segment=None, duration_samples=total_samples,
                  sample_rate=RATE, original_audio_in_preview=bool(background) and mix.get("source") == "original", preview_path=str(preview_output),
                  audio_qa=mix_qa, mix_settings={k: mix[k] for k in ("enabled", "source", "gain", "ducking", "ducking_strength", "device")}, dubbed_audio_path=str(dubbed_output))
    dubbed_rows = [{**row, "voice_id": settings["voice_id"], "audio_path": None if clip.get("audio_scope") == "whole_srt" else clip["audio_path"],
                    "warnings": row["warnings"] + ([f"Đã điều chỉnh tốc độ {clip['tempo']:.3f}× để vừa timeline."] if clip.get("tempo") and clip["tempo"] > 1 else [])} for row, clip in zip(rows, clips)]
    atomic_json(output_directory(config,"transcripts") / f"{job_id}.dubbed_segments.json", {"segments": validate_segments(dubbed_rows)})
    atomic_json(report_path, report)
    atomic_json(output / f"{job_id}.timeline.json", report)
    from storage.repository import now
    with repo.db:
        repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage='render'", (job_id,))
        for stage, file, setting_hash in (("tts", aligned, config_hash(settings)), ("dubbed_audio", dubbed_output, config_hash(mix_qa["input_hashes"])), ("preview", preview_output, config_hash({"source_hash": report["source_hash"], "tts": settings, "mix": mix_qa["input_hashes"]}))):
            repo.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?,?)", (job_id, stage, str(file), digest, setting_hash, hashes.get(file) or sha256(file, token)))
        repo.db.execute("UPDATE jobs SET status='completed', stage='completed', progress=1.0, output_path=?, updated_at=? WHERE id=?", (str(preview_output), now(), job_id))
    from core.region_subtitles import has_active_visuals, reapply_visuals
    auto = config.get("automatic") or {}
    auto_will_sub = bool(auto.get("enabled") and auto.get("phase") == "narration" and auto.get("subtitles") != "off")
    will_reapply = has_active_visuals(repo, job_id, config) and not auto_will_sub
    if not will_reapply:
        from storage.cleanup import prune_job_previews
        prune_job_previews(repo, workspace, job_id, keep=preview_output)
        progress({"stage": "completed", "message": "Đã gắn thuyết minh theo timeline vào Bản sửa."})
        return preview_output
    updated = reapply_visuals(repo, workspace, job_id, config, token, limits, progress)
    if updated:
        report["preview_path"] = str(updated)
        atomic_json(report_path, report)
        atomic_json(output / f"{job_id}.timeline.json", report)
        return updated
    from storage.cleanup import prune_job_previews
    prune_job_previews(repo, workspace, job_id, keep=preview_output)
    progress({"stage": "completed", "message": "Đã gắn thuyết minh theo timeline vào Bản sửa."})
    return preview_output
