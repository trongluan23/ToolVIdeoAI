"""Verified instrumental stem cache; never mix the original speech track."""
import importlib.util
import os
import subprocess
from pathlib import Path

from core.audio import extract_audio
from core.pipeline import config_hash
from core.narration import audio_duration
from utils.common import StudioError, Cancelled, sha256
from utils.runtime import module_command
from workers.process import run_process

MODEL_CONFIG = {"model": "htdemucs", "stems": "vocals", "cache_version": 1}


def cuda_available():
    try:
        import torch
        return torch.cuda.is_available()
    except (ImportError, OSError):
        return False


def ensure_background(repo, workspace, job_id, source, mix, token, limits, progress):
    if not mix["enabled"]:
        return None, []
    directory = workspace.owned(job_id)
    source_hash = sha256(source, token)
    if mix.get("source") == "original":
        original = repo.artifact(job_id, "original_audio")
        if original:
            path = Path(original["path"]).resolve()
            if (path.is_relative_to(directory) and path.is_file() and original["input_hash"] == source_hash
                    and sha256(path, token) == original["content_hash"]):
                audio_duration(path, token, limits)
                return path, []
        folder = directory / "original-mix"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "original.wav"
        repo.update(job_id, stage="original_audio", progress=None)
        progress({"stage": "original_audio", "message": "Giữ âm thanh gốc để giảm âm khi có thuyết minh."})
        extract_audio(source, path, token, limits)
        repo.save_artifact(job_id, "original_audio", path, source_hash, config_hash({"purpose": "original-mix-v1"}), sha256(path, token))
        return path, []
    setting_hash = config_hash(MODEL_CONFIG)
    cached = repo.artifact(job_id, "background")
    if cached and cached["input_hash"] == source_hash and cached["config_hash"] == setting_hash:
        path = Path(cached["path"]).resolve()
        if path.is_relative_to(directory) and path.is_file() and sha256(path, token) == cached["content_hash"]:
            audio_duration(path, token, limits)
            return path, ["Nhạc tách có thể còn sót giọng; cần nghe kiểm tra trước khi xuất bản."]
    if not mix["allow_model_download"]:
        raise StudioError("background_consent", "Chưa có stem nhạc hợp lệ. Cho phép tải model tách nhạc trong Cài đặt → Giọng đọc cho lần chạy này, hoặc tắt Giữ nhạc nền.")
    if importlib.util.find_spec("demucs") is None:
        raise StudioError("missing_demucs", "Giữ nhạc nền cần Demucs (extra separation). Chưa cài dependency; chưa gọi tạo giọng AI33.")
    repo.update(job_id, stage="separation", progress=None)
    progress({"stage": "separation", "message": "Tách nhạc nền local trước khi tạo giọng; không trộn lời gốc."})
    folder = directory / "narration-background"
    folder.mkdir(parents=True, exist_ok=True)
    original = repo.artifact(job_id, "original_audio")
    original_path = Path(original["path"]).resolve() if original else None
    if (not original or original["input_hash"] != source_hash or not original_path.is_relative_to(directory)
            or not original_path.is_file() or sha256(original_path, token) != original["content_hash"]):
        original_path = folder / "input.wav"
        extract_audio(source, original_path, token, limits)
    env = os.environ.copy()
    env["TORCH_HOME"] = str(workspace.root / "models" / "demucs")
    env["HF_HOME"] = str(workspace.root / "models" / "demucs" / "huggingface")
    env["HF_HUB_CACHE"] = str(workspace.root / "models" / "demucs" / "huggingface" / "hub")
    from utils.dependencies import mps_available
    wants_gpu = mix["device"] in ("cuda", "auto")
    # macOS has no CUDA; the Apple GPU (Metal/MPS) runs Demucs several times faster than the CPU.
    device = "cuda" if wants_gpu and cuda_available() else "mps" if wants_gpu and mps_available() else "cpu"
    warnings = []
    if mix["device"] == "cuda" and device == "cpu":
        warnings.append("CUDA không khả dụng; tách nhạc bằng CPU.")
    if device == "mps":
        env["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"  # rare ops without a Metal kernel run on the CPU instead of failing
    output = folder / "stems"
    def separate(selected):
        run_process(module_command("demucs.separate", "--two-stems", "vocals", "-n", "htdemucs",
                     "-d", selected, "-o", output, original_path), token,
                    timeout=limits.timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        separate(device)
    except Cancelled:
        raise
    except StudioError:
        if device not in ("cuda", "mps"):
            raise
        warnings.append(f"Tách nhạc bằng {'CUDA' if device == 'cuda' else 'GPU Apple'} thất bại; đã thử lại bằng CPU.")
        separate("cpu")
    token.check()
    instrumental = output / "htdemucs" / original_path.stem / "no_vocals.wav"
    if not instrumental.is_file():
        raise StudioError("background_missing", "Demucs không trả stem no_vocals; không dùng audio gốc thay thế.")
    duration = audio_duration(instrumental, token, limits)
    original_duration = audio_duration(original_path, token, limits)
    if abs(duration - original_duration) > 0.25 or instrumental.stat().st_size > limits.max_bytes:
        raise StudioError("background_duration", "Stem nhạc thiếu hoặc sai thời lượng; không trộn file bị cắt.")
    repo.save_artifact(job_id, "background", instrumental, source_hash, setting_hash, sha256(instrumental, token))
    warnings.append("Demucs có thể còn sót giọng; cần nghe kiểm tra nhạc nền trước khi xuất bản.")
    return instrumental, warnings
