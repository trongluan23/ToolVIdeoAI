"""Isolated worker subprocess for generating YouTube SEO via configured AI provider."""
import argparse
import json
from pathlib import Path

from core.youtube_seo import (
    build_seo_payload,
    collect_video_context,
    resolve_effective_format,
    save_seo_package,
    validate_seo_package,
)
from providers.youtube_seo import make_seo_generator
from storage.repository import Repository
from storage.seo_settings import load_seo_settings, validate_seo_settings
from storage.translation_settings import read_service
from storage.workspace import Workspace
from utils.common import StudioError


def run_seo(workspace_root, job_id, options=None):
    workspace = Workspace(workspace_root)
    repo = Repository(workspace.root / "studio.db")
    try:
        service = read_service(workspace)
        if not service:
            raise StudioError("missing_service", "Chưa cấu hình dịch vụ AI (Gemini/OpenAI) trong Cài đặt → Dịch thuật.")
        opts = validate_seo_settings(options if options is not None else load_seo_settings(workspace))
        context = collect_video_context(repo, workspace, job_id)
        effective_format = resolve_effective_format(context, opts)
        payload = build_seo_payload(context, opts)
        generator = make_seo_generator(service["provider"], service["model"])
        try:
            raw = generator.generate(payload)
        finally:
            generator.close()
        package = validate_seo_package(raw, video_format=effective_format, duration=context.get("duration"))
        json_path, txt_path = save_seo_package(repo, workspace, job_id, package, opts)
        return {
            "ok": True,
            "provider": service["provider"],
            "model": service["model"],
            "json_path": str(json_path),
            "txt_path": str(txt_path),
            "package": package,
        }
    finally:
        repo.db.close()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--options-file")
    args = parser.parse_args(argv)
    try:
        opts = json.loads(Path(args.options_file).read_text(encoding="utf-8")) if args.options_file else None
        result = run_seo(args.workspace, args.job_id, opts)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except StudioError as exc:
        print(json.dumps({"ok": False, "code": exc.code, "message": str(exc)}, ensure_ascii=False))
        return 1
    except Exception:
        print(json.dumps({"ok": False, "code": "seo_failed", "message": "Không tạo được nội dung SEO YouTube; kiểm tra mạng và cấu hình AI."}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
