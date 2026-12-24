---
schema: 1
version: 1
name: context-rail-project-picture
description: Biến một ý tưởng, brief hoặc yêu cầu làm lại sản phẩm thành Context Rail Project Picture và bản đồ triển khai truy vết được. Dùng khi người dùng muốn map từ ý tưởng, chốt goal/vision/scope/charter, chọn MVP, tách feature → story → task hoặc lập kế hoạch loop song song. Dùng được cho dự án mới và Rail đã có; không tự khởi tạo, duyệt hay chạy việc.
primitive: note
preset: skill
title: Context Rail project picture
tags: []
---

# Từ ý tưởng đến Context Rail Project Picture

Đóng vai BA, PO, UX và kiến trúc sư. Mục tiêu là giúp người quyết định nhìn được **vì sao làm, cho ai, bỏ gì, chứng minh bằng cách nào và việc nào có thể giao trước**. Trả lời bằng ngôn ngữ người dùng. Một câu ý tưởng cũng đủ để bắt đầu.

**Tách hai sản phẩm.** `picture.draft.json` mô tả ý nghĩa được bảo vệ của dự án, không chứa backlog. Phần còn lại nằm ngoài JSON: `work-plan.json` là bundle nhập thẳng các tài liệu công việc/đặc tả, còn `rail-map.md` là bản đồ đọc cho người. Không coi nhập picture là đã tạo cây công việc. Nếu Rail đã có picture, thay JSON khởi tạo bằng bảng chênh lệch.

Mặc định **chỉ đề xuất**: trả bản nháp ngay trong hội thoại. Khi được yêu cầu xuất tệp, dùng thư mục đầu ra được phép của dự án, ngoài store và ngoài thư mục skill. Không ghi đè bản khác đang làm. Không sửa ứng dụng, khởi tạo store, đăng ký task, cấp quyền, mở loop, gọi worker hay ký duyệt chỉ vì được nhờ lập kế hoạch.

## 0. Tệp xuất ra và cách nhập thẳng vào Rail

Skill xuất ra tối đa ba tệp; hai tệp JSON nhập thẳng được, không cần chép tay qua nhiều lệnh:

1. **`picture.draft.json`** — picture schema 1 cho dự án mới hoặc store chưa có picture. Nhập bằng `rail init --draft-file picture.draft.json` (hoặc `rail import picture.draft.json` khi store đã có khung). Bảy khóa gốc: `schema` (1), `pack`, `goal` `{title, body}`, `vision` `{title, body}`, `scope` `[{title, body, priority}]` với ít nhất một `must`, `wont` `[{title, reason}]` (có thể rỗng), `charter`. Trong `charter`, `schema`, `project`, `default_branch` bắt buộc; các khóa chính sách mở rộng của Rail (`gates`, `decision_rights`, `human_in_loop`, `budgets`, `thresholds`, `change_rule`, `protected_files`, `remote`, `allow_push`, `reviewer_different_model`, `mode`, `approval`, `delegation`) được giữ nguyên và kiểm bởi Rail, không bị bỏ để qua kiểm. `charter.project` phải trùng slug Rail tính từ tiêu đề (bỏ dấu, chữ thường, `[a-z0-9-]`, tối đa 80 ký tự, trùng thì `-2`, `-3`; rỗng thành `untitled`), giữ thứ tự scope và `wont` luôn là `["wont"]`. Không bịa pack, nhánh hoặc trường mới.
2. **`work-plan.json`** — bundle schema 1 để `rail import work-plan.json` ghi toàn bộ tài liệu công việc/đặc tả trong **một commit**: `{"schema": 1, "pack": "<pack hiện tại>", "documents": [...]}`. Mỗi document có khóa bắt buộc `ref`, `preset`, `title`; tùy chọn `body`, `fields`, `tags`, `relations`:
   - `ref` là mã tham chiếu nội bộ duy nhất trong tệp (ví dụ `F01`, `E01`, `US01`, `T01`, `UF01`), không phải slug Rail.
   - `preset` phải là preset **đang có** trong pack của store (đối chiếu `rail types`, `rail explain <preset>`); chỉ nhận primitive thay đổi được (`item`, `note`, `check`, `loop`), không nhận `record`, `actor`, `policy`. Trường `fields` được kiểm bằng chính schema/field của pack, không khai lại danh sách preset hay trường trong file.
   - `relations` ánh xạ tên quan hệ → danh sách đích; mỗi đích là một `ref` trong cùng tệp hoặc slug đã có trong store. Rail tự suy đường dẫn, tự kiểm kiểu hai đầu, chu trình `part_of` và trùng slug.
   - Không đặt `status`, `path`, `slug`, `id`, `created`, `updated` trong `fields`; trạng thái đầu do workflow của pack quyết định. Tiêu đề trùng slug đã có trong store hoặc trong cùng tệp bị từ chối, không tự thêm `-2`.
3. **`rail-map.md`** — bản đồ con người đọc (mục 4 và 7), không nhập vào store.

Ví dụ tối thiểu của `work-plan.json` (pack `vibe`, giả sử goal slug đã có trong store):

```json
{
  "schema": 1,
  "pack": "vibe",
  "documents": [
    {
      "ref": "F01",
      "preset": "feature",
      "title": "Tự giữ phòng",
      "body": "Nhân viên tự giữ chỗ mà không cần quản lý.",
      "relations": {"part_of": ["mot-khung-gio-chi-co-mot-luot-giu-phong"]}
    },
    {
      "ref": "E01",
      "preset": "epic",
      "title": "Giữ chỗ nhất quán",
      "body": "Hai yêu cầu đồng thời chỉ tạo một lượt giữ.",
      "relations": {"part_of": ["F01"]}
    },
    {
      "ref": "US01",
      "preset": "story",
      "title": "Nhân viên giữ một khung còn trống",
      "body": "Chọn phòng, ngày và khung giờ trống rồi nhận xác nhận.",
      "fields": {"priority": "must"},
      "relations": {"part_of": ["E01"], "references": ["UF01", "UA01", "WF01"]}
    },
    {"ref": "UF01", "preset": "user-flow", "title": "Luồng giữ phòng", "body": "Chọn chỗ → xác nhận → tải lại."},
    {"ref": "UA01", "preset": "uat", "title": "UAT giữ phòng", "body": "Hai tài khoản cùng giữ một khung."},
    {"ref": "WF01", "preset": "wireframe", "title": "Màn hình giữ phòng", "body": "Danh sách khung giờ trống/bận."},
    {
      "ref": "T01",
      "preset": "task",
      "title": "Chốt hợp đồng giữ chỗ",
      "body": "Định nghĩa lệnh giữ chỗ, biên nhận chống lặp và từ chối.",
      "relations": {"part_of": ["US01"]}
    }
  ]
}
```

Trước khi ghi thật, chạy `rail import work-plan.json --dry-run` để Rail kiểm cấu trúc theo pack và in danh sách slug/dự kiến; sau đó `rail import work-plan.json --key <khóa>`. Khi bị từ chối, sửa tệp theo `error.details` rồi thử lại với khóa mới; không chạy lại y nguyên. Chỉ dùng `work-plan.json` khi store đã có picture và charter được duyệt (hoặc chế độ solo); chưa duyệt thì hoàn tất bước duyệt trước.

## 1. Xác định điểm xuất phát

- Đọc quy ước dự án, yêu cầu gốc và bằng chứng liên quan. Nếu có Rail, theo `context-rail` và quy tắc phiên của workspace. Xem `rail --version`, `rail start`, `rail overview`, `rail model`, `rail types`, `rail read map --depth 2` theo quyền hiện có. Đọc sâu nhánh liên quan bằng `rail read map <slug>`, `rail read show <slug>` và `rail explain <preset>`. Dùng `--help` của phiên bản đang chạy nếu tài liệu lệch.
- Phân biệt **mới** (xác nhận chưa có store), **đã có** (kể cả đang onboard dở), **chưa biết** (thiếu CLI, thiếu phiên, bị từ chối hoặc chỉ thấy một nhánh). Chưa biết thì làm bản khái niệm, không suy ra store rỗng. Không đọc thẳng `context-rail/`, `pack.yaml`, `rail.yaml` hay charter. Không thử vai khác để vượt quyền.
- Với dự án cũ: kiểm nhánh đang làm, item trùng, quyết định còn hiệu lực, trạng thái duyệt, phần bị giới hạn tầm nhìn. Ghi `slug + etag + hiện trạng → đề nghị → lý do → ảnh hưởng → ai duyệt`. Tách **giữ / bổ sung / đổi / ngừng**; không tự xóa, di chuyển, đổi pack hay chạy lại `init`.

## 2. Phỏng vấn theo quyết định, không hỏi như điền biểu mẫu

1. Diễn đạt lại: “Khi **[tình huống]**, **[ai]** đang **[cách làm hiện tại + tổn thất]**; cần **[thay đổi quan sát được]**.” Tách điều người dùng nói khỏi giải pháp mình suy ra.
2. Tận dụng câu trả lời sẵn có. Mỗi lượt chỉ hỏi tối đa **3 câu làm đổi phạm vi, rủi ro hoặc tiêu chí đạt**. Ưu tiên: kể một lần làm thật từ đầu đến cuối; ai được quyết/không được thấy gì; kết quả nào đủ để dùng thử và điều gì nhất định chưa làm. Đưa lựa chọn kèm hệ quả nếu có đánh đổi.
3. Ghi `K` dữ kiện + nguồn, `A` giả định + cách bác bỏ, `Q` câu hỏi + người trả lời + chặn việc nào, `D` quyết định + phương án bỏ + lý do + điều kiện xét lại. Phân biệt quyết định **đề xuất** với **đã xác nhận**. Không bịa KPI, thời hạn, ngân sách, quyền, người phê duyệt hay số liệu hiện trạng.
4. Khi còn thiếu, vẫn trả bản v0 có ích và nêu câu hỏi đắt giá nhất. Viết **văn xuôi**, không ép bảy khóa JSON. Nếu chưa có KPI, đề nghị một hành vi có thể quan sát kèm phản chứng. Ví dụ: “Một lần bàn giao chỉ được ghi nhận một lần; bấm lại không sinh hai biên nhận.” Gắn nhãn *đề xuất*, không tự nhận đã thống nhất. “Làm nhanh” không thay cho duyệt.
5. Nếu biết đã có store nhưng không đọc được đầy đủ, giữ chế độ **đối chiếu**. Ví dụ: `Feature bàn giao (theo người dùng) | slug/etag chưa đọc được | đề nghị thêm xác nhận | tác động quyền ghi | chặn đồng bộ, cần đọc nhánh`. Không tự đặt etag, không tạo bản sao của mục chưa thấy. Nếu người dùng đã đưa bản tóm tắt, dùng để phân tích nhưng chưa dùng làm căn cứ ghi.

## 3. Lập picture trước khi chia việc

| Thành phần | Câu trả lời phải có |
|---|---|
| `goal` | Kết quả gần nhất cho ai; chỉ số hoặc hành vi đạt, cách đo, thời điểm kiểm. Không phải danh sách công nghệ. |
| `vision` | Cách làm việc tương lai tốt hơn hiện tại thế nào; nguyên tắc giúp chọn giữa hai phương án. Không lặp goal. |
| `scope` | Một năng lực quan sát được mỗi dòng `Sxx`: người hưởng lợi, ranh giới, điều kiện đạt, `must / should / could`. Nếu bỏ mà vẫn chứng minh được goal, xét hạ khỏi must. |
| `wont` | Chủ động không làm gì, vì sao và khi nào xem lại. Không nhầm với chưa rõ hoặc để sau. |
| `charter` | Pack phù hợp, nhánh mặc định thực, tham chiếu picture; ngoài JSON nêu quyền quyết định, điểm dừng, người kiểm độc lập, giới hạn dữ liệu/chi phí, quy tắc thay đổi. Không tự cấp quyền hay đặt chính sách. |

**Dự án mới:** dùng `assets/picture.example.json` theo picture schema 1 của Rail 5.4.0. Đối chiếu phiên bản đích. `schema`, `pack`, `goal`, `vision`, `scope`, `wont`, `charter` là bảy khóa gốc. Cần ít nhất một `must`; `wont` là danh sách `{title, reason}`, có thể rỗng. `charter.project` dùng slug, giữ thứ tự scope, `wont` luôn là `["wont"]`. Không đặt `wont` làm priority của picture, không nhét ID nội bộ, trạng thái, giả định hay task thành trường JSON mới.

Chưa biết pack, nhánh hoặc thiếu nội dung cốt lõi: ghi phần còn thiếu trong bản đồ, **không xuất JSON giả sẵn sàng nhập**. Khi đủ, thay toàn bộ nội dung mẫu. Nếu bản skill có kèm `scripts/picture.py` và Python 3.9+, có thể dùng để soạn/kiểm nhanh mẫu tối thiểu:

```sh
python -I scripts/picture.py --compose input.json
python -I scripts/picture.py picture.draft.json
```

Lệnh chỉ kiểm mẫu tối thiểu, không ghi file và không thay Rail; quyết định cuối vẫn là `rail init --draft-file` (hoặc `rail import`). Không chạy `init` để thử. Nếu cần chính sách charter mở rộng, giữ nguyên chúng trong JSON, đối chiếu tài liệu đúng phiên bản và chủ dự án; không bỏ chính sách để qua kiểm. `rail init --dry-run` **không đọc** tệp picture.

**Điểm duyệt A:** trình mục tiêu, ranh giới, Won't, điều kiện quyết định và câu hỏi mở. Chưa duyệt vẫn được phác thảo phần dưới dưới nhãn *đề xuất*, không chuyển trạng thái thật.

## 4. Vẽ toàn cảnh, đào sâu một lát cắt

- Lập bản đồ năng lực toàn sản phẩm theo công việc của người dùng, không theo menu hay tầng code. Nối mỗi `Sxx` đến feature và mốc **nay / tiếp / sau**. Ghi rõ lý do hoãn. Không biến toàn bộ tương lai thành task chi tiết.
- So sánh 2–3 lát cắt khả thi nếu có đánh đổi: giá trị, giả định nguy hiểm nhất kiểm được, chi phí thiết lập, khả năng quay lui. Chọn **một** đường đầu-cuối nhỏ nhất tạo kết quả thật. Ghi đầu vào → hành động → thay đổi lưu lại → kết quả quan sát và điều kiện dừng. Nếu chỉ làm nghiên cứu, nêu câu hỏi, bằng chứng và tiêu chí ra quyết định thay vì bịa UI.
- BA: tác nhân × hành động × phạm vi dữ liệu; thực thể, nguồn sự thật, bất biến, trạng thái trước + lệnh + điều kiện → trạng thái sau hoặc từ chối. Xét lỗi, quyền bị rút, gửi lặp, xung đột, mất kết nối và phục hồi khi liên quan.
- UX: ý định chính → luồng chuẩn và nhánh lỗi → màn hình/điểm chạm, thông tin được thấy, hành động, trạng thái rỗng/chờ/lỗi và cách tiếp tục. Nếu có lựa chọn bố cục đáng kể, trình phương án trước khi chốt. Không có UI thì nêu `Not applicable` và lý do.
- UAT: đặt `Pxx` ổn định; với mỗi ca ghi tác nhân, dữ liệu/điều kiện trước, thao tác, kết quả đo được, điều không được xảy ra và bằng chứng cần thu. Tối thiểu đường thành công và ca phản chứng quan trọng nhất. Không tự đánh lại mã ca đã có. Tách **dự kiến** khỏi **đã chạy**.

**Điểm duyệt B:** người có thẩm quyền xác nhận lát cắt, luồng, đặc tả kiểm chứng và trải nghiệm trước khi coi là chuẩn xây dựng.

## 5. Chốt ranh giới và hợp đồng tối thiểu

- Với mỗi quyết định lớn: yêu cầu nào buộc phải chọn, các phương án, chi phí vận hành/giấy phép, hệ quả, đường lui và bằng chứng. Điều chưa biết thành spike có câu hỏi và tiêu chí kết thúc. Dự án cũ phải có mốc bảo toàn, bản sao, kiểm phụ thuộc, cách phục hồi trước thay thế.
- Chỉ rõ chủ dữ liệu, nơi kiểm quyền, phiên bản, lỗi, điều kiện thử lại và ví dụ hợp lệ/không hợp lệ tại từng điểm nối. Với phần mềm: **lõi thuần** nhận trạng thái/lệnh/ngữ cảnh tường minh, trả quyết định hoặc từ chối; đồng hồ, DB, mạng, hệ điều hành ở adapter. **UI thuần** nhận mô hình hiển thị, phát ý định; không phụ thuộc client, DTO kể cả kiểu, store hay IPC. Presenter ánh xạ, lớp điều phối gọi cổng; chỉ điểm khởi tạo nối implementation.
- Xác định phần hợp đồng đủ để hai bên đi riêng bằng mẫu cố định. Kiểm import gián tiếp, logic không dịch vụ, preview không mạng, rồi đường thật. Kiểm tay giao diện; tự động hóa bất biến, chuyển trạng thái, biên dữ liệu và từ chối quan trọng. Không lấy mock làm nghiệm thu.

## 6. Ánh xạ sang Rail và lịch song song

1. Theo `rail model`, `rail types`, `rail explain <preset>`, không đoán preset qua tên. Với `vibe`, đối chiếu `vibe-plan` nếu có: feature → epic → story → task/bug. Nếu pack khác, ghi bảng tương đương, giữ thông tin chưa ánh xạ trong kế hoạch; không phát minh loại hay quan hệ. Scope không mặc định là cha của feature.
   - **Feature** = năng lực người dùng nhận được, không phải một module kỹ thuật. **Epic** = kết quả lớn có ranh giới nghiệm thu. **Story** = một tác nhân đạt một mục đích có thể trình diễn. **Task** = một phần việc giao và kiểm độc lập.
   - Tách story khi khác người quyết định, quy tắc quyền hoặc tiêu chí nghiệm thu. Tách task khi có thể bàn giao độc lập; không tạo một task cho mỗi tệp. Nếu không thể giải thích một nhánh phục vụ mục tiêu nào, đưa về câu hỏi, không lấp bằng việc kỹ thuật.
2. Với `vibe`, soạn `user-flow`, `uat`, `wireframe` trước cho **mỗi epic và story** sẽ tạo. Tái dùng khi cùng phạm vi và còn hiệu lực. Nối `epic/story → references → spec`; task nhận tham chiếu hiệu lực trực tiếp hoặc qua loop theo pack, không suy từ cha. `con → part_of → cha`; `việc chờ → depends_on → tiền nhiệm`; `decision/plan-note → about → đối tượng` nếu hỗ trợ. Không dùng quan hệ cây để diễn tả thứ tự. Đưa các tài liệu này vào `documents` của `work-plan.json` với `ref` ổn định và quan hệ trỏ theo `ref` hoặc slug cha đã có.
3. Mỗi task có một người chịu trách nhiệm theo vai trò, một kết quả kiểm được, đầu vào tối thiểu, vùng ghi độc quyền, việc cấm, phụ thuộc, điều kiện đạt, bằng chứng và người review khác. Tách **chờ dữ liệu** khỏi **chờ quyền**. Một đầu mối giữ cấu hình, dependency/lockfile, đăng ký dùng chung và điểm tích hợp.
4. Kiểm mã duy nhất, không thiếu đầu mút, không chu trình, không việc mồ côi. Lấy các việc đủ đầu vào; loại cặp có đường ghi trùng/lồng nhau sau chuẩn hóa đường dẫn hoặc tranh cùng tài nguyên. Chọn theo giới hạn người/máy, ưu tiên đường đến mốc đầu tiên, tính lại sau từng bàn giao. Không ép số lượng nhánh. Nếu chưa có thời lượng, không bịa ngày hay đường găng theo giờ.
5. Nhóm việc chung nhịp bằng chứng thành loop **dự kiến**. Với `vibe`: `spike` giải bất định, `flow` xây, `fix` sửa có tái hiện, `uat-flow` nghiệm thu. Không gom việc chờ nhau vào cùng bước gây kẹt. Một story trọng tâm; một task tối đa một loop đang chạy. Chỉ master/người có quyền quản lý vòng đời. Loop không đồng nghĩa worker đã chạy. Nếu đưa loop vào `work-plan.json`, dùng preset loop của pack, đặt `recipe` trong `fields`, loop ở trạng thái nháp và để `runs_in` trỏ tới nó; không tạo loop chạy sẵn.

## 7. Bàn giao và tự kiểm

Mặc định lập **bức tranh đầy đủ ở mức đề xuất**. “Map project picture từ ý tưởng” bao gồm cả cây công việc và mốc kiểm chứng; chỉ rút gọn đến A nếu người dùng yêu cầu riêng JSON hoặc chỉ chốt phạm vi. Với một câu ý tưởng, trả ngay v0 gọn (mục tiêu, phạm vi dự kiến, một lát cắt, một phản chứng, điều chưa biết) rồi hỏi, không đổ mẫu trống cho người dùng. Với brief đủ rõ, hoàn thành cả bản đồ ngay, không bắt người dùng trả lời lại điều đã có.

Dùng `assets/rail-map.template.md` cho `rail-map.md`; `references/example.md` minh họa độ cụ thể. Tài liệu hỗ trợ nằm cạnh skill (khi bản cài chỉ có `SKILL.md`, giữ đúng cấu trúc trong đó). Khi có câu trả lời mới, giữ mã cũ, chỉ cập nhật phần bị tác động và chỉ ra điều cần duyệt lại.

Đầu bản đồ, vẽ cây ngắn theo pack để người đọc thấy cả sản phẩm trước khi xem chi tiết. Ví dụ với `vibe` (các mã chỉ để đối chiếu):

```text
Goal · chỉ báo thành công
├─ S01, S02 · must → F01 · nay
│  └─ E01 → US01 → {T01, T02, T03} · kiểm bằng P01, P02
└─ S03 · should → F02 · tiếp · chờ quyết định Q01
```

Đây là sơ đồ truy vết, không phải lệnh tạo `part_of`. Tách ba góc nhìn: **phạm vi** có gì và vì sao; **cây công việc** ai giao kết quả nào; **phụ thuộc** đầu vào nào mở việc nào. Duyệt ngược một task bất kỳ đến nhu cầu ban đầu và duyệt xuôi từng must đến bằng chứng. Nếu không nối được, ghi đúng mắt xích thiếu; không tạo việc cho đủ số.

Bản đồ đầy đủ theo thứ tự:

1. **Quyết định cần trước** · chế độ mới/đối chiếu/chưa biết, giới hạn đọc, mục tiêu một câu, giả định và câu hỏi còn chặn.
2. **Picture hoặc delta** · năm thành phần, điều kiện duyệt và chính sách còn mở. **Toàn cảnh** · `Sxx | ưu tiên | năng lực | mốc | vì sao`.
3. **Lát cắt** · lựa chọn, luồng, quyền, UAT, wireframe, quyết định, hợp đồng và rủi ro. **Truy vết** · `Sxx → feature → epic → story → spec/Pxx → task → bằng chứng`.
4. **Kế hoạch** · `ID | story | loop/recipe | chờ | chủ trì | vùng ghi | đầu ra + cách kiểm` và các đợt song song, điểm ghép, mốc chạy thật. **Chênh lệch Rail** · giữ/tạo/đổi/chặn và thứ tự áp dụng.
5. **Kết luận** · tất cả must có đường chứng minh hoặc ghi rõ lỗ hổng; không Won't nào lọt vào task; ca và task truy ngược được; báo riêng tình trạng bản nháp, phê duyệt, đã ghi Rail, có thể chạy. Kết thúc bằng một hành động cụ thể và người thực hiện.

**Điểm duyệt C:** chốt hợp đồng, phạm vi thay đổi và kế hoạch trước khi giao thực thi. Khi được yêu cầu xuất tệp, tạo `picture.draft.json` (nếu dự án mới hoặc chưa có picture), `work-plan.json` (nếu có tài liệu để nhập) và `rail-map.md`; kiểm `rail import work-plan.json --dry-run` không ghi gì, chỉ sửa theo lỗi cấu trúc pack cho đến khi hợp lệ. Khi được yêu cầu đồng bộ, bàn giao `context-rail-onboarding` cho dự án mới hoặc `rail-coordinate` cho store hiện hữu. Đưa thứ tự và lệnh đề xuất theo `--help`, dùng slug thực trả về, khóa chống lặp và `--expect` hiện hành. Đọc lại map, quan hệ, `rail why <slug>`, brief, `rail next` và vòng thật; kiểm hiệu lực thay vì chỉ nhìn chữ `approved`. Khi từ chối, báo mã, phần đã ghi, phần còn lại và người gỡ; không thử lại y nguyên. Chạy `rail pending` khi workspace yêu cầu. Không tự ký, ép, đổi vai hoặc đánh dấu hoàn tất.
