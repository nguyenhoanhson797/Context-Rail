# Ví dụ · Từ “hay trùng lịch phòng” đến một bản đồ Rail

Đây là ví dụ giả định, **không phải dữ liệu của dự án đang mở**. Đọc khi cần hình dung độ chi tiết của `rail-map.md`. Các mã `S01`, `F01`, `P01`… là mã truy vết nội bộ, không phải slug Rail. Mục chưa có bằng chứng phải giữ là câu hỏi, không lấy mặc định trong ví dụ.

## 1. Từ một câu đến quyết định đầu tiên

> “Công ty muốn có app đặt phòng họp vì mọi người hay trùng lịch.”

**V0 có thể trả ngay:** Có hai cách hiểu: mọi người không biết phòng nào trống, hoặc đã có lịch nhưng hai người vẫn đặt được cùng một giờ. Phương án đầu chỉ cần hiển thị; phương án sau cần một nơi duy nhất quyết định ai giữ chỗ. Đề nghị kiểm trường hợp hai người cùng chọn một giờ trước khi dựng lịch cả tháng.

1. Lần trùng gần nhất xảy ra như thế nào, và hiện ai có quyền chốt lịch?
2. Mọi người được xem tên người đặt hay chỉ thấy trống/bận? Ai có thể giữ phòng?
3. Khi hai người cùng chọn, kết quả nào đủ cho buổi thử? Có cần đồng bộ lịch bên ngoài ngay không?

**Giả sử đã nhận câu trả lời cho ví dụ:** K01 nhân viên đang nhắn trong nhóm, không có nguồn chốt; K02 người dùng thường chỉ xem trống/bận và tự giữ một khung giờ; K03 chỉ một người được xác nhận, không cần lịch ngoài. Chưa có số liệu tần suất, không hứa giảm theo phần trăm.

- `A-LOGIN` · Giả định công ty có sẵn đăng nhập. Kiểm bằng hai tài khoản thử trước I01. Nếu sai, bổ sung việc chuẩn bị danh tính và xem lại thứ tự ghép.
- `Q-ROOM` · Ai quản lý danh sách phòng? Chủ vận hành trả lời trước khi dùng thật; có thể dùng phòng mẫu cho buổi thử.

```text
Goal: Không trùng lượt khi hai người cùng giữ chỗ
├─ S01 + S02 → F01 Tự giữ phòng → E01 Giữ chỗ nhất quán
│  └─ US01 · Nhân viên giữ một khung còn trống → UF01, UA01, WF01
│     └─ C01, U01, B01, A01, I01, Q01 → kiểm P01–P04
├─ S03 → F02 Quản lý lượt đã đặt · tiếp
└─ S04 → F03 Theo dõi sử dụng · sau
```

Cây trên để đọc phạm vi, không phải danh sách lệnh `part_of`. Các task được nối bằng phụ thuộc ở mục 4.

## 2. Picture và lộ trình

[JSON minh họa](../assets/picture.example.json) dùng `vibe` và `main` cho dự án giả định. Goal là tính nhất quán sau khi giữ chỗ; vision là tự phục vụ không lộ thông tin. Nhánh, pack và quyền phải kiểm lại cho từng dự án. Phân công đề nghị ngoài JSON: PO chốt phạm vi và nghiệm thu; vận hành cấp dữ liệu thử; người review khác người làm. Không dùng dữ liệu nhân viên thật trong fixture. Nếu đổi chính sách quyền, phải rà lại P01–P04 và trình lại phần bị tác động.

| Scope | Ưu tiên | Năng lực | Mốc | Lý do |
|---|---|---|---|---|
| S01 · Tra cứu giờ trống | must | F01 · Tự giữ phòng | Nay | Người dùng cần biết giờ còn trống trước và sau thao tác. |
| S02 · Giữ phòng không trùng | must | F01 | Nay | Chứng minh rủi ro chính. |
| S03 · Hủy lượt của mình | should | F02 · Quản lý lượt đã đặt | Tiếp | Cần chính sách hủy; chưa bắt buộc để thử tranh chỗ. |
| S04 · Thống kê tần suất sử dụng | could | F03 · Theo dõi sử dụng | Sau | Chỉ hữu ích khi đã có đủ dữ liệu. |

**Won't:** không đồng bộ lịch bên ngoài. Không có task “chuẩn bị tích hợp lịch” trong lát cắt. Nếu yêu cầu thay đổi, mở lại quyết định này, không thêm việc ngầm.

## 3. Lát cắt, đặc tả và hợp đồng

Chỉ xem lịch thì rẻ nhưng chưa chứng minh được chống trùng. Đặt định kỳ hoặc hủy nhiều lượt lại thêm chính sách không cần cho lần thử. Chọn **một phòng, một khung có sẵn, hai tài khoản thường**. Với `vibe`, dự kiến `F01 → E01 Giữ chỗ nhất quán → US01 Nhân viên giữ một khung còn trống`. `E01` và `US01` cùng phạm vi ở lần này nên dùng chung rõ ràng ba đặc tả dưới đây; khi mở rộng epic phải rà lại.

### UF01 · user-flow

Nhân viên đăng nhập → chọn ngày và phòng → xem trống/bận → chọn giờ trống → xác nhận → tải lại. Nếu có người giữ trước, hiển thị bận và cho chọn khung khác. Nếu mất phản hồi, kiểm kết quả của yêu cầu cũ, không tự tạo lượt mới. Người chưa đăng nhập không được giữ; người dùng thường không có quyền đọc tên người khác từ lịch chung.

### UA01 · uat

Dùng dữ liệu thử mới cho từng ca. A và B là hai tài khoản thường đã đăng nhập, R1 là phòng mẫu, T1 là khung cố định. Bằng chứng ở cột cuối **chưa thu**.

| Ca | Điều kiện và thao tác | Kết quả, kể cả điều không được xảy ra | Bằng chứng cần thu |
|---|---|---|---|
| P01 | R1/T1 còn trống, A giữ và tải lại, B xem lịch | A được xác nhận, cả hai thấy bận, không có tên A trên lịch chung | Thao tác hai phiên và phản hồi lịch đã lọc |
| P02 | A và B cùng thấy trống, gửi giữ R1/T1 đồng thời | Một xác nhận, một báo bận, chỉ một lượt đã lưu | Kết quả hai lệnh và đối chiếu kho thử |
| P03 | Hệ thống đã ghi cho A nhưng phản hồi bị mất, A thử lại cùng khóa và nội dung | Trả cùng biên nhận, không tạo thêm lượt | Mã biên nhận thử và số lượt trước/sau |
| P04 | A hết phiên trước khi xác nhận | Không ghi lượt, xóa chi tiết phiên cũ và yêu cầu đăng nhập | Trạng thái màn hình và số lượt không đổi |

### WF01 · wireframe

```text
[Ngày ▾]  [Phòng R1 ▾]
09:00–09:30   Trống      [Giữ phòng]
09:30–10:00   Bận        —
```

Khi đang lưu, khóa nút vừa bấm. Khi xung đột, đổi dòng thành “Bận”, giữ bộ lọc và đưa lựa chọn sang khung khác. Khi không có khung giờ, cho đổi ngày. Khi mất mạng, phân biệt “chưa biết kết quả” với “bị từ chối”. Không hiện tên người đặt. Đây là phác thảo để duyệt, không phải UI đã kiểm.

### D01 · Nơi quyết định giữ chỗ

**Đề xuất:** không chốt bằng trạng thái nút. Hai màn hình có thể đều thấy trống. Lõi nhận `slot, intent, context` bất biến và trả quyết định; adapter máy chủ bảo đảm ghi có điều kiện trên cặp `(room_id, slot_id)` cùng biên nhận chống lặp. Kiểm quyền hiện tại trước khi trả biên nhận, xét lệnh lặp trước kết luận khung đã bận. Nếu sau này cho đặt khoảng giờ tùy ý, quy tắc cặp khóa không còn đủ, phải xét lại D01.

Mẫu nối tối thiểu: `R1/T1 + yêu cầu mới khi trống → held`; `khác người khi bận → occupied`; `cùng người, khóa và nội dung → biên nhận cũ`; `hết phiên → denied`. Lịch chung chỉ công bố khung giờ và trống/bận. View nhận dòng đã định dạng và phát `hold(slotRef)`; presenter chuyển kết quả sang trạng thái hiển thị. Không truyền DTO dịch vụ vào view.

## 4. Bản đồ công việc dự kiến

| ID | Story | Loop / recipe | Chờ | Vai trò | Vùng ghi minh họa | Đầu ra và kiểm chứng |
|---|---|---|---|---|---|---|
| C01 | US01 | LC / flow | — | Hợp đồng | `contracts/slots/` | Các ví dụ D01; mẫu lịch không có danh tính. |
| U01 | US01 | LU / flow | C01 | UI | `views/slots/` | WF01 bằng VM riêng, không API; kiểm tay chờ, bận, hết phiên. |
| B01 | US01 | LB / flow | C01 | Nghiệp vụ | `domain/slots/` | Quyết định thuần; cùng đầu vào cùng kết quả, từ chối không đổi trạng thái. |
| A01 | US01 | LA / flow | B01 | Lưu trữ | `adapters/slots/` | Ghi thật có điều kiện và chống lặp; thử P02–P03 với kho thử. |
| I01 | US01 | LI / flow | U01,A01 | Tích hợp | `bootstrap/slots/` | Nối presenter, cổng, adapter; chạy P01 qua UI và dịch vụ thật. |
| Q01 | US01 | LQ / uat-flow | I01 | Kiểm độc lập | `evidence/slots/` | Đối chiếu P01–P04, dùng lại bằng chứng đúng phiên bản; ghi ca chưa đạt. |

Chỉ đầu mối tích hợp giữ cấu hình chung, các nhánh không sửa vùng khác. Người khác review mỗi kết quả. Khi có hai người triển khai: `C01 → (U01 ∥ B01)`, `B01 → A01` ngay cả khi U01 chưa xong, `(U01 + A01) → I01 → Q01`. Nếu chỉ có một người, giữ phụ thuộc và làm tuần tự. Hai đầu vào chặn ghép: tài khoản thử và kho thử riêng. Đây không phải các loop đang chạy.

| Nguồn | Đường truy vết | Cần chứng minh |
|---|---|---|
| S01 | F01 → E01 → US01 → UF01/WF01/UA01 · P01,P04 → C01,U01,I01,Q01 | Lịch đúng, không rò dữ liệu, không ghi khi hết phiên. |
| S02 | F01 → E01 → US01 → UF01/WF01/UA01 · P01–P04 → C01,B01,A01,I01,Q01 | Một lượt duy nhất, lặp an toàn, quyền được kiểm lại. |

## 5. Đưa sang Rail mà không trộn đề xuất và sự thật

**Nếu mới:** chủ dự án xác nhận picture và đường dẫn đích. Bàn giao draft cho người được phép theo `context-rail-onboarding`. `rail init --draft-file <file>` là thao tác **ghi**; bản nháp không phải phê duyệt. Chỉ lập danh sách lệnh cho phiên bản, pack và quyền đã biết. Sau khi có store, đọc lại `rail overview`, `rail model`, `rail types`, `rail read map`, tránh tạo goal thứ hai.

**Nếu đã có:** giả sử feature “Lịch phòng” có sẵn. Không chạy `init`. Ví dụ bảng đối chiếu dưới đây dùng ký hiệu giữ chỗ, không phải etag thật.

| Mục hiện tại / bản đọc | Đề nghị | Tác động và người quyết |
|---|---|---|
| Feature lịch phòng / `<etag đọc lại>` | Giữ, tái dùng làm F01 | Điều phối kiểm cùng mục tiêu, không tạo trùng. |
| Scope chỉ đọc lịch / `<etag đọc lại>` | Đề nghị bổ sung S02 có quyền ghi | Chủ dự án duyệt thay đổi bảo vệ; chặn đồng bộ phần ghi. |
| UAT cũ không thử đồng thời / `<etag đọc lại>` | Đối chiếu ca cũ, bổ sung P02–P03 không đánh số lại | PO xác nhận bản mới; không dùng kết quả cũ làm bằng chứng. |

**Thứ tự dự kiến sau khi đủ quyền:** đối chiếu goal/feature → tạo hoặc dùng lại UF01, UA01, WF01 → gắn cả E01 và US01 với đủ ba spec → gắn task vào US01 và kiểm tham chiếu hiệu lực → thêm cạnh phụ thuộc → kiểm thứ tự, brief, điều kiện mở loop. Các dạng lệnh sau **chỉ là mẫu**, không chạy trong chế độ lập bản đồ:

```text
rail change add <preset> "<tên>" --rel part_of=<slug-cha> --body-file <mô-tả> --key <khóa-thao-tác>
rail change link <slug-story> references <slug-uat> --expect <etag-story-hiện-tại>
rail change link <slug-A01> depends_on <slug-B01> --expect <etag-A01-hiện-tại>
rail read show <slug-A01>
rail work brief <slug-A01> --role implementer
```

Đọc lại etag sau mỗi lần ghi vào cùng đối tượng; không đoán slug từ `A01`. Nếu mất phản hồi, đối chiếu trước khi thử lại cùng khóa. Khi thiếu quyền, dừng ở bảng trên. Không dùng `change propose` để đề xuất sửa nội dung: trên CLI 5.4.0 lệnh đó chỉ đề xuất **trạng thái**.

**Kết luận mẫu:** 2/2 must có ca và kế hoạch chứng minh, 0 ca đã chạy. Picture là đề xuất, chưa ghi Rail, chưa mở vòng. Việc tiếp theo: PO xác nhận lịch chỉ hiển thị trống/bận và một khung chỉ có một lượt giữ trước khi chốt P01–P04.
