# BACAZO R41 trên GitHub Pages

Trang xem dự báo bóng đá và đối chiếu kết quả. GitHub Actions làm mới dữ liệu mỗi giờ và GitHub Pages phục vụ giao diện. Thời gian thực tế phụ thuộc hàng đợi và nguồn lịch.

- Bật **Settings → Pages → Source → GitHub Actions**. Bấm **Actions → Refresh BACAZO website → Run workflow** nếu lần chạy đầu chưa được kích hoạt.
- Nhánh **bacazo-state** lưu dữ liệu đối chiếu. Mỗi lượt chạy đọc lại nhánh này trước khi đối chiếu.
- Nếu nguồn thiếu hoặc chưa đủ dự báo trước trận cho 48 giải, Trang chủ tiếp tục dùng dữ liệu đã đăng. Đối chiếu vẫn cập nhật từ các dự báo đã lưu.

Nguồn lịch và lịch sử gồm [OpenFootball](https://github.com/openfootball/football.json) và [open-matchday](https://github.com/oladeeayo/open-matchday). Dự án cung cấp thông tin phi thương mại. Nguồn xác minh kết quả được ghi theo từng trận.
