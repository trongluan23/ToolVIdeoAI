"""Local VieNeu TTS narration: one voice clip per sentence, placed at its own timestamp.

Clips are cached by text and voice, so editing one sentence only re-synthesizes that sentence.
Silence the model adds around a sentence is trimmed. A sentence may start up to MAX_DELAY_MS late when
the previous one is still speaking, and is sped up within MAX_TEMPO to end before the next sentence;
anything still too long overlaps the next sentence and is flagged on it instead of being cut.
Speech past the end of the video stops the job.
"""
import json
import math
import os
import subprocess
import threading
import time
import wave

from core.media import probe, check_space
from core.narration import translation_input
from core.pipeline import config_hash
from core.timeline_narration import source_video, timeline_plan, frame_count, finish_timeline, RATE
from storage.narration_settings import validate_settings, validate_mix
from utils.common import StudioError, atomic_json, sha256
from utils.runtime import module_command
from workers.process import run_process

ENGINE = "vieneu-v3-turbo-v1"
MAX_TEMPO = 1.4   # beyond this, Vietnamese speech becomes hard to follow
MAX_DELAY_MS = 300  # the project's target for start-time deviation
EDGE_PAD = 48 * 30  # samples of silence kept around trimmed speech
EDGE_LEVEL = 300    # mean |amplitude| over 10 ms that counts as speech
TEMPO_SLACK = 1.02  # tiny overruns are cheaper to leave than to resample
SILENT = 32


def model_cache(workspace):
    return workspace.root / "models" / "vieneu"


def clip_key(text, settings):
    return config_hash({"engine": ENGINE, "voice": settings["voice_id"], "text": text})


def synthesize(items, settings, workspace, folder, token, limits, progress, *, allow_download):
    """Run the VieNeu worker for the sentences without a cached clip; returns worker warnings."""
    if not items:
        return []
    request = folder / "request.json"
    atomic_json(request, {"voice": settings["voice_id"], "device": settings["device"], "items": items})
    cache = model_cache(workspace)
    env = os.environ.copy()
    env.update(HF_HOME=str(cache), HF_HUB_CACHE=str(cache / "hub"), HF_HUB_DISABLE_XET="1", HF_HUB_DISABLE_TELEMETRY="1",
               PYTHONIOENCODING="utf-8")
    if allow_download:
        env.pop("HF_HUB_OFFLINE", None)
    else:
        env["HF_HUB_OFFLINE"] = "1"
    events = {"error": None, "warnings": [], "at": time.monotonic()}
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "rb"), os.fdopen(write_fd, "wb", buffering=0)

    def consume():
        with reader:
            for line in reader:
                try:
                    value = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                events["at"] = time.monotonic()
                if "error" in value:
                    events["error"] = value
                elif "warning" in value:
                    events["warnings"].append(str(value["warning"]))
                elif "backend" in value:
                    progress({"stage": "tts", "message": "VieNeu chạy bằng " + ("GPU (CUDA)." if value["backend"] == "cuda" else "CPU.")})
                elif value.get("loading"):
                    progress({"stage": "tts", "message": "Đang nạp model VieNeu trên máy" + (" (có thể tải model lần đầu)…" if allow_download else "…")})
                elif "done" in value:
                    progress({"stage": "tts", "completed_segments": value["done"], "total_segments": value["total"],
                              "message": f"VieNeu đang đọc câu {value['done']}/{value['total']} trên máy."})
    thread = threading.Thread(target=consume, daemon=True)
    thread.start()
    try:
        try:
            run_process(module_command("workers.vieneu_tts", request), token, timeout=limits.timeout, stdout=writer,
                        stderr=subprocess.DEVNULL, env=env, activity=lambda: events["at"])
        except StudioError as exc:
            writer.close()
            thread.join(timeout=5)
            if exc.code == "process_failed" and events["error"]:
                raise StudioError(events["error"].get("code", "vieneu_failed"), events["error"]["error"]) from None
            raise
    finally:
        writer.close()
        thread.join(timeout=5)
        request.unlink(missing_ok=True)
    return events["warnings"]


def fit_clip(clip, budget, folder, token, limits, slack=TEMPO_SLACK):
    """Speed a clip up within MAX_TEMPO to fit its slot. Returns (path, frames, tempo or None)."""
    frames = frame_count(clip)
    if frames <= budget * slack:
        return clip, frames, None
    # Round up, so the sped-up clip is never a few samples longer than its slot.
    tempo = min(math.ceil(frames / budget * 1000) / 1000, MAX_TEMPO)
    target = folder / f"{clip.stem}.x{tempo:.3f}.wav"
    if not target.is_file():
        temporary = target.with_name(target.stem + ".part.wav")
        try:
            run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(clip),
                         "-filter:a", f"atempo={tempo}", "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le", str(temporary)],
                        token, timeout=limits.timeout)
            token.check()
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target, frame_count(target), tempo


def trim_clip(clip, folder):
    """Drop leading/trailing silence the model adds, keeping EDGE_PAD; cached next to the clip."""
    import numpy as np
    target = folder / f"{clip.stem}.trim.wav"
    if target.is_file():
        return target
    samples = read_clip(clip)
    level = np.convolve(np.abs(samples), np.ones(480) / 480, "same")
    voiced = np.nonzero(level > EDGE_LEVEL)[0]
    if not voiced.size:
        raise StudioError("vieneu_audio", "VieNeu trả một câu không có tiếng; kiểm tra bản dịch câu đó.")
    kept = samples[max(0, voiced[0] - EDGE_PAD):voiced[-1] + EDGE_PAD]
    temporary = target.with_name(target.stem + ".part.wav")
    try:
        with wave.open(str(temporary), "wb") as output:
            output.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            output.writeframes(kept.astype("<i2").tobytes())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def read_clip(path):
    import numpy as np
    with wave.open(str(path), "rb") as stream:
        return np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2").astype(np.int32)


def build_timeline(placements, total_frames, destination, token, limits):
    """Write one 48 kHz mono track; overlapping clips are summed. Returns the number of clipped samples."""
    import numpy as np
    if total_frames * 2 + 65536 > limits.max_bytes:
        raise StudioError("size_limit", "Audio timeline vượt giới hạn dung lượng.")
    check_space(destination.parent, limits, total_frames * 2 + 65536)
    temporary = destination.with_suffix(".part.wav")
    state = {"position": 0, "clipped": 0}
    silence = b"\0\0" * RATE

    def write(output, samples):
        state["clipped"] += int(np.count_nonzero((samples > 32767) | (samples < -32768)))
        output.writeframesraw(np.clip(samples, -32768, 32767).astype("<i2").tobytes())
        state["position"] += len(samples)

    def write_silence(output, count):
        while count > 0:
            token.check()
            chunk = min(RATE, count)
            output.writeframesraw(silence[:chunk * 2])
            state["position"] += chunk
            count -= chunk

    try:
        with wave.open(str(temporary), "wb") as output:
            output.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            carry = np.zeros(0, dtype=np.int32)
            for start, path in placements:
                token.check()
                samples = read_clip(path)
                gap = start - state["position"]
                if gap >= len(carry):
                    write(output, carry)
                    write_silence(output, gap - len(carry))
                    carry = np.zeros(0, dtype=np.int32)
                else:
                    write(output, carry[:gap])
                    carry = carry[gap:]
                merged = np.zeros(max(len(carry), len(samples)), dtype=np.int32)
                merged[:len(carry)] += carry
                merged[:len(samples)] += samples
                carry = merged
            room = total_frames - state["position"]
            # The last EDGE_PAD samples are padding added by trim_clip, not speech; only real speech past the end stops the job.
            if len(carry) > room and np.any(np.abs(carry[room:max(room, len(carry) - EDGE_PAD)]) > SILENT):
                raise StudioError("vieneu_overflow", "Giọng VieNeu của câu cuối vượt quá cuối video. Rút gọn bản dịch câu cuối; ứng dụng không cắt lời.")
            write(output, carry[:room])
            write_silence(output, total_frames - state["position"])
        token.check()
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return state["clipped"]


def run_vieneu(repo, workspace, job_id, config, token, limits, progress):
    from utils.dependencies import require_media_tools
    from core.background import ensure_background
    require_media_tools()
    if not config.get("tts_consent"):
        raise StudioError("tts_consent", "Cần xác nhận tạo giọng trước khi chạy.")
    path, _ = translation_input(repo, workspace, job_id)
    digest = sha256(path, token)
    if digest != config.get("narration_translation_hash"):
        raise StudioError("tts_translation", "Bản dịch đã thay đổi; bấm Tạo giọng lại để xác nhận.")
    rows = json.loads(path.read_text(encoding="utf-8"))["segments"]
    settings = validate_settings(config["tts"])
    source = source_video(repo, workspace, job_id, token)
    duration = float(probe(source, token)["format"]["duration"])
    if not 0 < duration <= limits.max_duration:
        raise StudioError("duration_limit", "Thời lượng video không hợp lệ hoặc vượt giới hạn.")
    plan, total_frames = timeline_plan(rows, duration)
    directory = workspace.owned(job_id)
    folder = directory / "vieneu-narration"
    clips_dir = folder / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    mix = validate_mix(config.get("tts_mix", {}))
    background, warnings = ensure_background(repo, workspace, job_id, source, mix, token, limits, progress)
    repo.update(job_id, stage="tts", progress=None)

    keys = [clip_key(row["translated_text"].strip(), settings) for row in rows]
    paths = [clips_dir / f"{key}.wav" for key in keys]
    missing, seen = [], set()
    for row, key, clip in zip(rows, keys, paths):
        if key in seen:
            continue
        seen.add(key)
        try:
            valid = clip.is_file() and frame_count(clip) > 0
        except (StudioError, wave.Error, EOFError, OSError):
            valid = False
        if not valid:
            clip.unlink(missing_ok=True)
            missing.append({"id": row["id"], "text": row["translated_text"].strip(), "path": str(clip)})
    reused = len(rows) - len(missing)
    progress({"stage": "tts", "message": f"VieNeu tạo {len(missing)} câu trên máy" + (f", dùng lại {reused} câu đã có." if reused else ".")})
    # Rough room for new 48 kHz 16-bit clips (2 bytes x 48 samples per ms), doubled for possible speed-ups.
    check_space(clips_dir, limits, sum(row["end_ms"] - row["start_ms"] for row in rows) * 96 * 2)
    warnings += synthesize(missing, settings, workspace, folder, token, limits, progress,
                           allow_download=bool(config.get("tts_allow_model_download")))

    placements, clips, rows_out, overlaps = [], [], [], 0
    delay_limit = MAX_DELAY_MS * 48
    previous_end = 0
    for index, (row, slot, clip) in enumerate(zip(rows, plan, paths)):
        token.check()
        start = slot["start_sample"]
        # Wait (briefly) for the previous sentence instead of talking over it.
        actual = min(max(start, previous_end), start + delay_limit)
        next_start = plan[index + 1]["start_sample"] if index + 1 < len(plan) else total_frames
        last = index + 1 == len(plan)
        # The last sentence must end inside the video: fit it to its own slot, and wait only as long as it still fits.
        room = max(next_start - (start if last else actual), 48 * 100)
        fitted, frames, tempo = fit_clip(trim_clip(clip, clips_dir), room, clips_dir, token, limits, slack=1.0 if last else TEMPO_SLACK)
        if last:
            actual = max(start, min(actual, total_frames - frames))
        previous_end = actual + frames
        # The next sentence can still wait MAX_DELAY_MS; past that the two voices overlap.
        overflow_ms = max(0, round((previous_end - next_start - (delay_limit if index + 1 < len(plan) else 0)) / 48))
        notes = list(row.get("warnings") or [])
        if overflow_ms > 50 and index + 1 < len(plan):
            overlaps += 1
            notes.append(f"Giọng VieNeu dài hơn khoảng thời gian {overflow_ms} ms dù đã tăng tốc tối đa {MAX_TEMPO}×; "
                         "lấn sang câu sau. Rút gọn bản dịch rồi tạo giọng lại.")
        placements.append((actual, fitted))
        clips.append({**slot, "audio_path": str(fitted), "audio_scope": "segment", "tempo": tempo, "timing_source": "local_segment",
                      "actual_start_ms": round(actual / 48), "delay_ms": round((actual - start) / 48),
                      "voice_frames": frames, "overflow_ms": overflow_ms})
        rows_out.append({**row, "warnings": notes})

    aligned = folder / "timeline.wav"
    progress({"stage": "tts", "message": "Đang ghép các câu VieNeu theo timestamp."})
    clipped = build_timeline(placements, total_frames, aligned, token, limits)
    if overlaps:
        warnings.append(f"{overlaps} câu VieNeu dài hơn khoảng thời gian và lấn sang câu sau; xem cảnh báo từng đoạn và rút gọn bản dịch.")
    if clipped:
        warnings.append(f"{clipped} mẫu âm bị chạm ngưỡng ở chỗ các câu chồng lên nhau.")
    if delayed := sum(1 for clip in clips if clip["delay_ms"] > 0):
        warnings.append(f"{delayed} câu bắt đầu trễ tối đa {MAX_DELAY_MS} ms để không đè lên câu trước.")
    if any(clip["tempo"] for clip in clips):
        warnings.append(f"Một số câu được tăng tốc tối đa {MAX_TEMPO}× để vừa khoảng thời gian.")
    report = {"input_hash": digest, "source_hash": sha256(source, token), "settings": settings, "segments": clips,
              "input_format": "segments", "timing_source": "local_segment", "engine": ENGINE,
              "timing_verification": f"Mỗi câu bắt đầu tại start_ms, trễ tối đa {MAX_DELAY_MS} ms khi câu trước chưa dứt; đã đo độ dài từng câu, chưa đo onset âm tiết.",
              "synchronized_to_video": False, "current_segment": None, "warnings": warnings}
    atomic_json(directory / "narration-timeline.json", report)
    return finish_timeline(repo, workspace, job_id, config, token, limits, progress, rows_out, source, settings, mix, report, aligned, clips, background)
