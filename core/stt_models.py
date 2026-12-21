"""Find local faster-whisper models. Never downloads anything."""
import json
import os
from pathlib import Path

from utils.common import atomic_json

# Offered in the first-run dialog: name -> (description, approximate bytes).
OFFERED = {
    "large-v3-turbo": ("Chính xác hơn, nên dùng cho video tiếng Trung", 1_622_000_000),
    "small": ("Nhẹ hơn, kém chính xác hơn", 486_000_000),
}
REPOS = {"large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo", "turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo"}


def repo_id(name):
    return name if "/" in name else REPOS.get(name, f"Systran/faster-whisper-{name}")


def is_model(path):
    path = Path(path)
    return all((path / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json"))


def models_root(workspace_root):
    return Path(workspace_root) / "models"


def model_directory(workspace_root, name):
    return models_root(workspace_root) / ("faster-whisper-" + name.replace("/", "--"))


def find(name, workspace_root):
    """Return something WhisperModel can load offline, or None when a download is needed."""
    name = (name or "").strip()
    if not name:
        return None
    if is_model(name):
        return name
    if Path(name).is_absolute():
        return None
    local = model_directory(workspace_root, name)
    if is_model(local):
        return str(local)
    hub = os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"
    snapshots = Path(hub) / ("models--" + repo_id(name).replace("/", "--")) / "snapshots"
    return next((str(p) for p in snapshots.glob("*") if is_model(p)), None)


def remember(workspace_root, model):
    atomic_json(Path(workspace_root) / "stt-model.json", {"model": str(model)})


def remembered(workspace_root):
    try:
        model = json.loads((Path(workspace_root) / "stt-model.json").read_text(encoding="utf-8"))["model"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return find(model, workspace_root) if isinstance(model, str) else None
