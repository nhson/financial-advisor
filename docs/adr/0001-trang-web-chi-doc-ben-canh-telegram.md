# Thêm một trang web chỉ đọc bên cạnh Telegram, để xem gợi ý và chi tiêu theo tháng

> Superseded by ADR 0003 (2026-12-23): Son muốn một ứng dụng web đầy đủ thay cho trang chỉ đọc.

PRD ban đầu để kênh web ngoài phạm vi. Telegram hợp với cảnh báo và câu trả lời ngắn, nhưng chật khi cần xem lịch sử gợi ý và biểu đồ chi tiêu nhiều tháng. Son muốn có chỗ để nhìn lại các gợi ý bot đã đưa ra.

Decision: Thêm một trang web chỉ đọc, do cùng ứng dụng backend sinh HTML (sau Caddy), ưu tiên điện thoại, chữ tiếng Việt. Trang có hai phần: (1) danh sách gợi ý, mới nhất trước, lọc theo tháng; (2) chi tiêu theo danh mục từng tháng (3 đến 6 tháng gần nhất), cùng định nghĩa chi tiêu với bot. Không sửa dữ liệu, không danh sách giao dịch, không số tài khoản; mọi thao tác vẫn ở Telegram. Đăng nhập bằng lệnh `/web`: bot gửi một đường dẫn dùng một lần, hết hạn sau 15 phút; mở ra thì tạo phiên lưu ở máy chủ, sống 30 ngày (cookie Secure, HttpOnly). Có nút Đăng xuất; `/dangxuat` và `/xoadulieu` huỷ mọi phiên. Mỗi gợi ý được lưu khi gửi, qua một hàm domain duy nhất (lưu rồi gửi). Xem trang được ghi vào nhật ký tương tác (loại `web`, tối đa một lần mỗi ngày). Trang chặn công cụ tìm kiếm. Zalo vẫn ngoài phạm vi.

Considered and rejected: Telegram Login Widget (cần đăng ký tên miền với BotFather và tải script của Telegram, không hơn gì đường dẫn một lần); tên đăng nhập và mật khẩu (thêm một bí mật phải giữ và luồng đặt lại); tính gợi ý lúc mở trang thay vì lưu (mất lịch sử, mà lịch sử là lý do có trang); một dự án frontend riêng (thừa cho một người dùng); trạng thái "Đã làm / Bỏ qua" cho gợi ý (để sau, khi dùng thật cho thấy cần).

Consequences: Tài khoản Telegram (có xác minh hai bước) vẫn là chìa khoá duy nhất vào dữ liệu. Cần thêm bảng `suggestions` và `web_sessions`, hai lệnh `/web` và `/dangxuat`, và một quy tắc kiến trúc: các tính năng sinh gợi ý (F4, F6, F7, F10) phải đi qua hàm lưu-rồi-gửi, nếu không trang sẽ thiếu gợi ý mà không ai biết. Trang chỉ đáng xây khi đã có ít nhất một tính năng sinh gợi ý (có lẽ F4), nên nó nằm trong backlog sau feat-001. Đây cũng là bước đầu cho kênh web của bản công khai, nhưng chưa phải kênh đầy đủ.
