"""Read an existing AI33 task only. Never submits generation or prints secrets."""
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from providers.ai33 import AI33, task_id
from storage.credentials import get_key
from storage.repository import Repository
from storage.workspace import Workspace
from core.narration import cache_paths, active_speech_text
from utils.common import StudioError, atomic_json


def shape(value, field="", depth=0):
    if depth > 8:
        return "depth-limit"
    if isinstance(value, dict):
        return {k: shape(v, k, depth + 1) for k, v in list(value.items())[:50] if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,50}", k)}
    if isinstance(value, list):
        return {"type": "list", "length": len(value), "sample": [shape(v, field, depth + 1) for v in value[:2]]}
    if isinstance(value, str):
        if field in ("status", "state", "task_status") and re.fullmatch(r"[A-Za-z_ -]{1,40}", value):
            return value
        if value.startswith("https://"):
            return {"type": "https-url", "host": urlsplit(value).hostname}
        return {"type": "string", "length": len(value)}
    if field in ("status", "status_code", "code", "progress", "success", "ok") and isinstance(value, (bool, int, float)):
        return value
    return {"type": type(value).__name__}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_id")
    parser.add_argument("--workspace", type=Path, default=ROOT / ".studio")
    parser.add_argument("--recover-audio", action="store_true", help="Tải/xuất audio của mã đã nhận; chặn tuyệt đối POST tạo giọng")
    args = parser.parse_args()
    workspace = Workspace(args.workspace)
    repo = Repository(workspace.root / "studio.db")
    try:
        job = repo.get(args.job_id)
        config = json.loads(job["config_json"])
        text = active_speech_text(repo, workspace, args.job_id)
        _, checkpoint = cache_paths(workspace.owned(args.job_id), text, config["tts"], input_format="srt" if config.get("tts_mode") == "srt" else "text")
        saved = json.loads(checkpoint.read_text(encoding="utf-8"))
        remote = task_id(saved["task_id"])
        key = get_key("ai33")
        if not key:
            raise StudioError("missing_api_key", "Không đọc được key AI33 đã lưu trong môi trường hiện tại.")
        result = AI33(key).request_json("GET", "/v1/task/" + remote)
        report = {"job_id": args.job_id, "generation_called": False, "response_shape": shape(result)}
        atomic_json(workspace.root / "ai33-status-shape.json", report)
        print(json.dumps(report, ensure_ascii=True))
        if args.recover_audio:
            from core.narration import run_narration
            from utils.common import CancellationToken
            from utils.config import Limits
            class ExistingTaskOnly(AI33):
                allow_submit = False
                def submit(self, *args, **kwargs):
                    raise StudioError("ai33_existing_only", "Công cụ khôi phục không được phép tạo giọng mới.")
            with workspace.lock():
                job = repo.get(args.job_id)
                if job["status"] not in ("failed", "cancelled", "interrupted") or config.get("next_action") != "tts":
                    raise StudioError("tts_state", "Chỉ khôi phục task tạo giọng đã dừng.")
                repo.update(args.job_id, "running", stage="tts", error_code=None, error_message=None)
                try:
                    output = run_narration(repo, workspace, args.job_id, config, CancellationToken(), Limits(**config["limits"]),
                                           lambda event: None, client=ExistingTaskOnly(key))
                except Exception as exc:
                    repo.update(args.job_id, "failed", error_code=exc.code if isinstance(exc, StudioError) else "tts_recovery_failed",
                                error_message=str(exc) if isinstance(exc, StudioError) else "Khôi phục audio thất bại; giữ mã xử lý để tiếp tục.")
                    raise
            print(json.dumps({"job_id": args.job_id, "output": str(output), "generation_called": False}, ensure_ascii=True))
        return 0
    except StudioError as exc:
        print(json.dumps({"error_code": exc.code, "message": str(exc)}, ensure_ascii=True))
        return 1
    finally:
        repo.close()


if __name__ == "__main__":
    raise SystemExit(main())
