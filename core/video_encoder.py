"""Hardware H.264 encoder probing (NVIDIA NVENC on Windows/Linux, Apple VideoToolbox on macOS) with crisp, fast CPU libx264 fallback."""
import functools, os, re, shutil, subprocess, sys
from utils.common import StudioError
from workers.process import run_process

NVENC_ARGS = ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "20", "-b:v", "0", "-pix_fmt", "yuv420p"]
# Measured on a real 1080p episode with blur + burned captions: `faster` without `-tune animation`
# (which doubles reference frames) is ~3x faster than `fast + animation`, 14% smaller, SSIM -0.45 dB.
CPU_X264_ARGS = ["-c:v", "libx264", "-preset", "faster", "-crf", "20", "-pix_fmt", "yuv420p"]
# Apple Silicon media engine: constant-quality mode (-q:v, 1-100; ~65 looks like x264 CRF 20 on captions/animation).
# -allow_sw 0 refuses Apple's slow software path so a machine without the engine falls back to libx264 instead.
VIDEOTOOLBOX_ARGS = ["-c:v", "h264_videotoolbox", "-q:v", "65", "-allow_sw", "0", "-profile:v", "high", "-pix_fmt", "yuv420p"]
HW_FALLBACK_ENCODERS = ("h264_nvenc", "h264_videotoolbox")
MACOS = sys.platform == "darwin"
_DRIVER_RE = re.compile(r"minimum required Nvidia driver[^\n]*?(\d+\.\d+)", re.I)


def _probe_codec(ffmpeg, codec_args):
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        return subprocess.run(
            [ffmpeg, "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=160x90:d=0.04:r=25",
             "-frames:v", "1", *codec_args, "-pix_fmt", "yuv420p", "-f", "null", "-"],
            capture_output=True, text=True, timeout=8, **kw,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


@functools.lru_cache(maxsize=1)
def probe_nvenc():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"available": False, "hw_encoder": None, "reason": "Thiếu FFmpeg trong PATH."}
    p = _probe_codec(ffmpeg, ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "20"])
    if p is None:
        return {"available": False, "hw_encoder": None, "reason": "Không kiểm tra được bộ mã hóa h264_nvenc."}
    if p.returncode == 0:
        return {"available": True, "hw_encoder": "h264_nvenc", "reason": "h264_nvenc sẵn sàng."}
    err = p.stderr or ""
    if (m := _DRIVER_RE.search(err)):
        reason = f"Driver NVIDIA hiện tại cũ hơn yêu cầu của FFmpeg (cần >= {m.group(1)} để bật h264_nvenc); dùng CPU libx264 veryfast."
    elif any(k in err.lower() for k in ("no capable devices", "cannot load", "nvenc")):
        reason = "Không có GPU/driver NVIDIA hỗ trợ h264_nvenc; dùng CPU libx264 veryfast."
    else:
        reason = "h264_nvenc không khả dụng; dùng CPU libx264 veryfast."
    return {"available": False, "hw_encoder": None, "reason": reason}


@functools.lru_cache(maxsize=1)
def probe_videotoolbox():
    if not MACOS:
        return {"available": False, "hw_encoder": None, "reason": "VideoToolbox chỉ có trên macOS."}
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"available": False, "hw_encoder": None, "reason": "Thiếu FFmpeg trong PATH."}
    p = _probe_codec(ffmpeg, ["-c:v", "h264_videotoolbox", "-q:v", "65", "-allow_sw", "0"])
    if p is not None and p.returncode == 0:
        return {"available": True, "hw_encoder": "h264_videotoolbox", "reason": "Bộ mã hóa phần cứng Apple (VideoToolbox) sẵn sàng."}
    return {"available": False, "hw_encoder": None, "reason": "Máy không có bộ mã hóa phần cứng Apple khả dụng; dùng CPU libx264."}


def probe_hw_encoder():
    """The hardware H.264 encoder this machine can use: VideoToolbox on macOS, NVENC elsewhere."""
    return probe_videotoolbox() if MACOS else probe_nvenc()


def select_h264_encoder(prefer_gpu=True):
    if prefer_gpu and MACOS and probe_videotoolbox()["available"]:
        return ("h264_videotoolbox", list(VIDEOTOOLBOX_ARGS))
    if prefer_gpu and not MACOS and probe_nvenc()["available"]:
        return ("h264_nvenc", list(NVENC_ARGS))
    return ("libx264", list(CPU_X264_ARGS))


def run_with_encoder_fallback(build_args, token, *, timeout, cwd=None, activity=None, prefer_gpu=True):
    enc, args = select_h264_encoder(prefer_gpu=prefer_gpu)
    try:
        run_process(build_args(args), token, timeout=timeout, cwd=cwd, activity=activity)
        return enc, False
    except StudioError as exc:
        if enc in HW_FALLBACK_ENCODERS and exc.code == "process_failed":
            run_process(build_args(list(CPU_X264_ARGS)), token, timeout=timeout, cwd=cwd, activity=activity)
            return "libx264", True
        raise
