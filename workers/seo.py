"""Isolated worker subprocess for generating YouTube SEO via configured AI provider."""
import argparse, json
from pathlib import Path

from core.youtube_seo import build_seo_payload, collect_video_context, resolve_effective_format, save_seo_package, validate_seo_package
from providers.youtube_seo import make_seo_generator
from storage.repository import Repository
from storage.seo_settings import load_seo_settings, validate_seo_settings
from storage.translation_settings import read_service
from storage.workspace import Workspace
from utils.common import StudioError


def run_seo(workspace_root, job_id, options=None):
    ws = Workspace(workspace_root)
    repo = Repository(ws.root / "studio.db")
    try:
        svc = read_service(ws)
        if not svc:
            raise StudioError("missing_service", "Chưa cấu hình dịch vụ AI (Gemini/OpenAI) trong Cài đặt → Dịch thuật.")
        opts = validate_seo_settings(options if options is not None else load_seo_settings(ws))
        ctx = collect_video_context(repo, ws, job_id)
        fmt = resolve_effective_format(ctx, opts)
        gen = make_seo_generator(svc["provider"], svc["model"])
        try:
            raw = gen.generate(build_seo_payload(ctx, opts))
        finally:
            gen.close()
        pkg = validate_seo_package(raw, video_format=fmt, duration=ctx.get("duration"))
        jp, tp = save_seo_package(repo, ws, job_id, pkg, opts)
        return {"ok": True, "provider": svc["provider"], "model": svc["model"], "json_path": str(jp), "txt_path": str(tp), "package": pkg}
    finally:
        repo.db.close()


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--workspace", required=True); p.add_argument("--job-id", required=True); p.add_argument("--options-file")
    args = p.parse_args(argv)
    try:
        opts = json.loads(Path(args.options_file).read_text(encoding="utf-8")) if args.options_file else None
        print(json.dumps(run_seo(args.workspace, args.job_id, opts), ensure_ascii=False))
        return 0
    except StudioError as exc:
        print(json.dumps({"ok": False, "code": exc.code, "message": str(exc)}, ensure_ascii=False))
        return 1
    except Exception:
        print(json.dumps({"ok": False, "code": "seo_failed", "message": "Không tạo được nội dung SEO YouTube; kiểm tra mạng và cấu hình AI."}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
