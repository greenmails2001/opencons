# Nghiệm thu chốt kỳ Full EVM

| Yêu cầu | Bằng chứng | Kết quả |
| --- | --- | --- |
| Chỉ gửi kỳ đủ điều kiện từ baseline đã duyệt, kèm tham chiếu AC | Kiểm thử API xác nhận gửi hợp lệ và từ chối baseline nháp, tham chiếu rỗng hoặc bản đo thuộc baseline khác. | Đạt |
| Phê duyệt hoặc từ chối bằng tài khoản độc lập | Kiểm thử API xác nhận người gửi bị chặn, người có quyền khác duyệt được, người ngoài dự án bị từ chối và yêu cầu theo baseline đã bị thay phải chuyển qua nhánh từ chối. | Đạt |
| Sửa và gửi lại sau từ chối | Ca API xác nhận cập nhật bản đo được mở lại, lưu lý do và giữ số liệu của yêu cầu bị từ chối. | Đạt |
| Giữ lịch sử và khóa số liệu đã báo cáo | Ca API so sánh PV, EV, AC, BAC, SPI và CPI với bản đo, xác nhận số liệu đã chốt giữ nguyên khi thay baseline, và từ chối ghi đè, xóa bản đo hoặc gửi trùng ngày. Hai ca migration kiểm tra ràng buộc PostgreSQL. | Đạt |
| Hồi quy register Full EVM | Bộ kiểm thử API chốt kỳ và register Full EVM chạy trên PostgreSQL cô lập, gồm ca quản lý là thành viên dự án duyệt kỳ. | 34 ca đạt |

## Bàn giao

- TypeScript, Ruff và ESLint đạt. Vitest đạt 68 ca. Bundle Vite dựng trên máy isolated environment và đối chiếu SHA-256 sau khi tải.
- Migration `vits03_evm_config` → `vits04_evm_period_close` đạt trên bản sao UAT. Bản đóng gói staging có health, schema và Alembic khớp.
- Chromium trên bản đóng gói staging gửi hai kỳ và xác nhận người gửi không tự duyệt. Quản lý trong nhóm dự án duyệt một kỳ và từ chối kỳ còn lại có lý do. Kỳ đã đóng lưu PV 500, EV 450, AC 500, BAC 1.000, SPI 0,90 và CPI 0,90. API từ chối ghi lại bản đo đã chốt bằng HTTP 409.
- Chốt kỳ lưu tham chiếu chứng từ kế toán dạng văn bản và số liệu lũy kế của bản đo Full EVM tại ngày chốt. Người duyệt đối chiếu nguồn kế toán theo mã tham chiếu. Tích hợp sổ cái tự động và sửa kỳ đã chốt cần quy trình riêng.
- Xem [hướng dẫn thao tác và kiểm thử](quickstart.md), [đặc tả](spec.md) và [kế hoạch](plan.md).
