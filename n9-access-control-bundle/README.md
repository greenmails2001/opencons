# N9 Access Control — gói bàn giao phát triển
Version: 1.0-draft | Date: 2026-12-10 | Proposed Plan ID: N9-PLAN-ACCESS-20261210-0001
Baseline nghiên cứu: OpenConstructionERP v20.8.0; phải pin commit thực tế ở T01. Trạng thái: DESIGN / NOT IMPLEMENTED.

**Execution update 2026-12-13:** đã tiếp nhận bundle trong repo hiện tại; trạng thái dòng trên là baseline tài liệu lúc bàn giao. Plan ID `N9-PLAN-ACCESS-20261210-0001` được giữ nguyên. Target thực tế v20.6.1+custom được pin tại `evidence/T01/baseline.json`; backlog duy nhất là `spec-kit/tasks.md`, checkpoint hiện tại tại `evidence/STATUS.md`. G1 đã PASS cho implementation tắt trong fixture/dev cô lập; chưa có Managed rollout hoặc production acceptance. Dev kiêm UAT, production/deploy/data thật ngoài phạm vi thực thi hiện tại.

## Quyết định đã chốt bởi chủ sản phẩm
1. Native Admin (kể cả alias resolve thành admin) nằm ngoài phạm vi custom. Không tạo Admin Profile; không dùng Group/Profile để cấp hoặc thu hẹp Native Admin. Giữ nguyên quyền native và bảo vệ tài khoản quản trị.
2. Giữ Native Role. Permission Profile có Base Role làm trần: Viewer, Editor, Manager; chọn quyền nhỏ hơn hoặc bằng trần. Muốn cao hơn phải thay Base Role và qua kiểm tra quyền quản trị.
3. Một Group có nhiều Profile; một Profile có nhiều Group; User tham gia nhiều Group. Quyền và phạm vi phải cùng một grant hợp lệ, không ghép chéo.
4. Group có thể thu hẹp quyền Profile (không cấp vượt); chỉ explicit allowlist, mặc định deny cho Managed.
5. Native project/team, SDK, hooks, audit, permission registry được ưu tiên. Không sửa trực tiếp enum, schema nghiệp vụ, URL API; không cam kết zero-core.
6. Scope code là local/dev/staging, không triển khai production hoặc chuyển User thật sang Managed nếu chưa có phê duyệt và bằng chứng nghiệm thu.

## Đọc theo thứ tự
| Tài liệu | Mục đích |
|---|---|
| bmad/01-PRD.md | Product brief, yêu cầu, use case, ưu tiên |
| bmad/02-architecture.md | Quyết định thiết kế, trust boundaries, thay đổi code, rủi ro |
| bmad/03-epics-stories.md | Epic/Story gắn T01–T42 |
| spec-kit/constitution.md | Nguyên tắc bắt buộc; không bị task tự sửa |
| spec-kit/spec.md | Hành vi chuẩn hóa và acceptance criteria |
| spec-kit/plan.md | Kế hoạch kỹ thuật, dependency, rollout |
| spec-kit/data-model.md | DB objects, constraints, migration |
| spec-kit/contracts/authorization.md | API, interfaces, policy semantics |
| spec-kit/tasks.md | Task ID, dependencies, file, evidence, AC |
| spec-kit/test-matrix.md | Test IDs cho API/DB/UI/upgrade |
| spec-kit/checklist.md | Gate readiness, release, review |
| superpowers/execution-runbook.md | TDD, systematic debugging, review, verification |
| PROMPT-START.md | Prompt khởi động Codex/TaskAgent |
| PROMPT-RESUME.md | Prompt tiếp tục ngắn; sử dụng sau khi bootstrap |
| evidence/STATUS.md | Trạng thái ban đầu, ledger |
| sources.md | Mã nguồn upstream và tài liệu phương pháp |

BMAD là lớp quyết định sản phẩm/kiến trúc; Spec Kit là nguồn chuẩn nghiệm thu và task; Superpowers là cách thực thi từng task. Không tạo ba backlog song song. Bộ này áp dụng phương pháp, chưa cài hay chạy các tool/skill trên repository của anh. Agent phải khám phá phiên bản workflow thực tế đã cài trước khi gọi lệnh.
Nếu repository đã có Master Plan, giữ ID và trạng thái cũ, map tài liệu này vào plan hiện hữu; không reset hoặc tạo bản sao backlog.
