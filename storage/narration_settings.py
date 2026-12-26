import json
import math

from utils.common import StudioError, atomic_json


PROVIDERS = ("ai33", "vieneu")
VIENEU_DEFAULT_VOICE = "Hải Đăng"
# Preset names of VieNeu-TTS v3 Turbo (README of pnnbao97/VieNeu-TTS); the worker checks the real list from the model.
VIENEU_VOICES = ("Hải Đăng", "Adam bựa", "Trúc Ly", "Thiện Minh", "Mai Anh", "Thùy Dung", "Thiền Tâm Đức", "Ngọc Huyền",
                 "Quang Sơn", "Ngọc Trân", "Minh Đức", "Phạm Tuyên", "Xuân Vĩnh", "Thanh Bình", "Ngọc Linh", "Đoan Trang",
                 "Quỳnh Anh", "Quốc Tuấn", "Adam", "Thái Sơn", "Thục Đoan", "Minh Triết", "Mỹ Duyên", "Đức Trí", "Kim Thanh")


def validate_vieneu(value):
    voice = value.get("voice_id") or VIENEU_DEFAULT_VOICE
    device = value.get("device", "auto")
    if not isinstance(voice, str) or not voice.strip() or len(voice.strip()) > 80 or any(ord(c) < 32 or ord(c) == 127 for c in voice):
        raise StudioError("tts_voice", "Chọn giọng VieNeu trong Cài đặt → Giọng đọc.")
    if device not in ("cpu", "cuda", "auto"):
        raise StudioError("tts_device", "Thiết bị VieNeu cần là cpu, cuda hoặc auto.")
    # Each sentence is placed at its own timestamp; the app speeds up only long sentences, so the base speed stays 1.0.
    return {"provider": "vieneu", "voice_id": " ".join(voice.split()), "speed": 1.0, "device": device}


def validate_settings(value):
    provider = value.get("provider", "ai33")
    if provider not in PROVIDERS:
        raise StudioError("tts_provider", "Chọn dịch vụ giọng đọc AI33 hoặc VieNeu TTS.")
    if provider == "vieneu":
        return validate_vieneu(value)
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


def _stored(workspace):
    path = workspace.root / "narration-settings.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def load_voices(workspace):
    """Last voice saved for each provider, so either can be picked at generation time. Missing ones are left out."""
    data = _stored(workspace)
    voices = {}
    candidates = list((data.get("voices") or {}).values()) + ([data] if data.get("voice_id") or data.get("provider") else [])
    for value in candidates:
        try:
            settings = validate_settings(value)
        except StudioError:
            continue
        voices[settings["provider"]] = settings
    if "vieneu" not in voices:
        voices["vieneu"] = validate_vieneu({})
    return voices


def save_settings(workspace, value, others=()):
    """Save the active voice; `others` are voices of the other providers to remember too."""
    mix = validate_mix(value.get("mix", {}))
    mix["allow_model_download"] = False
    settings = validate_settings(value)
    voices = load_voices(workspace)
    voices.update({v["provider"]: v for v in map(validate_settings, others)})
    voices = {name: v for name, v in voices.items() if name != settings["provider"]}
    voices[settings["provider"]] = settings
    value = {**settings, "mix": mix, "voices": voices}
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
