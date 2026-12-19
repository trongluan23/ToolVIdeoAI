import importlib.metadata
import platform
import shutil
import subprocess
import sys


def doctor():
    result = {"os": platform.platform(), "python": sys.version.split()[0],
              "python_recommended": "3.11; 3.14 đã kiểm thử CLI/GUI, chất lượng AI chưa nghiệm thu", "tools": {}}
    for name in ("ffmpeg", "ffprobe", "nvidia-smi"):
        path = shutil.which(name)
        item = {"path": path}
        if path:
            args = [path, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"] if name == "nvidia-smi" else [path, "-version"]
            try:
                p = subprocess.run(args, capture_output=True, text=True, timeout=10)
                item["version"] = p.stdout.splitlines()[0] if p.stdout else "Không truy vấn được"
            except (OSError, subprocess.TimeoutExpired):
                item["version"] = "Không truy vấn được"
        result["tools"][name] = item
    try:
        result["yt_dlp"] = importlib.metadata.version("yt-dlp")
    except importlib.metadata.PackageNotFoundError:
        result["yt_dlp"] = None
    result["optional_packages"] = {}
    for name in ("PySide6", "faster-whisper", "ctranslate2", "openai", "google-genai", "keyring", "demucs"):
        try:
            result["optional_packages"][name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result["optional_packages"][name] = None
    cuda_devices = 0
    try:
        import ctranslate2
        cuda_devices = int(ctranslate2.get_cuda_device_count())
    except Exception:
        cuda_devices = 0
    from core.video_encoder import probe_nvenc
    nvenc = probe_nvenc()
    result["gpu_acceleration"] = {
        "stt_cuda_devices": cuda_devices,
        "stt_cuda_ready": cuda_devices > 0,
        "nvenc_available": nvenc["available"],
        "nvenc_note": nvenc["reason"],
    }
    return result


def require_media_tools():
    from utils.common import StudioError
    for name in ("ffmpeg", "ffprobe"):
        if not shutil.which(name):
            raise StudioError("missing_dependency", f"Thiếu {name}. Cài FFmpeg và thêm thư mục bin vào PATH.")
