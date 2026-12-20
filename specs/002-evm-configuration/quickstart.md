# Kiểm tra cấu hình EVM trong Schedule

1. Mở **Schedule → Table**. Lọc **Phương pháp EVM** rồi chọn từng activity, **Chọn dòng đang lọc** hoặc **Chọn tất cả**. Dòng WBS tổng hợp có nút cấu hình riêng.
2. Chọn **Cập nhật phương pháp EVM hàng loạt**. Chọn phương pháp và ngày báo cáo để mô phỏng. **Xem trước tác động** hiển thị danh sách activity đổi và PV, EV, AC, SPI, CPI trước/sau. Kiểm tra các mốc hoặc ngày hoàn tất còn thiếu rồi **Áp dụng**.
3. Mở **Cấu hình EVM** để đặt **Mặc định dự án** hoặc **Mặc định WBS**. Activity tạo mới lấy mặc định từ WBS gần nhất, sau đó tới dự án. Các activity cũ giữ phương pháp đã lưu. Dùng **Khôi phục kế thừa** theo hàng hoặc hàng loạt để bỏ override.
4. Tạo **Mẫu mốc có trọng số**. Mỗi mốc có tên, trọng số tương đối dương và số ngày lịch kể từ ngày bắt đầu kế hoạch. Chọn activity và áp mẫu. Mở **Progress** để cập nhật ngày hoàn thành mốc EVM. Duration, Physical và Units tiếp tục nằm trong phần đo tiến độ.
5. Chọn **Global Change**, đặt các điều kiện IF và phương pháp THEN. Điều kiện kết hợp bằng AND. Work Package dùng một giá trị được gán trong **Schedule Activity Codes**. Xem trước rồi áp dụng.
6. Mở **Lịch sử thay đổi → Hoàn tác**, xem trước và xác nhận. Kiểm tra API từ chối hoàn tác khi cấu hình hoặc chứng cứ đã bị một thay đổi sau đó chi phối.
7. Vào **Schedule → EVM**. So sánh ngày trước ngày hiệu lực với ngày hiện hành. Mốc lịch sử giữ cấu hình cũ. Bản ghi báo cáo đã lưu và baseline đã duyệt được giữ nguyên. Giá trị live vẫn dựa vào chi phí và tiến độ Schedule, còn AC theo kỳ phụ thuộc nguồn chi phí hiện có.

## Đề xuất nâng cấp tiếp

- Thêm quy trình chốt kỳ EVM có ngày hiệu lực, mã baseline được dùng, người phê duyệt, nguồn AC, và PV/EV/AC/BAC/SPI/CPI cố định theo kỳ. Cho phép forecast song song với số đã chốt.
- Bổ sung bảng kiểm độ sẵn sàng theo WBS để phát hiện thiếu BAC, lịch milestone, ngày hoàn tất 0–100 và số liệu AC theo kỳ. Đưa cảnh báo vào trình xem trước để người lập kế hoạch xử lý trước khi phát hành.
- Bổ sung bộ quy tắc đặt tên, chia sẻ và lặp lại theo dự án nếu doanh nghiệp cần quản lý nhiều gói cùng cấu hình. Xem xét phê duyệt thay đổi sau khi chốt baseline dựa trên quyền hiện có.

Tham khảo [P6 Global Change](https://docs.oracle.com/cd/F51303_01/English/User_Guides/p6_pro_user/globalchange.htm), [P6 cấu hình earned value ở WBS](https://docs.oracle.com/cd/F51303_01/English/User_Guides/p6_pro_user/define_earned_value_settings_for_a_specific_work_breakdown_structure_element.htm) và [Microsoft Project Earned Value](https://support.microsoft.com/en-us/office/earned-value-analysis-for-the-rest-of-us-6a49f56d-d7bc-44eb-8b56-2ff5526403cc).
