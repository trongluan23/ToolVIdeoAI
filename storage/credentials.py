from utils.common import StudioError

SERVICE = "AI Video Studio"
PROVIDERS = {"openai", "gemini", "ai33"}


def keyring_backend():
    import keyring
    backend = keyring.get_keyring()
    # Never silently fall back to an installed plaintext keyring implementation.
    if not type(backend).__module__.startswith("keyring.backends.Windows"):
        raise StudioError("credential_backend", "Cần Windows Credential Manager để lưu thông tin xác thực an toàn.")
    return backend


def save_key(provider, secret):
    if provider not in PROVIDERS or not secret.strip():
        raise StudioError("invalid_api_key", "Provider/API key không hợp lệ.")
    try:
        keyring_backend().set_password(SERVICE, provider, secret.strip())
    except StudioError:
        raise
    except Exception:
        raise StudioError("credential_write", "Không lưu được API key vào Windows Credential Manager.") from None


def get_key(provider):
    if provider not in PROVIDERS:
        raise StudioError("invalid_provider", "Provider dịch không hợp lệ.")
    try:
        return keyring_backend().get_password(SERVICE, provider)
    except StudioError:
        raise
    except Exception:
        raise StudioError("credential_read", "Không đọc được API key từ Windows Credential Manager.") from None
