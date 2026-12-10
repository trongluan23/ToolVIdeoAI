import json
import math

from utils.common import StudioError, atomic_json


def validate_settings(value):
    voice = value.get("voice_id", "")
    speed = value.get("speed", 1.0)
    if not isinstance(voice, str) or not voice.strip() or len(voice) > 240 or any(ord(c) < 33 for c in voice.strip()):
        raise StudioError("tts_voice", "Nhập voice ID AI33 trong Cài đặt → Giọng đọc.")
    if isinstance(speed, bool) or not isinstance(speed, (float, int)) or not math.isfinite(speed) or not 0.5 <= speed <= 1.5:
        raise StudioError("tts_speed", "Tốc độ AI33 phải trong khoảng 0.5–1.5.")
    return {"provider": "ai33", "voice_id": voice.strip(), "speed": float(speed)}


def load_settings(workspace):
    path = workspace.root / "narration-settings.json"
    return validate_settings(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else validate_settings({})


def save_settings(workspace, value):
    mix = validate_mix(value.get("mix", {}))
    mix["allow_model_download"] = False
    value = {**validate_settings(value), "mix": mix}
    atomic_json(workspace.root / "narration-settings.json", value)
    return value


def validate_mix(value):
    if not isinstance(value, dict):
        raise StudioError("mix_settings", "Cấu hình nhạc nền không hợp lệ.")
    enabled, ducking, consent = value.get("enabled", False), value.get("ducking", True), value.get("allow_model_download", False)
    gain = value.get("gain", 0.25)
    device = value.get("device", "cpu")
    source = value.get("source", "demucs")
    strength = value.get("ducking_strength", "medium")
    if strength not in ("light", "medium", "strong"):
        raise StudioError("mix_settings", "Mức giảm âm cần là light/medium/strong.")
    if source not in ("original", "demucs"):
        raise StudioError("mix_settings", "Nguồn âm thanh cần là original hoặc demucs.")
    if any(type(v) is not bool for v in (enabled, ducking, consent)) or type(gain) not in (int, float) or not math.isfinite(gain) or not 0 <= gain <= 1 or device not in ("cpu", "cuda", "auto"):
        raise StudioError("mix_settings", "Âm lượng nền cần từ 0–100%, thiết bị cpu/cuda/auto.")
    return {"enabled": enabled, "source": source, "gain": float(gain), "ducking": True if source == "original" else ducking, "ducking_strength": strength, "device": device, "allow_model_download": consent}


def load_mix(workspace):
    path = workspace.root / "narration-settings.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    mix = validate_mix(data.get("mix", {}))
    mix["allow_model_download"] = False
    return mix
