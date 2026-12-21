# Bundled ffmpeg/ffprobe take precedence over whatever the machine has in PATH.
import os
import sys

os.environ["PATH"] = os.path.join(sys._MEIPASS, "bin") + os.pathsep + os.environ.get("PATH", "")

# python.org/PyInstaller builds on macOS have no CA file of their own: trust certifi's bundle (see utils/tls.py).
if os.name != "nt" and not os.environ.get("SSL_CERT_FILE"):
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    except ImportError:
        pass
