import pytest
from google.genai.errors import ClientError
from providers.errors import provider_error


@pytest.mark.parametrize("status,reason,expected", [
    (400, "API_KEY_INVALID", "provider_auth"), (401, "", "provider_auth"),
    (403, "", "provider_permission"), (404, "", "provider_model"),
    (429, "", "provider_quota"), (400, "", "provider_request"), (402, "", "provider_billing"),
])
def test_real_gemini_sdk_error_mapping(status, reason, expected):
    exc = ClientError(status, {"error": {"message": "SECRET-key https://private.example", "details": [{"reason": reason}]}})
    mapped = provider_error(exc)
    assert mapped.code == expected
    assert "SECRET" not in str(mapped) and "private.example" not in str(mapped)


def test_schema_and_restriction_errors_are_actionable():
    exc = ClientError(400, {"error": {"message": "Invalid response_json_schema SECRET"}})
    assert provider_error(exc).code == "provider_schema"
    exc = ClientError(403, {"error": {"details": [{"reason": "API_KEY_SERVICE_BLOCKED"}]}})
    assert provider_error(exc).code == "provider_key_restricted"
