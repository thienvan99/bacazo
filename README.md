# BACAZO R41 trên GitHub Pages

Trang xem dự báo bóng đá và đối chiếu kết quả. GitHub Actions làm mới dữ liệu mỗi giờ và GitHub Pages phục vụ giao diện. Thời gian thực tế phụ thuộc hàng đợi và nguồn lịch.

- Bật **Settings → Pages → Source → GitHub Actions**. Bấm **Actions → Refresh BACAZO website → Run workflow** nếu lần chạy đầu chưa được kích hoạt.
- Nhánh **bacazo-state** lưu dữ liệu đối chiếu. Mỗi lượt chạy đọc lại nhánh này trước khi đối chiếu.
- Trang chủ giữ danh mục 48 giải, kể cả khi một giải chưa có trận sắp đá. Nếu nguồn lịch không xác nhận được phạm vi này, Trang chủ dùng bản đã đăng và Đối chiếu vẫn cập nhật từ các dự báo đã lưu.

Nguồn lịch và lịch sử gồm [OpenFootball](https://github.com/openfootball/football.json) và [open-matchday](https://github.com/oladeeayo/open-matchday). Dự án cung cấp thông tin phi thương mại. Nguồn xác minh kết quả được ghi theo từng trận.

Lịch sử dự báo bổ sung tỷ số đã kết thúc từ [OpenLigaDB](https://www.openligadb.de/en/license) cho Premier League, Bundesliga, 2. Bundesliga và 3. Liga theo ODbL 1.0, và từ [American Soccer Analysis](https://app.americansocceranalysis.com/api/v1/openapi.json) cho mùa thường MLS theo CC BY-SA 4.0. Bộ nhớ đệm tỷ số nằm trong thư mục `history/` của nhánh `bacazo-state`. Tệp được chuẩn hóa và giữ riêng theo nguồn, kèm giấy phép tương ứng. Công thức R41 và các dự báo đã lưu trước trận dùng cho Đối chiếu được giữ nguyên.

Trong chi tiết trận, bảng **Phân tích tỷ số sau 90 phút** đọc cùng phân phối với dự báo R41. Bảng hiển thị 0–5 bàn mỗi đội và xác suất nằm ngoài phần hiển thị.

Báo cáo kiểm định có tại `data/model-evaluation.json`. Chạy lại bằng `python scripts/check_score_models.py --output report.json --history-cache <thư mục history>` sau khi cài `scripts/model-trial-requirements.txt`. Dữ liệu bổ sung và thời gian chạy có thể làm thay đổi phạm vi so với bản kiểm định đã công bố.

Bản so sánh Dixon–Coles ước lượng từ dữ liệu dùng cùng lịch và điều kiện lưu trước trận của Đối chiếu. Dự báo thử nghiệm được lưu cùng bản R41 khi đủ dữ liệu và được chấm với tỷ số 90 phút đã xác minh. `data/model-comparison.json` báo số cặp đã lưu, đang chờ, bị loại và chỉ số của hai mô hình trên cùng các trận đã chấm.

**DựBáo2** dùng phương pháp Shin để khử biên của xác suất thắng–hòa–thua và tổng bàn 2,5 trước trận, rồi khớp mô hình Poisson độc lập. Nguồn chính là The Odds API. API-Football bổ sung khi thiếu dữ liệu ở Ngoại hạng Anh, La Liga và Champions League. Khóa được đọc từ GitHub Actions Secrets. Cột giữa và ô Đối chiếu đọc cùng ba tỷ số đã lưu riêng trước giờ đá. Sau khi xác minh kết quả 90 phút, Đối chiếu hiển thị kịch bản trúng hoặc trượt. Chỉ số trên các cặp đã lưu nằm ở trường `second_score_top3` trong `data/model-comparison.json`.

The Odds API lấy dữ liệu theo các giải có lịch ngày mai (giờ Việt Nam), ưu tiên giải có trận đá sớm. Mỗi giải được ghi nhận một lần cho ngày thi đấu khi API trả về danh sách trận. Cột DựBáo2 báo khi hết lượt hoặc khi số lượt còn lại chưa đủ cho một giải. Quản trị viên cập nhật `BACAZO_MARKET_KEY` trong [GitHub Actions Secrets](https://github.com/thienvan99/bacazo/settings/secrets/actions).
