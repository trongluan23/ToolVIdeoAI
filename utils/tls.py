"""Trusted CA bundle for HTTPS on macOS/Linux.

Windows Python reads the system certificate store. The python.org macOS build (and a PyInstaller app made
from it) only looks at its own, usually missing, cert.pem, so every urllib/ssl HTTPS call fails with
CERTIFICATE_VERIFY_FAILED. Point OpenSSL at certifi's bundle when no usable CA file is configured.
"""
import os
import ssl

WINDOWS = os.name == "nt"


def ensure_ca_bundle():
    if WINDOWS or os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return None
    paths = ssl.get_default_verify_paths()
    if (paths.cafile and os.path.isfile(paths.cafile)) or (paths.capath and os.path.isdir(paths.capath) and os.listdir(paths.capath)):
        return None
    try:
        import certifi
    except ImportError:
        return None
    os.environ["SSL_CERT_FILE"] = certifi.where()
    return os.environ["SSL_CERT_FILE"]
