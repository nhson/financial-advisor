# Sao lưu được khoá trên máy chủ, chỉ Son mở được

Ngân sách, quy tắc, Nhập tay, các chỉnh sửa và câu trả lời về Hũ chỉ có trên một máy chủ; SePay chỉ trả lại được giao dịch ngân hàng. Mất máy chủ là mất hết. Bản sao phải nằm ở nơi khác, mà dữ liệu trong đó là toàn bộ chi tiêu của Son. Thiết kế cũ vừa muốn khoá riêng nằm ngoài máy chủ, vừa muốn máy chủ tự thử khôi phục mỗi tuần; hai điều này không thể cùng đúng.

Decision: Mỗi đêm bot tạo một Sao lưu của cơ sở dữ liệu chính, mã hoá bằng khoá công khai `age` rồi đưa lên Cloudflare R2. Khoá riêng chỉ Son giữ, không bao giờ nằm trên máy chủ. Bot kiểm tra bản sao trước khi mã hoá và kiểm tra tệp đã lên đủ; Son tự khôi phục thử trên máy Mac trước khi coi là xong, rồi ba tháng một lần. Bot giữ 30 ngày và chỉ xoá bản cũ sau khi có bản mới tốt. `/xoadulieu` xoá luôn các Sao lưu. Khi sao lưu đã bật, phiên bản mới phải sao lưu được trước khi đổi cấu trúc dữ liệu, không thì không khởi động.

Considered and rejected: gửi tệp mã hoá vào Telegram (không cần tài khoản mới, nhưng rối khung chat và bot không xoá được bản cũ); giữ khoá riêng trên máy chủ để tự thử khôi phục (ai vào được máy chủ là đọc được mọi bản sao); để R2 tự xoá theo hạn (bot ngừng chạy một tháng là mất cả bản tốt cuối cùng); giữ Sao lưu sau `/xoadulieu` (trái với lời hứa xoá toàn bộ dữ liệu); nút khôi phục trên web (dễ ghi đè nhầm, và phải đưa khoá riêng lên máy chủ).

Consequences: Mất khoá riêng là không mở được bản nào. Khoá truy cập R2 trên máy chủ xoá được Sao lưu, nên người chiếm được máy chủ cũng xoá được. Mất nhiều nhất một ngày Nhập tay, chỉnh sửa và câu trả lời. Một lần sao lưu hỏng lúc nâng cấp làm bot ngừng chạy cho đến khi sửa xong. Token, mật khẩu và cấu hình tài khoản ngân hàng không có trong Sao lưu, phải nhập lại từ trình quản lý mật khẩu.
