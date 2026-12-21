"""Download one speech model after the user agreed; prints JSON progress lines."""
import argparse
import json
import os
import shutil
import threading
from pathlib import Path

from core.stt_models import is_model, model_directory, models_root, repo_id
from utils.common import StudioError

PATTERNS = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]


def emit(**event):
    print(json.dumps(event), flush=True)


def folder_size(path):
    total = 0
    for p in path.rglob("*"):
        try:
            total += p.stat().st_size if p.is_file() else 0
        except OSError:
            pass
    return total


def download(name, workspace_root):
    target = model_directory(workspace_root, name)
    if is_model(target):
        return target
    # Plain HTTPS keeps partial files on disk, so progress is visible and downloads resume.
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    from fnmatch import fnmatch
    from huggingface_hub import HfApi, snapshot_download
    files = [f for f in HfApi().model_info(repo_id(name), files_metadata=True).siblings
             if any(fnmatch(f.rfilename, pattern) for pattern in PATTERNS)]
    total = sum(f.size or 0 for f in files)
    partial = models_root(workspace_root) / ("dl-" + name.replace("/", "--"))
    partial.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(partial).free < total - folder_size(partial) + 500_000_000:
        raise StudioError("disk_space", f"Không đủ ổ đĩa để tải model; cần trống khoảng {(total + 500_000_000) / 1e9:.1f} GB.")
    done = threading.Event()

    def report():
        while not done.wait(0.5):
            emit(downloaded=min(folder_size(partial), total), total=total)
    thread = threading.Thread(target=report, daemon=True)
    thread.start()
    try:
        snapshot_download(repo_id(name), local_dir=str(partial), allow_patterns=PATTERNS)
    finally:
        done.set()
        thread.join()
    if not is_model(partial):
        raise StudioError("model_incomplete", "Model tải về thiếu file. Hãy thử tải lại.")
    shutil.rmtree(target, ignore_errors=True)
    partial.rename(target)
    return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    try:
        emit(path=str(download(args.name, args.workspace.resolve())))
        return 0
    except StudioError as exc:
        emit(error=str(exc))
    except Exception as exc:
        emit(error="Không tải được model. Kiểm tra Internet, tường lửa và dung lượng ổ đĩa rồi thử lại; phần đã tải được giữ lại.", kind=type(exc).__name__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
