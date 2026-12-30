from .schemas import ErrorCode, StructuredError

MESSAGES = {
    "E101": "Định dạng tệp không được hỗ trợ.",
    "E102": "Tổng dung lượng vượt giới hạn tải lên.",
    "E103": "Tệp nén không an toàn hoặc quá lớn.",
    "E104": "Nội dung XML không an toàn.",
    "E105": "Số trang vượt giới hạn cho phép.",
    "E106": "Dữ liệu tải lên hoặc tùy chọn không hợp lệ.",
    "E201": "Ảnh không hợp lệ.",
    "E202": "Độ phân giải quá thấp.",
    "E203": "Ảnh không có nội dung.",
    "E301": "Không nhận dạng được bản nhạc.",
    "E302": "Nhận dạng bản nhạc quá thời gian.",
    "E303": "Chưa có bộ chuyển đổi cho định dạng này.",
    "E311": "Bộ nhận dạng đã vượt thời gian chờ.",
    "E312": "Bộ nhận dạng đã dừng đột ngột.",
    "E401": "Cấu trúc bản nhạc không hợp lệ.",
    "E402": "Không khớp được nốt giữa MusicXML và MEI.",
    "E403": "Kiểm tra đồng bộ MIDI thất bại.",
    "E404": "Phiên bản bản nhạc đã thay đổi.",
    "E405": "Vạch nhịp giữa các bè không thẳng hàng.",
    "E501": "Đã đạt giới hạn ngân sách xử lý.",
    "E502": "Quá nhiều yêu cầu. Vui lòng thử lại sau.",
    "E503": "Địa chỉ webhook không an toàn hoặc không phân giải được.",
}


ACTIONS = {
    "E102": "Giảm dung lượng hoặc chia nhỏ tệp trước khi tải lên.",
    "E105": "Chia bản nhạc thành các tệp ít trang hơn.",
    "E201": "Chụp lại trang nhạc rõ nét, thẳng và đủ sáng.",
    "E202": "Dùng ảnh gốc có độ phân giải cao hơn hoặc PDF vector.",
    "E301": "Kiểm tra các khuông có đủ dòng và thử nhận dạng từng trang.",
    "E303": "Kiểm tra đường dẫn đến bộ chuyển đổi trong .env.",
    "E311": "Thử tách trang phức tạp hoặc đóng ứng dụng nặng rồi chạy lại.",
    "E312": "Đóng ứng dụng tốn RAM và thử lại riêng trang gặp lỗi.",
    "E402": "Kiểm tra ô nhịp được đánh dấu hoặc xuất lại bản nhạc dưới dạng MusicXML.",
    "E404": "Tải lại phiên bản mới nhất trước khi chỉnh sửa.",
    "E502": "Đợi một lát rồi thử lại.",
}


def problem(code: str, *, stage="request", subcode="", detail="", context=None,
            message="", action="") -> StructuredError:
    context = context or {}
    if not message and code in {"E311", "E312"} and context.get("engine"):
        page = f" ở trang {context['page']}" if context.get("page") else ""
        if code == "E311" and context.get("timeout_seconds"):
            message = f"{context['engine']} vượt thời gian chờ {context['timeout_seconds']} giây{page}."
        elif code == "E312":
            message = f"{context['engine']} dừng đột ngột{page}."
    if not message and code == "E402" and "measure" in context and "staff" in context:
        message = f"Không khớp được ký hiệu ở ô nhịp {context['measure']}, khuông {context['staff']}."
    return StructuredError(code=ErrorCode(code), message=message or MESSAGES[code], stage=stage,
                           subcode=subcode, technical_detail=str(detail)[:4096],
                           context=context, retryable=code in {"E311", "E312", "E502"},
                           user_action=action or ACTIONS.get(code, "Kiểm tra tệp nguồn và thử lại."))
