# Đối chiếu nghiệm thu OpenCons ITS

Phạm vi đối chiếu là tám yêu cầu ban đầu. [Spec](spec.md), [plan](plan.md), [tasks](tasks.md) và [hướng dẫn UI](quickstart.md) dùng chung các mã FR và T bên dưới.

| Yêu cầu gốc | Spec → plan → task | Kiểm tra và bàn giao |
| --- | --- | --- |
| 1. EVM có milestone | FR-001/002 → bước 1 → T002/T009 | Kiểm tra PV/EV theo ngày, SPI/CPI và ba đường S-Curve với fixture ITS UAT. Schedule EVM dùng ngày do người dùng chọn. |
| 2. Phương pháp theo gói WBS | FR-001/002 → bước 1 → T002/T009 | Bảng có Linear, Milestone, 0–100. Hồi quy giữ mặc định Linear, kiểm milestone 30% và ghi nhận 0–100 lúc kết thúc. |
| 3. NCR và chặn bàn giao | FR-005/006 → bước 2 → T003/T008 | Failed tạo một NCR trên mỗi revision. Open NCR chuyển đúng phiếu. Đã thử chặn khi còn Critical, xác nhận độc lập và phát hành chứng thư trên staging. |
| 4. Phê duyệt và khóa cứng | FR-003 → bước 2 → T003/T006 | PostgreSQL kiểm đủ bốn bước, từ chối chỉnh sửa và giữ dữ liệu khi tạo Rev+1. Phạm vi khóa là biên bản đo kiểm ITS FAT/SAT/SIT. |
| 5. Mẫu JSONB và hold-point | FR-004 → bước 2 → T003/T008 | Form sinh theo loại thiết bị và tiêu chí dự án. Đã kiểm SAT release thiếu approval bị từ chối, SAT đạt và duyệt cho phép SIT, mở lại SAT làm SIT đã release thành Stale. |
| 6. Sổ thiết bị ITS | FR-007 → bước 3 → T004 | Hồ sơ lưu Serial, MAC, IP, số tham chiếu CO/CQ và hạn kiểm định. Trạng thái sắp hết hoặc hết hạn hiển thị trong sổ thiết bị. Phạm vi CO/CQ là số tham chiếu. |
| 7. Lý trình và GPS | FR-008 → bước 4 → T005 | Lọc theo lý trình ở WBS, khảo sát và thiết bị. Kiểm tra API xác nhận cập nhật GPS vẫn giữ footprint GeoTIFF. |
| 8. Offline IndexedDB | Đánh giá riêng → T007 | Đã đánh giá hàng đợi IndexedDB hiện có. Bộ kiểm thử offline đạt 125 ca, bỏ qua 8 ca. Nhập đo kiểm và khảo sát ITS offline còn ở phạm vi pilot. |

## Các lỗi được xử lý trong đợt đối chiếu

- `its-sat-ncr-traceability` kiểm tra điều kiện SAT hiện hành và mở đúng NCR.
- `its-evm-report-date` thêm bộ chọn ngày cho báo cáo EVM.
- `its-regression-gates` chạy migration theo thứ tự dependency và chỉ dùng người trong dự án cho demo Construction Control.

## Kết quả bàn giao

- Image `opencons:its-uat-audit-20261203` đang chạy tại staging `127.0.0.1:18086`. Health xác nhận frontend, schema và Alembic. Chromium đạt ca đổi ngày EVM và mở đúng NCR trên image này.
- Hai bộ kiểm thử backend đạt 84 ca. Bộ dossier đạt thêm 25 ca và bốn ca ITS PostgreSQL được chạy lại với xác nhận khóa DELETE và cổng O&M. Vitest đạt 79 ca. Ruff và ESLint đạt trên các file kiểm tra.
- Bundle Vite hoàn tất trên máy build isolated environment và checksum đã đối chiếu khi tải. Gate TypeScript toàn repo trên máy chạy staging bị dừng vì áp lực bộ nhớ.

- Dùng dữ liệu ITS UAT và môi trường PostgreSQL cô lập. Biên bản staging đã xác minh khôi phục cặp database và volume cùng thời điểm.
- Đã triển khai T010 lên `opencons.proj.vn` ngày 03/12/2026. Backup PostgreSQL và `/data` khớp checksum. Migration đến `vits02_evm_station` giữ nguyên số lượng dự án, tài liệu và người dùng. Health công khai xác nhận ứng dụng, frontend, database và Alembic hoạt động sau khi mở lại ingress.
- Test PostgreSQL xác minh dossier O&M từ chối phát hành khi còn Critical. Bộ test dossier xác minh tạo ZIP và tải xuống khi đủ điều kiện. Staging đã phát hành chứng thư nghiệm thu Construction Control số CERT-HOP-001. Hồ sơ O&M thực tế cần danh mục tài liệu riêng của dự án.
- N9 SSO có cơ chế liên kết issuer + subject với người dùng OpenCons bằng thao tác trong Settings. SSO thử nghiệm riêng đã đi hết luồng. Khi đối chiếu database production, chưa có tài khoản active liên kết với `https://auth.proj.vn`. Đăng nhập N9 thật còn cần một tài khoản AD để nghiệm thu callback.

## Hồ sơ dự án Cao Tốc ABCD

- Trên bản khôi phục từ production, API tải xuống trả đúng 9 tệp STEP theo kích thước, định dạng và checksum. Việc đối chiếu tệp xác minh khả năng truy cập tài liệu dự án. Phân loại và duyệt bằng chứng hoàn công thuộc quy trình dự án.
- Trên production, gói hạ tầng có 12 mục bắt buộc, gồm CO, CQ và giấy kiểm định. Gói yêu cầu bằng chứng đã xác minh, hoàn thành commissioning, xử lý punch list và nghiệm thu có chữ ký. Cổng `strict_release` trả HTTP 409 khi thử phát hành và khi yêu cầu tạo dossier thiếu hồ sơ với `allow_incomplete`.
- Dự án còn thiếu bằng chứng hoàn công, hướng dẫn O&M, bảo hành, commissioning, CO/CQ, kiểm định và chứng thư nghiệm thu đã ký. Khóa cơ sở dữ liệu bao phủ biên bản FAT/SAT/SIT đã duyệt. Cổng dossier kiểm tra ở API. Quy trình revision riêng cho chứng chỉ CO/CQ và dossier còn mở.
