import json
import math
import shutil
import struct
import wave
from pathlib import Path

import pytest

from core.audio_mix import mix_audio, pcm_metrics
from core.background import ensure_background, MODEL_CONFIG
from core.pipeline import config_hash
from storage.narration_settings import validate_mix, save_settings, load_mix
from utils.common import CancellationToken, StudioError, sha256
from utils.config import Limits


def create_tone(path, duration=2.0, frequency=100, level=0.7, active=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(48000)
        stream.writeframes(b"".join(struct.pack("<h", int(32700 * level * math.sin(i * 2 * math.pi * frequency / 48000)))
                                    if active is None or active[0] <= i / 48000 < active[1] else b"\0\0" for i in range(round(duration * 48000))))


def band_amplitude(path, start, frequency=100):
    with wave.open(str(path), "rb") as stream:
        stream.setpos(round(start * 48000))
        raw = stream.readframes(4800)
    data = struct.unpack("<" + "h" * (len(raw) // 2), raw)[::2]
    real = sum(n * math.cos(i * 2 * math.pi * frequency / 48000) for i, n in enumerate(data))
    imaginary = sum(n * math.sin(i * 2 * math.pi * frequency / 48000) for i, n in enumerate(data))
    return math.hypot(real, imaginary) / len(data)


def test_float_mix_ducking_normalization_and_cache(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    voice, background = tmp_path / "voice.wav", tmp_path / "bed.wav"
    create_tone(voice, frequency=880, level=0.95, active=(0.5, 1.5))
    create_tone(background, level=0.95)
    limits = Limits(min_free_bytes=1)
    settings = validate_mix({"enabled": True, "gain": 1.0, "ducking": True})
    final, report = mix_audio(voice, background, settings, tmp_path, CancellationToken(), limits)
    assert report["true_peak_dbtp"] <= -1
    assert report["clipped_samples"] == 0
    assert report["frames"] == 96000
    assert report["channels"] == 2
    assert band_amplitude(final, 0.8) < band_amplitude(final, 0.2) * 0.6
    assert abs(report["integrated_lufs"] - (-16)) < 2
    stamp = final.stat().st_mtime_ns
    again, cached = mix_audio(voice, background, settings, tmp_path, CancellationToken(), limits)
    assert again == final and again.stat().st_mtime_ns == stamp
    assert cached == report


def test_background_cache_is_verified_and_cpu_fallback_is_bounded(media, job_factory, monkeypatch):
    repo, workspace, job = job_factory(media)
    repo.update(job, "running")
    import core.background as module
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(module, "cuda_available", lambda: True)
    calls = []
    def separate(args, token, **kwargs):
        selected = args[args.index("-d") + 1]
        calls.append(selected)
        assert Path(kwargs["env"]["TORCH_HOME"]).is_relative_to(workspace.root)
        assert Path(kwargs["env"]["HF_HOME"]).is_relative_to(workspace.root)
        assert Path(kwargs["env"]["HF_HUB_CACHE"]).is_relative_to(workspace.root)
        if selected == "cuda":
            raise StudioError("process_failed", "CUDA fixture failure")
        original = Path(args[-1])
        output = Path(args[args.index("-o") + 1]) / "htdemucs" / original.stem / "no_vocals.wav"
        output.parent.mkdir(parents=True)
        shutil.copyfile(original, output)
        return b"", b""
    monkeypatch.setattr(module, "run_process", separate)
    settings = validate_mix({"enabled": True, "device": "cuda", "allow_model_download": True})
    path, warnings = ensure_background(repo, workspace, job, media, settings, CancellationToken(), Limits(min_free_bytes=1), lambda e: None)
    assert calls == ["cuda", "cpu"]
    assert any("CPU" in warning for warning in warnings)
    settings["allow_model_download"] = False
    assert ensure_background(repo, workspace, job, media, settings, CancellationToken(), Limits(min_free_bytes=1), lambda e: None)[0] == path
    assert calls == ["cuda", "cpu"]
    path.write_bytes(b"corrupt")
    with pytest.raises(StudioError) as error:
        ensure_background(repo, workspace, job, media, settings, CancellationToken(), Limits(min_free_bytes=1), lambda e: None)
    assert error.value.code == "background_consent"


def test_no_model_download_consent_is_persisted(tmp_path):
    from storage.workspace import Workspace
    workspace = Workspace(tmp_path)
    save_settings(workspace, {"voice_id": "vbee:fixture", "mix": {"enabled": True, "gain": 0.3, "allow_model_download": True}})
    value = load_mix(workspace)
    assert value["enabled"] and value["gain"] == 0.3
    assert not value["allow_model_download"]


def test_mix_refuses_unverified_background_and_disk_limit(tmp_path):
    voice = tmp_path / "voice.wav"
    create_tone(voice)
    with pytest.raises(StudioError) as error:
        mix_audio(voice, None, validate_mix({"enabled": True}), tmp_path, CancellationToken(), Limits(min_free_bytes=1))
    assert error.value.code == "background_missing"
    with pytest.raises(StudioError) as error:
        mix_audio(voice, None, validate_mix({}), tmp_path, CancellationToken(), Limits(max_bytes=100, min_free_bytes=1))
    assert error.value.code == "size_limit"


@pytest.mark.parametrize("voice_level", [0.8, 0.04])
def test_original_audio_stays_quiet_before_during_and_after_voice(tmp_path, voice_level):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    voice, original = tmp_path / "voice.wav", tmp_path / "original.wav"
    create_tone(voice, duration=4, frequency=880, level=voice_level, active=(0.8, 1.8))
    create_tone(original, duration=4, frequency=100, level=0.7)
    settings = validate_mix({"enabled": True, "source": "original", "gain": 1, "ducking": False, "ducking_strength": "strong"})
    assert settings["ducking"]  # Original speech must stay below the narrator.
    final, report = mix_audio(voice, original, settings, tmp_path, CancellationToken(), Limits(min_free_bytes=1))
    before, during, after = [band_amplitude(final, t) for t in (0.2, 1.1, 3.2)]
    assert .98 < during / before < 1.02
    assert 0.9 < after / before < 1.1
    assert band_amplitude(final, 1.1, 880) > during
    assert report["frames"] == 192000 and report["clipped_samples"] == 0
    assert report["background_source"] == "original"
    assert report["background_level_mode"] == "constant" and not report["ducking"]


def test_original_audio_requires_no_model_and_preserves_source(media, job_factory, monkeypatch):
    repo, workspace, job = job_factory(media)
    repo.update(job, "running")
    original_hash = sha256(media)
    import core.background as module
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda name: pytest.fail("Must not check Demucs"))
    mix = validate_mix({"enabled": True, "source": "original", "gain": 1})
    token, limits = CancellationToken(), Limits(min_free_bytes=1)
    path, warnings = ensure_background(repo, workspace, job, media, mix, token, limits, lambda e: None)
    assert path.is_file() and not warnings
    assert sha256(media) == original_hash
    stamp = path.stat().st_mtime_ns
    assert ensure_background(repo, workspace, job, media, mix, token, limits, lambda e: None)[0] == path
    assert path.stat().st_mtime_ns == stamp


def test_original_ducking_levels_are_ordered_and_keep_voice(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    voice, original = tmp_path / "voice.wav", tmp_path / "original.wav"
    create_tone(voice, duration=4, frequency=880, level=0.4, active=(0.8, 1.8))
    create_tone(original, duration=4, frequency=100, level=0.7)
    ratios = {}
    for level in ("light", "medium", "strong"):
        settings = validate_mix({"enabled": True, "source": "original", "gain": 1, "ducking_strength": level})
        final, report = mix_audio(voice, original, settings, tmp_path, CancellationToken(), Limits(min_free_bytes=1))
        ratios[level] = band_amplitude(final, 1.1) / band_amplitude(final, 1.1, 880)
        assert report["clipped_samples"] == 0 and report["frames"] == 192000
    assert ratios["strong"] * 3 < ratios["medium"] < ratios["light"]
    assert validate_mix({})["ducking_strength"] == "medium"


def test_original_level_is_constant_through_all_short_and_long_gaps(tmp_path, monkeypatch):
    monkeypatch.setattr("core.ducking.build_control", lambda *a: pytest.fail("Original audio must not use speech detection/ducking"))
    voice, original = tmp_path/"voice.wav", tmp_path/"original.wav"
    windows = [(0.8,1.5),(1.7,2.4),(2.8,3.5),(4.7,5.4),(8.0,8.6)]
    with wave.open(str(voice),"wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(48000)
        stream.writeframes(b"".join(struct.pack("<h",round(32700*.4*math.sin(i*2*math.pi*880/48000)))
            if any(start <= i/48000 < end for start,end in windows) else b"\0\0" for i in range(48000*10)))
    create_tone(original,duration=10,frequency=100,level=.7)
    settings = validate_mix({"enabled":True,"source":"original","gain":1,"ducking_strength":"medium"})
    final, report = mix_audio(voice,original,settings,tmp_path,CancellationToken(),Limits(min_free_bytes=1))
    steady = band_amplitude(final,1.1)
    pauses = [band_amplitude(final,at) for at in (1.55,2.5,3.9,4.3)]
    assert all(.9 < value/steady < 1.1 for value in pauses)
    assert .98 < band_amplitude(final,.2)/steady < 1.02
    assert .98 < band_amplitude(final,6.9)/steady < 1.02
    assert .98 < band_amplitude(final,9.5)/steady < 1.02
    assert band_amplitude(final,1.1,880) > steady
    assert report["ducking_envelope"] is None and not report["ducking"]
    assert report["normalization_mode"] == "constant_gain"
    assert report["frames"] == 480000 and report["clipped_samples"] == 0


def test_ducking_control_silence_stereo_and_cancellation(tmp_path):
    from core.ducking import build_control
    from utils.common import Cancelled
    silent = tmp_path/"silent.wav"
    create_tone(silent,active=(0,0))
    control = tmp_path/"control.wav"
    qa = build_control(silent,control,CancellationToken())
    assert qa["groups"] == 0
    with wave.open(str(control),"rb") as stream:
        assert not any(stream.readframes(stream.getnframes()))
    stereo = tmp_path/"right-only.wav"
    with wave.open(str(stereo),"wb") as stream:
        stream.setnchannels(2)
        stream.setsampwidth(2)
        stream.setframerate(48000)
        stream.writeframes(b"".join(struct.pack("<hh",0,round(12000*math.sin(i*2*math.pi*440/48000))) for i in range(48000)))
    assert build_control(stereo,control,CancellationToken())["groups"] == 1
    token = CancellationToken()
    token.cancel()
    with pytest.raises(Cancelled):
        build_control(stereo,tmp_path/"cancelled.wav",token)


def test_apple_gpu_separates_on_mps_with_cpu_fallback(media, job_factory, monkeypatch):
    repo, workspace, job = job_factory(media)
    repo.update(job, "running")
    import core.background as module
    import utils.dependencies as deps
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(module, "cuda_available", lambda: False)
    monkeypatch.setattr(deps, "mps_available", lambda: True)
    calls, envs = [], []
    def separate(args, token, **kwargs):
        selected = args[args.index("-d") + 1]
        calls.append(selected); envs.append(kwargs["env"].get("PYTORCH_ENABLE_MPS_FALLBACK"))
        if selected == "mps":
            raise StudioError("process_failed", "Metal fixture failure")
        original = Path(args[-1])
        output = Path(args[args.index("-o") + 1]) / "htdemucs" / original.stem / "no_vocals.wav"
        output.parent.mkdir(parents=True)
        shutil.copyfile(original, output)
        return b"", b""
    monkeypatch.setattr(module, "run_process", separate)
    settings = validate_mix({"enabled": True, "device": "auto", "allow_model_download": True})
    path, warnings = ensure_background(repo, workspace, job, media, settings, CancellationToken(), Limits(min_free_bytes=1), lambda e: None)
    assert calls == ["mps", "cpu"] and envs[0] == "1" and path.is_file()
    assert any("GPU Apple" in w for w in warnings)


def test_cpu_choice_never_uses_apple_gpu(media, job_factory, monkeypatch):
    repo, workspace, job = job_factory(media)
    repo.update(job, "running")
    import core.background as module
    import utils.dependencies as deps
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(deps, "mps_available", lambda: True)
    calls = []
    def separate(args, token, **kwargs):
        calls.append(args[args.index("-d") + 1])
        original = Path(args[-1])
        output = Path(args[args.index("-o") + 1]) / "htdemucs" / original.stem / "no_vocals.wav"
        output.parent.mkdir(parents=True); shutil.copyfile(original, output)
        return b"", b""
    monkeypatch.setattr(module, "run_process", separate)
    ensure_background(repo, workspace, job, media, validate_mix({"enabled": True, "device": "cpu", "allow_model_download": True}),
                      CancellationToken(), Limits(min_free_bytes=1), lambda e: None)
    assert calls == ["cpu"]
