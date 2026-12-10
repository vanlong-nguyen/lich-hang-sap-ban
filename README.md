# Lịch hàng sắp bán

Mỗi sáng 7:47 (giờ Nhật) GitHub tự chạy `scan.py`: đọc RSS của uptodate.tokyo, lấy ngày phát hành, hạn 抽選, giá, chấm điểm "đáng săn" theo từ khóa, rồi cập nhật `docs/data.json`. Trang lịch trong `docs/` được đăng lên GitHub Pages.

- Chạy tay: tab **Actions** → **Quét mỗi sáng** → **Run workflow**.
- Thêm nguồn: thêm vào `SOURCES` trong `scan.py`.
- Đổi từ khóa chấm điểm: sửa `KEYWORDS` trong `scan.py`.
- Thêm món tay: thêm vào `docs/data.json` với `"manual": true` (máy sẽ không ghi đè).
- Test: `python scan.py tests/feed.xml`
