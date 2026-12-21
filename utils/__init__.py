"""Shared helpers. Importing this package makes HTTPS work on macOS builds without a system CA file."""
from utils.tls import ensure_ca_bundle as _ensure_ca_bundle

_ensure_ca_bundle()
