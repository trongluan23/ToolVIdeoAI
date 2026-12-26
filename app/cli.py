import argparse, json, signal, sys, threading
from dataclasses import asdict
from pathlib import Path

from core.downloader import download
from core.pipeline import run_job
from storage.repository import Repository
from storage.workspace import Workspace
from utils.common import CancellationToken, StudioError
from utils.config import Limits
from utils.dependencies import doctor, require_media_tools
from utils.runtime import default_output, default_workspace
from utils.validation import extract_url, normalize_source_url, validate_url


def parser():
    p = argparse.ArgumentParser(description="AI Video Studio — Sprint 1: tải và nhập video (native CLI)")
    p.add_argument("--workspace", type=Path, default=default_workspace(), help="Thư mục dữ liệu ứng dụng")
    p.add_argument("--cancel-file", type=Path, help=argparse.SUPPRESS)
    p.add_argument("--keep-queue", action="store_true", help=argparse.SUPPRESS)
    commands = p.add_subparsers(dest="command", required=True)
    for name, text in (("doctor", "Kiểm tra môi trường"), ("jobs", "Lịch sử công việc"), ("gui", "Mở giao diện desktop PySide6")):
        c = commands.add_parser(name, help=text)
        if name == "doctor":
            c.add_argument("--check-https", metavar="URL", help="Thử kết nối HTTPS (kiểm tra chứng chỉ) tới URL")
            c.add_argument("--check-webengine", action="store_true", help="Thử mở trình duyệt nhúng QtWebEngine (dùng cho Douyin)")
            c.add_argument("--check-keyring", action="store_true", help="Cho biết kho khóa bảo mật của hệ điều hành có dùng được không")
    defaults = Limits()
    for name in ("analyze", "download", "import", "process"):
        c = commands.add_parser(name)
        c.add_argument("source", help="URL HTTPS hoặc file local" if name == "process" else "File local" if name == "import" else "URL HTTPS")
        c.add_argument("--confirm-rights", action="store_true", help="Xác nhận có quyền tải và chuyển thể nội dung")
        c.add_argument("--output", type=Path, default=default_output())
        c.add_argument("--max-bytes", type=int, default=defaults.max_bytes)
        c.add_argument("--max-duration", type=int, default=defaults.max_duration, help="Giây")
        c.add_argument("--min-free-bytes", type=int, default=defaults.min_free_bytes)
        c.add_argument("--timeout", type=int, default=defaults.timeout, help="Giây cho bộ tải")
        c.add_argument("--cookies", type=Path, default=None, help="File cookies.txt (Netscape) cho Douyin/Bilibili/YouTube")
        c.add_argument("--cookies-from-browser", choices=("firefox", "edge", "chrome", "brave"), default=None, help="Đọc cookie trực tiếp từ trình duyệt")
        if name == "process":
            
            c.add_argument("--mode", choices=("transcribe", "translate"), default="transcribe")
            c.add_argument("--model", default="small")
            c.add_argument("--device", choices=("cpu", "cuda", "auto"), default="cpu")
            c.add_argument("--language", default="", help="Để trống để tự nhận diện")
            c.add_argument("--allow-model-download", action="store_true")
            c.add_argument("--ocr-subtitles", action="store_true", help="Đối chiếu phụ đề Trung ở dải dưới bằng OCR local đã cài")
            c.add_argument("--uncertainty-mode", choices=("strict", "approximate"), default="approximate", help="Dịch sát hoặc cho phép gần nghĩa có đánh dấu khi nguồn chưa rõ")
            c.add_argument("--cloud-consent", action="store_true", help="Đồng ý gửi transcript và chi phí tối đa 3 lần thử/nhóm")
            c.add_argument("--provider", choices=("openai", "gemini"), default="openai")
            c.add_argument("--translation-model", default=None)
            c.add_argument("--target", default="vi")
            c.add_argument("--glossary", type=Path)
            c.add_argument("--batch-size", type=int, default=40)
            c.add_argument("--max-words", type=int, default=3000)
            c.add_argument("--max-chars", type=int, default=8000)
            c.add_argument("--max-output-tokens", type=int, default=8192)
            c.add_argument("--separate-vocals", action="store_true")
    c = commands.add_parser("resume", help="Tiếp tục job bị hủy/lỗi/gián đoạn từ checkpoint hợp lệ")
    c.add_argument("job_id"); c.add_argument("--confirm-rights", action="store_true")
    c = commands.add_parser("narrate", help="Tạo giọng khớp timeline và Bản sửa trên cùng task")
    c.add_argument("job_id")
    c.add_argument("--provider", choices=("ai33", "vieneu"), default=None, help="Dịch vụ giọng: ai33 (cloud) hoặc vieneu (trên máy); bỏ trống để dùng dịch vụ đã lưu trong GUI")
    c.add_argument("--voice-id", default=None, help="Voice ID AI33 hoặc tên giọng VieNeu; bỏ trống để dùng giọng đã lưu cho dịch vụ đó")
    c.add_argument("--device", choices=("auto", "cuda", "cpu"), default=None, help="Thiết bị VieNeu (mặc định auto: GPU nếu có)")
    c.add_argument("--allow-voice-model-download", action="store_true", help="Cho phép tải model VieNeu (~1 GB) nếu máy chưa có")
    c.add_argument("--speed", type=float, default=None, help="SRT chỉ hỗ trợ 1.0; AI33 tự căn thời gian")
    c.add_argument("--cloud-consent", action="store_true", help="Đồng ý gửi một SRT toàn bản dịch tới AI33; sửa SRT cần tạo lại toàn file, có thể trừ credits")
    c.add_argument("--confirm-rights", action="store_true")
    c.add_argument("--keep-background", action=argparse.BooleanOptionalAction, default=None, help="Giữ nhạc nền bằng stem Demucs đã xác minh")
    c.add_argument("--background-gain", type=float, default=None, help="Âm lượng nền từ 0 đến 1")
    c.add_argument("--background-source", choices=("original", "demucs"), default=None, help="Giữ âm thanh gốc và giảm khi có lời, hoặc tách nhạc Demucs")
    c.add_argument("--no-ducking", action="store_true", help="Không giảm nhạc khi có lời đọc")
    c.add_argument("--separation-device", choices=("cpu", "cuda", "auto"), default=None)
    c.add_argument("--allow-separation-model-download", action="store_true", help="Cho phép tải model Demucs cho lần chạy này")
    c = commands.add_parser("seo", help="Tạo tiêu đề, mô tả, mốc thời gian, hashtag & tags SEO YouTube cho task")
    c.add_argument("job_id")
    c.add_argument("--prompt-only", action="store_true", help="Chỉ in prompt SEO miễn phí để dán vào ChatGPT/Gemini web, không gọi API")
    c.add_argument("--cloud-consent", action="store_true", help="Đồng ý gửi lời thoại lên AI cloud để tạo SEO YouTube")
    c.add_argument("--category", choices=("animation", "review", "knowledge", "entertainment", "general"), default=None)
    c.add_argument("--video-format", choices=("auto", "long", "shorts"), default=None)
    return p


def progress(event):
    print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    if args.command == "gui":
        try:
            from app.desktop import main as desktop_main
        except ImportError:
            from utils.runtime import venv_python
            print(f"Thiếu dependency giao diện. Chạy: {venv_python()} -m pip install -e '.[desktop,translation,speech]'", file=sys.stderr)
            return 1
        return desktop_main(args.workspace)
    token = CancellationToken()
    old_handler = signal.signal(signal.SIGINT, lambda *_: token.cancel())
    repo, finished = None, threading.Event()
    if args.cancel_file:
        def watch_cancel():
            while not finished.wait(0.1):
                if args.cancel_file.exists():
                    token.cancel(); break
        threading.Thread(target=watch_cancel, daemon=True).start()
    try:
        if args.command == "doctor":
            from utils.dependencies import check_https, check_keyring, check_webengine
            info = doctor()
            if args.check_https: info["https"] = check_https(args.check_https)
            if args.check_webengine: info["webengine"] = check_webengine()
            if args.check_keyring: info["keyring"] = check_keyring()
            print(json.dumps(info, ensure_ascii=False, indent=2)); return 0
        if args.command not in ("jobs", "seo") and not args.confirm_rights:
            raise StudioError("rights_required", "Cần --confirm-rights để xác nhận quyền tải/chuyển thể nội dung.")
        workspace = Workspace(args.workspace)
        with workspace.lock():
            repo = Repository(workspace.root / "studio.db")
            repo.recover(include_queued=not args.keep_queue)
            if args.command == "jobs":
                print(json.dumps(repo.list(), ensure_ascii=False, indent=2)); return 0
            if args.command == "seo":
                from core.youtube_seo import build_free_prompt, collect_video_context
                from storage.seo_settings import load_seo_settings
                opts = load_seo_settings(workspace)
                if args.category: opts["category"] = args.category
                if args.video_format: opts["video_format"] = args.video_format
                if args.prompt_only:
                    print(build_free_prompt(collect_video_context(repo, workspace, args.job_id), opts))
                    return 0
                if not args.cloud_consent:
                    raise StudioError("cloud_consent", "Tạo SEO bằng AI cần --cloud-consent (hoặc dùng --prompt-only miễn phí).")
                from workers.seo import run_seo
                res = run_seo(workspace.root, args.job_id, opts)
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 0
            if args.command == "narrate":
                from core.narration import prepare_narration
                from storage.narration_settings import load_mix, load_settings, load_voices, validate_mix, validate_settings
                stored = load_settings(workspace) if (workspace.root / "narration-settings.json").exists() else None
                provider = args.provider or (stored["provider"] if stored else "ai33")
                settings = dict(load_voices(workspace).get(provider) or {"provider": provider})
                if args.voice_id:
                    settings["voice_id"] = args.voice_id
                if args.device:
                    settings["device"] = args.device
                if provider == "ai33" and not args.cloud_consent:
                    raise StudioError("tts_consent", "Cần --cloud-consent để gửi bản dịch và chấp thuận credits AI33.")
                if args.speed is not None:
                    if args.speed != 1:
                        raise StudioError("srt_speed", "SRT dùng tốc độ 1.0. Rút gọn lời hoặc sửa timestamp để điều chỉnh nhịp đọc.")
                    settings["speed"] = args.speed
                job_id, mix = args.job_id, load_mix(workspace)
                for attr, key in (("background_source", "source"), ("keep_background", "enabled"), ("background_gain", "gain"), ("separation_device", "device")):
                    if (val := getattr(args, attr)) is not None:
                        mix[key] = val
                if args.no_ducking: mix["ducking"] = False
                mix["allow_model_download"] = args.allow_separation_model_download
                prepare_narration(repo, workspace, job_id, validate_settings(settings), mix=validate_mix(mix),
                                  allow_model_download=args.allow_voice_model_download)
            elif args.command == "resume":
                job_id = args.job_id
            else:
                limits = Limits(args.max_bytes, args.max_duration, args.min_free_bytes, args.timeout)
                local, url = None, None
                extracted = extract_url(args.source)
                if args.command == "import" or (args.command == "process" and not extracted):
                    local = Path(args.source).resolve()
                    if not local.is_file(): raise StudioError("missing_source", "Không tìm thấy file local.")
                else:
                    url = validate_url(normalize_source_url(extracted or args.source))
                from storage.download_settings import resolve_download_settings, validate_download_settings
                dl_opts = resolve_download_settings(workspace, require_existing_file=bool(url))
                if args.cookies is not None:
                    dl_opts = validate_download_settings({"cookie_source": "file", "cookie_file": str(args.cookies)})
                elif args.cookies_from_browser:
                    dl_opts = validate_download_settings({"cookie_source": args.cookies_from_browser, "cookie_file": ""})
                require_media_tools()
                job_id, directory = workspace.create()
                if args.command == "analyze":
                    print(json.dumps(download(url, directory, limits, token, action="analyze", download_options=dl_opts, workspace_root=workspace.root), ensure_ascii=False, indent=2)); return 0
                config = {"limits": asdict(limits), "output_dir": str(args.output.resolve()), "rights_confirmed": True}
                if url and dl_opts["cookie_source"] != "none":
                    config["download"] = dl_opts
                if args.command == "process":
                    from providers.translation import DEFAULT_MODELS
                    if args.mode == "translate" and not args.cloud_consent:
                        raise StudioError("cloud_consent", "Dịch cloud cần --cloud-consent để đồng ý gửi transcript và chi phí.")
                    glossary = json.loads(args.glossary.read_text(encoding="utf-8")) if args.glossary else {}
                    config.update(
                        mode=args.mode, cloud_consent=args.cloud_consent, separate_vocals=args.separate_vocals,
                        stt={"model": args.model, "device": args.device, "language": args.language,
                             "allow_model_download": args.allow_model_download, "ocr": args.ocr_subtitles},
                        translation={"provider": args.provider, "model": args.translation_model or DEFAULT_MODELS[args.provider],
                                     "target": args.target, "glossary": glossary, "batch_size": args.batch_size,
                                     "max_words": args.max_words, "max_chars": args.max_chars, "max_output_tokens": args.max_output_tokens,
                                     "quality_policy": "faithful-context-v2", "uncertainty_mode": args.uncertainty_mode},
                    )
                repo.create(job_id, url, str(local) if local else None, config, directory)
            print(json.dumps({"job_id": job_id}), file=sys.stderr, flush=True)
            output = run_job(repo, workspace, job_id, token, progress)
            print(json.dumps({"job_id": job_id, "output": str(output)}, ensure_ascii=False))
            return 0
    except StudioError as exc:
        print(json.dumps({"error_code": exc.code, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 130 if exc.code == "cancelled" else 1
    except (OSError, ValueError):
        print(json.dumps({"error_code": "configuration_or_io", "message": "Kiểm tra đường dẫn, quyền ghi và các giới hạn cấu hình."}, ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        finished.set(); signal.signal(signal.SIGINT, old_handler)
        if repo: repo.close()


if __name__ == "__main__":
    raise SystemExit(main())
