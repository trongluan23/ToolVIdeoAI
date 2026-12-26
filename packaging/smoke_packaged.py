"""Exercise the packaged app with a PATH holding only system folders (no Python, no FFmpeg).
No cloud calls and no model downloads, except the optional checks below.
SMOKE_DOUYIN_URL=<url>: analyze one Douyin link. SMOKE_VIENEU=1: download the VieNeu model and read one sentence.

Windows: smoke_packaged.py dist/AIVideoStudio
macOS:   smoke_packaged.py dist/AIVideoStudio.app
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

app = Path(sys.argv[1]).resolve()
env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV", "QT"))}
if os.name == "nt":
    exe_dir, suffix = app, ".exe"
    windir = os.environ["WINDIR"]
    env["PATH"] = os.pathsep.join([rf"{windir}\System32", windir])
else:
    # A .app keeps its executables in Contents/MacOS; a plain PyInstaller folder keeps them at the top.
    exe_dir, suffix = (app / "Contents" / "MacOS" if app.suffix == ".app" else app), ""
    env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
worker, gui = exe_dir / f"AIVideoStudioWorker{suffix}", exe_dir / f"AIVideoStudio{suffix}"


def run(*args, ok=(0,)):
    done = subprocess.run([str(worker), "-m", *map(str, args)], env=env, cwd=tmp, capture_output=True, text=True, encoding="utf-8", timeout=300)
    if done.returncode not in ok:
        raise SystemExit(f"FAIL {args[:3]}: exit {done.returncode}\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}")
    return done


with tempfile.TemporaryDirectory(prefix="studio đóng gói ", ignore_cleanup_errors=True) as folder:
    tmp = Path(folder)
    info = json.loads(run("app.cli", "doctor").stdout)
    for tool in ("ffmpeg", "ffprobe"):
        assert Path(info["tools"][tool]["path"]).is_relative_to(app), info["tools"]
    assert all(info["optional_packages"].values()), info["optional_packages"]
    print("doctor: bundled ffmpeg/ffprobe and all optional packages found")

    checks = json.loads(run("app.cli", "doctor", "--check-https", "https://pypi.org/", "--check-webengine", "--check-keyring").stdout)
    assert checks["https"]["ok"], checks["https"]   # CA bundle works from the frozen app (macOS has no system cert.pem for it)
    assert checks["webengine"]["ok"], checks["webengine"]   # embedded Chromium used by the Douyin downloader starts
    assert checks["keyring"]["ok"], checks["keyring"]   # API keys go to the OS store (Credential Manager / Keychain)
    accel = info["gpu_acceleration"]
    print(f"acceleration: {accel}")
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice title=Hardware acceleration::{accel}")
    print(f"https/webengine/keyring: ok ({checks['keyring']['store']}, tls {checks['tls']})")

    # Real Douyin lookup: informational, since a CI machine abroad may get a captcha. It must never fail on TLS or a crash.
    if os.environ.get("SMOKE_DOUYIN_URL"):
        done = run("app.cli", "--workspace", tmp / "dy", "analyze", os.environ["SMOKE_DOUYIN_URL"], "--confirm-rights", ok=(0, 1, 2))
        lines = [l for l in done.stderr.splitlines() if l.startswith("{")]
        outcome = json.loads(lines[-1]) if lines else {"error_code": f"exit {done.returncode}"}
        code = outcome.get("error_code", "ok") if done.returncode else "ok"
        print(f"douyin analyze: {code} {outcome.get('message', '')}")
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::notice title=Douyin analyze::{code} {outcome.get('message', '')}")
        assert code not in ("tls_certificate", "download_failed", "process_failed", "configuration_or_io"), outcome
    if sys.platform == "darwin":
        # Homebrew FFmpeg links dozens of dylibs; every one must point inside the bundle, or it breaks on a clean Mac.
        for tool in ("ffmpeg", "ffprobe"):
            links = subprocess.run(["otool", "-L", info["tools"][tool]["path"]], capture_output=True, text=True, check=True).stdout
            leaked = [l.strip() for l in links.splitlines()[1:] if l.strip().startswith(("/opt/homebrew", "/usr/local"))]
            assert not leaked, f"{tool} still links outside the bundle: {leaked}"
        print("otool: bundled ffmpeg/ffprobe only link system or bundled libraries")

    clip = tmp / "clip.mp4"
    subprocess.run([info["tools"]["ffmpeg"]["path"], "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25",
                    "-f", "lavfi", "-i", "sine=f=440", "-t", "2", "-pix_fmt", "yuv420p", str(clip)], check=True)
    state, out = tmp / "data", tmp / "output"
    run("app.cli", "--workspace", state, "import", clip, "--confirm-rights", "--output", out)
    assert any(out.rglob("*.mp4")), "import produced no video"
    print("import: ok")

    run("demucs.separate", "--help")
    run("scripts.recover_translation", "--help")
    run("workers.seo", "--help")
    run("workers.model_download", "--help")
    print("workers: demucs, recovery, seo start")

    if os.environ.get("SMOKE_VIENEU") == "1":
        # The same worker call the app makes: model cache in its own folder, download allowed, one sentence.
        import wave
        clip, request = tmp / "vieneu câu 1.wav", tmp / "vieneu-request.json"
        request.write_text(json.dumps({"voice": "Hải Đăng", "device": "auto", "items": [
            {"id": "s1", "text": "Xin chào, đây là giọng đọc thử trên máy Mac.", "path": str(clip)}]}, ensure_ascii=False), encoding="utf-8")
        vieneu_env = {**env, "HF_HOME": str(tmp / "vieneu-cache"), "HF_HUB_CACHE": str(tmp / "vieneu-cache" / "hub"),
                      "HF_HUB_DISABLE_XET": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONIOENCODING": "utf-8"}
        started = time.monotonic()
        done = subprocess.run([str(worker), "-m", "workers.vieneu_tts", str(request)], env=vieneu_env, cwd=tmp,
                              capture_output=True, text=True, encoding="utf-8", timeout=2400)
        events = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        if done.returncode != 0 or not clip.is_file():
            raise SystemExit(f"FAIL vieneu: exit {done.returncode}\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")
        with wave.open(str(clip)) as w:
            seconds = w.getnframes() / w.getframerate()
        backend = next((e["backend"] for e in events if "backend" in e), "?")
        assert 1.0 < seconds < 15.0, f"vieneu clip is {seconds:.2f} s"
        note = f"vieneu: {seconds:.1f} s of speech on {backend}, {time.monotonic() - started:.0f} s with model download"
        print(note)
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::notice title=VieNeu::{note}")

    probe = subprocess.Popen([str(gui), "--workspace", str(tmp / "gui")], env=env, cwd=tmp)
    time.sleep(15)
    assert probe.poll() is None, f"GUI exited with {probe.returncode}"
    assert (tmp / "gui" / "studio.db").is_file(), "GUI did not open its workspace"
    probe.kill(); probe.wait()
    print("gui: stays open with a fresh workspace")
print("PASS")
