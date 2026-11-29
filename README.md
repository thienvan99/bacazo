# BACAZO R41 trên GitHub Pages

Trang xem dự báo bóng đá và đối chiếu kết quả. GitHub Actions làm mới dữ liệu mỗi giờ và GitHub Pages phục vụ giao diện. Thời gian thực tế phụ thuộc hàng đợi và nguồn lịch.

- Bật **Settings → Pages → Source → GitHub Actions**. Bấm **Actions → Refresh BACAZO website → Run workflow** nếu lần chạy đầu chưa được kích hoạt.
- Nhánh **bacazo-state** lưu dữ liệu đối chiếu. Mỗi lượt chạy đọc lại nhánh này trước khi đối chiếu.
- Trang chủ giữ danh mục 48 giải, kể cả khi một giải chưa có trận sắp đá. Nếu nguồn lịch không xác nhận được phạm vi này, Trang chủ dùng bản đã đăng và Đối chiếu vẫn cập nhật từ các dự báo đã lưu.

Nguồn lịch và lịch sử gồm [OpenFootball](https://github.com/openfootball/football.json) và [open-matchday](https://github.com/oladeeayo/open-matchday). Dự án cung cấp thông tin phi thương mại. Nguồn xác minh kết quả được ghi theo từng trận.

Lịch sử dự báo bổ sung tỷ số đã kết thúc từ [OpenLigaDB](https://www.openligadb.de/en/license) cho Premier League, Bundesliga, 2. Bundesliga và 3. Liga theo ODbL 1.0, và từ [American Soccer Analysis](https://app.americansocceranalysis.com/api/v1/openapi.json) cho mùa thường MLS theo CC BY-SA 4.0. Bộ nhớ đệm tỷ số nằm trong thư mục `history/` của nhánh `bacazo-state`. Tệp được chuẩn hóa và giữ riêng theo nguồn, kèm giấy phép tương ứng. Công thức R41 và các dự báo đã lưu trước trận dùng cho Đối chiếu được giữ nguyên.
