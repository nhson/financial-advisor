# Coach không tự tính: mọi số tiền trong câu trả lời lấy từ ứng dụng và được kiểm trước khi gửi

F1 cho Son hỏi về tiền của mình bằng lời. Mô hình ngôn ngữ viết tiếng Việt tốt nhưng có thể cộng sai hoặc bịa số, và một con số sai về tiền thật làm mất niềm tin vào cả bot. PRD yêu cầu câu trả lời về chi tiêu dùng số thật từ cơ sở dữ liệu.

Decision: Coach chỉ đọc. Mô hình chọn trong năm phép tra cứu có sẵn (Chi tiêu theo danh mục, so sánh hai khoảng thời gian, Thu nhập và Lương, Ngân sách tháng này, tìm Giao dịch tối đa 20 dòng). Ứng dụng tính mọi tổng, chênh lệch, phần trăm và số tiền mỗi ngày; mô hình chỉ diễn đạt. Trước khi gửi, ứng dụng kiểm từng số tiền trong câu trả lời: phải khớp (kể cả khi đã làm tròn) với kết quả tra cứu hoặc với câu hỏi của Son. Có số không khớp thì mô hình được viết lại một lần; vẫn sai thì bot gửi thẳng các con số đã tra cứu, không kèm lời của AI. Coach không có phép tra cứu nào ghi dữ liệu: khi Son muốn thay đổi, coach chỉ sang lệnh hoặc trang web phù hợp.

Considered and rejected: tin mô hình và chỉ dặn trong prompt (không có gì chặn một con số bịa); cho mô hình viết SQL (khó kiểm, và định nghĩa Chi tiêu sẽ bị viết lại mỗi lần một kiểu); đưa toàn bộ giao dịch vào prompt (tốn hơn, gửi nhiều dữ liệu riêng tư hơn mức cần, và mô hình lại phải tự cộng); cho coach đặt ngân sách hay xoá giao dịch (hiểu nhầm một câu là hỏng dữ liệu; xem lại khi dùng thật cho thấy cần).

Consequences: Câu hỏi nằm ngoài năm phép tra cứu thì coach phải nói là chưa làm được, không đoán. Phép tính mới cần thêm code, không chỉ sửa prompt. Bước kiểm có thể chặn nhầm một câu đúng; khi đó Son vẫn nhận được con số, chỉ kém tự nhiên. Kiểm tra này chỉ xét số tiền, không bảo đảm lời diễn giải quanh con số là đúng.

Update 2026-12-28 (F6.7, #55): Coach có thêm hai phép tra cứu chỉ đọc, thành bảy: Hũ (sáu hũ, phần Chưa chuyển, và phần còn lại nếu chi thêm số tiền Son nêu) và Mục tiêu (đã có, còn thiếu, có kịp ngày cần không, Chưa gán). Cả hai dùng đúng số của trang Hũ, `/hu` và `/muctieu`, và mọi số tiền vẫn qua bước kiểm ở trên. Số trong hũ không bao giờ được gọi là số dư ngân hàng (ADR 0005).
