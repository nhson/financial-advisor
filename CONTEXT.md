# financial-advisor

A personal AI money coach on Telegram for one user (Son), fed by his own bank transactions through SePay webhooks, to test the product before any public launch.

<!--
Glossary language: Vietnamese. Write the terms and definitions in that language.
One entry per domain term, added during grilling (/grill-with-docs) as terms settle, not upfront.

Entry shape:

**Term** *(english gloss)*:
What it means in this project, in one or two sentences. What it is not.
_Avoid_: synonyms the code and copy must not use, and why.
-->

## Language

### Người dùng và tài khoản

**Người dùng** *(user)*:
Người dùng bot để quản lý tiền của chính mình. MVP chỉ có một người dùng (Son), nhưng mọi dữ liệu đều thuộc về một người dùng.
_Avoid_: khách hàng, chủ tài khoản (dễ nhầm với chủ tài khoản ngân hàng)

**Tài khoản liên kết** *(linked account)*:
Một tài khoản ngân hàng của người dùng được nối qua SePay để giao dịch tự chảy vào bot. MVP: tài khoản TPBank của Son, nối tay trên my.sepay.vn; bản công khai: người dùng tự nối qua SePay.
_Avoid_: tài khoản (đứng một mình), ví, account

### Giao dịch

**Giao dịch** *(transaction)*:
Một lần tiền vào hoặc ra của người dùng, dù đến tự động từ tài khoản liên kết hay được nhập tay, bằng giọng nói hoặc ảnh hoá đơn.
_Avoid_: khoản chi (chỉ là giao dịch tiền ra không phải chuyển nội bộ), transaction

**Nhập tay** *(manual entry)*:
Giao dịch người dùng tự gõ vào bot (ví dụ "cafe 45k") hoặc thêm bằng form trên web (số tiền, tiền ra/vào, nội dung, ngày, danh mục), cho tiền mặt, ví điện tử hay ngân hàng chưa liên kết. Không sửa được số tiền, nội dung hay ngày: Xoá rồi nhập lại. Mặc định là tiền ra; dấu "+" ở đầu hoặc ngay trước số tiền là tiền vào ("Minh trả +100k"), dấu "-" là tiền ra. Được lưu ngay, kèm nút Đổi danh mục và Xoá. Không phải giao dịch từ tài khoản liên kết: nhập tay một khoản đã trả bằng TPBank sẽ bị tính hai lần, nên bot cảnh báo khi có thể trùng.
_Avoid_: giao dịch thủ công, ghi chép, manual

**Chuyển nội bộ** *(internal transfer)*:
Tiền chuyển giữa các tài khoản, ví hoặc sổ tiết kiệm của chính người dùng. Không bao giờ tính là chi tiêu hay thu nhập.
_Avoid_: chuyển khoản (quá chung: mọi giao dịch ngân hàng đều là chuyển khoản)

**Thu nhập** *(income)*:
Tiền vào mà người dùng kiếm được. Không gồm chuyển nội bộ và hoàn tiền.
_Avoid_: tiền vào (tiền vào gồm cả chuyển nội bộ và hoàn tiền)

**Lương** *(salary)*:
Loại thu nhập định kỳ từ công việc chính, được nhận ra theo quy tắc phân loại sau khi người dùng xác nhận lần đầu. Lương về thì bot gửi gợi ý chia vào 6 hũ.
_Avoid_: payday (chỉ dùng cho ngày, không phải khoản tiền)

**Hoàn tiền** *(refund/repayment)*:
Tiền vào trả lại một khoản đã chi (bạn bè trả phần chia tiền, cửa hàng hoàn tiền). Làm giảm chi tiêu ở danh mục người dùng chọn, không tính là thu nhập.
_Avoid_: thu nhập khác

**Chi tiêu** *(spending)*:
Tổng giao dịch tiền ra trừ chuyển nội bộ, trừ đi hoàn tiền, trong một tháng ngân sách.
_Avoid_: chi phí, tiêu dùng

### Phân loại

**Danh mục** *(category)*:
Nhóm chi tiêu một cấp (không có danh mục con), ví dụ Ăn uống, Di chuyển, Khác. Người dùng có thể thêm, đổi tên hoặc ẩn trên web. Đổi tên vẫn là cùng một danh mục, nên các tháng trước cũng theo tên mới. Khác là nơi chứa giao dịch bot chưa xếp được, không đổi tên và không ẩn được.
_Avoid_: nhóm, loại, tag

**Quy tắc phân loại** *(categorisation rule)*:
Ghi nhớ của bot rằng giao dịch có một tài khoản nhận hoặc từ khoá nội dung nhất định thuộc một danh mục, chuyển nội bộ hay lương. Sinh ra mỗi khi người dùng sửa danh mục, đánh dấu chuyển nội bộ hay thu nhập, hoặc xác nhận lương, dù trên Telegram hay web (hoàn tiền không sinh quy tắc). Chỉ áp cho giao dịch mới, không xếp lại giao dịch cũ. Khi học được, xác nhận ghi "lần sau mình nhớ".
_Avoid_: rule, mapping

**Danh mục ẩn** *(hidden category)*:
Danh mục người dùng đã cất đi: không chọn được nữa và bot không xếp giao dịch mới vào, nhưng giao dịch cũ vẫn thuộc về nó và vẫn tính vào chi tiêu. Có thể Hiện lại.
_Avoid_: danh mục đã xoá (không có gì bị xoá), lưu trữ

### Ngân sách

**Tháng ngân sách** *(budget month)*:
Tháng dương lịch, từ ngày 1 đến cuối tháng, giờ Việt Nam. Chi tiêu, ngân sách và điểm sức khoẻ tài chính đều tính theo tháng này, không theo kỳ lương.
_Avoid_: kỳ lương, chu kỳ

**Ngân sách** *(budget)*:
Số tiền tối đa người dùng định chi cho một danh mục trong một tháng ngân sách, ví dụ 3 triệu cho Ăn uống. Đặt một lần thì lặp lại mỗi tháng cho đến khi đổi; đổi thì áp dụng từ tháng hiện tại, các tháng trước giữ hạn mức cũ. Tiền chưa tiêu không cộng dồn sang tháng sau. Chỉ theo danh mục, chưa có ngân sách tổng.
_Avoid_: hạn mức chi tiêu (dài), budget

**Cảnh báo ngân sách** *(budget alert)*:
Gợi ý gửi khi chi tiêu của một danh mục trong tháng hiện tại vượt 80% hoặc 100% ngân sách, mỗi ngưỡng tối đa một lần mỗi danh mục mỗi tháng. Kèm một bước tiếp theo cụ thể: ở 80% là số còn lại mỗi ngày đến cuối tháng; ở 100% là số đã vượt và nút Tăng ngân sách.
_Avoid_: thông báo (quá chung: mọi tin nhắn giao dịch cũng là thông báo)

**Tóm tắt** *(daily/weekly summary)*:
Tin nhắn bot gửi đúng giờ người dùng chọn (mặc định 21:00 hàng ngày; hoặc Chủ nhật hàng tuần; hoặc tắt) qua /tomtat hay trên web: chi tiêu hôm nay hoặc tuần này theo danh mục, chi tiêu tháng này, từng ngân sách và một Bước tiếp. Ngày không có khoản chi nào vẫn có tóm tắt, kèm lời nhắc ghi chi tiêu tiền mặt. Tóm tắt có Bước tiếp là một Gợi ý.
_Avoid_: báo cáo (để dành cho báo cáo tháng, F10), digest

**Bước tiếp** *(next step)*:
Một việc cụ thể, bằng con số, đi kèm tóm tắt hoặc cảnh báo ngân sách: danh mục gần chạm ngân sách nhất còn bao nhiêu mỗi ngày đến cuối tháng; nếu mọi ngân sách đã vượt thì danh mục vượt nhiều nhất. Không có ngân sách thì không có Bước tiếp.
_Avoid_: lời khuyên (nghe như tư vấn tài chính)

### Hũ và mục tiêu

**Hũ** *(jar)*:
Một trong sáu phần cố định mà Thu nhập được chia vào: Thiết yếu (55%), Tiết kiệm dài hạn (10%), Tự do tài chính (10%), Giáo dục (10%), Hưởng thụ (10%), Cho đi (5%). Tỷ lệ đổi được trên web, tổng luôn là 100%. Mỗi danh mục thuộc một hũ. Tiền trong hũ cộng dồn qua các tháng và có thể âm; khác với Ngân sách, vốn giới hạn một danh mục trong một tháng. Là con số trong bot, không phải tiền thật ở ngân hàng.
_Avoid_: lọ, quỹ (nhầm với quỹ khẩn cấp và quỹ đầu tư), số dư (bot không thấy số dư thật), ví

**Hũ tiết kiệm** *(saving jar)*:
Hai hũ Tiết kiệm dài hạn và Tự do tài chính. Phần được chia chỉ tính là đã để dành khi người dùng xác nhận đã chuyển tiền, hoặc khi có giao dịch thuộc danh mục Đầu tư/Tiết kiệm. Người dùng cũng có thể tự chuyển tiền từ hũ khác sang.
_Avoid_: sổ tiết kiệm (là sản phẩm của ngân hàng)

**Chưa chuyển** *(not yet set aside)*:
Phần Thu nhập đã chia cho hũ tiết kiệm mà người dùng chưa xác nhận. Bỏ qua thì phần này về hũ Thiết yếu; không trả lời thì cộng vào lần nhận lương sau.
_Avoid_: nợ, còn thiếu (nghe như trách móc)

**Chưa tính vào hũ** *(held investment)*:
Một giao dịch Đầu tư/Tiết kiệm mà chỉ người dùng biết thuộc hũ nào: có thể chính là tiền đã xác nhận đã chuyển, hoặc là tiền gửi sổ tiết kiệm. Bot hỏi một lần và chưa cộng vào hũ nào cho đến khi có câu trả lời. Khác với Chưa chuyển, là tiền chưa để riêng ra.
_Avoid_: đang chờ, treo

**Mục tiêu** *(savings goal)*:
Một việc cần để dành tiền trong hũ Tiết kiệm dài hạn, có tên, số tiền cần và có thể có ngày cần, ví dụ quỹ khẩn cấp, chuyến đi, laptop. Tối đa 5 mục tiêu cùng lúc. Hũ Tự do tài chính không có mục tiêu.
_Avoid_: kế hoạch, goal

**Chưa gán** *(not in a goal)*:
Phần tiền trong hũ Tiết kiệm dài hạn chưa thuộc Mục tiêu nào: số có sẵn lúc bắt đầu, phần không mục tiêu nào cần, tiền của mục tiêu đã kết thúc. Mọi điều chỉnh của hũ rơi vào đây, nên có thể âm. Khác với Chưa chuyển, là tiền chưa vào hũ.
_Avoid_: tiền thừa, còn dư

**Trả từ hũ khác** *(paid from another jar)*:
Người dùng chọn Hũ hoặc Mục tiêu trả cho một giao dịch Chi tiêu, hoặc nhận lại một khoản Hoàn tiền, thay cho hũ của Danh mục. Danh mục, Ngân sách và Chi tiêu không đổi. Mục tiêu không đủ thì Chưa gán trả phần còn lại. Khác với chuyển tiền giữa các hũ, vốn không gắn với giao dịch nào.
_Avoid_: đổi hũ (nghe như đổi hũ của Danh mục)

### Dữ liệu

**Sao lưu** *(backup)*:
Bản sao đã mã hoá của toàn bộ dữ liệu, tạo mỗi đêm và cất ngoài máy chủ. Chỉ người dùng có khoá riêng để mở. Xoá dữ liệu thì các Sao lưu cũng bị xoá.
_Avoid_: xuất CSV (là tệp để người dùng đọc, không khôi phục được bot)

### Coach

**Coach** *(AI money coach)*:
Phần của bot trả lời câu hỏi về tiền bằng lời, trên Telegram, từ dữ liệu của chính người dùng. Chỉ đọc: muốn thay đổi gì, coach chỉ sang lệnh hoặc trang web phù hợp. Số tiền do ứng dụng tính, coach chỉ diễn đạt. Xưng "mình", gọi "bạn".
_Avoid_: trợ lý ảo, chatbot, cố vấn (nghe như tư vấn tài chính có giấy phép)

**Câu hỏi** *(question)*:
Tin nhắn bằng lời mà người dùng chờ coach trả lời, kể cả khi có số ("tháng 11 tiêu bao nhiêu", "có nên mua điện thoại 5tr không?"). Gồm cả tin nhờ bot làm việc gì ("đặt ngân sách cà phê 300k giúp mình"): coach không làm thay mà chỉ lệnh hoặc trang cần dùng. Không phải Nhập tay: không lưu giao dịch nào. Khi không chắc, bot hỏi lại bằng hai nút Ghi khoản này và Trả lời câu hỏi.
_Avoid_: lệnh (lệnh bắt đầu bằng "/")

### Gợi ý

**Gợi ý** *(suggestion)*:
Một bước tiếp theo cụ thể mà bot đề xuất từ dữ liệu của chính người dùng: cách chia lương vào 6 hũ, còn bao nhiêu mỗi ngày đến cuối tháng, một lãi suất tiết kiệm tốt hơn. Mỗi gợi ý được lưu lại khi gửi, để xem lại trên trang web. Gợi ý do bot chủ động đưa ra; câu trả lời của coach không phải là Gợi ý, dù có kèm lời khuyên. Chỉ mang tính giáo dục, không phải tư vấn đầu tư.
_Avoid_: khuyến nghị, lời khuyên (nghe như tư vấn tài chính có giấy phép), recommendation
