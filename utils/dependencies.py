import functools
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
    from core.video_encoder import probe_hw_encoder, probe_nvenc
    nvenc = probe_nvenc() if sys.platform != "darwin" else {"available": False, "reason": "macOS dùng VideoToolbox."}
    hw = probe_hw_encoder()
    result["gpu_acceleration"] = {
        "stt_cuda_devices": cuda_devices,
        "stt_cuda_ready": cuda_devices > 0,
        "nvenc_available": nvenc["available"],
        "nvenc_note": nvenc["reason"],
        "hw_video_encoder": hw["hw_encoder"],
        "hw_video_note": hw["reason"],
        "apple_mps": mps_available(),
        "cpu_threads": cpu_threads(),
    }
    import os
    import ssl
    paths = ssl.get_default_verify_paths()
    result["tls"] = {"ssl_cert_file": os.environ.get("SSL_CERT_FILE"), "default_cafile": paths.cafile,
                     "ca_file_found": bool(os.environ.get("SSL_CERT_FILE") and os.path.isfile(os.environ["SSL_CERT_FILE"]))
                     or bool(paths.cafile and os.path.isfile(paths.cafile)) or os.name == "nt"}
    return result


def mps_available():
    """Apple GPU (Metal) for PyTorch work such as Demucs on Apple Silicon."""
    if sys.platform != "darwin":
        return False
    try:
        import torch
        return bool(torch.backends.mps.is_available())
    except Exception:
        return False


@functools.lru_cache(maxsize=1)
def cpu_threads():
    """Threads for CPU inference: Apple performance cores only (efficiency cores slow OpenMP down), else 0 = library default."""
    if sys.platform != "darwin":
        return 0
    try:
        out = subprocess.run(["sysctl", "-n", "hw.perflevel0.physicalcpu"], capture_output=True, text=True, timeout=5).stdout.strip()
        return max(1, int(out))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        import os
        return max(1, (os.cpu_count() or 4) // 2)


def check_https(url, timeout=20):
    """Open one HTTPS URL with certificate verification, the way the Douyin/AI33 code does."""
    import ssl
    import urllib.error
    import urllib.request
    try:
        request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=timeout, context=ssl.create_default_context()) as resp:
            return {"ok": True, "status": resp.status}
    except urllib.error.HTTPError as exc:
        return {"ok": True, "status": exc.code}  # TLS handshake worked; the server answered.
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "certificate_error": "CERTIFICATE_VERIFY_FAILED" in str(exc)}


def check_webengine(timeout_ms=30000):
    """Load a local page in an offscreen QtWebEngine view, as the Douyin downloader does."""
    try:
        from PySide6.QtCore import QEventLoop, QTimer, Qt
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        return {"ok": False, "error": f"ImportError: {exc}"}
    app = QApplication.instance() or QApplication(["webengine-check"])
    view = QWebEngineView(); view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True); view.resize(320, 240); view.show()
    loop, state = QEventLoop(), {"loaded": None, "title": None}
    def loaded(ok):
        state["loaded"] = ok
        view.page().runJavaScript("document.title", lambda title: (state.update(title=title), loop.quit()))
    view.loadFinished.connect(loaded)
    QTimer.singleShot(timeout_ms, loop.quit)
    view.setHtml("<html><head><title>studio-ok</title></head><body>ok</body></html>")
    loop.exec()
    view.close(); view.deleteLater(); app.processEvents()
    return {"ok": bool(state["loaded"]) and state["title"] == "studio-ok", **state}


def check_keyring():
    try:
        from storage.credentials import keyring_backend, store_name
        backend = keyring_backend()
        return {"ok": True, "store": store_name(), "backend": type(backend).__module__}
    except Exception as exc:
        import keyring
        return {"ok": False, "store": None, "backend": type(keyring.get_keyring()).__module__, "error": str(exc)}


def require_media_tools():
    from utils.common import StudioError
    for name in ("ffmpeg", "ffprobe"):
        if not shutil.which(name):
            raise StudioError("missing_dependency", f"Thiếu {name}. Cài FFmpeg và thêm thư mục bin vào PATH.")
