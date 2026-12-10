import json
import math
import shutil
from pathlib import Path

from utils.common import StudioError
from workers.process import run_process


def probe(path, token):
    raw, _ = run_process([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-show_format", "-show_streams", "-of", "json", str(Path(path).resolve()),
    ], token, timeout=60)
    try:
        data = json.loads(raw)
        videos = [s for s in data["streams"] if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")]
        duration = float(data["format"]["duration"])
        if not videos or not math.isfinite(duration) or duration <= 0:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise StudioError("invalid_media", "File không có video/thời lượng hợp lệ.") from None
    return data


def check_media(data, path, limits):
    if float(data["format"]["duration"]) > limits.max_duration:
        raise StudioError("duration_limit", "Video vượt giới hạn thời lượng.")
    if Path(path).stat().st_size > limits.max_bytes:
        raise StudioError("size_limit", "Video vượt giới hạn kích thước.")


def check_space(path, limits, needed=0):
    if shutil.disk_usage(path).free < limits.min_free_bytes + needed:
        raise StudioError("disk_full", "Không đủ dung lượng đĩa dự phòng.")


def verify_quality(info, data):
    """Check observable selected-format dimensions/FPS, without claiming cloud availability."""
    from fractions import Fraction
    selected = info.get("selected_formats", [])
    videos = [s for s in data["streams"] if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")]
    video = videos[0]
    expected = next((f for f in selected if f.get("vcodec") not in (None, "none")), info)
    for key in ("width", "height"):
        if expected.get(key) and video.get(key) != expected[key]:
            raise StudioError("quality_mismatch", "Kích thước media khác định dạng video đã chọn.")
    fps = expected.get("fps")
    try:
        actual = float(Fraction(video.get("avg_frame_rate", "0/1")))
    except (ValueError, ZeroDivisionError):
        actual = 0
    if fps and (not actual or abs(float(fps) - actual) > max(0.05, float(fps) * 0.001)):
        raise StudioError("quality_mismatch", "FPS media khác định dạng video đã chọn.")
