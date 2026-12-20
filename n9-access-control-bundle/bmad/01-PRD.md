# BMAD — Product requirements document
## Problem / mục tiêu
OpenConstructionERP có Native Role phân cấp và module_access per-user; chưa có policy động theo nhóm thực thi đồng nhất. Quản lý hàng trăm User theo chức danh và dự án đòi hỏi cấu hình tập trung. Cần giảm công việc gán tay, không phá workflow native, tránh vượt quyền, nâng cấp upstream có kiểm thử.
## Người dùng
- System Admin native: cấu hình Profile/Group, không chịu custom restriction; cấp role qua đường native được kiểm soát.
- Quản trị viên được ủy quyền: chỉ quản lý membership/group nếu cấp capability riêng trong tương lai; v1 không mở quyền chỉnh policy cho non-admin.
- QS/Finance/HSE/BIM/PM: nhận nhiều Profile qua Group, dữ liệu đúng phạm vi.
- Auditor: đọc quyết định và lịch sử theo quyền được cấp.
- API/TaskAgent: quyền bằng hoặc thấp hơn chủ sở hữu và scope được cấp, không có bypass riêng.
## Phạm vi
P0: Profile CRUD, Native ceiling, Group nhiều Profile, nhiều User, allowlist, clone, role/module/API mapping, Managed/Legacy, authoritative API gates, revocation, audit, frontend, baseline upgrade.
P1: Project scope, record restriction từng loại có coverage thực tế, workflow/AI/BI/WebSocket enforcement, release gate toàn phạm vi.
P2 tùy chọn: group override chi tiết, per-user restriction (deny-only), SCIM mapping nội bộ, delegated administration, policy versions UI. Không cam kết P2 trong P0. Group module/permission cap có thể triển khai P1; design sẵn để không phải đổi schema quan trọng.
Ngoài phạm vi: custom Admin, thêm enum Role, unrestricted Dynamic RBAC, field-level security, permission SQL trực tiếp toàn DB, tạo permission tùy ý chưa có semantics, thay URL/core business logic, external portal auth redesign.
## FR
| ID | Requirement |
|---|---|
| FR-01 | Native Admin/alias admin không thuộc custom; không tạo Profile admin hoặc enroll admin Managed; custom không được nâng/hạ native role |
| FR-02 | Profile CRUD, clone, activate/deactivate; ceiling thuộc viewer/editor/manager; chọn only registered eligible permission; reject vượt trần tại server |
| FR-03 | Group CRUD; N:M Group–Profile và User–Group; assign/revoke atomic; duplicate idempotent |
| FR-04 | Managed allowlist, scope cùng grant; baseline role user + profile ceiling cùng áp dụng; group cap thu hẹp; deny mặc định |
| FR-05 | Module access None/View/Edit/Full là cap nghiệp vụ; mapping theo semantics key, không theo method/URL tùy tiện |
| FR-06 | REST/JWT/optional JWT/API Key và mọi đường thuộc rollout enforce cùng quyết định; không registry fallback sau deny |
| FR-07 | Native project/team cap; scope group/assignment; list/detail/export/bulk đồng nhất; record types chưa enforce bị ghi rõ không hỗ trợ |
| FR-08 | Workflow giữ native role, assignee/quorum/SoD; scoped matching grant kiểm cả step role để tránh lấy role cao từ group khác |
| FR-09 | MCP/AI/jobs/socket/BI phải enforce hoặc chặn Managed chưa hỗ trợ; SQL BI trực tiếp nằm ngoài cam kết |
| FR-10 | Managed vs Legacy explicit; xóa membership cuối, policy error, disabled plugin không fallback; System Admin giữ native |
| FR-11 | UI native matrix read/reuse, Profile matrix khóa vượt ceiling; Group pick nhiều Profile; quyền hiệu lực giải thích provenance |
| FR-12 | Audit before/after, actor, tenant, revision; thay đổi quyền có hiệu lực qua mọi worker và session |
| FR-13 | Native Role/permission thay đổi và new upstream keys không tự grant; upgrade gate + no permission expansion |
| FR-14 | Tenant isolation, service identity, authn/session checks, API-key caps; không lộ cross-tenant |
| FR-15 | Native behavior giữ nguyên cho Legacy, trước rollout có coverage inventory; cấp quyền và sửa policy native admin-only |
## NFR
NFR-01 Fail closed khi thiếu mapping, lỗi resolver hoặc policy không đọc được, không chấp nhận silent fallback.
NFR-02 No API URL changes; additive schema; legacy compatibility tests pass.
NFR-03 Query batch tránh N+1; benchmark baseline/T01, mục tiêu đề xuất p95 tăng <= 15% cho gated path và không tăng theo số record trong list (review nếu vượt), không lấy cache stale làm lý do bỏ revocation.
NFR-04 Multiworker deterministic revision, audit traceable, sensitive policy details không trả cho caller thường.
NFR-05 Cross-tenant và privilege escalation tests bắt buộc; không tuyên bố production-ready với mock-only.
NFR-06 Upstream upgrade reproducible: patch manifest, diff, route coverage and semantic drift, migration fresh + existing.
## Use cases
UC01 Admin chọn Editor tạo profile QS, chọn boq.read/update; branch_merge bị khóa. Backend reject key vượt trần kể cả forged request.
UC02 Group QS-A gắn QS Reader + QS Editor, 30 user được nhận hợp quyền từ các grant hợp lệ. Group cap View chặn update của cả hai profile.
UC03 User thuộc Group A (Editor/A) và Group B (Manager/B): không merge tại A bằng quyền từ B; Manager ceiling chỉ ở B.
UC04 Profile view-only: tác giả BOQ không được dùng ngoại lệ native delete; Legacy vẫn giữ ngoại lệ.
UC05 Finance Manager được decide Invoice, không được decide BOQ khi grant chỉ scope Finance; workflow role và business invariants vẫn áp dụng.
UC06 Thu hồi profile/member khi JWT, API key, WS, job vẫn còn; các action sau khi revoke phải bị chặn theo contract.
UC07 Upstream thêm API key permission: existing profiles không có grant; phát hiện route mới chưa phân loại; không kích hoạt Managed ở route đó.
UC08 Native Admin bị thử enroll/assign hoặc SCIM auto promotion từ Managed: reject/hold theo transition policy, không làm orphan admin cuối.
## KPI / nghiệm thu
- 100% scoped routes đã phân loại, mỗi route được enforce hoặc blocked trước Managed rollout; 0 known bypass trong phạm vi.
- 100% acceptance/test matrix bắt buộc pass trong staging và có evidence.
- 1 Group chỉnh được nhiều Profile, bulk membership; không cấu hình từng user theo mặc định.
- 0 thay đổi schema business tables nếu không có ADR phê duyệt; 0 native Role enum changes.
