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


@pytest.mark.parametrize("module", ["keyring.backends.Windows", "keyring.backends.macOS", "keyring.backends.SecretService"])
def test_os_keyrings_are_accepted(monkeypatch, module):
    import keyring
    Vault = type("Keyring", (), {"__module__": module, "set_password": lambda self, *a: None})
    monkeypatch.setattr(keyring, "get_keyring", lambda: Vault())
    credentials.save_key("gemini", "secret")


@pytest.mark.parametrize("module", ["keyring.backends.fail", "keyrings.alt.file", "keyring.backends.null", "keyring.backends.macOSfake"])
def test_insecure_keyrings_are_rejected(monkeypatch, module):
    import keyring
    Vault = type("Keyring", (), {"__module__": module, "set_password": lambda self, *a: None})
    monkeypatch.setattr(keyring, "get_keyring", lambda: Vault())
    with pytest.raises(StudioError) as error:
        credentials.save_key("gemini", "secret")
    assert error.value.code == "credential_backend" and credentials.store_name() in str(error.value)
