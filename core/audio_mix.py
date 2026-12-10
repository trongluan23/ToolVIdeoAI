"""Float-domain mixing, optional music ducking and measured loudness QA."""
import array
import json
import math
import os
import sys
import wave

from core.media import check_space
from core.pipeline import config_hash
from utils.common import StudioError, atomic_json, sha256
from workers.process import run_process

RATE = 48000
ORIGINAL_LEVELS = {"light": .08, "medium": .025, "strong": .006}


def measure_loudness(path, token, limits):
    _, stderr = run_process(["ffmpeg", "-v", "info", "-hide_banner", "-nostats", "-nostdin", "-protocol_whitelist", "file,pipe", "-i", str(path),
                             "-vn", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], token, timeout=limits.timeout)
    try:
        text = stderr.decode("utf-8", errors="replace")
        data, _ = json.JSONDecoder().raw_decode(text[text.rfind("{"):])
        values = {key: float(data[key]) for key in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")}
        if not all(math.isfinite(v) for v in values.values()):
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        raise StudioError("audio_loudness", "Không đo được âm lượng hữu hạn; audio có thể im lặng hoặc hỏng. Không xuất bản sửa giả.") from None
    return values


def pcm_metrics(path, token):
    peak, clipped = 0, 0
    with wave.open(str(path), "rb") as stream:
        if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (RATE, 2, 2):
            raise StudioError("mix_format", "Audio sau trộn cần PCM 48 kHz stereo 16 bit.")
        frames = stream.getnframes()
        while data := stream.readframes(RATE):
            token.check()
            samples = array.array("h", data)
            if sys.byteorder != "little":
                samples.byteswap()
            peak = max(peak, max((abs(n) for n in samples), default=0))
            clipped += sum(n <= -32768 or n >= 32767 for n in samples)
    return {"frames": frames, "sample_peak": peak / 32768, "clipped_samples": clipped, "sample_rate": RATE, "channels": 2}


def mix_audio(voice, background, mix, folder, token, limits):
    with wave.open(str(voice), "rb") as stream:
        total_frames = stream.getnframes()
        if stream.getframerate() != RATE:
            raise StudioError("mix_format", "Giọng timeline phải ở 48 kHz.")
    duration = total_frames / RATE
    fingerprint = {"voice": sha256(voice, token), "background": sha256(background, token) if background else None,
                   "gain": mix["gain"], "ducking": mix["ducking"], "ducking_strength": mix.get("ducking_strength", "medium"), "source": mix.get("source", "demucs"), "version": 7}
    cache = folder.parent / "mix" / config_hash(fingerprint)[:16]
    cache.mkdir(parents=True, exist_ok=True)
    final, report_path = cache / "dubbed_audio.wav", cache / "mix-qa.json"
    if final.is_file() and report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("input_hashes") == fingerprint and report.get("output_hash") == sha256(final, token):
            return final, report
    if mix["enabled"] and background is None:
        raise StudioError("background_missing", "Chưa có stem nhạc nền; không dùng track chứa lời gốc thay thế.")
    needed = total_frames * 2 * 4 * 3 + 65536
    if total_frames * 4 + 65536 > limits.max_bytes:
        raise StudioError("size_limit", "dubbed_audio.wav dự kiến vượt giới hạn dung lượng.")
    check_space(cache, limits, needed)
    floating = cache / "mix-float.wav"
    control = cache / "duck-control.wav"
    ducking_envelope = None
    fixed_original = bool(background) and mix.get("source") == "original"
    effective_gain = mix["gain"] * (ORIGINAL_LEVELS[mix.get("ducking_strength", "medium")] if fixed_original else 1)
    args = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(voice)]
    if background:
        args += ["-protocol_whitelist", "file,pipe", "-i", str(background)]
        bed = f"[1:a]aresample={RATE},aformat=channel_layouts=stereo,volume={effective_gain:.8f},apad,atrim=duration={duration:.8f}[bed];"
        if mix["ducking"] and not fixed_original:
            from core.ducking import build_control
            ducking_envelope = build_control(voice, control, token)
            args += ["-protocol_whitelist", "file,pipe", "-i", str(control)]
            compressor = "threshold=0.03:ratio=8:attack=15:release=250"
            # Keep the control detector above denormal zero during long silence.
            # This floor is below the threshold and never enters the audible mix.
            graph = (f"[0:a]aformat=channel_layouts=stereo[v];[2:a]aresample={RATE},aformat=channel_layouts=stereo,adenorm=level=-100:type=dc[side];" + bed +
                     f"[bed][side]sidechaincompress={compressor}[duck];" +
                     "[v][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[out]")
        else:
            graph = "[0:a]aformat=channel_layouts=stereo[v];" + bed + "[v][bed]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[out]"
        args += ["-filter_complex", graph, "-map", "[out]"]
    else:
        args += ["-map", "0:a:0"]
    # Floating-point intermediate preserves peaks above 0 dBFS until normalization.
    args += ["-vn", "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_f32le", str(floating)]
    temporary = cache / "dubbed_audio.part.wav"
    try:
        run_process(args, token, timeout=limits.timeout)
        measured = measure_loudness(floating, token, limits)
        normalizer = ("loudnorm=I=-16:TP=-1.5:LRA=11:linear=true:" +
                      f"measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:" +
                      f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:offset={measured['target_offset']}")
        normalization_gain_db = None
        if fixed_original:
            # One gain for the entire mix. Dynamic loudness correction could
            # otherwise bring the quiet original back up during long pauses.
            normalization_gain_db = min(-16-measured["input_i"], -1.5-measured["input_tp"])
            normalizer = f"volume={normalization_gain_db:.8f}dB"
        run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(floating),
                     "-af", normalizer, "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_s16le", "-fs", str(limits.max_bytes + 1), str(temporary)], token, timeout=limits.timeout)
        metrics = pcm_metrics(temporary, token)
        verified = measure_loudness(temporary, token, limits)
        if metrics["frames"] != total_frames:
            raise StudioError("mix_timeline", "Trộn/chuẩn hóa làm đổi số sample timeline; không xuất audio bị lệch hoặc cắt.")
        if metrics["clipped_samples"] or verified["input_tp"] > -1.0:
            raise StudioError("audio_clipping", "Audio sau trộn vượt giới hạn true peak; không xuất bản sửa clipping.")
        if temporary.stat().st_size > limits.max_bytes:
            raise StudioError("size_limit", "Audio sau trộn vượt giới hạn dung lượng.")
        token.check()
        os.replace(temporary, final)
        report = {**metrics, "integrated_lufs": verified["input_i"], "true_peak_dbtp": verified["input_tp"],
                  "loudness_range_lu": verified["input_lra"], "target_lufs": -16, "target_true_peak_dbtp": -1.5,
                  "background_mixed": bool(background), "background_source": mix.get("source", "demucs"), "background_gain": mix["gain"], "ducking": bool(background) and mix["ducking"] and not fixed_original,
                  "background_level_mode": "constant" if fixed_original else "speech_groups" if ducking_envelope else "plain",
                  "background_effective_gain": effective_gain,
                  "normalization_mode": "constant_gain" if fixed_original else "two_pass_loudnorm", "normalization_gain_db": normalization_gain_db,
                  "ducking_strength": mix.get("ducking_strength", "medium"),
                  "ducking_envelope": ducking_envelope,
                  "output_hash": sha256(final, token), "input_hashes": fingerprint}
        atomic_json(report_path, report)
        return final, report
    finally:
        temporary.unlink(missing_ok=True)
        floating.unlink(missing_ok=True)
        control.unlink(missing_ok=True)
