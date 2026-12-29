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
    "E401": "Cấu trúc bản nhạc không hợp lệ.",
    "E402": "Không khớp được nốt giữa MusicXML và MEI.",
    "E403": "Kiểm tra đồng bộ MIDI thất bại.",
    "E404": "Phiên bản bản nhạc đã thay đổi.",
    "E405": "Vạch nhịp giữa các bè không thẳng hàng.",
    "E501": "Đã đạt giới hạn ngân sách xử lý.",
    "E502": "Quá nhiều yêu cầu. Vui lòng thử lại sau.",
    "E503": "Địa chỉ webhook không an toàn hoặc không phân giải được.",
}


def problem(code: str) -> StructuredError:
    return StructuredError(code=ErrorCode(code), message=MESSAGES[code])
