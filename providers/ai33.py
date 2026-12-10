"""AI33/OpenSpeaker V3 REST adapter. No implicit generation retries.

Contract: https://openspeaker.ai/developers and /api-guide.txt.
Full task response shapes require verification with an account; unknown shapes
fail closed while retaining the accepted task ID.
"""
import http.client
import ipaddress
import json
import re
import socket
import ssl
from pathlib import Path
from urllib.parse import urlsplit

from utils.common import StudioError
from utils.validation import validate_url

API = "https://api.openspeaker.ai"
TASK_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")


def task_id(value):
    if not isinstance(value, str) or not TASK_ID.fullmatch(value):
        raise StudioError("ai33_response", "AI33 không trả mã xử lý hợp lệ. Không tự gửi yêu cầu tạo giọng lần nữa.")
    return value


class PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            raise StudioError("unsafe_address", "Từ chối kết nối AI33/CDN tới địa chỉ mạng riêng.")
        # Pin the already checked address; TLS still verifies the hostname.
        sock = socket.create_connection((addresses[0][4][0], self.port), self.timeout)
        try:
            self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise


def http_error(status):
    messages = {401: ("ai33_auth", "API key AI33 không hợp lệ. Lưu key AI33 trong Cài đặt → Giọng đọc."),
                403: ("ai33_access", "AI33 từ chối truy cập; kiểm tra quyền API và credits."),
                402: ("ai33_quota", "AI33 yêu cầu kiểm tra credits. Ứng dụng không tự nạp tiền."),
                429: ("ai33_quota", "AI33 giới hạn tần suất hoặc credits. Dừng và tiếp tục sau."),
                404: ("ai33_endpoint", "Không tìm thấy endpoint/mã xử lý AI33; kiểm tra tài liệu API hiện hành."),
                422: ("ai33_request", "AI33 từ chối cấu hình giọng hoặc văn bản. Kiểm tra voice ID.")}
    code, message = messages.get(status, ("ai33_http", f"AI33/CDN trả HTTP {status}; giữ checkpoint, không tự tạo lại giọng."))
    return StudioError(code, message)


class AI33:
    def __init__(self, key):
        if not isinstance(key, str) or not key.strip() or len(key) > 8192 or any(ord(c) < 33 for c in key):
            raise StudioError("ai33_auth", "API key AI33 có định dạng không hợp lệ; nhập lại trong Cài đặt → Giọng đọc.")
        self.key = key

    def _request(self, method, url, payload=None, authenticated=False):
        validate_url(url, source=False, resolve=False)
        parts = urlsplit(url)
        if authenticated and parts.hostname != "api.openspeaker.ai":
            raise StudioError("unsafe_provider", "Chỉ gửi API key tới API chính thức của OpenSpeaker.")
        connection = PublicHTTPS(parts.hostname, timeout=20)
        headers = {"Accept": "application/json" if authenticated else "audio/*", "User-Agent": "AI-Video-Studio/0.1"}
        if authenticated:
            headers["xi-api-key"] = self.key
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, parts.path + ("?" + parts.query if parts.query else ""), body, headers)
            return connection, connection.getresponse()
        except Exception:
            connection.close()
            raise

    def request_json(self, method, path, payload=None):
        connection = None
        try:
            connection, response = self._request(method, API + path, payload, authenticated=True)
            if response.status not in (200, 201, 202):
                raise http_error(response.status)
            raw = response.read(2 * 1024**2 + 1)
            if len(raw) > 2 * 1024**2:
                raise ValueError()
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, UnicodeError):
            raise StudioError("ai33_response", "Không đọc được phản hồi JSON AI33. Checkpoint được giữ lại.") from None
        except (OSError, http.client.HTTPException):
            raise StudioError("ai33_network", "Mất kết nối/timeout AI33. Không tự gửi lại yêu cầu tạo giọng có phí.") from None
        finally:
            if connection:
                connection.close()

    def submit(self, text, settings):
        value = self.request_json("POST", "/v3/text-to-speech", {"text": text, "voice_id": settings["voice_id"], "speed": settings["speed"]})
        data = value.get("data") if isinstance(value.get("data"), dict) else value
        return task_id(data.get("task_id"))

    def poll(self, remote_id):
        value = self.request_json("GET", "/v1/task/" + task_id(remote_id))
        data = value.get("data") if isinstance(value.get("data"), dict) else value
        returned_id = data.get("id", data.get("task_id"))
        if returned_id is not None and returned_id != remote_id:
            raise StudioError("ai33_response", "AI33 trả kết quả của mã xử lý khác. Giữ checkpoint, không tải audio nhầm task.")
        return data

    def download(self, url, destination, token, limits):
        connection = None
        destination = Path(destination)
        try:
            for _ in range(4):
                token.check()
                connection, response = self._request("GET", url)
                if response.status in (301, 302, 303, 307, 308):
                    from urllib.parse import urljoin
                    url = urljoin(url, response.getheader("Location", ""))
                    connection.close()
                    connection = None
                    continue
                if response.status != 200:
                    raise http_error(response.status)
                from core.media import check_space
                size = 0
                with destination.open("wb") as stream:
                    while block := response.read(65536):
                        token.check()
                        size += len(block)
                        if size > limits.max_bytes:
                            raise StudioError("size_limit", "Audio AI33 vượt giới hạn dung lượng.")
                        check_space(destination.parent, limits, len(block))
                        stream.write(block)
                if not size:
                    raise StudioError("ai33_audio", "AI33 trả file audio trống.")
                return
            raise StudioError("ai33_redirect", "Quá nhiều chuyển hướng khi tải audio AI33.")
        except (OSError, http.client.HTTPException):
            raise StudioError("ai33_download", "Không tải được audio AI33; mã xử lý được giữ để thử tải lại.") from None
        finally:
            if connection:
                connection.close()


def status_summary(result):
    """Only operational fields; never store text, keys or signed media URLs."""
    status = result.get("status", result.get("state", result.get("task_status")))
    safe_status = status if isinstance(status, str) and re.fullmatch(r"[A-Za-z_ -]{1,40}", status) else "unknown"
    progress = result.get("progress")
    return {"status": safe_status, "progress": progress if type(progress) in (int, float) and 0 <= progress <= 100 else None}


def audio_url(result):
    summary = status_summary(result)
    status = summary["status"].strip().lower().replace("-", "_").replace(" ", "_")
    if status in ("failed", "failure", "error", "cancelled", "canceled", "rejected", "expired"):
        raise StudioError("ai33_generation_failed", "Tác vụ AI33 thất bại. Kiểm tra lịch sử trên AI33; không tự tạo lại yêu cầu có phí.")
    if status in ("pending", "queued", "waiting", "processing", "running", "in_progress", "doing", "created", "initializing", "starting", "submitted"):
        return None
    for data in (result, result.get("metadata"), result.get("output"), result.get("result")):
        if isinstance(data, dict) and isinstance(data.get("audio_url"), str):
            return data["audio_url"]
    if status in ("completed", "done", "success", "succeeded"):
        raise StudioError("ai33_response", "AI33 báo xong nhưng chưa có audio_url được hỗ trợ. Giữ mã xử lý để kiểm tra, không tạo lại yêu cầu.")
    identity = result.get("id", result.get("task_id"))
    progress = summary["progress"]
    # A valid task envelope with unfinished progress is still processing, even
    # when AI33 introduces a new intermediate label. The caller bounds polling
    # by its timeout; this never authorizes submission or claims completion.
    if isinstance(identity, str) and TASK_ID.fullmatch(identity) and progress is not None and progress < 100:
        return None
    raise StudioError("ai33_response", "Chưa nhận diện được cấu trúc trạng thái AI33. Cần đối chiếu tài liệu trong tài khoản; không tự tạo lại yêu cầu.")
