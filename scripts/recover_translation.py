"""Recover durable translation cache without constructing any cloud provider."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.incremental_translation import restore_cached_translation
from storage.repository import Repository
from storage.workspace import Workspace
from utils.common import StudioError, atomic_json


def main():
    parser = argparse.ArgumentParser(description="Khôi phục bản dịch tạm từ cache, không gọi API")
    parser.add_argument("job_id")
    parser.add_argument("--workspace", type=Path, default=ROOT / ".studio")
    args = parser.parse_args()
    workspace = Workspace(args.workspace)
    with workspace.lock():
        repo = Repository(workspace.root / "studio.db")
        try:
            job = repo.get(args.job_id)
            if job["mode"] != "translate" or job["status"] == "running":
                raise StudioError("recovery_state", "Chỉ khôi phục cache cho job dịch đã dừng.")
            directory = workspace.owned(args.job_id)
            config = json.loads(job["config_json"])
            data = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
            restore_cached_translation(data["segments"], config.get("translation", {}), directory)
            partial = json.loads((directory / "translation.partial.json").read_text(encoding="utf-8"))
            from storage.output_paths import output_directory
            output = output_directory(config,"transcripts") / f"{args.job_id}.translation.partial.json"
            atomic_json(output, partial)
            repo.update(args.job_id, output_path=str(output))
            print(json.dumps({"job_id": args.job_id, "completed_segments": partial["completed_segments"],
                              "total_segments": partial["total_segments"], "output": str(output), "generation_called": False}, ensure_ascii=True))
        finally:
            repo.close()


if __name__ == "__main__":
    main()
