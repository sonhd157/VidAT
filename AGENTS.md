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
Đã đẩy GitHub: `48ee507`. Commit trên máy chưa push: `ef0d8d0 .. 348c089`. Thay đổi chưa commit: toàn bộ phần A dưới đây.

### Kế hoạch đã được người dùng duyệt, làm theo thứ tự A → B → C

**A. Bỏ mặc định "sức khỏe", phân nhóm kênh theo chính sách nền tảng** (gần xong, CHƯA COMMIT)
- Xong: `lab/content_groups.json` (17 nhóm: chung, sức khỏe, tài chính, tin tức, pháp luật, trẻ em, giáo dục, KH-CN,
  game, giải trí, gia đình, ẩm thực, du lịch, làm đẹp, thể thao, mẹo vặt, thú cưng; mỗi nhóm có danh mục YouTube,
  made_for_kids, mức kiểm chứng, nguồn ưu tiên, câu nhắc bắt buộc, điều cấm, rủi ro quảng cáo, quy tắc hình, bình
  luận, affiliate, mùa vụ). Tóm tắt từ trang chính sách chính thức; phần TikTok/Meta mới đọc được một phần.
- Xong: `lab/groups.py`: `block(cat, purpose)` tạo khối quy tắc cho từng bước; `senior()`, `made_for_kids()`,
  `yt_category()`, `verify()`, `disclaimer()`, `affiliate()`, `seasons()`, `make_profile()` (Claude soạn hồ sơ kênh).
  Kênh có thêm trường: `group`, `group2`, `audience`, `senior`, `tone`, `profile`.
- Xong: bỏ quy tắc sức khỏe gắn cứng trong pipeline (script/review/ảnh/đọc chậm/câu nhắc mô tả), adsafe, sources
  (bỏ qua kiểm chứng với nhóm không cần nguồn), qa, comments, monetize (affiliate theo nhóm, PDF chữ to chỉ khi
  senior), localize, revise, shorts_from_long, niche, planner (mùa vụ theo nhóm), compose (chữ phụ đề nhỏ hơn 12% khi
  không phải kênh lớn tuổi), youtube_upload (`categoryId` và `selfDeclaredMadeForKids` theo nhóm, `--category auto`).
- Xong: giao diện tab "Chủ đề chính" → mục "Nhóm nội dung và hồ sơ kênh".
- Kênh demo "Sống Khỏe Sống An" đã gán nhóm Sức khỏe + Gia đình, khán giả lớn tuổi, có hồ sơ 9 quy tắc.
- Đã kiểm tra: bước review trên bản sao `jobs/_regress` cho kết quả tương đương bản cũ (7/10, có câu nhắc bác sĩ,
  theo đúng hồ sơ kênh).
- CÒN LẠI:
  1. Chạy `adsafe.check(JOBS/'_regress', autofix=False)` so với bản cũ; mở giao diện kiểm tra mục mới.
  2. Tạo kênh thử nhóm khác (vd Game), làm 1 Short (`--no-flow` nếu Flow hết lượt) xem quy tắc tự đổi; rồi xóa kênh
     thử và `jobs/_regress`.
  3. Cập nhật README (mục "Nhóm nội dung và hồ sơ kênh"), commit.

**B. Đăng bài lên website riêng của người dùng qua MCP** (chưa làm)
- Tool là MCP client (HTTP + token), cấu hình theo từng kênh: URL, token (lưu `topics/<id>/website.json`, gitignore),
  chuyên mục. Kênh chỉ đăng vào đúng site/chuyên mục của nó. Mặc định trạng thái nháp.
- Viết đặc tả `docs/website-mcp.md` cho website: công cụ `list_categories`, `upload_media` (ảnh/MP3 → URL),
  `create_post` (title, slug, content, cover, tags, category, SEO meta, video link, status=draft), `update_post`,
  `get_post`; cho phép ánh xạ tên công cụ khác trong cấu hình kênh.
- Khi chưa có website: xuất file. Viết máy chủ MCP giả lập chạy trên máy để thử client.

**C. Sản phẩm phụ từ video đã duyệt** (chưa làm; 0 credit Flow, thêm 1 lần gọi Claude/video, theo hồ sơ kênh)
- Bài viết website; carousel Facebook 5-8 ảnh 1080×1080 (dùng lại `pipeline.render_thumb`, đăng nháp qua Page token
  có sẵn); podcast MP3 cho video dài (-16 LUFS, chương, bìa 3000×3000, đưa lên web qua `upload_media` nếu có);
  gói TikTok/Reels/Zalo trong thư mục `social/`. Mục "Sản phẩm phụ" ở tab Duyệt và Thư viện; tùy chọn theo kênh:
  tự làm sau khi duyệt hoặc bấm khi cần. Thư mục `site/` không bị dọn tự động.

### Hoãn (đã ghi trong STRATEGY.md, không làm khi chưa được yêu cầu)
Duyệt qua Telegram bot; người dẫn chuyện cố định bằng Veo. Không làm "thu chi" và "theo dõi tin".

### Chưa kiểm chứng được
Ổ cứng ngoài thật; đăng YouTube/đọc số liệu thật (chưa kết nối kênh); tạo ảnh nhân vật và ảnh tham chiếu trên Flow
(Flow hết lượt hôm 20/12).
