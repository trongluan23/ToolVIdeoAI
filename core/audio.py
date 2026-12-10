import os
import json
import math
import shutil
from pathlib import Path

from core.media import check_space
from utils.common import StudioError
from workers.process import run_process


def extract_audio(source, destination, token, limits, *, mono=False):
    destination = Path(destination)
    temporary = destination.with_suffix(".part.wav")
    metadata, _ = run_process(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-select_streams", "a:0",
                               "-show_entries", "stream=sample_rate,channels,duration:format=duration", "-of", "json", str(source)], token, timeout=60)
    info = json.loads(metadata)
    if not info.get("streams"):
        raise StudioError("no_audio", "Video không có track âm thanh để nhận diện lời thoại.")
    stream = info["streams"][0]
    duration = float(stream.get("duration") or info.get("format", {}).get("duration", 0))
    if not math.isfinite(duration) or duration <= 0:
        raise StudioError("audio_duration", "Không xác định được thời lượng audio.")
    expected = int(duration * (16000 if mono else int(stream["sample_rate"])) * (1 if mono else int(stream["channels"])) * 2)
    if expected > limits.max_bytes:
        raise StudioError("size_limit", "Audio PCM dự kiến vượt giới hạn dung lượng.")
    check_space(destination.parent, limits, expected + 65536)
    cap = min(limits.max_bytes + 1, shutil.disk_usage(destination.parent).free - limits.min_free_bytes)
    args = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe",
            "-i", str(source), "-map", "0:a:0", "-vn", "-c:a", "pcm_s16le"]
    if mono:
        args += ["-ar", "16000", "-ac", "1"]
    args += ["-fs", str(cap), str(temporary)]
    try:
        run_process(args, token, timeout=limits.timeout)
        token.check()
        check_space(destination.parent, limits)
        if temporary.stat().st_size > limits.max_bytes:
            raise StudioError("size_limit", "Audio trích xuất vượt giới hạn dung lượng.")
        if temporary.stat().st_size < max(0, expected - 16000):
            raise StudioError("audio_incomplete", "Audio trích xuất ngắn hơn dự kiến; không dùng file bị cắt cho STT.")
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
