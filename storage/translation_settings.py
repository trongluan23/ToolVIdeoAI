"""One translation service per workspace; job fields record execution snapshots."""
import json

from providers.translation import DEFAULT_MODELS
from utils.common import StudioError, atomic_json


def validate_service(value):
    if not isinstance(value, dict) or value.get("provider") not in DEFAULT_MODELS:
        raise StudioError("invalid_provider", "Chọn dịch vụ dịch dùng chung hợp lệ.")
    model = value.get("model")
    if not isinstance(model, str) or not model.strip() or len(model) > 160:
        raise StudioError("invalid_model", "Nhập model dịch dùng chung hợp lệ.")
    return {"provider": value["provider"], "model": model.strip()}


def read_service(workspace):
    path = workspace.root / "translation-provider.json"
    if not path.exists():
        return None
    try:
        return validate_service(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError):
        raise StudioError("translation_settings", "Không đọc được dịch vụ dịch dùng chung. Kiểm tra Cài đặt.") from None


def save_service(workspace, value):
    service = validate_service(value)
    atomic_json(workspace.root / "translation-provider.json", service)
    return service


def initialize_service(workspace, repo, fallback=None):
    service = read_service(workspace)
    if service:
        return service
    settings_path = workspace.root / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    candidate = settings.get("translation", {})
    if candidate.get("provider") not in DEFAULT_MODELS or not candidate.get("model"):
        # Migrate installations which saved STT only: retain the service proven
        # by a finished translation instead of silently falling back to OpenAI.
        working = [job for job in repo.list() if job["mode"] == "translate" and job["status"] in ("completed", "awaiting_review")]
        candidate = json.loads(working[0]["config_json"]).get("translation", {}) if working else fallback or {"provider": "openai", "model": DEFAULT_MODELS["openai"]}
    return save_service(workspace, candidate)


def synchronize_jobs(repo, service):
    for job in repo.list():
        if job["mode"] == "translate" and job["status"] in ("queued", "failed", "cancelled", "interrupted"):
            repo.use_translation_service(job["id"], service)
