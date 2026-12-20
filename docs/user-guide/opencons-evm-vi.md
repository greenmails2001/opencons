# OpenCons ERP · Từ BOQ đến báo cáo EVM

Hướng dẫn thực hành trên OpenCons 20.6.1 cho kỹ sư kế hoạch, QS và người kiểm soát chi phí. Có thể xem ngay EVM của lịch mẫu, sau đó lập một đường cơ sở và chốt số liệu cho một kỳ báo cáo. [Đăng nhập OpenCons](https://opencons.proj.vn/login)

## 1. Mở dự án và kiểm tra BOQ

1. Đăng nhập bằng tài khoản OpenCons đã được duyệt. Để thực hành tạo và phê duyệt đường cơ sở, dùng tài khoản được cấp quyền tạo, sửa và phê duyệt EVM.
2. Chọn **Dự án mẫu Việt Nam** trong bộ chọn dự án. Mở **BOQ** và chọn bảng khối lượng có cùng tên.
3. Kiểm tra 12 dòng công tác, khối lượng, đơn giá, thành tiền và đơn vị tiền **VND**. Mẫu dùng khối lượng IFC và đơn giá tham chiếu CWICR Hà Nội. Khi làm hồ sơ thật, dùng đơn giá ngân sách đã duyệt cùng phạm vi và cơ sở thuế cho mọi chỉ số.

**BAC** là tổng ngân sách kế hoạch của phạm vi theo dõi. Lịch mẫu hiện có **BAC = 151.759.093 VND** sau khi làm tròn theo VND.

## 2. Xem EVM nhanh từ tiến độ

1. Mở **Tiến độ 4D** và chọn lịch **Dự án mẫu Việt Nam**. Lịch đã có **14 hoạt động**, trong đó **12 hoạt động liên kết BOQ**. [Mở Tiến độ 4D](https://opencons.proj.vn/schedule)
2. Khi làm dự án mới, bấm **Generate from BOQ** trong màn hình lịch, chọn BOQ đã có giá và xem trước. Kiểm tra liên kết, chi phí kế hoạch và ngày bắt đầu/kết thúc của các hoạt động. Nếu lịch đã có số liệu thực hiện, giữ lịch đó và thử tạo lại trên một lịch riêng để bảo toàn số liệu.
3. Mở tab **EVM** trên lịch. Đọc ngày hiển thị cạnh tiêu đề và kiểm tra BAC, PV, EV, AC. Tab này tính từ chi phí kế hoạch, ngày hoạt động, phần trăm hoàn thành và chi phí thực tế đang lưu trên lịch. Ngày của tab này mặc định là ngày máy chủ.
4. Khi cập nhật hiện trường, dùng **Bảng tiến độ** hoặc chỉnh phần trăm hoàn thành của hoạt động trong bảng lịch. Dùng khối lượng hoàn thành đã xác nhận làm căn cứ. Trong tab **Tiến độ**, dùng **Ngày dữ liệu → Tiến tới** nếu cần chốt mốc theo dõi của lịch. Khi cần lưu lịch để đối chiếu về sau, dùng **Save baseline**. Đường cơ sở lịch và đường cơ sở EVM được lưu riêng.

Tại **01/12/2026** tôi đã kiểm tra lịch mẫu qua API. **PV = 44.690.798 VND**, **EV = 0** và **AC = 0**. CPI chưa tính được vì AC bằng 0. Để chốt EVM theo ngày báo cáo và nhập trực tiếp chi phí từ kế toán, tiếp tục ở màn hình **Giá trị thu được**.

## 3. Tạo và phê duyệt đường cơ sở EVM

1. Giữ đúng dự án đang chọn rồi mở **Giá trị thu được → Đường cơ sở mới**. Đặt tên **EVM mẫu Việt Nam** và nhập **Ngân sách khi hoàn thành** là `151759093`. Bấm **Tạo**. [Mở Giá trị thu được](https://opencons.proj.vn/full-evm)
2. Điền các kỳ PV lũy kế theo bảng. Các giá trị này được đọc từ lịch mẫu tại từng ngày, cùng phạm vi và cùng BAC. Bản 20.6.1 có màn hình tạo bản nháp và xem kế hoạch, còn việc nạp các kỳ thực hiện qua API ở phần cuối hướng dẫn.

| Ngày kết thúc kỳ | PV lũy kế (VND) |
|---|---:|
| 01/12/2026 | 44.690.798 |
| 08/12/2026 | 112.043.095 |
| 16/12/2026 | 151.759.093 |

3. Mở lại đường cơ sở và kiểm tra đủ ba kỳ ở tab **Kế hoạch**. Bấm **Kiểm tra lại**. Các ngày kết thúc kỳ phải tăng dần, PV lũy kế không giảm và PV kỳ cuối phải bằng BAC.
4. Bấm **Phê duyệt** khi hết lỗi. OpenCons chuyển đường cơ sở đã phê duyệt trước đó của cùng dự án sang trạng thái đã thay thế. Khi cần đổi kế hoạch đã duyệt, tạo một phiên bản đường cơ sở mới để giữ lịch sử.

## 4. Ghi số liệu tại ngày chốt

1. Xác định ngày chốt chung cho ba số lũy kế. **PV** lấy từ kế hoạch đã duyệt. **EV** bằng tổng khối lượng hoàn thành được chấp nhận nhân đơn giá ngân sách tương ứng. **AC** là chi phí đã phát sinh cho cùng phạm vi và cùng ngày, theo sổ chi phí hoặc bảng đối soát kế toán.
2. Chọn đường cơ sở vừa duyệt. Vào **Tiến độ → Ghi số liệu đo**.
3. Để chạy thử, nhập **Tính đến ngày** `2026-12-01`, **Giá trị thu được** `40000000`, **Chi phí thực tế** `48000000` và phương pháp dự báo `cpi`. Hai số EV và AC này là dữ liệu minh họa. Để trống **Giá trị kế hoạch** để OpenCons lấy `44690798` từ đường cơ sở.
4. Ghi chú **Số liệu minh họa** rồi bấm **Ghi lại**. Chọn đúng ngày báo cáo khi đối chiếu. Ghi lại trên cùng đường cơ sở và cùng ngày sẽ cập nhật số đo của ngày đó.

## 5. Đọc kết quả và chốt báo cáo

| Chỉ số | Cách đọc | Kết quả bài tập |
|---|---|---:|
| **SPI** | EV ÷ PV. Dưới 1 nghĩa là khối lượng hoàn thành theo giá trị ngân sách thấp hơn kế hoạch. | **0,895** |
| **CPI** | EV ÷ AC. Dưới 1 nghĩa là chi phí phát sinh vượt giá trị ngân sách của phần việc hoàn thành. | **0,833** |
| **SV** | EV − PV. Đây là chênh lệch tiến độ tính theo VND. | **−4.690.798 VND** |
| **CV** | EV − AC. Số âm thể hiện vượt chi phí. | **−8.000.000 VND** |
| **EAC** | BAC ÷ CPI. Dự báo tổng chi phí nếu hiệu suất chi phí hiện tại tiếp diễn. | **182.110.912 VND** |
| **ETC** | EAC − AC. Chi phí dự báo cho phần việc còn lại. | **134.110.912 VND** |
| **VAC** | BAC − EAC. Số âm thể hiện dự báo vượt ngân sách. | **−30.351.819 VND** |

Màn hình có thể làm tròn chỉ số hiển thị. Trước khi gửi báo cáo, ghi tên dự án, phiên bản đường cơ sở, ngày chốt, BAC/PV/EV/AC, SPI/CPI, phương pháp EAC và hành động xử lý. Với bài tập này, cần rà phần việc chậm so với kế hoạch và truy nguyên chi phí vượt 8 triệu VND so với giá trị phần việc đã hoàn thành.

Nếu chỉ số còn trống, kiểm tra mẫu số trước. SPI cần **PV > 0**, CPI cần **AC > 0**. Nếu BAC bằng 0 hoặc thấp hơn BOQ dự kiến, kiểm tra đã chọn đúng lịch và các công tác đã nhận chi phí kế hoạch. Trong màn hình Giá trị thu được, EAC của kỳ nằm ngay trên thẻ số đo. Tab **Dự báo → Tính toán** còn có luồng dự báo riêng dùng snapshot mới nhất từ **Tài chính → EVM Dashboard**.

## Nạp các kỳ PV cho bản nháp

Đoạn lệnh sau dùng Python 3, không cần cài thư viện. Người có quyền sửa EVM chạy sau khi tạo bản nháp **EVM mẫu Việt Nam**. Lệnh hỏi mật khẩu mà không hiển thị trên màn hình. Kiểm tra tên dự án và tên bản nháp trước khi chạy. Thao tác thay toàn bộ các kỳ trên bản nháp đã chọn.

```bash
python3 - <<'PY'
from getpass import getpass
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

base = "https://opencons.proj.vn/api/v1"
name = "EVM mẫu Việt Nam"
project_id = "ba3a36d1-ea69-4a39-85a2-715bb636a3ad"


def call(path, method="GET", body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(base + path, data, headers, method=method), timeout=20) as response:
        return json.load(response)


credentials = {"email": input("Email OpenCons: "), "password": getpass("Mật khẩu: ")}
token = call("/users/auth/login/", "POST", credentials)["access_token"]
query = urlencode({"project_id": project_id})
items = call("/full-evm/baselines/?" + query, token=token)["items"]
drafts = [item for item in items if item["name"] == name and item["status"] == "draft"]
if len(drafts) != 1:
    raise SystemExit("Cần đúng một bản nháp EVM mẫu Việt Nam trong dự án mẫu.")

draft = drafts[0]
periods = [
    {"period_end": "2026-12-01", "label": "Kỳ 1", "planned_value": "44690798"},
    {"period_end": "2026-12-08", "label": "Kỳ 2", "planned_value": "112043095"},
    {"period_end": "2026-12-16", "label": "Kỳ 3", "planned_value": "151759093"},
]
updated = call(f"/full-evm/baselines/{draft['id']}/periods/", "PUT", {"periods": periods}, token)
print(f"Đã nạp {len(updated['periods'])} kỳ cho {updated['name']}.")
PY
```
