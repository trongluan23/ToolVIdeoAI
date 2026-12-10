"""Read model metadata only: never generate text or upload a transcript."""
import argparse
import json
import sys
from itertools import islice
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from providers.errors import provider_error
from storage.credentials import get_key
from utils.common import StudioError, atomic_json


def main():
    parser = argparse.ArgumentParser(description="Kiểm tra API key/model bằng metadata, không gọi dịch")
    parser.add_argument("--provider", choices=("gemini", "openai"), required=True)
    parser.add_argument("--model")
    parser.add_argument("--list-models", action="store_true", help="Chỉ liệt kê model; không tạo nội dung")
    parser.add_argument("--prompt-key", action="store_true", help="Nhập key tạm thời có che ký tự; không lưu key")
    parser.add_argument("--report", type=Path, default=ROOT / ".studio" / "provider-check.json")
    args = parser.parse_args()
    if not args.model and not args.list_models:
        parser.error("Cần --model hoặc --list-models")
    result = {"provider": args.provider, "model": args.model, "operation": "model_metadata_only", "generation_called": False}
    client = None
    try:
        if args.prompt_key:
            from getpass import getpass
            key = getpass("API key (hidden, not saved): ").strip()
        else:
            key = get_key(args.provider)
        if not key:
            raise StudioError("missing_api_key", "Chưa lưu API key trong Windows Credential Manager.")
        if args.provider == "gemini":
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=15000, retry_options=types.HttpRetryOptions(attempts=1)))
        else:
            from openai import OpenAI
            client = OpenAI(api_key=key, timeout=15, max_retries=0)
        try:
            if args.list_models:
                items = list(islice(client.models.list(), 100))
                result.update(ok=True, available_models=[m.name.removeprefix("models/") if args.provider == "gemini" else m.id
                                                        for m in items if args.provider != "gemini" or "generateContent" in (m.supported_actions or [])])
                result["note"] = "Metadata không đảm bảo quyền generateContent hoặc hạn mức miễn phí."
            else:
                item = client.models.get(model=args.model) if args.provider == "gemini" else client.models.retrieve(args.model)
                result.update(ok=True, model_found=True)
                if args.provider == "gemini":
                    result["supported_actions"] = item.supported_actions
        except Exception as exc:
            mapped = provider_error(exc)
            result.update(ok=False, error_code=mapped.code, message=str(mapped), http_status=getattr(exc, "code", None) or getattr(exc, "status_code", None))
            if mapped.code == "provider_model":
                try:
                    models = client.models.list()
                    result["available_models"] = [m.name if args.provider == "gemini" else m.id for m in islice(models, 60)]
                except Exception:
                    result["available_models"] = []
    except Exception as exc:
        mapped = exc if isinstance(exc, StudioError) else provider_error(exc)
        result.update(ok=False, error_code=mapped.code, message=str(mapped))
    finally:
        if client:
            client.close()
    atomic_json(args.report, result)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
