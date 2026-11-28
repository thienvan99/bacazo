# BACAZO V1 — QUYẾT ĐỊNH OWNER ĐIỀU CHỈNH, THAY THẾ PHẦN C CỦA KD-258

**Mã:** `OWNER-V1-20261115-KD258-C-AUTO-01`  
**Ngày văn bản:** 15/11/2026 (ICT)  
**Phạm vi:** V1 ONLY — ngân sách dịch vụ mới 0 đồng.  
**Chủ thể ban hành:** Owner BACAZO V1. Văn bản do Điều phối soạn theo chỉ thị Owner; có hiệu lực khi Owner xác nhận bằng việc đưa văn bản này vào nguồn/quy tắc chính thức của dự án. Không phải quyết định PASS của Kiểm định độc lập, chữ ký mật mã hay chứng thực máy đích.

## Điều 1. Mục tiêu và hiệu lực thay thế

1. Owner cấp quyền cho Điều phối và Codex thực hiện việc tự động thu nhận, kiểm định, hiển thị lịch thi đấu và kết quả thật, tích hợp dự báo 1X2 bằng M0b vào kho nghiệp vụ chính thức, đối chiếu kết quả 90 phút và đánh giá theo RULES. Phạm vi duy nhất: Premier League, La Liga, Bundesliga, Serie A, Ligue 1.
2. Kể từ khi văn bản có hiệu lực, **thay thế phần C tại mục 3 và các hạn chế phụ thuộc tại mục 4 của KD-258**, đồng thời điều chỉnh phạm vi C của KD-254, đối với tuyến tự động năm giải được quy định ở văn bản này. `C_CAPTURE_EXEC=HOLD`, `admission=0` và lệnh cấm GET/local read dữ liệu thật không còn là lệnh cấm bao trùm đối với tuyến mới. Thay bằng các quyền có điều kiện và điều kiện tiếp nhận cụ thể tại Điều 2–5. Không cần xin lại cùng quyền Owner.
3. Giới hạn thử nghiệm một hàng #100, một GET, off-host và phiên cũ của KD-254 không áp dụng cho tuyến cập nhật định kỳ mới được cấp tại đây. Không sửa, xóa hoặc diễn giải lại kết luận lịch sử của phiên cũ; không tái sử dụng lượt consumed, quyền TSA cũ hoặc quyền laptop đã đóng tại KD-258.
4. Giữ nguyên các phần không được điều chỉnh của KD-258 và RULES, Source Rights, Project Policy, QA-LEAN-GATE-001, H24 strict, B2, O-03, R2/O04, chống dữ liệu tương lai, bất biến lịch sử, phục hồi và các cổng công bố/production tương ứng. Quyết định này không tự chứng nhận C1/C2/C3, Official90, H24 strict, B2 hoặc O-03 đã đạt.

## Điều 2. C1 — Nguồn, kết nối và cập nhật tự động

1. Owner chấp thuận đích danh nguồn OpenFootball, repository `openfootball/football.json` (quyền CC0 kế thừa theo KD-254/KD-180 đúng phạm vi), cùng nguồn lịch sử `JSON_NGUON.zip` của dự án: hai mùa 2025-26 và 2026-27, năm giải trên. Cho phép đọc toàn bộ 5 file JSON theo mùa, xử lý trong bộ nhớ, giữ các trường nghiệp vụ và chứng cứ nguồn cần thiết theo Điều 3; không mở quyền nguồn bên thứ ba khác. Giấy phép và điều khoản nguồn vẫn phải phù hợp; nếu có thay đổi ảnh hưởng quyền thì dừng đúng nguồn bị ảnh hưởng, không suy diễn quyền từ văn bản này.
2. Cho phép HTTPS GET đến `https://api.github.com/repos/openfootball/football.json/commits/master` để xác định commit và `https://raw.githubusercontent.com/openfootball/football.json/<commit>/<season>/<league>.1.json`, với `<commit>` là SHA commit 40 ký tự hex, `<season>` là một trong hai mùa nêu trên, `<league>` là `en`, `es`, `de`, `it`, `fr`. Owner chấp thuận IP metadata cần thiết của các yêu cầu này từ máy được phép. Không gửi thông tin bí mật hoặc dữ liệu dự án khác ra ngoài. Không đăng ký gói trả phí hoặc thêm dịch vụ mới.
3. Triển khai worker tự động khi ứng dụng chạy, chu kỳ mặc định 60 phút đối với mùa đang diễn ra; mùa lịch sử chỉ nạp theo nhu cầu phân tích hoặc khi nguồn có revision cần đối chiếu, không tải lại vô ích. Mỗi chu kỳ tối đa một yêu cầu xác định revision và năm yêu cầu tệp cho mỗi mùa được xử lý; bỏ qua tải lại revision đã tiếp nhận đầy đủ. Giữ HTTPS/TLS xác minh chứng chỉ, allowlist endpoint, giới hạn dung lượng hiện hành, timeout 15 giây/request, không redirect/fallback, không retry trong cùng chu kỳ; khi lỗi tạm thời, chờ ít nhất 15 phút hoặc lâu hơn theo giới hạn nguồn. Không tạo vòng retry dày hay tải song song không kiểm soát.
4. **Không có công tắc online cho người dùng.** Tự động kết nối khi cấu hình và các điều kiện của đúng hành động đã được xác nhận. Backend có cơ chế ngừng khi quyền bị thu hồi, nguồn đổi điều khoản hoặc kiểm tra an toàn thất bại; giao diện hiển thị trạng thái chỉ đọc, lần cập nhật, lỗi và độ tươi dữ liệu. Không dùng biến môi trường đơn lẻ, cờ UI hoặc receipt giả để thay bằng chứng quyền.
5. Quyền mới bao gồm một lượt kiểm tra kết nối thật cần thiết và hoạt động định kỳ sau khi tuyến hiện hành đã đạt điều kiện kỹ thuật tương ứng. Điều phối chuẩn bị và kiểm thử delta; Kiểm định độc lập xác nhận phần T2 cần thiết từ chứng cứ thực tế. Codex được thực hiện lượt kiểm tra thật có kiểm soát sau tiền kiểm nguồn/đích và kiểm tra mã an toàn; không yêu cầu chứng từ của lần tải chưa diễn ra để cấm thực hiện chính lượt kiểm tra được cấp này. Không suy kiểm tra kết nối thành nghiệm thu production.

## Điều 3. C2 — Đích xử lý, lưu trữ, bảo toàn dữ liệu

1. Owner cho phép triển khai trên PC của dự án, và laptop do Owner chỉ định khi cần chuyển máy. Chỉ làm việc trong thư mục dự án và đích mới do Owner chọn hoặc xác định được là đích thuộc quyền quản lý của Owner. Quyền này là quyền mới cho tuyến V1, không khôi phục tuyến laptop KD-258 hay phiên cũ. Không quét máy, không tăng đặc quyền, không đổi ACL, không mở thêm quyền cloud/sync.
2. Cho phép thu nhận tạm trong RAM và hiển thị cục bộ dữ liệu nguồn; cho phép lưu bền các bản ghi lịch, kết quả nguồn, forecast, kết quả đã xác minh, báo cáo và chứng cứ cần thiết khi đích lưu đáp ứng quyền đích/ACL/retention/copies/backup/restore/revoke. Trước khi ghi bền, xác nhận đúng đường dẫn thực tế, quyền ghi, phạm vi bản sao/đồng bộ đã được phép, và cách phục hồi không ghi đè. Không mặc định `UNKNOWN=NONE`. Có thể kiểm tối thiểu trong đích dự án và dùng biên nhận hiện có; không yêu cầu khảo sát lại toàn máy hoặc thu lại chứng cứ đã đủ. Nếu chưa đủ quyền lưu bền thì chỉ được dùng chế độ RAM cục bộ phù hợp quyền, không ghi kho hoặc cache bền ngoài quyền.
3. **Không thay đổi schema lưu trữ** (cấu trúc bảng, cột, trigger, ràng buộc và hợp đồng lưu trữ đã duyệt); không migration, không nới journal để lách bất biến, không sửa/xóa/ghi đè kho cũ. Dùng đúng schema và cơ chế sự kiện hiện hành nếu đã đáp ứng hợp đồng; nếu cần kho mới thì tạo đích riêng dùng cùng schema và xác minh backup/restore. Mọi cập nhật nghiệp vụ hợp lệ chỉ bổ sung bản ghi/phiên bản theo hợp đồng. Không mở kho thật chỉ để thử lỗi. Không đánh đồng phép tạo kho mới với phép sửa lịch sử cũ.
4. Tách scope (phạm vi dữ liệu) rõ ràng: TEST_ONLY, dữ liệu hồi cứu, dữ liệu nguồn chưa đủ điều kiện và dữ liệu dự báo chính thức. Không để đường đọc, restore, đính chính, báo cáo hoặc thống kê làm lẫn scope. Nếu schema hiện hành không biểu diễn được những phân biệt bắt buộc, dừng riêng việc ghi phụ thuộc; trình đúng giới hạn kỹ thuật, không tự đổi schema. Các tuyến đọc/hiển thị độc lập tiếp tục theo quyền.
5. Giữ nguồn gốc, revision, SHA-256, nhận diện trận và phiên bản, trạng thái thu nhận, thời điểm quan sát và chứng cứ theo quyền lưu giữ. Không giữ thêm bản sao raw không cần thiết; áp dụng R2/O04 và Source Rights đối với retention, thu hồi, sao lưu và phục hồi. Không ghi nhãn kết quả, token hoặc bí mật vào log ngoài phạm vi được phép. Báo cáo dữ liệu thiếu, lỗi, trái quyền hoặc không xác minh được, không âm thầm ghi đè dữ liệu có trước.

## Điều 4. C3 — Thời điểm, phân tách hồi cứu và admission chính thức

1. Tách ba mức, không dùng một trạng thái GO chung thay cho các điều kiện riêng:

| Mức | Hành động được cấp quyền | Điều kiện kỹ thuật |
|---|---|---|
| `C_CAPTURE_VIEW_AUTHORIZED` | GET, phân tích và hiển thị lịch/kết quả nguồn chưa xác minh | C1 đúng nguồn/transport; C2 đúng phạm vi RAM/hiển thị. Chưa có chứng cứ thời điểm độc lập thì `trusted_observed_at=null`, ghi rõ chưa verified. Không yêu cầu H24 hoặc Official90 cho hành động này. |
| `C_SOURCE_PERSIST_AUTHORIZED` | Lưu bền dữ liệu nguồn và lịch sử riêng để xử lý tiếp | C1 và C2 cho đúng đích lưu; có provenance, receipt nội bộ/ghi nhận thời gian thật ở mức chưa tin cậy, kiểm tra dữ liệu và bất biến. Chưa đủ C3 thì giữ trạng thái chưa đủ điều kiện, không công nhận strict hoặc điểm chính thức. |
| `C_OFFICIAL_ADMISSION_CONDITIONAL` | Đưa lịch hợp lệ vào tuyến nghiệp vụ chính thức, tính và khóa forecast M0b trước trận; đưa kết quả 90 phút đã xác minh vào đối chiếu/chấm điểm | Đạt đầy đủ điều kiện tương ứng của RULES, Source Rights, Project Policy, C1/C2/C3, H24 strict, B2, O-03 và các cổng ghi kho có liên quan. Kiểm định độc lập xác nhận cơ chế thực thi; kiểm điều kiện tự động cho từng bản ghi. |

Các trạng thái trên là định danh quyền/chính sách mới trong văn bản, không phải giá trị schema mới, không phải PASS quan sát. Khi chuyển thành mã, dùng hợp đồng lưu trữ hiện hành; không hard-code `admitted=true` chỉ vì có quyết định Owner.

2. Thu nhận/hiển thị hoặc lưu nguồn có `trusted_observed_at=null` không tự trở thành dữ liệu đủ điều kiện dự báo strict. **C3 vẫn bắt buộc đối với việc công nhận thời điểm tin cậy và admission strict**, nhưng không còn là tiền điều kiện blanket cho GET/hiển thị nguồn chưa xác minh và lưu nguồn chưa admitted trong đúng quyền C2. Không dùng HTTP Date, Git date, mtime, SHA đơn thuần hoặc đồng hồ PC để giả làm timestamp tin cậy. Nếu cơ chế receipt/bound/cutoff chưa đạt, tiếp tục capture theo quyền mới, đánh dấu rõ chưa đủ điều kiện và chỉ chặn việc công nhận phụ thuộc.
3. Chỉ tạo forecast chính thức cho trận chưa có nhãn bị quan sát trước khóa và có thời gian thi đấu/nguồn/định danh/đầu vào được xác minh phù hợp cutoff. H24 strict giữ nguyên: nguồn/features không muộn hơn T−25h, trusted persist không muộn hơn T−24h, grace=0 theo RULES. Forecast đã khóa không sửa; không backdate, không dùng snapshot hoặc kết quả có sau cutoff, không phục hồi dự báo cũ bằng cách tính lại sau khi biết nhãn. Trận không đủ điều kiện phải được ghi lý do/exclusion và coverage đúng mẫu số.
4. Kết quả ghi từ nguồn OpenFootball không tự được coi là Official90. Chỉ đối chiếu/chấm chính thức trên forecast đã khóa với kết quả 90 phút đã xác minh, đúng fixture/version, quyền nguồn và chứng cứ; loại hiệp phụ/luân lưu nếu có, xử lý hoãn/hủy/đá lại và đính chính append-only theo RULES/O-02. Việc qua mốc kickoff+90 hoặc có tỷ số trong nguồn không thay thế xác minh.
5. Dữ liệu lịch sử mùa 2025-26 và phần đã diễn ra của 2026-27 phục vụ kho hồi cứu riêng. Mục Diễn giải tự đọc và xử lý lịch sử theo quyền; kết quả hồi cứu phải gắn nhãn riêng, không nhập làm forecast trước trận, không tính vào cohort H24 strict hoặc ngưỡng 150/300/500 chính thức. Không fit, đổi tham số hoặc chọn lại M0b; chỉ phân tích theo đúng protocol và mốc khả dụng dữ liệu. Không tạo thông tin pregame giả từ dữ liệu đã biết kết quả.

## Điều 5. Chỉ thị triển khai và nghiệm thu tối thiểu

1. Mã nguồn nền hiện hành để triển khai: `BACAZO_V1_PC_CAPTURE_RUNTIME_CANDIDATE_20261115.zip`, SHA-256 `92935f83bc0e4c61e47b57a8254dcc204dcf66a55a41e223bd7c02d4d0b74b6e`. Nếu Owner cung cấp phiên bản mới hơn, lập delta từ bản hợp lệ mới nhất, không quay lui vô cớ. Kế thừa mọi kết quả đã đạt đúng phạm vi; giữ mã nguồn thống nhất. Không chỉ bỏ điều kiện deny trong `transport_plan.py`: phải nối worker, schema hiện hành, tiếp nhận dữ liệu, M0b, ghi bất biến, đối chiếu, báo cáo, UI và bảo vệ scope thành chu trình thực tế.
2. Các pin bất biến bắt buộc trước và sau khi sửa:
   - Hai engine `web/assets/engine.js`, `baseline/vendor/engine.js`: `9de36d638632dd30eb40292e6350af205b1b62f22d4112a710a122f24b856ba5`.
   - `web/model/parameters.json`: `768f4fc3edb66f6916f815c29de96d14399b18855a160cecbaf235fcda65fc85`.
   - `baseline/m0b_binding.js`: `86bb3d12a4e07c27af3994dc03450f0783c6363d554c7a6bf081d2984824ede3`.
   - Đối chiếu schema và kho cũ ở phạm vi có quyền; không thay các phần đã đạt, không sửa QA ledger hoặc lịch sử kiểm thử.
3. Điều phối tự thực hiện T0/T1, xây dựng bộ tải và tuyến nghiệp vụ thật, kiểm tra nội bộ; chỉ giao Codex những phần cần máy đích hoặc môi trường không trực tiếp tiếp cận. Codex được chạy thử có kiểm soát trong đích đúng quyền, không sửa pin, không dùng DB thật để fault injection. Kiểm định độc lập quyết định T2 theo QA-LEAN-GATE-001 và quyền ủy quyền hiện hành; không yêu cầu Owner ký lại các quyền đã cấp tại văn bản này. Không tự cấp QA PASS hoặc production GO.
4. Chứng cứ delta tối thiểu: (a) đủ năm giải, nguồn/commit/hash, lỗi HTTP/TLS/timeout/JSON/trùng/batch thiếu, không công bố dữ liệu dở như dữ liệu đầy đủ; (b) giữ schema, kho cũ và pin M0b, chống dữ liệu tương lai, chống ghi trùng, kiểm backup/restore, restart/crash và thu hồi quyền; (c) dữ liệu thật hợp quyền hiển thị, trạng thái nguồn chưa xác minh phân biệt rõ với forecast/Official90; kiểm các ca admission hợp lệ và bị từ chối, chứng cứ thời điểm thực và thử nghiệm UI trên máy đích. Ghi log/exit/expected/actual phù hợp, phân biệt TEST_ONLY, LIVE_CAPTURE, ADMISSION và NOT_RUN. Chỉ chạy hồi quy phần bị ảnh hưởng.
5. Khi điều kiện của một mức chưa đạt, dừng đúng hành động phụ thuộc, giữ dữ liệu đã lưu an toàn và nêu lỗi rõ ràng. Không dùng dữ liệu giả để che kho rỗng, không báo đã có dữ liệu thật nếu chưa GET/nhập thật, không báo hoàn thành dự báo chính thức chỉ vì đã xem dữ liệu nguồn. Không yêu cầu chứng cứ full seal/TSA, fit, Telegram hoặc production làm điều kiện cho nhánh capture/view độc lập nếu không có quan hệ bắt buộc với hành động đó.
6. Bàn giao một ZIP nguồn hợp nhất, manifest hiện hành, SHA-256, danh sách delta, hướng dẫn chạy, trạng thái quyền từng mức và chứng cứ kiểm thử; không tạo nhiều gói chuẩn bị trung gian nếu không cần. Mục tiêu cuối: tự động tải dữ liệu thật năm giải → kiểm định → dự báo 1X2 M0b → khóa dự báo hợp lệ → xác minh Official90 → chấm điểm → báo cáo → theo dõi/đề xuất cải thiện theo RULES.

## Điều 6. Giới hạn và trách nhiệm quản trị

- Không mở quyền công bố công khai, production, Telegram gửi thật, TSA, real fit, B/B1, PIN/LEASE, quyền admin rộng hoặc nguồn khác bằng văn bản này. Các cổng đó giữ quyết định hiện hành; việc vận hành chính thức chỉ được công nhận khi đủ tiêu chí tương ứng.
- Không sửa nội dung KD-258 gốc, KD-254 gốc, các STOP/PASS lịch sử hoặc tự đánh dấu consumed lại. Ghi văn bản này thành bản ghi bổ sung append-only trong sổ quyền, chỉ rõ phần bị thay thế. Nếu nội dung khác của KD-258 xung đột trực tiếp với quyền C mới ở Điều 1–4, áp dụng văn bản mới cho đúng phạm vi C, không mở rộng sang nhánh khác.
- Không phát sinh chi phí dịch vụ mới. Các phát sinh cần nguồn khác, đổi schema, đổi mô hình, quyền ngoài dự án hoặc ngoại lệ RULES phải trình Owner; không yêu cầu phê duyệt lại các nội dung đã được cấp rõ.
- Văn bản này giải quyết **quyền thực hiện và cách phân cổng**, không xác nhận đã tải thật, đã nhập kho, đã kiểm thử Windows/laptop, đã có trusted timestamp, Official90 hoặc đã nghiệm thu. Kết quả các hành động phải được chứng minh bằng chứng cứ mới thực tế.

## Căn cứ và xác nhận

- KD-258 `V1-KD-20261114-258-PHA2-METADATA-LAPTOP-DISPOSITION`, ngày 14/11/2026, mục 3–4 (bản `03_QUY_TAC_QUYEN/00_QUYET_DINH_KD258.md` trong `BACAZO_V1_BAN_GIAO_CHAT_MOI_SAU_34_20261115.zip`, SHA-256 thành viên `a743a55e124551d25b25ca65b34dabd3c03cfba579968dfe6047d772ee095ae1`).
- KD-254 `V1-KD-20261114-254-A-TSA-POLICY-C-ROW100`, mục C; QA-LEAN-GATE-001 mục II–VI, IX; RULES và quy tắc dự án; lộ trình V1 v2.0 trong phạm vi không trái chỉ thị mới.
- Chỉ thị Owner ngày 15/11/2026: cấp toàn quyền thực hiện tự động thu nhận, hiển thị và đưa dữ liệu hợp lệ vào kho dự báo chính thức; đủ năm giải, không công tắc online, không đổi schema, không xóa kho cũ, không sửa M0b, không trộn hồi cứu với dự báo trước trận. Chỉ thị và hồ sơ quyền trước đó là căn cứ, không phải chứng thực kỹ thuật.

**Xác nhận ban hành:** Owner đưa nguyên văn tài liệu này vào nguồn chính thức của dự án để xác nhận phạm vi và hiệu lực. Điều phối cập nhật căn cứ quyền và triển khai theo các điều trên; Kiểm định độc lập tiếp nhận bản ghi mới và xét đúng delta, không tái áp dụng lệnh cấm C bao trùm đã được thay thế.


---

## PHỤ LỤC BỔ SUNG — OWNER-C-BALL20V2-OPENFOOTBALL-19-20261119

**Ngày:** 19/11/2026 (ICT)  
**Phạm vi:** BALL20V2 — chỉ thay thế giới hạn 5 giải OpenFootball ở phần C về phạm vi lưu trữ; không xóa hồ sơ quyết định cũ và không sửa quyền của provider khác.

Theo chỉ thị Owner trong dự án BALL20V2 ngày 19/11/2026, giới hạn lưu trữ OpenFootball trước đây chỉ gồm `en`, `es`, `de`, `it`, `fr` được **thay thế bằng phạm vi 19 giải** dưới đây. Danh sách 5 giải cũ chỉ còn là lịch sử, không còn là trần quyền lưu trữ hiện hành của BALL20V2.

| Mã BALL20V2 | Giải | File OpenFootball theo mùa |
|---|---|---|
| `en` | Premier League | `en.1.json` |
| `es` | La Liga | `es.1.json` |
| `de` | Bundesliga | `de.1.json` |
| `it` | Serie A | `it.1.json` |
| `fr` | Ligue 1 | `fr.1.json` |
| `nl.1` | Eredivisie | `nl.1.json` |
| `pt.1` | Primeira Liga | `pt.1.json` |
| `en.2` | Championship | `en.2.json` |
| `de.2` | 2. Bundesliga | `de.2.json` |
| `it.2` | Serie B | `it.2.json` |
| `en.3` | League One | `en.3.json` |
| `en.4` | League Two | `en.4.json` |
| `es.2` | Segunda División | `es.2.json` |
| `fr.2` | Ligue 2 | `fr.2.json` |
| `at.1` | Austrian Bundesliga | `at.1.json` |
| `be.1` | Belgian First Division A | `be.1.json` |
| `ch.1` | Swiss Super League | `ch.1.json` |
| `sco.1` | Scottish Premiership | `sco.1.json` |
| `tr.1` | Süper Lig | `tr.1.json` |

Quyền này cho phép BALL20V2 lưu trữ dữ liệu OpenFootball cần thiết thuộc 19 mã trên theo từng revision/mùa thực sự có file nguồn, giữ provenance/revision/SHA-256 và áp dụng cơ chế append-only hiện hành. **Không** có nghĩa là cả 19 file đều tồn tại trong mọi mùa; file không có tại revision đang xét phải được ghi `SOURCE_FILE_UNAVAILABLE` và bỏ qua, không tạo dữ liệu thay thế hoặc suy đoán mã.

### Cơ chế cập nhật lịch sử

Lịch sử vận hành tiếp tục được nâng cấp **theo đợt hằng ngày tại chu kỳ 23:00 ICT của B6.2**, không tái tạo ZIP lịch sử sau từng trận. Kết quả đã được rà soát có thể được ghi thành sự kiện phiên bản trong SQLite ledger để không mất dấu và phục vụ Daily Review; việc đưa các kết quả hợp lệ vào `history_updates` và dựng revision ZIP vận hành được gom thành một batch. Kết quả đến sau batch chờ batch kế tiếp. Không sửa/xóa baseline, không ghi đè bản revision cũ, không đổi schema SQLite.

### Giới hạn không được hiểu nhầm

1. README và `LICENSE.md` của repository `openfootball/football.json` hiện công bố dữ liệu/schema/scripts theo Public Domain / CC0 1.0. CC0 không bảo đảm độ chính xác, không bảo đảm file của mọi giải/mùa tồn tại và không thay thế việc kiểm tra rights của bên thứ ba nếu có.
2. Quyền mở rộng 19 giải không tự chứng minh `score.ft` là tỷ số 90 phút theo luật, không tự tạo `kickoff_utc`, không chứng nhận `Official90` và không tự đưa candidate vào B6.2.
3. Chỉ `FINAL_90` có định danh chính xác, kickoff UTC có offset, quan sát sau kickoff tối thiểu 90 phút, ngữ nghĩa loại trừ hiệp phụ/luân lưu được rà soát và record quyền/review hợp lệ mới được chuyển qua cổng B6.2.
4. Quyền lưu trữ nguồn không thay thế xác minh đích Windows: đường dẫn, ACL/quyền ghi tối thiểu, backup, restore, bản sao/sync và revoke vẫn phải được Codex kiểm tra trên máy Owner trước khi nghiệm thu vận hành thật.
5. Không mở rộng quyền cho OpenMatchday, Sportmonks, SportStatsAPI hoặc provider khác bằng phụ lục này.

**Hiệu lực:** Phụ lục này là bản ghi bổ sung append-only theo chỉ thị Owner ngày 19/11/2026. Nó chỉ thay thế giới hạn 5 giải OpenFootball cho BALL20V2; mọi điều kiện kỹ thuật, kiểm định và bảo toàn dữ liệu còn lại tiếp tục có hiệu lực.
