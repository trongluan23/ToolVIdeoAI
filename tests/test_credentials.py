import pytest
from storage import credentials
from utils.common import StudioError


def test_keyring_rejects_plaintext_backend(monkeypatch):
    import keyring
    class Plaintext:
        pass
    monkeypatch.setattr(keyring, "get_keyring", lambda: Plaintext())
    with pytest.raises(StudioError) as error:
        credentials.save_key("openai", "secret")
    assert error.value.code == "credential_backend"


def test_keyring_does_not_serialize_secrets(monkeypatch):
    calls = []
    class Vault:
        def set_password(self, *args):
            calls.append(args)
        def get_password(self, *args):
            return "secret"
    monkeypatch.setattr(credentials, "keyring_backend", lambda: Vault())
    credentials.save_key("openai", "secret")
    assert credentials.get_key("openai") == "secret"
    assert calls == [(credentials.SERVICE, "openai", "secret")]
