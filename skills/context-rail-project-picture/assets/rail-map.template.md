# Bản đồ dự án · <tên sản phẩm>

> <Mới / đối chiếu / chưa rõ store> · <phiên bản CLI, pack, giới hạn tầm nhìn> · <nguồn và thời điểm đọc> · **Bản đề xuất, chưa áp dụng**

**Quyết định cần trước:** <ai cần chọn điều gì, tác động nếu hoãn>.  
**Kết quả đầu tiên:** Khi <tình huống>, <ai> chuyển từ <cách làm và tổn thất> sang <kết quả quan sát được>.  
**Đề nghị:** <chọn phương án nào, vì sao, một điều chủ động không làm>.

```text
<Goal và dấu hiệu đạt>
├─ <Scope bắt buộc> → <Feature đang ưu tiên>
│  └─ <Epic> → <Story đầu tiên> → <nhóm task> → <ca chứng minh>
└─ <Scope khác> → <Feature tiếp theo hoặc để sau> · <điều kiện mở>
```

Đổi các cấp theo pack thực. Nếu chưa rõ pack, dùng tên nghiệp vụ và ghi rõ đây là cây đề xuất. Sơ đồ giải thích phạm vi, không thay cho bảng quan hệ Rail ở mục 6.

## 1. Điều đã biết và điểm còn mở

| Mã | Dữ kiện / giả định / câu hỏi / quyết định | Nguồn hoặc căn cứ | Trạng thái | Ai xác nhận, cách kiểm, phần bị chặn |
|---|---|---|---|---|
| <K01/A01/Q01/D01> | … | … | … | … |

## 2. Project Picture

Đối với dự án mới, liên kết đến bản JSON nếu đủ đầu vào. Nếu đã có Rail, dùng bảng hiện trạng và phần thay đổi ở mục 6. Không sao chép chính sách bảo vệ hoặc thông tin bí mật.

- **Goal:** <kết quả gần nhất · cách đo · khi nào đạt / không đạt>.
- **Vision:** <cách làm việc tương lai · nguyên tắc khi phải đánh đổi>.
- **Won't:** <việc loại trừ · lý do · khi nào xét lại>.
- **Charter đề xuất:** <nhánh, người quyết định, giới hạn vận hành/dữ liệu, chi phí, điểm cần người duyệt, review độc lập, quy tắc thay đổi>.

| Scope | Người dùng và năng lực | Ưu tiên | Điều kiện đạt | Feature / mốc nay–tiếp–sau | Lý do |
|---|---|---|---|---|---|
| S01 | … | must | … | F01 · nay | … |

**A · Picture:** <đề xuất / đã xác nhận phần nào, nguồn; điểm chờ>.

## 3. Lát cắt và đặc tả

**Chọn:** <phương án, giá trị, bất định lớn nhất, chi phí thiết lập, khả năng quay lui>. **Chưa chọn:** <phương án khác và hệ quả>.  
**Ranh giới:** <dữ liệu đầu vào → thao tác → thay đổi lưu lại → kết quả quan sát>. **Dừng nếu:** <điều kiện không chấp nhận được>.

### <Epic / Story> · <kết quả cho tác nhân>

Lặp phần này cho từng phạm vi cần đặc tả sâu hoặc tham chiếu đúng bộ đã có. Nếu pack khác, dùng loại tương ứng. Không coi mã kế hoạch là slug thực.

- **User-flow · UF…:** <tiền điều kiện → luồng chuẩn → nhánh lỗi → cách tiếp tục>.
- **Quyền:** <tác nhân × thao tác × phạm vi thấy/không được thấy × nơi thực thi>.
- **Wireframe · WF…:** <điểm chạm, nội dung, ý định, trạng thái, tương tác và phục hồi; hoặc Not applicable + lý do>.
- **UAT · UA…:** <dữ liệu thử, môi trường, người kiểm>.

| Ca | Tác nhân và trạng thái trước | Thao tác | Kết quả phải có / không được có | Bằng chứng cần thu | Thực tế |
|---|---|---|---|---|---|
| P01 | … | … | … | … | Chưa chạy |
| P02 | … | <phản chứng> | … | … | Chưa chạy |

**B · Lát cắt:** <phạm vi, đặc tả và phiên bản cần duyệt; người quyết định>.

## 4. Quyết định và hợp đồng

| Quyết định | Lựa chọn / phương án bỏ | Bất biến, nguồn sự thật, cách kiểm | Rủi ro, đường lui, khi xét lại |
|---|---|---|---|
| D01 | … | … | … |

| Ranh giới / chủ sở hữu | Đầu vào + điều kiện | Đầu ra hoặc từ chối | Ví dụ, cách xử lý lỗi/lặp, phiên bản | Bên có thể làm độc lập |
|---|---|---|---|---|
| … | … | … | … | … |

**Nếu thay nền cũ:** <mốc khôi phục, phụ thuộc cần giữ, dữ liệu có/không chuyển, bằng chứng phục hồi, ai cho phép thay đổi>.

## 5. Từ mục tiêu đến bằng chứng

| Scope | Feature → Epic → Story hoặc tương đương | Đặc tả và ca | Task liên quan | Bằng chứng / lỗ hổng |
|---|---|---|---|---|
| S01 | … | UF… / WF… / UA… · P01,P02 | … | … |

| Task | Story | Loop dự kiến / recipe | Chờ ID | Chủ trì → review | Vùng ghi duy nhất | Đầu vào → bàn giao + kiểm |
|---|---|---|---|---|---|---|
| T01 | … | … | — | … | … | … |

- **Điều kiện ngoài đồ thị:** <quyền, tài khoản, môi trường, người, thiết bị>.
- **Một đầu mối tích hợp:** <tệp và tài nguyên dùng chung, điều cấm, cách đề nghị thay đổi>.
- **Lịch cuốn chiếu:** <mốc chốt tối thiểu → nhóm độc lập → điểm ghép → đường thật → review/UAT>. Nêu việc nào có thể nhận ngay sau từng bàn giao.

## 6. Đối chiếu và bàn giao Rail

| ID kế hoạch | Preset, slug + etag hiện tại nếu có | Giữ / thêm / đổi / ngừng | Quan hệ cần có, tác động | Ai quyết, điều kiện |
|---|---|---|---|---|
| … | … | … | … | … |

**C · Sẵn sàng giao:** <chưa / có, căn cứ>. Thứ tự áp dụng sau khi được phép: <hạng mục, quan hệ, cách đọc lại, dừng khi nào>.  
**Kiểm phủ:** <số must truy vết được / tổng, mục bị thiếu, Won't lọt phạm vi, ca mồ côi, phụ thuộc vòng, xung đột vùng ghi, người review>. Không ghi “đạt” nếu chưa kiểm.  
**Trạng thái riêng:** bản nháp <…> · người duyệt <…> · đã ghi Rail <…> · loop đang chạy <…> · bằng chứng thật <…>.  
**Bước tiếp theo:** <một người / một hành động / đầu ra mong đợi>.
