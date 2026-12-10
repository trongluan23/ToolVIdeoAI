"""Offline Sprint 3 QA on generated tones/video; no provider or model downloads."""
import argparse
import json
import math
import os
import platform
import struct
import sys
import time
import uuid
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.audio_mix import mix_audio
from core.timeline_narration import fit_segment, write_timeline, make_preview
from storage.narration_settings import validate_mix
from utils.common import CancellationToken, atomic_json
from utils.config import Limits
from utils.dependencies import doctor, require_media_tools
from workers.process import run_process


def tone(path, seconds, frequency, amplitude):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(48000)
        stream.writeframes(b"".join(struct.pack("<h", round(amplitude * math.sin(i * 2 * math.pi * frequency / 48000))) for i in range(round(seconds * 48000))))


def packets(path, token):
    raw, _ = run_process(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_packets", "-show_data_hash", "sha256",
                          "-show_entries", "packet=data_hash", "-of", "json", str(path)], token)
    return [p["data_hash"] for p in json.loads(raw)["packets"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".studio" / "sprint3-qa")
    args = parser.parse_args()
    directory = args.output.resolve() / uuid.uuid4().hex[:12]
    directory.mkdir(parents=True)
    require_media_tools()
    token, limits = CancellationToken(), Limits(min_free_bytes=1)
    started = time.monotonic()
    clips = []
    for i, (start, budget, duration) in enumerate(((500, 800, 0.4), (2000, 800, 0.5), (4000, 500, 0.6))):
        folder = directory / f"segment-{i}"
        folder.mkdir()
        path = folder / "tone.wav"
        tone(path, duration, 880, 9000)
        fitted, frames, tempo = fit_segment(path, budget * 48, folder, token, limits)
        clips.append({"id": f"s{i}", "start_sample": start * 48, "frames": frames, "audio_path": str(fitted), "tempo": tempo})
    voice = directory / "timeline.wav"
    write_timeline(clips, voice, 6 * 48000, token, limits)
    with wave.open(str(voice), "rb") as stream:
        samples = struct.unpack("<" + "h" * stream.getnframes(), stream.readframes(stream.getnframes()))
    measured = []
    for clip in clips:
        start = clip["start_sample"]
        offset = next((i for i, value in enumerate(samples[start:start + 4800]) if abs(value) > 100), None)
        measured.append({"id": clip["id"], "planned_start_ms": start / 48, "detected_start_ms": (start + offset) / 48 if offset is not None else None,
                         "start_error_ms": offset / 48 if offset is not None else None, "tempo": clip["tempo"]})
    background = directory / "instrumental.wav"
    tone(background, 6.0, 120, 5000)
    mixed, mix_report = mix_audio(voice, background, validate_mix({"enabled": True, "gain": 0.25, "ducking": True}), directory, token, limits)
    source = directory / "source.mp4"
    run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25", "-t", "6",
                 "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(source)], token, timeout=60)
    preview = directory / "preview.mkv"
    make_preview(source, mixed, preview, token, limits)
    preserved = packets(source, token) == packets(preview, token)
    errors = [m["start_error_ms"] for m in measured]
    passed = all(e is not None and e <= 300 for e in errors) and mix_report["clipped_samples"] == 0 and mix_report["true_peak_dbtp"] <= -1 and preserved
    report = {"passed": passed, "dataset": "3 synthetic tones with known onsets + 6-second generated video/music", "provider_called": False,
              "timing_scope": "sample placement/onset of synthetic voice-only waveform; not Vietnamese phoneme quality", "segments": measured,
              "max_start_error_ms": max(errors) if all(e is not None for e in errors) else None, "audio_qa": mix_report,
              "video_packets_preserved": preserved, "pipeline_elapsed_s": time.monotonic() - started,
              "hardware": {"cpu": platform.processor(), "logical_cpus": os.cpu_count(), **doctor()}, "preview": str(preview)}
    atomic_json(directory / "report.json", report)
    atomic_json(args.output.resolve() / "latest.json", {"report": str(directory / "report.json"), "passed": passed})
    print(json.dumps({"passed": passed, "max_start_error_ms": report["max_start_error_ms"], "true_peak_dbtp": mix_report["true_peak_dbtp"],
                      "clipped_samples": mix_report["clipped_samples"], "report": str(directory / "report.json"), "provider_called": False}, ensure_ascii=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
