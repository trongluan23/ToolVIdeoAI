import json
import subprocess
import threading

from utils.common import StudioError, atomic_json
from utils.runtime import module_command
from workers.process import run_process


def download(url, workspace, limits, token, *, action="download", on_progress=lambda event: None, download_options=None, workspace_root=None):
    from dataclasses import asdict
    from storage.download_settings import validate_download_settings
    request = workspace / "download-request.json"
    dl_cfg = validate_download_settings(download_options, require_existing_file=True)
    payload = {"url": url, "workspace": str(workspace), "limits": asdict(limits), "action": action, "download": dl_cfg}
    if workspace_root is not None:
        payload["workspace_root"] = str(workspace_root)
    atomic_json(request, payload)
    result = workspace / "download-result.json"
    error = workspace / "download-error.json"
    result.unlink(missing_ok=True)
    error.unlink(missing_ok=True)
    # Progress is an append-only subprocess stdout stream, read in a dedicated thread.
    # Parent retains cancellation/timeout control even when extractor/network blocks.
    import os
    read_fd, write_fd = os.pipe()
    read_stream = os.fdopen(read_fd, "rb")
    write_stream = os.fdopen(write_fd, "wb", buffering=0)
    def consume():
        with read_stream:
            for line in read_stream:
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                on_progress(event)
    thread = threading.Thread(target=consume, daemon=True)
    thread.start()
    try:
        try:
            run_process(module_command("workers.download", request), token,
                        timeout=limits.timeout, stdout=write_stream, stderr=subprocess.DEVNULL)
        except StudioError as exc:
            if exc.code == "process_failed" and error.exists():
                details = json.loads(error.read_text(encoding="utf-8"))
                raise StudioError(details["code"], details["message"]) from None
            raise
    finally:
        write_stream.close()
        thread.join(timeout=5)
    if not result.exists():
        raise StudioError("download_incomplete", "Bộ tải không trả về metadata.")
    return json.loads(result.read_text(encoding="utf-8"))
