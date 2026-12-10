"""Actionable fixed messages without persisting arbitrary SDK responses."""
from utils.common import StudioError


def provider_error(exc):
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    details = getattr(exc, "details", {})
    error = details.get("error", details) if isinstance(details, dict) else {}
    reasons = {item.get("reason") for item in error.get("details", []) if isinstance(item, dict)} if isinstance(error, dict) else set()
    # Inspect only in memory; never copy these strings into the returned message.
    text = str(getattr(exc, "message", None) or exc).lower()
    if reasons & {"API_KEY_INVALID", "API_KEY_EXPIRED"} or any(s in text for s in ("api key not valid", "api key expired", "invalid api key", "incorrect api key")):
        return StudioError("provider_auth", "API key không hợp lệ hoặc đã hết hạn. Tạo key mới đúng provider và lưu lại trong Cài đặt.")
    if "reported as leaked" in text or "api key was leaked" in text:
        return StudioError("provider_auth", "Provider đã khóa API key bị báo lộ. Thu hồi key cũ và lưu key mới trong Cài đặt.")
    if status == 401:
        return StudioError("provider_auth", "Xác thực thất bại (HTTP 401). Kiểm tra API key đúng provider và lưu lại trong Cài đặt.")
    if status == 402 or reasons & {"BILLING_DISABLED", "PROJECT_BILLING_DISABLED"}:
        return StudioError("provider_billing", "Provider yêu cầu kiểm tra billing/tín dụng. Không tự bật thanh toán; kiểm tra tài khoản hoặc chọn phương án khác.")
    if status == 403:
        if reasons & {"API_KEY_SERVICE_BLOCKED", "API_KEY_IP_ADDRESS_BLOCKED", "API_KEY_HTTP_REFERRER_BLOCKED"}:
            return StudioError("provider_key_restricted", "Giới hạn của API key đang chặn yêu cầu. Kiểm tra API được phép, IP hoặc HTTP referrer trong cấu hình key.")
        if "SERVICE_DISABLED" in reasons:
            return StudioError("provider_api_disabled", "API cần dùng chưa được bật trên dự án của key. Kiểm tra cấu hình dự án trước khi thử lại.")
        return StudioError("provider_permission", "Truy cập bị từ chối (HTTP 403). Kiểm tra quyền model, giới hạn API key, API đã bật và khu vực của tài khoản.")
    if status == 404:
        return StudioError("provider_model", "Không tìm thấy model hoặc endpoint (HTTP 404). Chọn model hiện có trong danh sách model của provider.")
    if status == 400:
        if "not available in your country" in text or "location is not supported" in text:
            return StudioError("provider_region", "Gemini không hỗ trợ yêu cầu/tầng miễn phí trong khu vực của tài khoản hiện tại.")
        if any(part in text for part in ("response_json_schema", "responsejsonschema", "json schema", "additionalproperties", "response_schema")):
            return StudioError("provider_schema", "Model/API từ chối cấu trúc JSON schema của yêu cầu (HTTP 400). Cần kiểm tra khả năng structured output hoặc sửa adapter, không cần thay key chỉ vì lỗi này.")
        return StudioError("provider_request", "Yêu cầu không hợp lệ (HTTP 400). Kiểm tra model hỗ trợ JSON schema và tham số của API; đây chưa phải bằng chứng key sai.")
    if status == 429:
        return StudioError("provider_quota", "Đã hết quota hoặc bị giới hạn tần suất (HTTP 429). Kiểm tra hạn mức dự án và thử lại sau; không tự bật billing.")
    return StudioError("provider_failed", "Provider lỗi mạng/timeout hoặc dịch vụ tạm thời không khả dụng. Checkpoint đã được giữ lại.")
