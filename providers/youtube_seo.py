"""Real OpenAI / Gemini adapters for structured YouTube SEO generation."""
from core.youtube_seo import SEO_SCHEMA, SEO_SYSTEM_INSTRUCTION
from providers.errors import provider_error
from utils.common import StudioError


class OpenAISeoGenerator:
    def __init__(self, key, model, client=None, max_output_tokens=2500):
        if client is None:
            from openai import OpenAI
            client = OpenAI(api_key=key, timeout=45, max_retries=0)
        self.client, self.model, self.max_output_tokens = client, model, max_output_tokens

    def generate(self, payload_json):
        try:
            response = self.client.responses.create(
                model=self.model, store=False, max_output_tokens=self.max_output_tokens,
                instructions=SEO_SYSTEM_INSTRUCTION, input=payload_json,
                text={"format": {"type": "json_schema", "name": "youtube_seo", "strict": True, "schema": SEO_SCHEMA}},
            )
            if getattr(response, "status", None) == "incomplete":
                raise StudioError("seo_truncated", "Phản hồi SEO chạm giới hạn độ dài; thử lại.")
            return response.output_text
        except StudioError:
            raise
        except Exception as exc:
            raise provider_error(exc) from None

    def close(self):
        self.client.close()


class GeminiSeoGenerator:
    def __init__(self, key, model, client=None, max_output_tokens=2500):
        if client is None:
            from google import genai
            from google.genai import types
            client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(timeout=45000, retry_options=types.HttpRetryOptions(attempts=1)),
            )
        self.client, self.model, self.max_output_tokens = client, model, max_output_tokens

    def generate(self, payload_json):
        try:
            response = self.client.models.generate_content(
                model=self.model, contents=payload_json,
                config={
                    "system_instruction": SEO_SYSTEM_INSTRUCTION,
                    "response_mime_type": "application/json",
                    "response_json_schema": SEO_SCHEMA,
                    "max_output_tokens": self.max_output_tokens,
                },
            )
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                reason = getattr(candidates[0], "finish_reason", None)
                if getattr(reason, "name", str(reason)).split(".")[-1] == "MAX_TOKENS":
                    raise StudioError("seo_truncated", "Phản hồi SEO chạm giới hạn độ dài; thử lại.")
            return response.text or ""
        except StudioError:
            raise
        except Exception as exc:
            raise provider_error(exc) from None

    def close(self):
        self.client.close()


def make_seo_generator(provider, model):
    from storage.credentials import get_key
    key = get_key(provider)
    if not key:
        raise StudioError("missing_api_key", "Chưa có API key trong Windows Credential Manager. Mở Cài đặt để lưu key.")
    if provider == "openai":
        return OpenAISeoGenerator(key, model)
    if provider == "gemini":
        return GeminiSeoGenerator(key, model)
    raise StudioError("invalid_provider", "Provider AI không được hỗ trợ.")
