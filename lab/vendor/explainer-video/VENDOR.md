# Bộ dựng cảnh code (vendor)

Bản rút gọn của repo mã nguồn mở `doorlessai/explainer-video` (giấy phép MIT, xem `LICENSE`), commit `54a75ec`.

Chỉ giữ phần cần để dựng cảnh: `core/runtime/*.js` (sân khấu Canvas, hàm vẽ, camera), `core/render/{render-video,
browser,server,readcheck}.mjs`. Đã bỏ: toàn bộ 132 mẫu phong cách, tài liệu, README, SKILL.md, MCP server,
bộ đọc giọng và mọi nội dung quảng cáo/liên kết giới thiệu. Đã đổi tên các chỗ nhắc tên kênh/thương hiệu trong
chú thích mã (preset phụ đề `vox_paper` -> `archival_strip`).

Sửa của VidAT: trình duyệt chặn mọi yêu cầu ra ngoài localhost (`context.route` trong render-video/readcheck/probe),
bỏ `--no-sandbox` ngoài Linux, thêm `core/render/probe.mjs` (chạy thử cảnh để lấy lỗi JS thật).

Chạy bằng Node + Chrome + ffmpeg có sẵn trên máy, không Docker. Cài một lần: `npm install` trong thư mục này
(chỉ `playwright-core`, ~14 MB, không tải trình duyệt). Dùng qua `lab/explainer.py`; thử: `python explainer.py --selftest`.

Sửa của VidAT (22/12/2026): thêm khung `band-9:16` (1080x740) và `band-16:9` (1920x600) trong `stage.js`,
`render-video.mjs`, `readcheck.mjs`, `probe.mjs` (nhận khung ở tham số thứ hai) để cảnh không đè lên tiêu đề/phụ đề.

Sửa của VidAT (22/12/2026): `sketch-fx.js` — `drawChalkStroke`/`drawMarkerStroke` nhận điểm dạng `{x, y}` ngoài `[x, y]`; cài thêm `three` (npm) cho cảnh 3D.

Của riêng VidAT (23/12/2026), không có trong repo gốc: `core/runtime/cutaway.js` (bộ dựng công trình 3D cắt lớp, mặt cắt tô kín bằng stencil) và
`core/render/cutsheet.mjs` (chụp nhiều khung trong một lần mở trình duyệt). Dùng qua `lab/cutaway.py`.
Thêm 24/12/2026: `core/runtime/cutaway-world.js` (biển nổi sóng, trời mây, mưa, sóng bắn, tia đèn, người có nét mặt, thẻ sơ đồ 2D).
- `core/render/browser.mjs`: trên Windows ép Chrome ẩn dùng card đồ họa rời (`--use-angle=d3d11 --force_high_performance_gpu`); đặt `VIDAT_GPU=0` để tắt.
