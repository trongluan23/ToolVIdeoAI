import os
import sys

from utils.common import StudioError

SERVICE = "AI Video Studio"
PROVIDERS = {"openai", "gemini", "ai33"}
# Only OS-encrypted stores; never a plaintext or "fail" keyring backend.
SECURE_BACKENDS = {"keyring.backends.Windows": "Windows Credential Manager",
                   "keyring.backends.macOS": "macOS Keychain",
                   "keyring.backends.SecretService": "Secret Service",
                   "keyring.backends.libsecret": "Secret Service"}


def store_name():
    """Human name of this platform's secure credential store, for messages and tooltips."""
    return "Windows Credential Manager" if os.name == "nt" else "macOS Keychain" if sys.platform == "darwin" else "Secret Service"


def keyring_backend():
    import keyring
    backend = keyring.get_keyring()
    module = type(backend).__module__
    if not any(module == name or module.startswith(name + ".") for name in SECURE_BACKENDS):
        raise StudioError("credential_backend", f"Cần {store_name()} để lưu thông tin xác thực an toàn.")
    return backend


def save_key(provider, secret):
    if provider not in PROVIDERS or not secret.strip():
        raise StudioError("invalid_api_key", "Provider/API key không hợp lệ.")
    try:
        keyring_backend().set_password(SERVICE, provider, secret.strip())
    except StudioError:
        raise
    except Exception:
        raise StudioError("credential_write", f"Không lưu được API key vào {store_name()}.") from None


def get_key(provider):
    if provider not in PROVIDERS:
        raise StudioError("invalid_provider", "Provider dịch không hợp lệ.")
    try:
        return keyring_backend().get_password(SERVICE, provider)
    except StudioError:
        raise
    except Exception:
        raise StudioError("credential_read", f"Không đọc được API key từ {store_name()}.") from None
