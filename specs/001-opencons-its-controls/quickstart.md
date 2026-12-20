# Nghiệm thu OpenCons ITS trên staging

Dùng OpenCons ITS UAT trên máy chủ `http://127.0.0.1:18086`. Nếu mở từ máy khác, chuyển tiếp cổng staging qua SSH. Đăng nhập bằng tài khoản OpenCons của bộ UAT, chọn dự án có tên bắt đầu bằng **ITS UAT**. Thực hiện ca thay đổi dữ liệu trên một dự án thử riêng và dùng ba tài khoản khác nhau cho người lập, người review và người duyệt.

## 1. WBS và EVM

1. Mở **Schedule → Table**, chọn lịch dự án. Tìm dòng **ITS milestone package** và kiểm tra cột **EVM method** có **Linear**, **Milestone** và **0–100**. Hoạt động cũ mặc định **Linear**.
2. Chọn **Milestone** cho gói mua sắm. Mở **Progress**, chọn gói và tạo các step milestone có trọng số cùng ngày kế hoạch. Ghi ngày hoàn thành thực tế cho step đã đạt. Trong fixture, gói 600 có step 30% kế hoạch 10/01/2026 và hoàn thành 12/01/2026, tương ứng 180.
3. Với **0–100**, đặt ngày kết thúc kế hoạch và **EVM completion date** khi có bằng chứng hoàn tất. Fixture kế hoạch ghi 400 vào 15/02/2026 và EV ghi 400 vào 20/02/2026.
4. Vào **EVM**, dùng **Data date** đặt ngày **15/02/2026**. Fixture trả PV 1.000, EV 180, AC 180, SPI 0,18, CPI 1. Chọn **21/02/2026**, EV lên 580. S-Curve thể hiện ba đường PV, EV, AC. Xóa ngày để trở về ngày mặc định.
5. Các phương pháp này áp dụng cho **Schedule EVM**. Sổ **Full EVM** tiếp tục dùng baseline kỳ và số liệu nhập riêng. AC của lịch vẫn là số thực tế tổng hợp nếu chưa có dữ liệu chi phí theo ngày.

## 2. FAT, SAT, SIT và NCR

1. Tạo hệ thống trong **Commissioning**, ghi lại mã **System type** dùng cho thiết bị. Mở dự án → **Quality Concept → Commissioning stages**. Nếu dự án mới, chọn **Create quality concept**, cấu hình các stage FAT, SAT và SIT, rồi chọn **Update from commissioning**.
2. Trong **Edit stage**, nhập **Measurement templates** dưới dạng JSON, với khóa là mã loại thiết bị. Chọn ít nhất hai QA độc lập trong danh sách được phép review và approve. Ví dụ cấu trúc cho một dự án có tiêu chí điện trở tiếp địa dưới 4 ohm:

   ```json
   {
     "camera_anpr": [
       { "key": "resistance", "label": "Earthing resistance", "unit": "ohm", "operator": "lt", "limit": "4" }
     ]
   }
   ```

   Dùng ngưỡng và đơn vị đã được dự án phê chuẩn khi thử OTDR, VSWR hoặc WIM.
3. Chọn ô FAT của hệ thống, mở ca test nếu stage đã sẵn sàng, nhập **4** theo mẫu trên và **Save → Submit**. Chọn mức **Critical** cho ca chặn bàn giao. Báo cáo hiện **Failed**. **Open NCR** mở đúng phiếu của revision vừa gửi.
4. Đăng nhập người QA được gán. Xác minh người tạo NCR không tự đóng được. Cập nhật phiếu theo tiến trình xử lý, ghi biện pháp khắc phục và để QA độc lập đóng từ bước xác minh.
5. Tạo revision của báo cáo Failed sau khi review. Nhập **3,75**, **Save → Submit**. QA thứ nhất chọn **Review**, QA thứ hai chọn **Approve**. Sau khi duyệt, kiểm tra phép nhập đã khóa và lịch sử giữ nguyên phiên bản cũ khi tạo Rev+1.
6. Thực hiện tương tự với SAT. Từ Quality Concept chọn **Request release**. Trong **Construction Control → Hold points**, người được gán thực hiện release. Với SIT đo kiểm, SAT chỉ đủ điều kiện khi revision hiện hành **Approved/Passed** và hold đã **Released**. Thử vào SIT trước và sau khi release SAT. Nếu mở Rev+1 của SAT sau khi SIT đã release, SIT chuyển **Stale** và phải được xác minh lại.

## 3. Nghiệm thu và bàn giao

1. Vào **Construction Control → Handover**, chọn hồ sơ nghiệm thu và chạy **Assemble**. Khi còn lỗi Critical hoặc hold-point chưa giải phóng, thử **Issue** và xác nhận hệ thống từ chối.
2. Đóng Critical bằng QA độc lập và hoàn tất các hold cần thiết. Chạy **Assemble** lần nữa và phát hành. Fixture đã phát hành chứng thư `CERT-HOP-001` khi gate **Clear**. Thử phát hành lần hai và xác nhận hệ thống từ chối.
3. Vào **Handover & Closeout**, kiểm tra hồ sơ O&M của dự án. Đối chiếu các điều kiện bàn giao riêng của dossier và các lỗi Critical đang mở.

## 4. Thiết bị và lý trình

1. Vào **Equipment & Fleet → Equipment**, tạo hoặc sửa thiết bị. Bật **ITS profile**, chọn loại Camera ANPR, WIM hoặc PLC. Nhập Serial, MAC, IP, số tham chiếu CO/CQ, ngày hết hạn kiểm định và GPS. Quay lại danh sách, chọn **Calibration expiry → Expiring soon** hoặc **Expired**. Fixture có **ITS UAT Camera**.
2. Mở **Schedule → Table**. Chọn ô vị trí của gói WBS, nhập lý trình theo mét và cặp vĩ độ/kinh độ. Nhập `12350.125` vào bộ lọc lý trình để xem gói mẫu.
3. Mở **Project map**. Nếu dự án chưa có vị trí, chọn **Place on map** để đặt mốc. Mở **Surveys**, lọc cùng lý trình và mở khảo sát mẫu. Nhập GPS dưới phần vị trí. Kiểm tra vùng phủ ảnh GeoTIFF giữ nguyên sau khi lưu.
