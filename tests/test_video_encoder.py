from types import SimpleNamespace

import pytest

from core import video_encoder as ve
from utils.common import CancellationToken, Cancelled, StudioError


def test_probe_nvenc_parses_driver_version_and_success(monkeypatch):
    ve.probe_nvenc.cache_clear()
    monkeypatch.setattr(ve.shutil, "which", lambda name: "ffmpeg")
    monkeypatch.setattr(
        ve.subprocess, "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=1,
            stderr="The minimum required Nvidia driver for nvenc is 610.00 or newer",
        ),
    )
    info = ve.probe_nvenc()
    assert info["available"] is False
    assert "610.00" in info["reason"]
    assert ve.select_h264_encoder()[0] == "libx264"

    ve.probe_nvenc.cache_clear()
    monkeypatch.setattr(ve.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stderr=""))
    assert ve.probe_nvenc()["available"] is True
    enc, args = ve.select_h264_encoder()
    assert enc == "h264_nvenc" and "h264_nvenc" in args
    assert ve.select_h264_encoder(prefer_gpu=False)[0] == "libx264"
    ve.probe_nvenc.cache_clear()


def test_run_with_encoder_fallback_retries_cpu_on_nvenc_failure(monkeypatch):
    monkeypatch.setattr(ve, "select_h264_encoder", lambda prefer_gpu=True: ("h264_nvenc", list(ve.NVENC_ARGS)))
    seen = []

    def fake_run(cmd, token, **kw):
        seen.append(cmd)
        if "h264_nvenc" in cmd:
            raise StudioError("process_failed", "nvenc failed")
        return b"", b""

    monkeypatch.setattr(ve, "run_process", fake_run)
    used, fell_back = ve.run_with_encoder_fallback(lambda enc: ["ffmpeg", *enc, "out.mp4"], CancellationToken(), timeout=30)
    assert used == "libx264" and fell_back is True
    assert len(seen) == 2 and "h264_nvenc" in seen[0] and "libx264" in seen[1]

    # Never swallow cancellation
    def cancel_run(cmd, token, **kw):
        raise Cancelled()

    monkeypatch.setattr(ve, "run_process", cancel_run)
    with pytest.raises(Cancelled):
        ve.run_with_encoder_fallback(lambda enc: ["ffmpeg", *enc, "out.mp4"], CancellationToken(), timeout=30)


def test_probe_nvenc_uses_crisp_libx264_veryfast_when_nvenc_unavailable(monkeypatch):
    ve.probe_nvenc.cache_clear()
    monkeypatch.setattr(ve.shutil, "which", lambda name: "ffmpeg")
    monkeypatch.setattr(
        ve, "_probe_codec",
        lambda ffmpeg, args: SimpleNamespace(returncode=1, stderr="minimum required Nvidia driver is 610.00"),
    )
    info = ve.probe_nvenc()
    assert info["available"] is False and info["hw_encoder"] is None
    enc, args = ve.select_h264_encoder()
    assert enc == "libx264" and "faster" in args and "20" in args and "animation" not in args
    ve.probe_nvenc.cache_clear()
