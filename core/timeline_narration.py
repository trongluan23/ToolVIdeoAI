"""Timestamp-aligned narration with strict overflow checks and a local preview."""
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
from providers.speech import SpeechProvider

RATE = 48000
MAX_TEMPO = 1.5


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


def fit_segment(source, budget, folder, token, limits):
    frames = frame_count(source)
    if frames <= budget:
        return source, frames, 1.0
    ratio = frames / budget
    if ratio > MAX_TEMPO:
        raise StudioError("timeline_overflow", "Giọng đọc vượt khoảng thời gian cho phép dù tăng tốc tối đa 1.5×; cần rút gọn bản dịch.")
    tempo = min(MAX_TEMPO, ratio * 1.01)
    target = folder / "fitted.wav"
    temporary = folder / "fitted.part.wav"
    for _ in range(3):
        token.check()
        try:
            run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(source),
                         "-af", f"atempo={tempo:.8f}", "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le",
                         "-fs", str(limits.max_bytes + 1), str(temporary)], token, timeout=limits.timeout)
            fitted = frame_count(temporary)
            if temporary.stat().st_size > limits.max_bytes:
                raise StudioError("size_limit", "Audio căn thời gian vượt giới hạn dung lượng.")
            if 0 < fitted <= budget:
                os.replace(temporary, target)
                return target, fitted, tempo
            if tempo >= MAX_TEMPO:
                break
            tempo = min(MAX_TEMPO, tempo * max(1.01, fitted / budget * 1.01))
        finally:
            temporary.unlink(missing_ok=True)
    raise StudioError("timeline_overflow", "Không thể căn đoạn trong giới hạn tốc độ; giữ audio đầy đủ và yêu cầu rút gọn bản dịch.")


def write_timeline(clips, destination, total_samples, token, limits):
    needed = total_samples * 2 + 65536
    if needed > limits.max_bytes:
        raise StudioError("size_limit", "WAV timeline vượt giới hạn dung lượng.")
    check_space(destination.parent, limits, needed)
    temporary = destination.with_suffix(".part.wav")
    cursor = 0
    def silence(stream, count):
        while count:
            token.check()
            chunk = min(count, RATE)
            stream.writeframesraw(b"\0" * (chunk * 2))
            count -= chunk
    try:
        with wave.open(str(temporary), "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(RATE)
            for clip in clips:
                token.check()
                if clip["start_sample"] < cursor:
                    raise StudioError("timeline_overlap", "Audio chồng lấn; không ghép hoặc cắt lời âm thầm.")
                silence(target, clip["start_sample"] - cursor)
                with wave.open(str(clip["audio_path"]), "rb") as source:
                    while data := source.readframes(RATE):
                        token.check()
                        target.writeframesraw(data)
                cursor = clip["start_sample"] + clip["frames"]
            if cursor > total_samples:
                raise StudioError("timeline_overflow", "Audio vượt cuối video; không cắt lời.")
            silence(target, total_samples - cursor)
        token.check()
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def make_preview(source, audio, destination, token, limits):
    temporary = destination.with_suffix(".part.mkv")
    check_space(destination.parent, limits, source.stat().st_size + audio.stat().st_size + 65536)
    try:
        # One media clock: video and aligned speech are muxed into the same file.
        # Original speech is excluded, avoiding two narrators playing together.
        run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(source),
                     "-protocol_whitelist", "file,pipe", "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                     "-map_metadata", "0", "-c:v", "copy", "-c:a", "pcm_s16le", "-fs", str(limits.max_bytes + 1), str(temporary)], token, timeout=limits.timeout)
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


def run_timeline(repo, workspace, job_id, config, token, limits, progress, *, client: SpeechProvider | None = None, poll_interval=3):
    from utils.dependencies import require_media_tools
    require_media_tools()
    if not config.get("tts_consent"):
        raise StudioError("tts_consent", "Cần xác nhận chi phí tạo giọng theo từng đoạn trước khi chạy.")
    path, _ = translation_input(repo, workspace, job_id)
    digest = sha256(path, token)
    if digest != config.get("narration_translation_hash"):
        raise StudioError("tts_translation", "Bản dịch đã đổi sau khi yêu cầu; cần xác nhận lại.")
    rows = validate_segments(json.loads(path.read_text(encoding="utf-8"))["segments"])
    settings = validate_settings(config["tts"])
    source = source_video(repo, workspace, job_id, token)
    source_info = probe(source, token)
    duration = float(source_info["format"]["duration"])
    if not math.isfinite(duration) or duration > limits.max_duration:
        raise StudioError("duration_limit", "Video nguồn vượt giới hạn thời lượng.")
    plan, total_samples = timeline_plan(rows, duration)
    mix = validate_mix(config.get("tts_mix", {}))
    from core.background import ensure_background
    from core.audio_mix import mix_audio
    background, background_warnings = ensure_background(repo, workspace, job_id, source, mix, token, limits, progress)
    directory = workspace.owned(job_id)
    folder = directory / "timeline-narration"
    folder.mkdir(parents=True, exist_ok=True)
    report_path = directory / "narration-timeline.json"
    report = {"input_hash": digest, "source_hash": sha256(source, token), "settings": settings, "segments": [],
              "synchronized_to_video": False, "max_tempo": MAX_TEMPO, "warnings": background_warnings}
    if client is None:
        client = LazyAI33()
    repo.update(job_id, stage="tts", progress=None)
    clips = []
    for i, (row, slot) in enumerate(zip(rows, plan)):
        token.check()
        report["current_segment"] = row["id"]
        atomic_json(report_path, report)
        progress({"stage": "tts", "completed_segments": i, "total_segments": len(rows)})
        raw, checkpoint = speech_audio(directory, row["translated_text"].strip(), settings, token, limits,
                                       lambda event: progress({**event, "completed_segments": i, "total_segments": len(rows)}),
                                       client=client, poll_interval=poll_interval)
        fitted_folder = folder / config_hash({"audio_hash": checkpoint["wav_hash"], "budget": slot["budget_samples"], "max_tempo": MAX_TEMPO})
        fitted_folder.mkdir(parents=True, exist_ok=True)
        try:
            fitted, frames, tempo = fit_segment(raw, slot["budget_samples"], fitted_folder, token, limits)
        except StudioError as exc:
            if exc.code != "timeline_overflow":
                raise
            report["warnings"].append({"id": row["id"], "start_ms": row["start_ms"], "code": exc.code,
                                       "speech_ms": frame_count(raw) / 48, "available_ms": slot["budget_samples"] / 48})
            atomic_json(report_path, report)
            raise StudioError("timeline_overflow", f"Đoạn {row['id']} ({row['start_ms']} ms) đọc quá dài. Rút gọn bản dịch rồi tạo lại; các đoạn đã tạo được giữ trong cache, chưa xuất bản sửa bị tràn.") from None
        clip = {**slot, "audio_path": str(fitted), "frames": frames, "tempo": tempo,
                "actual_end_ms": row["start_ms"] + frames / 48}
        clips.append(clip)
        report["segments"].append(clip)
        atomic_json(report_path, report)
    aligned = folder / "timeline.wav"
    write_timeline(clips, aligned, total_samples, token, limits)
    return finish_timeline(repo, workspace, job_id, config, token, limits, progress, rows, source, settings, mix, report, aligned, clips, background)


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
    destination = output / f"{job_id}.timeline.wav"
    preview_output = output_directory(config,"previews") / f"{job_id}.preview.mkv"
    dubbed_output = output / f"{job_id}.dubbed_audio.wav"
    copy_atomic(aligned, destination, token, limits, progress)
    copy_atomic(mixed, dubbed_output, token, limits, progress)
    copy_atomic(preview, preview_output, token, limits, progress)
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
            repo.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?,?)", (job_id, stage, str(file), digest, setting_hash, sha256(file, token)))
        repo.db.execute("UPDATE jobs SET status='completed', stage='completed', progress=1.0, output_path=?, updated_at=? WHERE id=?", (str(preview_output), now(), job_id))
    progress({"stage": "completed", "message": "Đã gắn thuyết minh theo timeline vào Bản sửa."})
    return preview_output
