# Hũ là con số tính từ giao dịch, không phải số dư ngân hàng

F6 ban đầu chỉ có mục tiêu tiết kiệm và gợi ý khi nhận lương. Son muốn chia tiền theo phương pháp 6 hũ. Nhưng bot chỉ thấy một tài khoản TPBank, không chuyển được tiền, và không thấy sổ tiết kiệm, tiền mặt hay tài khoản chứng khoán. Nó không thể biết trong một hũ thật sự có bao nhiêu tiền.

Decision: Có sáu hũ cố định, chỉ tỷ lệ là đổi được. Mỗi Thu nhập (gồm Lương) được chia theo tỷ lệ lúc tiền về; mỗi Danh mục lấy tiền từ một hũ. Số trong hũ là tiền được chia vào trừ tiền đã chi, cộng dồn qua các tháng và có thể âm. Số này luôn tính lại từ giao dịch, tỷ lệ đã lưu cho từng Thu nhập, và những gì Son xác nhận, nên sửa hay xoá một giao dịch là hũ đúng theo. Hai hũ tiết kiệm chỉ tăng khi Son xác nhận đã chuyển tiền, hoặc khi có giao dịch Đầu tư/Tiết kiệm. Giao diện không bao giờ gọi số trong hũ là số dư. Ngân sách giữ nguyên bên cạnh hũ.

Considered and rejected: chỉ có mục tiêu, không có hũ (không cho biết còn được tiêu bao nhiêu ở từng nhóm); bắt đầu lại từ 0 mỗi tháng như Ngân sách (Lương về khoảng ngày 24 sẽ mất phần lớn sau một tuần); thay Ngân sách bằng hũ (mất giới hạn và cảnh báo theo từng danh mục đang dùng); lưu số dư hũ như một con số được cộng trừ dần (sửa một giao dịch cũ là lệch, khó tìm lại chỗ sai); tự coi mọi khoản Chuyển nội bộ là tiền để dành (bot phải đoán tiền đó dành cho việc gì).

Consequences: Đổi tỷ lệ chỉ áp cho Thu nhập về sau; đổi hũ của một danh mục tính lại từ ngày bắt đầu, nên phải cho Son xem số mới trước. Nếu Son quên xác nhận, hoặc chi tiền mặt mà không ghi, hũ sẽ khác thực tế. Một khoản đầu tư có thể vừa được xác nhận vừa đến từ ngân hàng, nên bot phải hỏi để không tính hai lần. Chi tiêu và số "Để dành" trên Tổng quan vẫn tính như cũ, nên có thể khác số trong hũ.

Update 2026-12-28 (F6.5, spec #48): Mục tiêu là ngoại lệ. Tiền vào hũ Tiết kiệm dài hạn được chia cho các mục tiêu ngay lúc đó và phần chia được lưu (`goal_moves`), vì chia lại từ đầu mỗi khi đổi mục tiêu sẽ làm số đã để dành nhảy lung tung. Hũ vẫn được tính lại từ giao dịch; phần chênh lệch nằm ở Chưa gán, là số trong hũ trừ các mục tiêu và không bao giờ được lưu.

Update 2026-12-28 (F6.2, #50): Tỷ lệ được lưu theo bộ, kèm lúc bắt đầu áp dụng, không lưu riêng cho từng Thu nhập; mỗi Thu nhập dùng bộ có hiệu lực lúc tiền về. Hũ tiết kiệm cũng tăng hoặc giảm khi Son tự chuyển tiền giữa các hũ trên web.

Update 2026-12-28 (F6.6, #54): Danh mục chỉ là hũ mặc định. Son có thể chọn hũ khác hoặc một Mục tiêu trả cho từng giao dịch (Trả từ hũ khác). Chỉ lựa chọn được lưu; số trong hũ vẫn tính lại từ giao dịch. Mục tiêu không xuống dưới 0: các lần tiền vào và ra được cộng theo thứ tự, phần thiếu do Chưa gán trả.
