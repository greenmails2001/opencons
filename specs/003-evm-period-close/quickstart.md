# Chốt kỳ Full EVM

## Chuẩn bị

- Chọn dự án thử có baseline Full EVM đã phê duyệt, kỳ có ngày đo đã tới và chứng từ chi phí lũy kế để đối chiếu. Dùng hai phiên trình duyệt riêng.
- Tài khoản A cần quyền dự án và `full_evm.create` để ghi số liệu và gửi. Tài khoản B phải là người khác, có quyền truy cập cùng dự án và `full_evm.approve` để duyệt hoặc từ chối. Tài khoản có `full_evm.read` và quyền dự án có thể xem lịch sử.
- Trong giao diện nâng cao, mở **Kiểm soát chi phí và rủi ro → Giá trị thu được**. Có thể vào thẳng `/full-evm` trên máy chủ kiểm thử rồi chọn dự án và baseline.

## Ghi, gửi và duyệt

1. Dùng tài khoản A, mở **Tiến độ → Ghi số liệu đo**. Chọn ngày đo, nhập EV và AC lũy kế đến ngày đó, rồi chọn **Ghi lại**. PV mặc định lấy từ đường chi phí kế hoạch của baseline. Kiểm tra kết quả xác thực và số liệu trước khi gửi.
2. Mở **Chốt kỳ EVM**. Chọn **Ngày đo**, nhập **Tham chiếu chứng từ AC** và kiểm tra PV, EV, AC, BAC, SPI, CPI trên bản xem trước. Chọn **Gửi phê duyệt**. Dòng của kỳ chuyển sang **Chờ duyệt**. Tài khoản A thấy thông báo yêu cầu người có quyền khác xem xét.
3. Dùng tài khoản B, mở cùng dự án, baseline và tab **Chốt kỳ EVM**. Đối chiếu ngày đo, nguồn số liệu, số chứng từ và các chỉ số. Chọn **Duyệt chốt kỳ → Xác nhận**. Kỳ chuyển sang **Đã chốt**, hiển thị người gửi và người duyệt. Thử ghi lại cùng ngày trong **Tiến độ** để kiểm tra ứng dụng từ chối sửa bản đo đã khóa.
4. Sau khi phê duyệt baseline mới trong dự án thử, mở lại **Chốt kỳ EVM** ở baseline cũ. Kiểm tra tên baseline, ngày đo, số chứng từ và các chỉ số đã chốt giữ nguyên. Một dự án chỉ có một yêu cầu **Chờ duyệt** hoặc một bản **Đã chốt** cho cùng ngày đo, kể cả khi thay baseline.

## Từ chối và gửi lại

1. Chọn một ngày đo khác để thử nhánh từ chối. Tài khoản B chọn **Từ chối chốt kỳ**, nhập **Lý do từ chối** rồi **Xác nhận**. Lịch sử hiển thị **Đã từ chối** cùng lý do và số liệu đã gửi lần đầu.
2. Tài khoản A sửa số liệu đo ở tab **Tiến độ** rồi gửi lại trong **Chốt kỳ EVM**. Lần gửi mới có bản ghi riêng. Nếu baseline đã bị thay trong khi chờ duyệt, tài khoản B từ chối yêu cầu cũ và tài khoản A ghi số liệu rồi gửi lại theo baseline hiện đang được phê duyệt.

**Tham chiếu chứng từ AC** là mã xác định được nguồn chi phí, ví dụ số sổ cái, số báo cáo chi phí hoặc mã biên bản đối chiếu. Người duyệt dùng mã này để tra chứng từ tại nguồn. Quy trình hiện dùng tham chiếu do người gửi nhập, việc tự đồng bộ hay đối soát với hệ thống kế toán nằm ngoài phạm vi.
