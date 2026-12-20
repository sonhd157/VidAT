# VidAT: hướng dẫn cho AI agent (Codex, Claude Code...)

Đọc file này trước khi làm. Trả lời người dùng và viết tài liệu **bằng tiếng Việt**.

## Dự án là gì
Công cụ chạy trên máy (Windows) tự làm video YouTube/TikTok/Facebook bằng AI, từ tìm ngách đến file MP4 và đăng bài.
Người dùng chỉ duyệt và bấm đăng. Toàn bộ mã nằm trong `lab/`. Hướng dẫn chi tiết từng tính năng: `lab/README.md`.
Chiến lược kiếm tiền, lộ trình và các việc hoãn: `lab/STRATEGY.md`.

- Giao diện: Gradio `lab/app.py` (http://127.0.0.1:7860), chạy qua `lab/launcher.py` (mã thoát 75 = khởi động lại).
- Pipeline: `lab/pipeline.py`, các bước
  `script, review, tts, media, qa, compose, check, render, thumb, kit, seo, sources, meta, ads, publish`.
  Chạy lại một bước: `venv\Scripts\python.exe pipeline.py --slug <job> --only-stage <bước>` hoặc `--from-stage`.
- Viết nội dung bằng `claude -p` (gói Claude Code của người dùng), hàm `analyzer.ask_claude` / `ask_claude_text`.
  Nếu đổi sang Codex CLI thì chỉ cần thay các chỗ gọi `claude -p` (grep `"claude", "-p"`).
- Hình/clip: Google Flow qua Playwright (`flow_client.py`, profile `.flow-profile`, người dùng tự đăng nhập).
- Giọng: VieNeu (venv riêng `venv-vieneu`, Python 3.12), Edge TTS, Kokoro, Piper.
- Dựng: HyperFrames trong Docker (`npx hyperframes@0.10.50 render --docker`, image `hyperframes-renderer:0.10.50`).
- Dữ liệu (video, ảnh, tmp): `storage.py` (có thể ở ổ ngoài, `storage.json` / env `VIDAT_DATA`).
- Kênh = "chủ đề chính" (`topics.py`, `topics.json`, `topics/<id>/`), mỗi kênh một kênh YouTube riêng.
- Python: `lab\venv\Scripts\python.exe` (3.14). Chạy với `PYTHONIOENCODING=utf-8`.

## Ràng buộc BẮT BUỘC
- Chỉ dùng: gói Claude Code (hoặc Codex) của người dùng, Google Flow (gói Google Pro), công cụ miễn phí ổn định.
  Không dùng API trả phí hay xin API key mới.
- Giữ khai báo nội dung AI (nhãn, `containsSyntheticMedia`). Logo kênh ở góc dưới-phải che dấu ✦ của Flow (người
  dùng không muốn thương hiệu khác trong video, nhưng không che giấu việc dùng AI).
- Đăng YouTube mặc định riêng tư; Facebook mặc định nháp. Không tự gửi trả lời bình luận.
- Không nhập mật khẩu/token thay người dùng; không bấm đồng ý điều khoản (vd hộp "Rights to use this image" của Flow).
- Không vượt CAPTCHA, không lách giới hạn dùng của Flow.
- Không commit: `client_secret.json`, `.youtube/`, `.flow-profile`, `topics/`, `topics.json`, `brand.json`, `ops.json`,
  `storage.json`, `backups/`, `jobs/`, token website. Xem `lab/.gitignore`.
- Dọn dữ liệu chỉ trong `lab/` và thư mục dữ liệu đã cài; không đụng file bên ngoài, không xóa Docker của dự án khác.
- Không tự chuyển dữ liệu thật sang ổ ngoài (người dùng tự làm trên giao diện).
- Nhân bản giọng chỉ khi chủ giọng đồng ý. Affiliate chỉ link của người dùng, có câu công khai. Không bịa số liệu.
- Không tạo lịch Windows (`schtasks /Create`): người dùng tự bấm "Bật".
- Commit xong không tự push nếu người dùng không yêu cầu.

## Trạng thái hiện tại (20/12/2026)
Đã đẩy GitHub: `48ee507`. Commit trên máy chưa push: từ `ef0d8d0` đến commit mới nhất (xem `git log origin/main..`).

### Kế hoạch A → B → C (người dùng duyệt 20/12/2026): ĐÃ XONG
- A. Nhóm nội dung (`content_groups.json`, `groups.py`) + hồ sơ kênh; bỏ mặc định sức khỏe ở mọi bước.
  Đã thử: kênh sức khỏe cho kết quả biên tập/quảng cáo tương đương bản cũ; kênh Game thử tự đổi danh mục YouTube 20,
  không câu nhắc bác sĩ, giọng khác.
- B. `website.py` (MCP client Streamable HTTP, JSON và SSE), đặc tả `docs/website-mcp.md`, máy giả lập
  `lab/tools/mock_site_mcp.py`. Đã thử với máy giả lập: kiểm tra, tạo nháp, cập nhật không trùng, sai token, chặn http.
- C. `byproducts.py`: bài viết, carousel, podcast, gói đăng tay; tự chạy sau duyệt (`review_desk.after_approve`).
  Đăng carousel Facebook mới thử khô (chưa có Page token thật).
- Gợi ý tiếp: carousel chọn ảnh theo đúng ý từng trang (hiện chia đều theo thứ tự cảnh); thử với website MCP thật.

### Hoãn (đã ghi trong STRATEGY.md, không làm khi chưa được yêu cầu)
Duyệt qua Telegram bot; người dẫn chuyện cố định bằng Veo. Không làm "thu chi" và "theo dõi tin".

### Chưa kiểm chứng được
Ổ cứng ngoài thật; đăng YouTube/đọc số liệu thật (chưa kết nối kênh); tạo ảnh nhân vật và ảnh tham chiếu trên Flow
(Flow hết lượt hôm 20/12).
