# VidAT: hướng dẫn cho AI agent (Codex, Claude Code...)

Đọc file này trước khi làm. Trả lời người dùng và viết tài liệu **bằng tiếng Việt**.

## Dự án là gì
Công cụ chạy trên máy (Windows) tự làm video YouTube/TikTok/Facebook bằng AI, từ tìm ngách đến file MP4 và đăng bài.
Người dùng chỉ duyệt và bấm đăng. Toàn bộ mã nằm trong `lab/`. Hướng dẫn chi tiết từng tính năng: `lab/README.md`.
Chiến lược kiếm tiền, lộ trình và các việc hoãn: `lab/STRATEGY.md`.

- Giao diện: Gradio `lab/app.py` (http://127.0.0.1:7860), chạy qua `lab/launcher.py` (mã thoát 75 = khởi động lại).
- Pipeline: `lab/pipeline.py`, các bước
  `script, review, tts, media, qa, compose, check, render, frames, thumb, kit, seo, sources, meta, ads, publish`.
  Chạy lại một bước: `venv\Scripts\python.exe pipeline.py --slug <job> --only-stage <bước>` hoặc `--from-stage`.
- Viết nội dung bằng `claude -p` (gói Claude Code của người dùng), hàm `analyzer.ask_claude` / `ask_claude_text`.
  Lệnh `claude -p` dựng ở `llm.cmd(task, ...)`: model + effort theo từng tác vụ (bảng `llm.DEFAULTS`, người dùng sửa ở
  tab Cài đặt, lưu `lab/llm.json`, không commit). Chỗ gọi mới: truyền `task=` hoặc thêm module vào `llm.MODULE_TASK`.
  Nếu đổi sang Codex CLI thì sửa `llm.cmd`.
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

## Trạng thái hiện tại (24/12/2026)
Commit trên máy chưa push: xem `git log origin/main..`.

### Kế hoạch A → B → C (người dùng duyệt 20/12/2026): ĐÃ XONG
- A. Nhóm nội dung (`content_groups.json`, `groups.py`) + hồ sơ kênh; bỏ mặc định sức khỏe ở mọi bước.
- B. `website.py` (MCP client Streamable HTTP, JSON và SSE), đặc tả `docs/website-mcp.md`, máy giả lập
  `lab/tools/mock_site_mcp.py`.
- C. `byproducts.py`: bài viết, carousel, podcast, gói đăng tay; tự chạy sau duyệt (`review_desk.after_approve`).

### Đợt 1-2-3 (người dùng duyệt 20/12/2026): ĐÃ XONG
1. Tiến độ bật kiếm tiền: `growth.py` + `ypp_rules.json` (ngưỡng YPP có ngày hiệu lực + link nguồn; sửa file khi
   YouTube đổi), tab Kiếm tiền; `planner.make(..., launch=True, prefer=...)` chế độ ra mắt kênh (gợi ý tìm kiếm YouTube
   thật, mỗi video dài `--shorts-after`); lịch Shorts riêng `schedule.shorts` (`review_desk.free_slots(kind=...)`).
2. Cụm bài SEO: `seo_site.py` (plan/write/publish), tab Website; JSON-LD Article/VideoObject/FAQPage (trường `jsonld`
   trong `create_post`), bài theo video cũng có JSON-LD.
3. Link affiliate đo được: `links.py` (sổ `topics/<id>/links.json`), công cụ MCP tùy chọn `create_shortlink`,
   `get_link_stats`; bước kit tạo link theo vị trí (mô tả, bình luận ghim, bài viết), lỗi thì dùng link gốc.
- Đã thử: mục 1 với số liệu giả (chưa có kênh thật); mục 2, 3 với máy giả lập và Claude thật.

### Đợt tiếp (người dùng duyệt 20/12/2026: ý 1, 2, 5): ĐÃ XONG
- Kiểm tra rập khuôn: `audit.py` (số đo bằng máy + Claude), tab Kiếm tiền; `audit.avoid_block` vào lời nhắc viết kịch bản.
- Thư viện ảnh/clip theo kênh: `library.py`, dữ liệu `storage.LIBRARY` (`library/<id>/`, có trong `storage.SUBDIRS`);
  nạp khi duyệt (`review_desk.after_approve`), dùng lại ở đầu `stage_media` (tắt: topic `library: false` / `--no-library`).
- Reels Facebook: `facebook_upload.py` thêm `is_ai_generated`, kiểm tra 3-90 giây/24-60 fps/khung dọc, giới hạn
  30/24 giờ, tự đăng nháp sau duyệt (`facebook.json` `auto`). `after_approve` giờ chạy cả khi kênh chưa nối YouTube.
- Gợi ý tiếp: carousel chọn ảnh theo đúng ý từng trang; thử với website MCP thật, kênh YouTube thật, Page Facebook thật.

### Khi Flow hết lượt (người dùng duyệt 20/12/2026: hướng 1 + 2): ĐÃ XONG
- Chờ hình: `pipeline.py` (`_try_defer`, `media_urgent`, `job.json` `waiting_media`, `--flow-limit wait|motion`,
  `--defer-media`), Flow lỗi thì làm kit/seo/sources rồi dừng "CHỜ HÌNH"; `batch.py` làm tiếp video chờ hình trước
  (`waiting_jobs`), hàng đợi giờ thêm `--defer-media` thay `--no-flow` (`no_flow` được lưu vào opts của job, đừng dùng
  nó cho việc tạm thời). Sát giờ đăng < 48 giờ hoặc chờ > 3 ngày thì dựng bằng đồ họa. Nút Thư viện "Làm ngay bằng đồ họa".
- Đồ họa chuyển động: `motion.py` (Claude chọn mẫu, `scenes[i].mg`, chống bịa số), `compose.py` (`card_html`/`card_js`
  thêm kinetic, icons, quote, question, timeline, bars, keyword; `clean_card` chuyển từ pipeline sang compose).
- Render: Docker không thấy ổ USB cắm sau khi Docker Desktop chạy -> `docker_sees` + dựng tạm `lab/.render-stage/`.

### Cảnh code (21/12/2026): ĐÃ XONG, mới thử trên 2 job
- `lab/explainer.py` + `lab/vendor/explainer-video/` (bản rút gọn MIT của `doorlessai/explainer-video`, xem `VENDOR.md`): cảnh
  thiếu ảnh/clip do Claude viết thân hàm vẽ, lọc mã + chống bịa số (`check_code`) + `probe` + `readcheck`, render MP4 bằng Node/Chrome/
  ffmpeg trên máy (KHÔNG Docker, không cài thêm; chỉ `playwright-core` trong `node_modules`, đã ignore). Gọi ở `stage_compose`
  (`pipeline.py`), clip chép vào `assets/flow/scene-N.mp4`, cache `jobs/<video>/code3d/`; lỗi thì rơi về `motion.py`.
- Công tắc theo kênh `flow`, `code3d` trong `topics.json` (`topics.media_switches`: Flow mặc định bật, cảnh code mặc định TẮT);
  `remember_opts` cho video mới kế thừa, `--use-flow`/`--code3d` ép bật, `--no-flow`/`--no-code3d` ép tắt; app có ô cùng tên.
- Phong cách hình (22/12/2026): 15 kiểu trong `lab/styles.py`, theo kênh (`topics.json` `code_style`) hoặc `--code-style`;
  thêm phong cách phụ cho cảnh số liệu (`code_style2`, `--code-style2`); mẫu ở `lab/docs/code-styles.jpg` (`explainer.py --gallery`). Chưa dựng thử trọn một video bằng phong cách mới.
- Ảnh Flow + đồ họa đè (22/12/2026): phong cách 2D đã chọn cũng quyết định phong cách ảnh Flow (`styles.FLOW`,
  `image_style`, giữ nhân vật của kênh); vài cảnh nhiều thông tin (`motion.plan_overlay`, tối đa 1/5) và cảnh thẻ được
  vẽ đè lên ảnh làm mờ; ảnh rõ vài giây đầu, chỉ bảng có số hoặc ≥3 mục (`motion.worth`, `scenes[i].ov`, `compose.card_html(back=...)`). Tắt bằng `--no-overlay`.
- Ghép Flow + code (22/12/2026): `--hybrid` / topic `hybrid` / ô cùng tên: `pipeline.hybrid_middle` bỏ Flow cho cảnh giữa,
  `explainer.make_scenes(force=, paper=True)` vẽ (kể cả cảnh thẻ), đặt trên nền giấy tối, bo góc. Đã thử 1 Shorts; 16:9 chưa thử.
- Tuyệt đối không mang theo quảng cáo/liên kết giới thiệu hay tên kênh/thương hiệu của repo gốc vào mã, lời nhắc, video, mô tả.
- 3D công trình cắt lớp (23/12/2026): phong cách `cutaway3d`, `lab/cutaway.py` + `vendor/.../runtime/cutaway.js`, cho kênh `behind-the-masonry`: hồ sơ đo đạc
  (`dossier.json`) trước kịch bản, MỘT mô hình chung cho cả video, cú máy JSON, toàn khung, không in chữ/phụ đề (`compose.build(clean=True)`). Hỏng thì dừng, không rơi về motion.
  Đã dựng trọn 1 video 16:9 (Cape Hatteras, 3:51); Shorts 9:16 và lịch chạy đêm chưa thử. loc.gov chặn truy cập tự động (không lách), hồ sơ dùng trang NPS và trang công khai khác.
- Ngôn ngữ (24/12/2026): `subs.py` dịch phụ đề (`subtitles.<mã>.srt`, `subs.json`), tải lên video đã đăng hoặc kèm khi đăng; `localize.py` hai chiều Việt/Anh.
  Đã thử dịch thật và tải lên với YouTube giả; chưa tải phụ đề lên kênh thật, chưa dựng trọn một bản Anh -> Việt.
- Bố cục (22/12/2026): cảnh code chỉ vẽ dải giữa khung (`explainer.BANDS`, khung `band-*` trong vendor), tiêu đề/phụ đề đặt ngoài
  dải (`.incode` trong `compose.py`), nhãn AI ở góc trên-phải. Đã dựng thử 1 Shorts; video dài 16:9 chưa thử. Cũng chưa chạy bấm "Tạo video" thật với công tắc kênh. Khi thử mã đọc/ghi `topics.json`, KHÔNG gọi `topics._save` với dữ liệu giả
  (file nằm cố định trong `lab/`, không theo `VIDAT_DATA`): sao lưu trước.

### Vận hành thật (24/12/2026)
- Ba kênh đã nối YouTube và đã đăng video: `song-khoe-song-an` (Việt, người ngoài 50), `boom-bust-math` (Anh, tài chính),
  `behind-the-masonry` (Anh, 3D cắt lớp). Người dùng chưa muốn/được khuyên chưa mở kênh thứ 4 (xét lại khoảng giữa 02/2027).
- Google Cloud đã bật YouTube Data API v3 và Analytics API; không cần API nào khác. Chưa bật thì báo link bật
  (`youtube_upload.check_api`), không ghi `stats.json` rỗng.
- Đăng từ Thư viện mà để trống giờ: tự hẹn theo lịch kênh (`review_desk.auto_slot`); Short cắt từ video dài hẹn SAU video
  gốc (`review_desk.slots_for`). Đổi giờ video đã tải lên: chưa có nút/lệnh trong tool.
- Behind the Masonry: lịch chạy đêm, video dài 16:9 và Shorts 9:16 đã dựng và tải lên. Trước khi thêm công trình vào kế
  hoạch nên kiểm tra số đo công khai; trong kế hoạch 24/12, Krak des Chevaliers và Petra còn thiếu số đo bên trong
  (ghi ở cột Lý do), cần tìm bản vẽ hoặc thay.
- Facebook: khuyên mở một Page cho Sống Khỏe Sống An trước; người dùng tự tạo app và token. Chưa thử với Page thật.

### Kiếm tiền và kiểm soát (người dùng duyệt 24/12/2026: ý 1, 2, 3)
- `gate.py` (bước `frames`, task `frames`): soát khung hình MP4 -> `frames.md` trong checklist. Thử trên 2 Shorts (0 lỗi)
  và 1 video dài (3 lỗi, đều đúng khi xem lại).
- `affiliate.py`: mã `{video}`, chèn link vào video dài đã đăng (chỉ khi bấm). Chưa kênh nào khai báo link; mới thử với
  link giả và YouTube giả.
- `weekly.py`: báo cáo tuần, chạy trong hàng đợi mỗi 7 ngày. `analytics.learn` chỉ tính video >= 30 lượt xem (trước đó
  từng viết "bài học" khi chưa có số; các file đó đã đổi tên `insights.khong-so-lieu.md`).

### Bài học vận hành (25/12/2026)
- Video 3D cắt lớp: vỏ phòng muốn nhìn vào trong không được nằm trong `cut.keep` (đã ghi vào `SHOT_DOC`). `gate.py` chỉ
  xem 30 khung và không bắt lỗi "không nhìn được bên trong": trước khi dựng lại, xem một khung của MỌI cảnh.
- Sửa cú máy trong `code3d/shots.json` thì chỉ cảnh đổi được dựng lại; sửa mã bộ dựng thì dựng lại toàn bộ.
- Thay video đã hẹn giờ: tải bản mới trước, thành công mới gỡ lịch bản cũ; đổi link trong Shorts còn giữ lại.
- YouTube chặn đăng sau khoảng 10 video/kênh trong một ngày (suy ra từ một lần, chưa chắc là giới hạn 24 giờ): đừng dồn
  quá nhiều video của một kênh vào một ngày.
- `ffrender.py` ghép video cắt lớp bằng ffmpeg (~4 phút thay vì ~36 phút HyperFrames/Docker). NVENC cần driver NVIDIA >= 610.
- Máy 15,7 GB: dựng 3D 3 cảnh cùng lúc là an toàn; việc dài chạy bằng tiến trình tách rời, vì tác vụ nền của Claude Code
  bị dừng khi máy sắp hết RAM.

### Hoãn (đã ghi trong STRATEGY.md, không làm khi chưa được yêu cầu)
Duyệt qua Telegram bot; người dẫn chuyện cố định bằng Veo; nhiều rãnh âm thanh trong một video; cảnh quay thật của
người dùng vào thư viện kênh (hướng 3 khi Flow hết lượt) (xem STRATEGY.md).
Không làm "thu chi", "theo dõi tin", bộ hồ sơ tài trợ/ebook.

### Chưa kiểm chứng được
Ổ cứng ngoài thật; `analytics.py` lấy số liệu từng video và `learn` sau khi bật Analytics API (`growth.fetch` đã chạy
thật với cả ba kênh); tải phụ đề dịch (`subs.py`) lên video thật; website MCP thật; đăng Facebook thật; tạo ảnh nhân vật
và ảnh tham chiếu trên Flow (Flow hết lượt hôm 20/12).
