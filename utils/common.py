import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path


class StudioError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Cancelled(StudioError):
    def __init__(self):
        super().__init__("cancelled", "Đã hủy công việc.")


class CancellationToken:
    def __init__(self):
        self._event = threading.Event()

    def cancel(self):
        self._event.set()

    def check(self):
        if self._event.is_set():
            raise Cancelled()


def atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError as exc:
                if os.name != "nt" or getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 5:
                    raise
                time.sleep(.02 * (attempt + 1))
    finally:
        Path(temporary).unlink(missing_ok=True)


def atomic_json(path, value):
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


# Large media is hashed by many stages; memoize by file identity to avoid re-reading GBs.
_HASH_CACHE, _HASH_MIN_BYTES = {}, 8 * 1024 * 1024


def _identity(path):
    st = os.stat(path)
    return (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)


def remember_hash(path, digest):
    try:
        key = _identity(path)
    except OSError:
        return digest
    if key[1] >= _HASH_MIN_BYTES:
        if len(_HASH_CACHE) > 256:
            _HASH_CACHE.clear()
        _HASH_CACHE[key] = digest
    return digest


def sha256(path, token=None, *, fresh=False):
    key = _identity(path)
    if not fresh and key in _HASH_CACHE:
        return _HASH_CACHE[key]
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(1024 * 1024):
            if token:
                token.check()
            digest.update(block)
    result = digest.hexdigest()
    if _identity(path) == key:
        remember_hash(path, result)
    return result
