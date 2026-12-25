# VidAT: tự tìm ngách, tự sản xuất video YouTube (không dùng API key)

Tìm ngách → chủ đề → kịch bản (Claude Code subscription) → **biên tập + kiểm chứng** (Claude) → giọng đọc (VieNeu
offline) → ảnh/clip minh họa (Google Flow, tự động qua Chrome riêng) → dựng HyperFrames → MP4 **Shorts 9:16** hoặc
**video dài 16:9** (render bằng Docker) → thumbnail, phụ đề `.srt`, `meta.json` có mốc chương và nguồn tham khảo →
**Hộp duyệt**: bạn xem, tích checklist, bấm Duyệt -> tool đăng riêng tư và tự công khai theo lịch của kênh.

Vòng làm việc hằng ngày: tối chọn ý tưởng → **hàng đợi qua đêm** tự sản xuất (kèm 3 Shorts cho mỗi video dài) → sáng mở
tab **Duyệt** → duyệt hoặc ghi chú "Yêu cầu sửa" (tool tự sửa, dựng lại) → video tự lên lịch đăng. Mỗi tuần tool đọc số liệu
kênh, rút bài học và tự áp dụng cho video sau.

Chiến lược kênh, chính sách kiếm tiền và lộ trình phát triển: xem [STRATEGY.md](STRATEGY.md).

## Giao diện (khuyên dùng)

Bấm đúp **VidAT** trên Desktop (hoặc `lab\VidAT.bat`). Trình duyệt mở `http://127.0.0.1:7860` (chỉ trên máy này).
App chạy ngầm (không có cửa sổ đen), tự khởi động lại nếu bị tắt bất thường; nhật ký ở `lab\app.log`. Tắt app bằng nút
**Tắt VidAT** ở tab Cài đặt. Cần Docker Desktop đang chạy và máy đã đăng nhập Claude Code.

- **Duyệt**: video chờ duyệt (kể cả từ hàng đợi). Xem video + thumbnail, sửa tiêu đề/mô tả, tích **checklist bắt buộc**
  (từ bước biên tập và kiểm tra hình), chọn khung giờ rồi bấm **Duyệt & xếp lịch đăng**; hoặc ghi chú và bấm **Yêu cầu sửa**.
- **Tạo video**: nhập chủ đề, bấm Tạo video, xem tiến trình; xong thì xem video và copy tiêu đề/mô tả/hashtag.
- **Tùy chọn**: ngôn ngữ, số cảnh, ảnh Flow (0 credit), clip Flow cảnh mở đầu (~24 credit), giới hạn credit.
- **Tùy chọn** có thêm hai công tắc nguồn hình **Dùng Google Flow** và **Cảnh code** (mặc định lấy từ kênh, xem mục "Cảnh code").
- **Tùy chọn** còn có **phong cách phụ đề** và **kiểu chuyển cảnh** (xem mục "Phụ đề và hiệu ứng").
- **Thư viện**: chọn video đã làm, bấm Mở; chạy lại từ một bước (ví dụ đổi logo → chạy lại từ "Dựng").
- **Phân tích**: **Tìm ngách** (nhập vài chủ đề hạt giống) hoặc dán link kênh YouTube/TikTok/website → báo cáo +
  ý tưởng; bấm "Dùng làm chủ đề video".
- **Định dạng** (ngay dưới ô chủ đề): Shorts 9:16 hoặc **Video dài 16:9** (chọn số phút, kiểu hình: ảnh Flow 0 credit hoặc chủ yếu
  clip Flow có ngân sách credit), bật/tắt bước biên tập + kiểm chứng.
- **Phân tích → Hàng đợi qua đêm**: tích nhiều ý tưởng trong báo cáo, đặt giờ bắt đầu (mặc định 23:00), bấm Đưa vào
  hàng đợi. Hàng đợi chạy ngầm, độc lập với giao diện; dừng bằng nút Dừng hàng đợi.
- **Chủ đề chính**: danh mục kênh. Ô **Chủ đề chính** trên cùng quyết định video mới, phân tích và Thư viện thuộc chủ đề nào.
- **Cài đặt**: tên kênh + logo, đăng nhập/kiểm tra Flow, kiểm tra môi trường.

Mỗi lúc chỉ chạy một video; bấm thêm sẽ xếp hàng.

## Dọn lịch nội dung

Tab **Lịch nội dung** → **Dọn lịch** → **Xem trước** rồi **Dọn lịch theo bảng trên**: xóa hẳn mục đã bỏ, dời video chưa làm
lên khung đăng trống sớm nhất (cách hôm nay ít nhất 2 ngày), giữ thứ tự; video đang làm/đã làm giữ ngày. Bản lịch trước
khi dọn ở `topics/<id>/plan.truoc-don.json`.

## Ảnh Flow và đồ họa đè lên ảnh

- Chọn **Phong cách hình** 2D thì ảnh Flow cũng được tạo theo phong cách đó, vẫn giữ nhân vật của kênh.
- Vài cảnh có số liệu, danh sách, so sánh (tối đa 1/5 số cảnh) và các cảnh thẻ được vẽ đè lên ảnh làm mờ (ảnh hiện rõ vài giây đầu rồi bảng mới vào; bảng phải có con số hoặc từ 3 mục). Không tốn credit,
  thêm 1 lượt Claude mỗi video. Tắt: thêm `--no-overlay` khi chạy `pipeline.py`.
- **Ghép Flow + code** (cài đặt kênh hoặc Tùy chọn, `--hybrid`): Flow chỉ làm ảnh cảnh đầu và cuối, code vẽ các cảnh giữa trên
  nền giấy tối; tự bật cảnh code, không đè đồ họa lên ảnh. Cảnh giữa đã có ảnh từ trước thì vẫn dùng ảnh.
- Video đã có ảnh thì giữ ảnh cũ; muốn đổi phong cách ảnh phải tạo video mới hoặc xóa ảnh trong `img/`.

## Cài một lần

```powershell
cd E:\DEV\VidAT\lab
.\venv\Scripts\python.exe flow_client.py login   # Chrome riêng mở ra: đăng nhập Google, vào được Flow thì ĐÓNG cửa sổ
.\venv\Scripts\python.exe flow_client.py check   # phải báo "đã đăng nhập: True"
```

Profile đăng nhập nằm ở `lab\.flow-profile` (chứa cookie Google: không chia sẻ, không commit).
Nếu `check` báo profile đang bận, đóng hết cửa sổ Chrome của profile đó.

## Chạy

```powershell
cd E:\DEV\VidAT\lab
$env:PYTHONIOENCODING = "utf-8"
.\venv\Scripts\python.exe pipeline.py "Chủ đề video" --lang vi --scenes 5          # ảnh Flow, 0 credit
.\venv\Scripts\python.exe pipeline.py "Chủ đề video" --lang vi --scenes 5 --flow   # + 1 clip video cảnh mở đầu (~24 credit)
```

Video dài 16:9 (khuyên dùng cho kênh kiếm tiền):

```powershell
# ảnh Flow + hiệu ứng, 0 credit
.\venv\Scripts\python.exe pipeline.py "Chủ đề" --format long --minutes 9 --category <chủ-đề-id>
# chủ yếu clip Veo 3.1 Lite (10 credit/clip 8s), tối đa 320 credit cho cả video
.\venv\Scripts\python.exe pipeline.py "Chủ đề" --format long --minutes 5 --visual video --flow-budget 320 --category <id>
```

Kết quả ở `jobs\<slug>\`: `<slug>.mp4`, `meta.json` (tiêu đề, mô tả có mốc chương + nguồn + miễn trừ, gợi ý affiliate),
`review.md` (**danh sách người duyệt phải tự kiểm**), `thumbnail.jpg`, `subtitles.srt`, `script.json`, `img\`, `flow\`.

| Tùy chọn | Ý nghĩa |
|---|---|
| `--flow` | thêm clip video Flow cho cảnh hook (tốn credit) |
| `--no-images` | không tạo ảnh nhân vật (cảnh dùng hình vẽ code) |
| `--no-flow` | bỏ hẳn Flow, chỉ đồ họa code |
| `--use-flow` | bật Flow dù kênh đang tắt (mặc định theo công tắc của kênh) |
| `--code3d` / `--no-code3d` | bật / tắt cảnh code (explainer.py); không ghi thì theo công tắc của kênh |
| `--max-credits N` | không bấm tạo nếu một mục tốn hơn N credit (mặc định 30) |
| `--headless` | chạy Chrome của Flow ẩn (nên thử có cửa sổ trước) |
| `--style S` | phụ đề: `karaoke` (mặc định), `pill`, `bold`, `minimal` |
| `--transition T` | chuyển cảnh: `mix` (luân phiên, mặc định), `fade`, `push`, `slide`, `zoom`, `flash`, `leak` |
| `--format long` | video dài 16:9: mở đầu, chương (thẻ "PHẦN n"), tóm tắt, kết; phụ đề 1 dòng chữ lớn; thumbnail |
| `--minutes N` | độ dài mục tiêu video dài (phút, mặc định 8) |
| `--visual image\|video` | video dài: ảnh Flow + hiệu ứng (0 credit) hoặc chủ yếu clip Flow |
| `--flow-budget N` | tổng credit Flow tối đa cho cả video (mặc định 300); hết ngân sách thì cảnh còn lại dùng ảnh |
| `--video-model M` | model clip Flow: `Veo 3.1 - Lite` (10 credit/8s, mặc định) hoặc `Omni 1.2 Flash` (24 credit) |
| `--rate -15%` | tốc độ đọc (video dài mặc định `-10%` cho người lớn tuổi) |
| `--no-review` | bỏ bước biên tập + kiểm chứng |
| `--no-music`, `--music-volume 0.14` | nhạc nền: đặt file mp3 không lời vào `music\<id chủ đề>\` hoặc `music\` (nên lấy từ YouTube Audio Library); tự giảm âm khi có lời |

Cảnh nào Flow lỗi thì tự dùng hình vẽ code, video vẫn ra. Gặp CAPTCHA hoặc hết phiên đăng nhập thì tool dừng
và báo; chạy `flow_client.py login` rồi tiếp tục bằng `--from-stage media`.

## Phụ đề và hiệu ứng

Phần dựng nằm trong `compose.py` (ý tưởng lấy từ registry HyperFrames: caption-pill-karaoke, caption-highlight,
caption-kinetic-slam, organic-light-leak-overlay, transitions-*), viết lại gọn trong một timeline GSAP.

- **Bố cục**: ảnh/clip phủ toàn khung, giữa khung để trống. Tiêu đề cảnh ở trên (y≈372), phụ đề ở đáy vùng an toàn
  chung của TikTok/Reels/Shorts (đáy chữ ≤ y 1248, x 120–780 để tránh cột nút bên phải). Chỉ làm tối mép trên/dưới.
- **Phụ đề theo cụm 2–6 từ**, mỗi lúc một cụm. Thời điểm từng từ lấy từ khoảng lặng trong giọng đọc (ffmpeg
  `silencedetect`) rồi chia theo độ dài từ: khớp theo câu, không cần nhận dạng giọng nói.
- **Phong cách**: `karaoke` (chữ trắng viền đen, từ đang đọc vàng và nảy), `pill` (hộp nền tối, tô nền từ đang đọc),
  `bold` (1–2 từ cỡ lớn đập vào luân phiên trái/phải), `minimal` (chữ thanh, gạch chân từ đang đọc).
- **Chuyển động**: mỗi cảnh một kiểu máy quay (zoom vào/ra, lia trái/phải/lên), chuyển cảnh chồng hình 0,45 s
  (mờ dần, đẩy, trượt, phóng mờ, chớp sáng, vệt sáng), tiêu đề trồi lên kèm gạch chân vẽ ra, thanh tiến độ trên cùng.

## Hộp duyệt, lịch đăng, sửa theo ghi chú

- Mỗi kênh có **lịch đăng** (mặc định thứ Ba và thứ Sáu 19:00, sửa ở tab Chủ đề chính). Khi duyệt, tool chọn khung trống
  gần nhất, tải video lên **riêng tư** và hẹn giờ công khai (`publishAt`). Kênh chưa kết nối thì chỉ đánh dấu đã duyệt.
- Không duyệt được nếu còn mục checklist chưa tích (`review.md` + `qa.md`).
- **Yêu cầu sửa** (`revise.py <slug> "ghi chú"`): Claude sửa đúng các cảnh liên quan (lời, chữ, prompt hình); chỉ cảnh đổi
  lời mới đọc lại, chỉ cảnh đổi hình mới tạo lại ảnh; biên tập + kiểm chứng lại rồi dựng lại, video quay về hàng chờ.
- Dòng lệnh: `review_desk.py list|slots <id chủ đề>`, `review_desk.py approve <slug> --all-checked`.
- Tùy chọn của mỗi video (định dạng, số phút, giọng...) được nhớ trong `jobs/<slug>/job.json`, chạy lại không cần nhập lại.
- Giao diện và hàng đợi không bao giờ dùng Chrome Flow hay render Docker cùng lúc (khóa `jobs/.lock-*`, tự chờ nhau).

## Kiểm tra hình AI (bước qa)

Sau khi có ảnh/clip, Claude xem từng hình (clip: 3 khung đầu-giữa-cuối) so với lời đọc. **Lỗi nặng** = người xem thường
nhận ra ngay (tay/mặt dị dạng, chữ lạ to), hình không khớp lời, hoặc không an toàn/sai y khoa. Ảnh lỗi nặng được **tự tạo
lại** (0 credit) rồi kiểm lại; clip lỗi nặng không tự tạo lại (tốn credit) mà vào checklist duyệt. Kết quả ở `qa.md`; chỉ
hình mới/đổi mới bị kiểm lại. Tắt bằng `--no-qa` (hoặc bỏ tích ô biên tập trên giao diện).

Flow báo **hết lượt** ("usage limit", không trừ credit) thì tool dừng gọi Flow, các cảnh còn lại dùng hình vẽ và log ghi
rõ; chạy lại từ bước Ảnh/clip Flow khi Flow hết hạn chế.

## Bản sắc kênh: nhân vật cố định, giọng riêng

Tab Chủ đề chính → **Bản sắc kênh**:
- **Phong cách + dàn nhân vật** (tiếng Anh): mọi video của kênh dùng đúng mô tả này (nút "Lấy từ video gần nhất" để bắt
  đầu nhanh). Kịch bản gọi nhân vật bằng tên, giữ nguyên ngoại hình, người xem nhận ra kênh.
- **Giọng riêng**: ghi âm/tải 6-12 giây giọng bạn đọc tự nhiên, tích ô xác nhận là giọng của bạn (hoặc có đồng ý của chủ
  giọng). Video tiếng Việt dùng VieNeu với giọng mặc định sẽ đọc bằng giọng nhân bản này.

## Bộ kiếm tiền (bước kit)

- **Link affiliate của bạn**: tab Chủ đề chính → Kiếm tiền, nhập tên sản phẩm, link (Shopee Affiliate...) và từ khóa.
  Video có lời đọc nhắc từ khóa thì mô tả tự có link + câu công khai "link tiếp thị liên kết". Tool không tự tìm/bịa link.
- **Link đo được lượt bấm**: website của kênh có công cụ `create_shortlink` thì mỗi video, mỗi sản phẩm có 3 link rút
  gọn riêng: mô tả, bình luận ghim (tự thêm dòng 🛒 + câu công khai), bài viết website. Xem lượt bấm ở tab **Kiếm tiền
  → Link tiếp thị liên kết** (theo vị trí, sản phẩm, video, bấm/1.000 lượt xem) kèm gợi ý: vị trí hiệu quả, link 14 ngày
  không ai bấm, loại sản phẩm video hay nhắc mà bạn chưa có link. Sổ link `topics/<id>/links.json`; hàng đợi cập nhật
  lượt bấm mỗi tuần. Website chưa có công cụ này: dùng link gốc như cũ.
- **Bình luận ghim** và **bài đăng cộng đồng** (có bình chọn) soạn sẵn, hiện trong tab Duyệt để dán sau khi đăng.
- **Video dài: PDF quà tặng** `checklist.pdf` (chữ to, có logo, ô tích) để tải lên Drive/bài cộng đồng.
- **Shorts dẫn về video gốc**: bật "tự cắt thêm 3 Shorts" ở hàng đợi (hoặc `--shorts-after`). Short có dòng "Xem video
  đầy đủ: <link>", link tự điền khi video gốc đã đăng; Short chỉ đăng được sau video gốc.

## SEO YouTube (bước seo)

Chạy tự động sau bước kit, không cần API key, chỉ dùng dữ liệu công khai:

1. **Nghiên cứu từ khóa:** Claude đề xuất các cụm khán giả hay gõ → lấy **gợi ý tìm kiếm của YouTube** (autocomplete, tức
   có người tìm thật) → bỏ cụm lạc đề → tìm thử 3 cụm khác nhau để xem đối thủ (tiêu đề, lượt xem, bao nhiêu video khớp đúng).
2. **Viết metadata:** từ khóa chính bao quát cả video (không lấy cụm chỉ khớp một chương), 3 tiêu đề 40-70 ký tự có từ khóa
   ở đầu và không giật tít, 2 câu đầu mô tả có từ khóa (hiện ở kết quả tìm kiếm), 10-18 tags (≤ 500 ký tự, có biến thể
   không dấu), 3-5 hashtag ngắn, tên danh sách phát (dùng lại danh sách đã có; Short vào cùng danh sách với video gốc).
   Bài học từ số liệu kênh (nếu có) cũng được đưa vào.
3. **Tab Duyệt → SEO:** điểm SEO 0-100 kèm từng mục đạt/chưa đạt, chọn 1 trong 3 tiêu đề gợi ý, sửa tags. Tiêu đề bạn
   chọn được giữ khi dựng lại metadata.
4. **Khi đăng:** gửi tags + ngôn ngữ, tải **phụ đề .srt** làm captions (YouTube lập chỉ mục được), thêm video vào **danh
   sách phát** (tự tạo nếu chưa có). Kênh đã kết nối trước bản này cần bấm **Kết nối kênh** lại để cấp quyền mới.

Kết quả lưu ở `jobs/<video>/seo.json`; xóa file này rồi chạy lại từ bước SEO để làm lại (không tốn credit Flow).
Bỏ bước này: `--no-seo`.

## Chất lượng video (âm thanh, mở đầu, thẻ thông tin, thumbnail)

- **Âm thanh chuẩn YouTube:** giọng + nhạc nền (nếu có trong `music/`) + tiếng "whoosh" nhẹ khi chuyển cảnh (Shorts: mọi
  cảnh; video dài: chỉ đầu chương), nhạc tự giảm khi có lời, cả bản trộn chuẩn hóa về **-14 LUFS**, đỉnh ≤ -1,5 dBTP.
  Tắt whoosh: `--no-sfx`; tắt nhạc: `--no-music`.
- **Nhiều câu mở đầu:** sau khi viết kịch bản, Claude viết 3 câu mở đầu khác kiểu (câu hỏi đúng nỗi lo / tình huống cụ thể
  / lời hứa giá trị), chấm cùng bản gốc theo: cụ thể, tò mò thật, khớp tiêu đề, trung thực, dễ nghe. Chỉ thay khi hơn bản
  gốc ít nhất 0,5 điểm. Kết quả trong `script.json` → `hooks`. Tắt: `--no-hook`.
- **Thẻ đồ họa thông tin:** Claude chèn cảnh dạng thẻ (danh sách kiểm, các bước, nên/tránh, con số có nguồn) ở khoảng
  10-15% số cảnh của video dài (Shorts tối đa 1). Thẻ vẽ bằng code, không tốn credit, từng dòng hiện đúng lúc giọng đọc nhắc tới.
- **3 thumbnail (video dài):** Claude đề xuất 3 chữ khác góc + ảnh nền khác nhau, 3 bố cục (chữ trái / chữ phải / dải
  đáy) → `thumbs/thumb-1..3.jpg`. Tab Duyệt chọn cái làm thumbnail chính; tải 2 cái còn lại vào **Test & Compare** trong
  YouTube Studio (API không hỗ trợ thử nghiệm này).

### Tạo thumbnail riêng (`thumbmaker.py`, tab Duyệt)
Mở mục **Tạo thumbnail riêng** trong tab Duyệt (hoặc `python thumbmaker.py <video> [--flow] [--note "..."]`). Claude nghĩ 3 ý tưởng
(2-4 chữ, một con số lớn **có trong kịch bản**, hình nền), tool dựng 3 ảnh 1280x720 màu theo kênh, logo ở góc dưới-phải.
Không tích Flow: nền đồ họa tự vẽ (đường giảm/tăng, tia sáng), không tốn lượt Flow, dùng được cả khi video làm không có ảnh.
Tích Flow: 2 ý đầu có ảnh nền do Flow vẽ (không chữ, không mặt người thật); Flow lỗi/hết lượt thì dùng nền đồ họa.
Kiểu 1 thành thumbnail chính (tải lên cùng video khi duyệt); đổi ở ô "Thumbnail chính". Đã có thumbnail riêng thì bước `thumb`
của pipeline không ghi đè. Video đã đăng: chỉ lưu trên máy, đổi trên YouTube ở tab Tối ưu.

## Bản xem nhanh và kiểm chứng nguồn

- **Bản xem nhanh:** tích "Render bản xem nhanh để duyệt" (hoặc `--preview`): render 12 khung/giây chất lượng nháp, nhanh
  khoảng gấp đôi. Khi bấm **Duyệt**, tool tự render bản 1080p 30 khung/giây chạy ngầm (`finalize.py`, nhật ký ở
  `jobs/<video>/finalize.log`) rồi tải lên riêng tư nếu kênh đã kết nối. Bản xem nhanh không bao giờ được đăng.
  Hàng đợi qua đêm luôn render bản cuối.
- **Kiểm chứng nguồn (bước sources):** Claude tìm trên web trang chính thức (WHO, CDC, NIA, NHS, Bộ Y tế...) cho 5-8 khẳng
  định quan trọng, đánh dấu có nguồn / chưa rõ / ngược lại kèm gợi ý sửa; tool mở thử từng link, bỏ link chết. Mô tả video có
  mục "Nguồn tham khảo" với link thật; điểm cần xem lại vào checklist duyệt (`sources.md`). Mất khoảng 1-2 phút. Tắt: `--no-sources`.
- **Chống nội dung lặp lại:** kịch bản mới được nhắc danh sách video đã có của kênh để chọn góc nhìn khác; sau khi viết, tool
  so cụm 3 từ với các video cũ, trùng từ 12% trở lên thì thêm mục vào checklist duyệt (`dup.md`). Hàng đợi bỏ qua ý tưởng có
  tiêu đề gần giống video đã có (`--allow-similar` để vẫn làm). Short cắt từ video dài không bị so với video gốc.

## Bình luận và thống kê

- **Tab Bình luận:** "Tải bình luận mới & soạn trả lời" đọc bình luận các video đã đăng (API chính thức), Claude soạn trả lời
  ấm áp, không chẩn đoán/không khuyên thuốc, đánh dấu spam để bỏ qua và tình huống khẩn cấp/khiếu nại để bạn tự xem. **Không
  gửi gì tự động:** chỉ trả lời được tích ở cột Gửi (sửa chữ được) mới đăng khi bấm Gửi. "Gom ý tưởng từ bình luận" biến câu
  hỏi của người xem thành ý tưởng video, bấm "Dùng làm chủ đề video" để làm. Dòng lệnh: `comments.py fetch|draft|ideas <chủ đề>`.
- **Tab Thống kê:** mỗi video một dòng: loại (Shorts/dài, ảnh/clip), credit Flow, số lượt gọi Claude, thời gian làm, trạng
  thái, đặt cạnh lượt xem, giờ xem, % xem, CTR, người đăng ký mới; bảng tổng hợp theo loại video. Chi phí ghi tự động vào
  `jobs/<video>/usage.json` từ bản này; video cũ hơn thì credit là ước tính (dấu ~).

## Bài học từ số liệu kênh

`analytics.py learn <id chủ đề>` (hoặc nút ở tab Chủ đề chính): đọc YouTube Analytics của video đã đăng (lượt xem, % xem
trung bình, CTR thumbnail nếu API trả về, điểm người xem bỏ đi nhiều nhất → cảnh tương ứng), Claude rút tối đa 8 bài học
có căn cứ → `topics/<id>/insights.md`. Bước viết kịch bản và tìm ngách tự áp dụng. Hàng đợi qua đêm tự cập nhật mỗi tuần.
Cần ít nhất 3 video đã đăng. Kênh đã kết nối trước bản này: bấm **Kết nối kênh** lại một lần để cấp thêm quyền chỉ đọc
số liệu (yt-analytics.readonly).

## Tìm ngách tiềm năng

```powershell
.\venv\Scripts\python.exe niche.py "sức khỏe người cao tuổi, bài tập cho người già" --category <id> --keywords 18 --ideas 24
```

Tool mở rộng từ khóa bằng **gợi ý tìm kiếm YouTube**, lấy 20 kết quả tìm kiếm mỗi từ khóa (lượt xem, độ dài) và số người
đăng ký của các kênh (đọc trang công khai). Từ đó chấm **điểm cơ hội**: cầu cao, có **kênh nhỏ vẫn thắng** (video nhiều
lượt xem hơn hẳn số sub), ít kênh lớn chiếm chỗ. Claude tổng hợp thành: các ngách xếp hạng, ngách đề xuất + định vị +
trụ cột nội dung + định dạng/độ dài, kế hoạch kiếm tiền theo mốc, nhóm sản phẩm affiliate, rủi ro chính sách, và danh
sách ý tưởng có chấm điểm. Báo cáo ở `analysis\niche-...\report.md`. Không cần API key, không đăng nhập.

## Sản xuất hàng loạt và cắt Shorts

```powershell
# chạy lần lượt nhiều ý tưởng (ví dụ qua đêm); tham số sau -- chuyển nguyên cho pipeline.py
.\venv\Scripts\python.exe batch.py --from-report analysis\niche-... --pick 1,2,5 --category <id> -- --format long --minutes 8
.\venv\Scripts\python.exe batch.py chu-de.txt --category <id> -- --format long   # mỗi dòng một chủ đề

# từ một video dài, Claude chọn 3 ý đứng riêng được -> 3 Shorts 9:16 mời xem video gốc (ảnh 0 credit)
.\venv\Scripts\python.exe shorts_from_long.py <slug video dài> --count 3          # --dry-run: chỉ xem các ý
```

Video lỗi được ghi lại và hàng đợi chạy tiếp. Sáng ra chỉ cần đọc `review.md`, xem video và đăng.

## Vận hành tin cậy khi chạy qua đêm (`ops.py`)

Trước mỗi hàng đợi, tool tự kiểm tra: Docker (chưa chạy thì tự mở Docker Desktop và chờ), image render, `claude`, giọng
đọc, ổ trống (dưới 8 GB thì không chạy), đăng nhập Flow, kênh YouTube (nếu có đăng). Kiểm tra bằng tay ở tab **Cài đặt >
Vận hành**, hoặc:

```powershell
.\venv\Scripts\python.exe ops.py health --category <id> --flow     # --fix: tự mở Docker Desktop
.\venv\Scripts\python.exe ops.py backup                            # sao lưu cấu hình -> backups\ (giữ 10 bản)
```

- **Flow lỗi không làm hỏng cả lô:** chưa đăng nhập, CAPTCHA, hết lượt hay giao diện Flow đổi (không thấy nút) thì cảnh
  đó dùng hình vẽ, video vẫn ra. Tool chụp màn hình Flow lúc lỗi vào `jobs\<video>\flow-debug\` và thêm một mục vào
  checklist tab Duyệt (`flow-issue.md`). Các video sau trong cùng lô bỏ Flow luôn. Muốn dừng hẳn thay vì dùng hình vẽ:
  `--strict-flow`.
- **Video lỗi được thử lại một lần** từ đúng bước hỏng (ghi ở `job.json` > `last_error`), sau 2 phút.
- **Báo về điện thoại (tùy chọn):** ntfy (miễn phí, không cần tài khoản; cài app ntfy rồi Subscribe đúng tên kênh) hoặc
  bot Telegram của bạn. Cấu hình ở tab Cài đặt, lưu trong `ops.json` (không đưa lên git). Chỉ gửi trạng thái ngắn: bắt
  đầu/xong/lỗi, Flow cần đăng nhập, ổ đầy. Mọi sự kiện luôn ghi vào `jobs\ops-events.log`.
- **Sao lưu tự động** trước mỗi hàng đợi: `topics.json`, `brand.json`, thư mục `topics\` (lịch nội dung, bài học, nhân
  vật, logo), trạng thái duyệt/đăng của từng video. KHÔNG gồm token đăng nhập (Flow, YouTube, Facebook) và video.

## Phong cách hình của cảnh code (`styles.py`)

Chọn theo kênh (tab Chủ đề chính, cạnh công tắc Cảnh code) hoặc từng video (**Tùy chọn → Phong cách hình**, hay
`pipeline.py --code-style <id>`). Mặc định `auto`. Chỉ tác dụng khi bật Cảnh code. Đổi phong cách rồi chạy lại từ bước
Dựng thì các cảnh code được vẽ lại (tốn thêm lượt Claude).

- 2D: `finance`, `flat`, `paper`, `chalk`, `whiteboard`, `blueprint`, `collage`, `neon`, `watercolor`, `comic`.
- 3D (dựng chậm hơn; cảnh lỗi thì vẽ 2D cùng tông): `iso3d`, `clay3d`, `data3d`, `lowpoly3d`, `holo3d`.

**Phong cách phụ** (`--code-style2`, mặc định `none`): chỉ cho cảnh mà trọng tâm là số liệu/phép tính (Claude đánh dấu khi lên ý
hình, tối đa nửa video); phong cách chính vẫn là phần lớn video.

Ảnh mẫu: `docs/code-styles.jpg`, dựng lại bằng `explainer.py --gallery [id ...]` (mỗi mẫu một lượt Claude).

## 3D công trình cắt lớp (`cutaway.py`, phong cách `cutaway3d`)

Cho kênh kể chuyện công trình (lâu đài, hải đăng, pháo đài, hầm). Bật ô **Cảnh code** và chọn **Phong cách hình → 3D công trình cắt lớp**.
Khác các phong cách còn lại, cả video dùng **một mô hình 3D** theo mét, nên công trình giống nhau ở mọi cảnh.

1. **Hồ sơ đo đạc** (`dossier.json`, làm trước kịch bản): Claude tìm bản đo vẽ công khai (HABS/HAER/HALS, National Park Service, Viollet-le-Duc...),
   ghi từng bộ phận kèm kích thước, link và độ chắc chắn `measured` / `published` / `estimated`. Link chết thì hạ xuống `estimated`. Kịch bản và nhãn
   không được nêu số `estimated` như sự thật. Đề tài không phải công trình cụ thể thì dừng và báo.
2. **Mô hình** (`code3d/model.js`): Claude viết bằng bộ dựng của VidAT, chụp 6 góc (`code3d/model-check.jpg`), tự xem và sửa tối đa 2 vòng.
3. **Cú máy** (`code3d/shots.json`): góc máy, lát cắt, phần tô sáng, tách lớp, mũi tên đường đi, nhãn. Chụp thử (`code3d/shots-*.jpg`), xem và sửa, cảnh đã sửa được xem lại thêm một lượt.
4. **Dựng** từng cảnh toàn khung. Cảnh không đổi thì dùng lại. Mô hình hay cú máy hỏng thì video dừng và báo lỗi, không tự thay bằng đồ họa khác.

- **Chữ trên hình:** chỉ nhãn 1-3 từ ở khoảng một phần ba số cảnh. Không in tiêu đề, thẻ chương hay phụ đề; phụ đề nằm ở `subtitles.srt` (đăng kèm YouTube),
  nên thêm được ngôn ngữ khác. Nhãn AI và logo kênh vẫn giữ.
- **Thumbnail:** ba ảnh nền chụp từ chính mô hình. Mô tả video tự ghi tên bản đo vẽ và câu "phần không có số liệu là ước lượng".
- Sửa tay được: sửa `model.js` hoặc `shots.json` rồi chạy lại từ bước **Dựng**. Muốn làm lại từ đầu thì xóa file tương ứng.
- Không dùng Flow, phong cách phụ hay chế độ ghép. Mỗi video tốn khoảng 5-10 lượt Claude (model đổi ở tab Cài đặt, các dòng "Cắt lớp").

## Lịch nội dung theo series và mùa vụ (`planner.py`)

Tab **Lịch nội dung**: Claude lập kế hoạch vài tuần cho kênh đang chọn, mỗi khung giờ đăng một video:
1-3 series nhiều tập nối tiếp, video theo mùa/sự kiện (đăng trước ngày lễ 3-10 ngày), "phần 2" của video làm tốt (khi có
số liệu kênh), câu hỏi người xem (tab Bình luận), ý tưởng ngách. Mục gần giống video đã có được đánh dấu ⚠.

1. Bấm **Lập kế hoạch**, đọc, tích các mục muốn bỏ, bấm **Duyệt kế hoạch** (một lần cho cả tháng).
2. Hàng đợi lấy các mục sắp đến ngày đăng (sản xuất trước 2-4 ngày), tối đa 2 video mỗi lần (đổi theo từng kênh ở ô **Số video tối đa mỗi lần chạy**, lưu `ops.json`):
   bấm **Sản xuất ngay các video đến hạn**, hoặc bật **Chạy tự động mỗi đêm** (Windows Task Scheduler; cần máy bật và
   bạn đang đăng nhập Windows; tắt bằng nút Tắt).
3. Sáng ra duyệt ở tab Duyệt như thường; khung giờ đăng lấy sẵn theo kế hoạch.

Video thuộc series: kịch bản biết là tập mấy, câu cuối mời xem tập sau; mô tả ghi tên series; danh sách phát = tên series.
Ngày lễ âm lịch chỉ lấy từ bảng có sẵn trong `planner.py` (Tết 2027, 2028), không để Claude tự đoán ngày.

**Chế độ ra mắt kênh mới** (ô tích cạnh Số tuần): tool lấy gợi ý tìm kiếm YouTube thật (từ ý tưởng báo cáo ngách của kênh,
chưa có thì từ định hướng kênh), Claude chọn chủ đề người xem đang tìm, mỗi video một từ khóa chính khác nhau, một series trụ cột 4-5
tập; mỗi video dài tự cắt 3 Shorts dẫn về video đó (`--shorts-after`). **Định dạng**: ưu tiên video dài / Shorts / cân
bằng. Khi kênh đã có số liệu (tab Kiếm tiền), kế hoạch tự nghiêng về con đường gần đạt ngưỡng hơn.

**Lịch Shorts riêng** (tab Chủ đề chính, dưới lịch đăng): chọn ngày và giờ đăng Shorts để Shorts cắt từ video dài không
chiếm khung giờ của video dài. Bỏ trống thì Shorts dùng chung lịch.

```powershell
.\venv\Scripts\python.exe planner.py make <id> --weeks 4 [--launch] [--prefer long|short|mix]
.\venv\Scripts\python.exe planner.py approve <id>
.\venv\Scripts\python.exe batch.py --from-plan --category <id> --max 2
```

Lỡ bỏ nhầm: dưới bảng lịch có ô **Mục đã bỏ**, tích rồi bấm **Bật lại các mục đã tích** (khung cũ đã qua hoặc bị chiếm thì đổi
sang khung kế tiếp; kế hoạch đã duyệt thì mục bật lại được sản xuất như cũ).

**Làm ngay (ưu tiên chèn lịch)**: chọn một mục trong kế hoạch hoặc gõ chủ đề mới; video được đưa lên khung đăng trống gần nhất
(mục chưa làm đang giữ khung đó bị đẩy lùi) và sản xuất ngay (`batch.py --item <id>`), không cần duyệt cả kế hoạch.

Muốn làm nhiều Shorts: chọn **Ưu tiên Shorts** (hoặc Cân bằng) khi lập kế hoạch; nếu kênh có lịch Shorts riêng
(`schedule.shorts`), các khung đó được đưa vào kế hoạch và luôn là video Short.

## Kiểm tra rập khuôn (`audit.py`, tab Kiếm tiền)
YouTube không cho kiếm tiền kênh có video **cùng một khuôn**, chỉ khác nhau qua loa ("inauthentic content"). Kênh làm
bằng AI dễ rơi vào đây nhất. Bấm **Kiểm tra kênh** (cần ít nhất 3 video có kịch bản): tool so 10-20 video gần nhất (câu mở
đầu/câu kết giống nhau, cụm 5 từ lặp ở nhiều video, tiêu đề cùng khuôn, thumbnail bố cục gần như nhau, độ dài đều tăm
tắp, tỉ lệ ảnh dùng lại), rồi Claude chỉ ra khuôn đáng lo kèm bằng chứng, cách đổi, điều nên giữ (giọng, logo, lời chào
ngắn là dấu ấn kênh, không phải rập khuôn).
- Các **quy tắc tránh lặp** rút ra được tự đưa vào bước viết kịch bản trong 60 ngày (`topics/<id>/audit.json`).
- Nên chạy trước khi nộp đơn và mỗi tháng; tab Kiếm tiền tự nhắc khi kênh tiến gần ngưỡng. Không thay được việc YouTube
  xét duyệt thật. Lệnh: `audit.py <id> [--n 20]`.

## Thư viện ảnh/clip của kênh (`library.py`)
Dùng lại ảnh/clip Flow đã được duyệt thay vì tạo mới. Ảnh Flow không tốn credit nhưng có giới hạn lượt/ngày; clip tốn
credit, nên clip dùng lại là tiết kiệm thật.
- **Nạp**: khi bạn duyệt video, ảnh/clip các cảnh QA chấm ổn được chép vào `library/<id kênh>/` trong thư mục dữ liệu
  (không bị dọn khi video bị dọn sau 8 ngày; đổi ổ lưu trữ thì được chuyển theo). Nút **Nạp từ video đã duyệt** nạp các
  video cũ.
- **Dùng lại** (bước media, trước khi gọi Flow): mỗi cảnh lọc vài ứng viên gần nghĩa, một lần gọi Claude xét từng ứng
  viên theo 3 điều: người (giới, tuổi, số người), bối cảnh, hành động/đồ vật chính; chỉ nhận khi đạt cả 3 và điểm >= 8/10.
  Ảnh dùng lại được cắt khung khác đi một chút và vẫn qua QA (QA chấm lỗi thì tạo lại bằng Flow).
- **Chống rập khuôn**: mỗi mục tối đa 3 video, nghỉ 14 ngày giữa hai lần dùng, mỗi video dùng lại tối đa 35% số cảnh, chỉ
  trong cùng kênh, cùng chiều khung hình. Tắt ở tab Chủ đề chính hoặc `pipeline.py --no-library`.

## Khi Flow hết lượt hoặc cần đăng nhập: chờ hình và đồ họa chuyển động
Claude còn hạn mức nhưng Flow không tạo được ảnh (hết lượt trong ngày, cần đăng nhập lại, CAPTCHA):
- **Chờ hình** (mặc định): video làm đủ phần chỉ cần Claude (kịch bản, biên tập, giọng đọc, bộ kiếm tiền, SEO, nguồn)
  rồi dừng ở trạng thái **⏸ chờ hình** (Thư viện, tab Duyệt, lịch nội dung). Lần chạy hàng đợi sau, nếu Flow dùng được,
  các video chờ hình được làm tiếp trước từ bước Ảnh/clip Flow (khung đăng sớm nhất trước, tính vào `--max`).
- **Không chờ nữa** khi còn dưới 48 giờ tới khung đăng đã định hoặc đã chờ quá 3 ngày: dựng luôn, cảnh thiếu hình dùng
  đồ họa chuyển động. Muốn làm ngay: chọn video trong Thư viện, bấm **Làm ngay bằng đồ họa** (lần này không gọi Flow).
  Không bao giờ chờ: thêm `--flow-limit motion` (sau dấu `--` của hàng đợi).
- **Đồ họa chuyển động** (`motion.py`): cảnh không có ảnh/clip (Flow lỗi, `--no-flow`, chờ quá hạn) không còn là hình tròn
  mặc định. Một lần gọi Claude cho cả video chọn mẫu cho từng cảnh và điền nội dung từ đúng lời đọc: chữ động (kinetic),
  biểu tượng emoji, trích dẫn, câu hỏi, dòng thời gian, biểu đồ cột, từ khóa lớn, và các thẻ có sẵn (danh sách, các bước,
  nên/tránh, con số). Mọi chữ số trong mẫu phải có trong lời đọc (biểu đồ cột chỉ dùng khi lời đọc nêu số), sai thì bỏ
  mẫu. Các ý hiện đúng lúc lời đọc nhắc tới; 4 kiểu nền xoay vòng. Lưu ở `script.json` (`scenes[i].mg`); sau này cảnh có
  ảnh/clip thì ảnh/clip được ưu tiên. Tắt: `--no-motion`. Chọn lại mẫu: `python -c "import motion,storage;
  motion.clear(storage.JOBS/'<slug>')"` rồi chạy lại từ **Dựng**.

## Cảnh code và công tắc nguồn hình của kênh (`explainer.py`)
Cảnh chưa có ảnh/clip (Flow hết lượt, tắt Flow, chờ quá hạn) có thể được **Claude viết mã vẽ hình hoạt họa** (biểu đồ, sơ đồ, đường
chạy số liệu) thay vì thẻ chữ của `motion.py`. Chỉ dùng khi cảnh thiếu hình; ảnh/clip luôn được ưu tiên.
- **Công tắc theo kênh** (tab Chủ đề chính → "Nguồn hình của kênh"): **Dùng Google Flow** (mặc định bật) và **Cảnh code**
  (mặc định TẮT, vì mỗi video thêm khoảng 4-10 lượt Claude và 1-2 phút dựng mỗi cảnh). Lưu ở `topics.json` (`flow`, `code3d`).
- **Khi tạo video** hai ô cùng tên ở **Tùy chọn** tự nhảy theo kênh đang chọn; đổi ở đó chỉ áp cho video đó. Hàng đợi/dòng lệnh
  video mới cũng kế thừa từ kênh; `--use-flow`, `--code3d`, `--no-flow`, `--no-code3d` thắng công tắc kênh. Video đã có
  giữ cài đặt cũ (lưu trong `job.json` `opts`).
- **Cách chạy**: ở bước Dựng, một lần gọi Claude chọn cảnh đáng vẽ (tối đa `VIDAT_CODE3D_MAX`, mặc định 3), mỗi cảnh 1-3 lần
  viết thân hàm `draw(t, st)`. Mã bị lọc (cấm mạng, DOM, `eval`, `Math.random`...), chữ số trên hình phải có trong lời đọc, rồi
  chạy thử, `readcheck` (chữ tràn/chồng), render MP4 không tiếng bằng Chrome + ffmpeg trên máy (không Docker). Hỏng ở bước
  nào thì cảnh đó dùng đồ họa chuyển động như cũ. Kết quả cache ở `jobs\<video>\code3d\`; xóa thư mục này để dựng lại.
- **Giới hạn**: chạy bằng CPU, chậm; `readcheck` không bắt được chữ đè hình hay đè phụ đề nên cần mắt người duyệt; mã do Claude
  viết chạy trong Chrome trên máy bạn (đã chặn mạng, nhưng yếu hơn cô lập bằng Docker).
- **Cài một lần**: `cd vendor\explainer-video; npm install` (chỉ `playwright-core`, ~14 MB). Thử: `python explainer.py --selftest`.
- **Nguồn và giấy phép**: `vendor/explainer-video/` là bản rút gọn của dự án mã nguồn mở MIT (giữ nguyên `LICENSE`), đã bỏ mẫu
  phong cách, tài liệu và mọi nội dung quảng cáo; xem `VENDOR.md`. Không đưa tên kênh/thương hiệu gốc vào video.

## Tiến độ bật kiếm tiền (`growth.py`, tab Kiếm tiền)

Kênh đang chọn còn cách điều kiện YouTube Partner Program bao xa: thanh tiến độ người đăng ký, giờ xem video dài 365 ngày,
lượt xem Shorts 90 ngày; ngày dự kiến đạt theo tốc độ 28 ngày qua; gợi ý nên làm gì (con đường gần nhất, video kéo giờ
xem nhất để làm phần 2, nhắc quy tắc đăng đều từ 2027).

- Ngưỡng nằm ở `ypp_rules.json` (có ngày hiệu lực, link trang chính thức, ngày kiểm tra). YouTube đổi ngưỡng thì sửa file
  này, không sửa mã. Kênh chưa vào chương trình và chưa kịp đủ người đăng ký trước 01/02/2027 được xét theo ngưỡng mới.
- Lượt xem Shorts dùng cửa sổ trượt 90 ngày nên không cộng dồn: tool so tốc độ hiện tại với tốc độ cần (vd "cần 222.222
  lượt/ngày, hiện 5.357").
- Số liệu lấy qua YouTube Analytics theo loại nội dung (video dài/Shorts) và là **ước tính**: YouTube chỉ tính giờ xem của
  video công khai, không tính quảng cáo. Số chính xác xem ở YouTube Studio, mục Kiếm tiền.
- Lịch sử lưu ở `topics/<id>/growth.json`. Hàng đợi qua đêm tự cập nhật mỗi 7 ngày.

```powershell
.\venv\Scripts\python.exe growth.py update <id>   # lấy số liệu + in báo cáo
.\venv\Scripts\python.exe growth.py show <id>
```

**Hẹn giờ khi đăng từ Thư viện:** để trống ô hẹn giờ thì nút đăng tự chọn khung trống theo lịch kênh (bỏ tích **Tự hẹn giờ** nếu muốn để riêng tư vô thời hạn). Short cắt từ video dài luôn được hẹn sau video gốc.

## Kiếm tiền và kiểm soát chất lượng

- **Soát khung hình** (bước `frames`, sau render): Claude xem tối đa 30 khung của MP4, báo chữ đè, chữ bị cắt, khung
  trống, hình lỗi kèm mốc thời gian; các mục này vào checklist tab Duyệt. Chạy tay: `python gate.py <job> --force`.
  Đăng thẳng từ Thư viện không qua checklist: xem `jobs/<video>/frames.md` trước.
- **Affiliate theo video**: link có `{video}` (vd `?sub_id={video}`) nhận mã riêng từng video (`link-codes.json`). Tab
  **Kiếm tiền**: *Xem trước* / *Chèn vào video đã đăng* (chỉ video dài, kèm câu công khai, chỉ khi bạn bấm).
- **Báo cáo tuần** (tab **Thống kê**, `python weekly.py`, hàng đợi tự làm mỗi 7 ngày): lượt xem, % xem, điểm bỏ đi và
  việc cần bạn bấm, cho mọi kênh. Bài học cho kịch bản chỉ rút khi có ít nhất 3 video đủ 30 lượt xem.

## Phụ đề ngôn ngữ khác và bản ngôn ngữ khác (`subs.py`, `localize.py`)

### Chỉ thêm phụ đề (không tạo video hay kênh mới)
**Thư viện** → chọn video → **Thêm phụ đề** (chọn được nhiều trong 12 ngôn ngữ; sẵn tiếng Việt cho video tiếng Anh và ngược lại) → **Tạo phụ đề**.
- Claude dịch `subtitles.srt`, giữ nguyên mốc giờ (cụm chữ ngắn được gộp thành dòng đủ ý). Kết quả: `jobs/<tên>/subtitles.<mã>.srt`, sửa tay được.
- Video đã đăng: tích **Tải lên YouTube nếu video đã đăng** để thêm phụ đề vào đúng video. Bấm lại thì thay bản cũ, không tạo trùng.
- Video chưa đăng: phụ đề tự tải kèm khi đăng. Dựng lại video làm đổi mốc giờ thì phải bấm dịch lại (bản cũ không được tải lên).
- Video có phụ đề in sẵn trong hình thì người xem bật phụ đề dịch sẽ thấy hai lớp chữ. Video 3D cắt lớp không in chữ nên không bị.
- Lệnh: `python subs.py <slug> --langs vi,es [--upload] [--force]`.

### Tạo bản ngôn ngữ khác thành video mới
Nút đổi theo ngôn ngữ video: video tiếng Việt có **Tạo bản tiếng Anh**, video tiếng Anh có **Tạo bản tiếng Việt**.

1. Cần một chủ đề chính (kênh) khác, đúng **Ngôn ngữ của kênh**, đã nối kênh YouTube riêng. Giờ đăng tính
   theo giờ Việt Nam: muốn ra khoảng 18:00 giờ miền Đông nước Mỹ thì đặt 06:00.
2. Ở **Thư viện**, chọn video ĐÃ DUYỆT, chọn kênh, bấm nút.
3. Claude chuyển thể (không dịch từng chữ; đổi số cấp cứu, đơn vị, tham chiếu địa phương; giữ mọi khẳng định đã kiểm chứng), dùng lại
   ảnh/clip Flow và mô hình 3D của bản gốc, cảnh code được vẽ lại theo ngôn ngữ mới; giọng Anh Edge (lỗi thì Kokoro) hoặc giọng Việt VieNeu;
   biên tập, SEO, nguồn, bình luận ghim, PDF theo ngôn ngữ mới.
4. Video mới `jobs\<slug>-en` hoặc `-vi` vào tab Duyệt của kênh đó, kèm danh sách chỗ đã đổi (`localize.md`, tiếng Việt).

Kênh tiếng Anh cũng lập được lịch nội dung (mùa vụ và ngày lễ Mỹ/Anh: Mother's Day, Thanksgiving, Grandparents Day...).
Thị trường tiếng Anh cạnh tranh hơn và YouTube xem xét nội dung sức khỏe kỹ hơn: bạn cần tự nghe/đọc duyệt bản tiếng Anh.

## Độ thân thiện quảng cáo (bước ads)

Sau bước meta, Claude đối chiếu tiêu đề, chữ thumbnail, mô tả, tags, bình luận ghim và lời đọc với các nhóm nội dung mà
YouTube giới hạn quảng cáo (hứa chữa bệnh, giật tít gây sợ hãi, mô tả chấn thương đồ họa, từ ngữ thô hay gợi dục, miệt
thị, khai thác sự kiện nhạy cảm...).
- Tiêu đề, mô tả, tags, bình luận ghim, chữ thumbnail: tự sửa (thumbnail được dựng lại).
- Lời đọc rủi ro CAO: tự sửa câu đó trong kịch bản rồi đọc lại và dựng lại từ bước giọng đọc (một lần).
- Còn rủi ro CAO thì nút **Duyệt** bị chặn; chỗ rủi ro vừa vào danh sách kiểm (`ads.md`).
- Tab Duyệt có mục **Độ thân thiện quảng cáo** và nút **Kiểm tra quảng cáo (tự sửa)** (cũng dùng cho video làm trước đó).
- Bước biên tập (review) cũng được dặn viết thân thiện quảng cáo từ đầu, để ít phải sửa sau.
Đây là đánh giá của Claude dựa trên chính sách YouTube, không phải kết quả của YouTube; biểu tượng kiếm tiền thật xem ở
YouTube Studio. Bỏ qua bằng `--no-ads`.

## Tối ưu sau khi đăng (`optimize.py`, tab Tối ưu)

- **Mốc 48 giờ** (video dài): CTR thumbnail thấp hơn 85% mức thường của kênh -> Claude đề xuất 3 cặp tiêu đề + thumbnail
  mới (dựng sẵn ảnh). Chưa đủ 300 lượt hiển thị thì chờ, quá 96 giờ thì thôi.
- **Mốc 7 ngày**: giữ chân người xem (% xem trung bình) cao hơn mức thường 10% trở lên -> đề xuất 2 chủ đề "phần 2"
  (bấm để thêm vào lịch nội dung) và cắt 3 Shorts (video dài chưa có Short).
- Mức thường = trung vị các video khác cùng định dạng của kênh; kênh chưa đủ 2 video thì dùng ngưỡng tham khảo trong
  `ops.json` (`opt_ctr_floor` 4, `opt_avp_long` 35, `opt_avp_short` 70). Đây là ngưỡng giả định, chỉnh theo kênh của bạn.
- Tool không tự đổi gì trên YouTube: bạn chọn ở tab **Tối ưu** rồi bấm **Đổi trên YouTube** (đổi tiêu đề qua API, đặt
  thumbnail mới; lịch sử đổi lưu trong `meta.json` `opt_history`).
- Hàng đợi theo lịch (`--from-plan`) tự kiểm tra mỗi lần chạy và báo về điện thoại khi có đề xuất.
```powershell
.\venv\Scripts\python.exe optimize.py run --category <id>
```

## Thư mục lưu dữ liệu, ổ cứng gắn ngoài (`storage.py`)

Video, ảnh/clip Flow, âm thanh, báo cáo phân tích (`jobs\`, `analysis\`) và file tạm (`tmp\`: ffmpeg, npx, Claude, bộ
nhớ đệm video của giao diện) nằm ở **thư mục lưu dữ liệu**. Mặc định là `lab\`; đặt sang ổ ngoài ở **Cài đặt → Thư mục
lưu dữ liệu**: nhập đường dẫn (vd `F:\VidAT-data`), tích **Chuyển dữ liệu hiện có sang**, bấm **Lưu và khởi động lại app**.
- Chuyển an toàn: kiểm tra đủ dung lượng, chép từng video, so dung lượng bản chép rồi mới đổi cấu hình và xóa bản cũ; lỗi
  giữa chừng thì giữ nguyên dữ liệu và cấu hình cũ. Không đổi được khi hàng đợi đang chạy.
- Cấu hình chủ đề, đăng nhập Flow/YouTube, token, lịch, sao lưu vẫn nằm trong `lab\` (cấu hình ở `lab\storage.json`).
- Ổ ngoài chưa cắm hoặc đổi ký tự ổ: tạo video, hàng đợi qua đêm và dọn dự án **dừng và báo**, giao diện hiện cảnh báo;
  tool không ghi sang chỗ khác để dữ liệu không bị chia đôi. Nên cố định ký tự ổ (Disk Management → Change Drive Letter).
- Nên dùng ổ NTFS hoặc exFAT. Docker Desktop đọc ghi được mọi ổ của Windows, **nhưng** ổ USB cắm sau khi Docker Desktop
  đã chạy thì Docker chỉ thấy thư mục rỗng (render báo "No index.html file found"). Bước render tự kiểm tra: nếu Docker
  không thấy thư mục dữ liệu thì dựng tạm trong `lab\.render-stage\` rồi chép video về (xóa bản tạm ngay sau đó). Muốn
  render thẳng trên ổ ngoài: khởi động lại Docker Desktop sau khi cắm ổ.
```powershell
.\venv\Scripts\python.exe storage.py show
.\venv\Scripts\python.exe storage.py set "F:\VidAT-data" --move
```

## Dọn dự án (`cleanup.py`)

Chỉ dọn trong thư mục `lab\` và thư mục lưu dữ liệu đã đặt (không đụng file nào khác, kể cả bộ nhớ đệm Docker):
- Video đã đăng: xóa ngay file dựng trung gian (`project`, `qa`, `flow-debug`).
- Video đã đăng **từ 8 ngày** (mốc tối ưu 7 ngày + 1): xóa hẳn MP4, ảnh, clip, âm thanh, thumbnail; chỉ giữ hồ sơ chữ
  (`*.json`, `*.md`, `*.srt`, vài KB) để chống trùng, học từ số liệu, trả lời bình luận, cắt Shorts, lập kế hoạch vẫn
  chạy. Sau đó không làm bản tiếng Anh từ video này được nữa (cần ảnh gốc).
- Video làm dở (không ra MP4) mà 8 ngày không ai đụng tới: xóa cả thư mục.
- Video chờ duyệt / cần sửa / đã duyệt chưa đăng: không bao giờ tự xóa.
- Nhật ký hàng đợi cũ hơn 8 ngày; `app.log` quá 5 MB thì giữ 1 MB cuối.
- File tạm trong `tmp\` của thư mục lưu dữ liệu cũ hơn 1 ngày.
Hàng đợi theo lịch tự dọn mỗi lần chạy; trên giao diện: **Cài đặt → Dọn dự án và tốc độ render** (Xem trước / Dọn ngay).
```powershell
.\venv\Scripts\python.exe cleanup.py            # xem trước
.\venv\Scripts\python.exe cleanup.py --apply    # dọn thật
```

## Model Claude cho từng tác vụ (`llm.py`, tab Cài đặt)
Mỗi lần gọi `claude -p` dùng model + effort riêng theo tác vụ. Mặc định tính theo thế hệ 5.6 (effort medium ≈ high của 5.5), mức cao nhất
chỉ là **opus/medium**: viết kịch bản, biên tập/kiểm chứng, lên ý hình cho cảnh code, tìm ngách, lịch nội dung. Việc cần đọc kỹ
(QA ảnh, tìm nguồn, quảng cáo, dịch, viết mã cảnh code, bài SEO web) dùng **sonnet/medium**; việc theo mẫu (SEO, thumbnail, bộ kiếm tiền...)
**sonnet/low**; nháp bình luận và đọc mô tả nhân vật **haiku/low**. Bí danh `opus`/`sonnet`/`haiku` tự trỏ model mới nhất mà Claude Code
đang cài (cập nhật bằng `claude update`). Sửa ở *Cài đặt → Model Claude cho từng tác vụ*, lưu vào `llm.json` (không commit); để trống =
mặc định của Claude Code. Chọn opus/fable thì khi hết lượt tự chuyển sang sonnet (`--fallback-model`).

### Chế độ gọn (tiết kiệm token nền)
Mặc định mỗi lệnh `claude -p` của tool nạp ~85.000 token nền (mọi MCP, skill, lời nhắc hệ thống của Claude Code) dù việc chỉ là viết JSON;
một video có hàng chục lần gọi nên đó là phần tốn nhất. Chế độ gọn (bật sẵn, ô tích ở tab Cài đặt hoặc `llm.json` `"lean": false`) thêm
`--strict-mcp-config --disable-slash-commands --system-prompt <ngắn>`: còn ~1.000-4.000 token nền, các công cụ Read/WebSearch/WebFetch
(QA ảnh, tìm nguồn) vẫn chạy. Đo ngày 22/12/2026 trên Claude Code 2.1.352. Không dùng `--bare` vì nó chỉ nhận API key.

### Hết lượt Claude: chờ rồi làm tiếp (`llm.check`)
Sau mỗi lệnh `claude -p`, tool nhận ra hết lượt (thông báo giới hạn trong đầu ra, hoặc đầu ra rỗng rồi gọi thử một câu ngắn cũng không được).
Pipeline dừng đúng bước đang làm (thoát mã 77), ghi `job.json` `waiting_claude` (bước, giờ dự kiến có lại nếu Claude báo) nên **không mất gì, kể cả
khi tắt máy**: kết quả các bước trước và các cảnh code đã dựng vẫn còn. Giao diện báo "⏸ Hết lượt Claude, chờ". Làm tiếp: tab Thư viện →
**Chạy lại** (ô bước đã chọn sẵn đúng bước dừng), hoặc để hàng đợi lần sau tự làm tiếp trước các video mới. Hàng đợi gặp hết lượt thì dừng cả hàng
đợi và báo về điện thoại. Thử giả lập: đặt biến môi trường `VIDAT_FAKE_LIMIT=1` khi chạy `pipeline.py`. Chưa gặp thông báo hết lượt thật của
bản Claude Code này nên mẫu nhận diện (`llm.LIMIT_RE`) có thể cần bổ sung.

### Ô "Chạy lại từ bước" (tab Thư viện)
Mỗi bước có ký hiệu phiên trước: ✅ xong · ❌ lỗi hoặc bị ngắt giữa chừng · ⏸ chờ (hình Flow/lượt Claude) · 🎬 đang chạy · ⬜ chưa chạy · ▶ bước
nên chạy tiếp; ô chọn sẵn bước đó và dòng "Phiên trước" ghi rõ đã xong gì. Bước xong được lưu trong `progress.json` (`ok`); video làm trước khi có
tính năng này thì suy từ các file đã có.

## Tiến độ dựng (`progress.py`)
Pipeline ghi `jobs/<video>/progress.json` (bước đang chạy, % ước lượng theo trọng số các bước, % render đọc từ HyperFrames
hoặc theo số đoạn). Giao diện hiện khung "Đang dựng N video" trên đầu trang, tự làm mới mỗi 3 giây.

## Tốc độ render

Docker Desktop chỉ có khoảng 7 GB RAM nên HyperFrames tự chọn rất ít luồng. Tool giờ render với 4 luồng (chỉnh ở **Cài
đặt → Dọn dự án và tốc độ render**, hoặc `ops.json` `render_workers`); đo trên máy này video 4 phút 50 giây: 36 phút 49 giây -> 12 phút 44 giây.
Video dài hơn khoảng 3 phút được render từng đoạn 2,5 phút rồi ghép (không mã hóa lại hình, gắn nguyên bản âm thanh chủ),
để ổ tạm chỉ phải chứa khung hình của một đoạn.

## Bộ nhân vật theo kênh (`cast.py`)

Mỗi kênh có bộ ảnh chuẩn nhân vật riêng, không dùng chung giữa các kênh:
1. Tab **Chủ đề chính → Bản sắc kênh**: viết phong cách + dàn nhân vật, **Lưu bản sắc kênh**, rồi **Tạo ảnh nhân vật**.
   Claude tách từng nhân vật, Flow vẽ mỗi người một ảnh chuẩn trong dự án Flow riêng tên `VidAT cast <id chủ đề>`; bản sao
   lưu ở `topics\<id>\cast\`.
2. Xem ảnh; nhân vật chưa ưng thì tích tên và bấm **Tạo ảnh nhân vật** lại; ưng thì **Duyệt bộ nhân vật**.
3. Từ đó, mỗi ảnh cảnh có nhắc tên nhân vật được gắn ảnh chuẩn của đúng kênh đó làm tham chiếu (mục "Add ingredients"
   của Flow, lấy từ dự án nhân vật, không tải file lên), và bước kiểm tra hình so ảnh cảnh với ảnh chuẩn: khác rõ
   (tuổi, tóc, kính, trang phục) là lỗi nặng, tự tạo lại.
Hiện chỉ áp dụng cho ảnh; clip video vẫn giữ nhân vật bằng mô tả chữ.

## Phân tích kênh / website

```powershell
.\venv\Scripts\python.exe analyzer.py "https://www.youtube.com/@tenkenh" --ideas 10
.\venv\Scripts\python.exe analyzer.py "https://www.tiktok.com/@tenkenh"
.\venv\Scripts\python.exe analyzer.py "https://example.com"
```

- YouTube/TikTok: `yt-dlp` đọc metadata công khai (tiêu đề, lượt xem, thời lượng) của ~40 video gần nhất mỗi tab.
  Không tải video, không đăng nhập, không API key. YouTube Shorts thường không có số lượt xem ở chế độ này.
  TikTok hay chặn công cụ tự động: lỗi thì thử lại sau.
- Website: đọc trang chủ (tiêu đề, mô tả, heading, tiêu đề bài viết).
- Claude Code (không bật công cụ nào, dữ liệu chỉ được coi là dữ liệu) viết báo cáo: ngách, khán giả, trụ cột nội
  dung, nội dung nổi bật, mẫu hook/tiêu đề, khoảng trống, và ý tưởng video có góc nhìn riêng.
- Kết quả ở `analysis\<tên>-<thời gian>\`: `report.md`, `analysis.json`, `data.json`.
- Ý tưởng chỉ để lấy cảm hứng: không chép tiêu đề, kịch bản, nhân vật hay hình ảnh của người khác.

## Chủ đề chính (mỗi chủ đề một kênh)

Mỗi chủ đề chính có: tên, **định hướng kênh** (ngách, khán giả, giọng điệu: Claude bám theo khi viết kịch bản và gợi ý
ý tưởng), tên kênh + logo hiện trong video, và **một kênh YouTube riêng**.

- Tạo video và phân tích **bắt buộc** chọn chủ đề chính. Video ghi chủ đề vào `jobs\<slug>\job.json`; chạy lại một
  video luôn giữ chủ đề cũ (chạy với chủ đề khác sẽ bị từ chối).
- **Chỉ đăng vào đúng kênh của chủ đề**: trước khi đăng, tool hỏi YouTube ID kênh của token và so với kênh đã gắn cho
  chủ đề; lệch là từ chối. Video chưa gắn chủ đề không đăng được: vào Thư viện, bỏ tích "Chỉ video của chủ đề đang
  chọn", chọn video, bấm **Gắn video này vào chủ đề đang chọn**. Video đã đăng thì không đổi chủ đề được.
- Logo/tên kênh của chủ đề thay cho logo mặc định trong Cài đặt (chạy lại từ bước "Dựng" để áp vào video cũ).
- Xóa chủ đề sẽ xóa kết nối YouTube của nó; video đã làm vẫn giữ nguyên.

```powershell
.\venv\Scripts\python.exe topics.py add "Sức khỏe mỗi ngày" --desc "Mẹo sức khỏe cho dân văn phòng" --channel "Sống Khỏe"
.\venv\Scripts\python.exe topics.py list
.\venv\Scripts\python.exe topics.py assign <slug> <chủ-đề-id>          # gắn video cũ
.\venv\Scripts\python.exe pipeline.py "Chủ đề video" --category <chủ-đề-id> --upload youtube
.\venv\Scripts\python.exe analyzer.py "https://www.youtube.com/@kenh" --category <chủ-đề-id>
```

Dữ liệu: `topics.json`, logo ở `topics\<id>\`, token YouTube ở `.youtube\<id>.json` (giữ kín).

## Nhóm nội dung và hồ sơ kênh (`groups.py`, `content_groups.json`)
Tool không mặc định cho một mảng nào. Mỗi kênh chọn **nhóm nội dung** ở tab **Chủ đề chính → Nhóm nội dung và hồ sơ
kênh**, mọi bước (kịch bản, biên tập, hình, kiểm tra hình, nguồn, quảng cáo, bình luận, bộ kiếm tiền, bản tiếng Anh,
lịch mùa vụ, đăng) tự theo quy tắc của nhóm đó.

- **17 nhóm** trong `content_groups.json`: chung, sức khỏe, tài chính, tin tức, pháp luật, trẻ em, giáo dục, khoa học
  công nghệ, game, giải trí, gia đình, ẩm thực, du lịch, làm đẹp, thể thao, mẹo vặt, thú cưng. Mỗi nhóm có: danh mục
  YouTube, có phải nội dung dành cho trẻ em không, mức kiểm chứng (chặt / cơ bản / không cần), nguồn ưu tiên, câu
  nhắc bắt buộc trong mô tả, điều cấm, rủi ro quảng cáo, quy tắc hình, quy tắc trả lời bình luận, có được gắn
  affiliate không, mùa vụ. Tóm tắt từ trang chính sách chính thức của YouTube/TikTok/Meta (link và ngày kiểm tra ở đầu
  file); sửa hoặc thêm nhóm trực tiếp trong file.
- **Khai báo kênh:** nhóm chính, nhóm phụ (tùy chọn, quy tắc gộp lại), khán giả, giọng điệu, ô **Khán giả lớn tuổi**
  (chỉ khi tích: video dài đọc chậm hơn 10%, phụ đề cỡ lớn, tài liệu in chữ to; kênh khác phụ đề nhỏ hơn 12%).
- **Hồ sơ kênh:** bấm **Claude soạn hồ sơ kênh** để có 5-10 quy tắc riêng (xưng hô, kiểu ví dụ, điều khán giả hay hiểu
  sai, chủ đề cần tránh, cách kết...), sửa rồi **Lưu**. Mọi bước viết nội dung đều đọc hồ sơ này.
- **Khi đăng YouTube:** danh mục theo nhóm (`--category auto`), nhóm Trẻ em tự khai báo "dành cho trẻ em" (YouTube
  tắt bình luận, quảng cáo không cá nhân hóa).
- Nhóm không gắn bán hàng (tin tức, trẻ em) thì bỏ qua link affiliate. Nhóm sáng tạo (game, giải trí) không có nguồn
  thì bỏ qua bước kiểm chứng nguồn.
- Kiểm tra bằng lệnh: `venv\Scripts\python.exe groups.py list`, `groups.py profile <id chủ đề>`.

## Website riêng qua MCP (`website.py`)
Website của bạn cung cấp MCP server theo đặc tả `docs/website-mcp.md` (ở gốc repo). Khai báo ở tab **Chủ đề chính →
Website riêng (MCP)**: địa chỉ `https://.../mcp`, token, chuyên mục, ánh xạ tên công cụ (nếu website đặt tên khác).
- Mỗi kênh chỉ đăng vào đúng website/chuyên mục của nó; bài luôn là **nháp**, gửi lại thì cập nhật bài cũ (không trùng).
- Gửi bài: tab **Duyệt** hoặc **Thư viện → Sản phẩm phụ → Gửi bài lên website (nháp)**; hoặc tích **Tự gửi bài nháp
  sau khi duyệt video**. Có ảnh bìa, podcast (nếu có), nguồn, câu nhắc bắt buộc của nhóm, nhãn AI.
- Website chưa sẵn sàng: bài vẫn xuất ra `jobs/<video>/site/` (`article.html`, `article.md`, `post.json`) để đăng tay.
- Thử không cần website: `venv\Scripts\python.exe tools\mock_site_mcp.py --port 8765 --token thu-nghiem`, khai báo
  URL `http://127.0.0.1:8765/mcp`. Lệnh: `website.py check <id chủ đề>`, `website.py publish <video> [--dry-run]`.

- Bài có dữ liệu có cấu trúc JSON-LD (`jsonld`: Article, thêm VideoObject khi video đã lên YouTube) và mục sản phẩm
  (link của bạn, `rel="sponsored"`, câu công khai) nếu video có link affiliate.

## Cụm bài SEO cho website (`seo_site.py`, tab Website)
Kéo người đọc từ Google về website và video của kênh.
1. Nhập **chủ đề cụm bài**, bấm **Lập cụm bài**: tool lấy gợi ý tìm kiếm Google + YouTube thật, Claude chia thành 1 bài
   **trụ cột** (tổng quan) + 4-10 bài **vệ tinh** (mỗi bài một câu hỏi, một từ khóa chính khác nhau), gắn video đã đăng
   phù hợp, tránh trùng các cụm cũ.
2. **Viết các bài chưa viết**: mỗi bài một lần gọi Claude, theo quy tắc nhóm nội dung và hồ sơ kênh. Nhóm kiểm chứng chặt
   (sức khỏe, tài chính, pháp luật...): Claude mở trang chính thức, tool mở lại từng link, link chết bị loại.
   Bài có liên kết nội bộ, video nhúng (`youtube-nocookie.com`), mục câu hỏi thường gặp, nguồn, câu nhắc bắt buộc, nhãn
   AI; JSON-LD Article + VideoObject + FAQPage. Lưu ở `topics/<id>/seo-site/<cụm>/` (có file `.html` để xem/đăng tay).
3. **Gửi nháp lên website**: tạo nháp từng bài, rồi gửi lại các bài có liên kết tới bài gửi sau (khi đã biết URL thật).
   Bạn duyệt và xuất bản trên website, sau đó kiểm tra bằng Rich Results Test của Google. Lưu ý: từ 8/2023 Google đã
   thu hẹp kết quả FAQ (chủ yếu cho trang chính phủ/y tế uy tín, chưa kiểm tra lại chính sách hiện tại); dữ liệu FAQ vẫn
   hợp lệ nhưng đừng trông vào nó để tăng lượt bấm. Phần mang lại lượt xem là nội dung trả lời đúng câu hỏi người tìm.

```powershell
.\venv\Scripts\python.exe seo_site.py plan <id> "chủ đề" --n 6
.\venv\Scripts\python.exe seo_site.py write <id> <cụm> [--only <bài>]
.\venv\Scripts\python.exe seo_site.py publish <id> <cụm> [--dry-run]
```

## Sản phẩm phụ (`byproducts.py`)
Từ video **đã duyệt**, không tốn credit Flow, thêm 1 lần gọi Claude, theo hồ sơ kênh. Tab **Thư viện → Sản phẩm phụ**
hoặc tích **Tự làm sản phẩm phụ sau khi duyệt video** (tab Chủ đề chính).
- **Bài viết web** 600-1200 từ (`site/article.json`), đăng qua website MCP.
- **Carousel** 5-8 ảnh 1080x1080 (`site/carousel/`): ảnh cảnh + chữ + logo + nhãn AI; nút **Đăng carousel lên
  Facebook (nháp)** tạo bài chưa xuất bản trên Page (dùng Page token đã khai báo).
- **Podcast** cho video dài (`site/podcast.mp3`): -16 LUFS, chương, bìa vuông 3000x3000.
- **Gói đăng tay** TikTok/Reels/Zalo (`social/`): chú thích, hashtag, nhắc bật nhãn AI.
- `site/` và `social/` không bao giờ bị dọn tự động. Lệnh: `byproducts.py <video> [--only article|carousel|podcast|social]`.

## Đăng YouTube

Dùng **YouTube Data API v3 chính thức** (miễn phí, OAuth). Thiết lập một lần:

1. [Google Cloud Console](https://console.cloud.google.com/): tạo dự án, bật **YouTube Data API v3** và **YouTube Analytics API** (thiếu cái sau thì hai nút lấy số liệu báo link để bật).
2. **Google Auth Platform**: tạo màn hình đồng ý loại External, thêm Gmail của bạn vào **Test users**.
3. **Clients → Create client → Desktop app**, tải JSON, lưu thành `lab\client_secret.json`
   (hoặc kéo vào ô trong tab Cài đặt).
4. Với mỗi chủ đề: `.\venv\Scripts\python.exe youtube_upload.py auth <chủ-đề-id>` (hoặc nút **Kết nối kênh YouTube
   cho chủ đề này** ở tab Chủ đề chính): chọn đúng tài khoản/kênh (kênh thương hiệu cũng được), cho phép.
   Một `client_secret.json` dùng chung cho mọi kênh.

```powershell
.\venv\Scripts\python.exe youtube_upload.py upload <slug>                      # riêng tư (mặc định)
.\venv\Scripts\python.exe youtube_upload.py upload <slug> --publish-at 2026-12-25T19:00:00+07:00
.\venv\Scripts\python.exe youtube_upload.py upload <slug> --dry-run            # chỉ xem dữ liệu sẽ gửi
.\venv\Scripts\python.exe pipeline.py "Chủ đề" --category <id> --upload youtube  # tạo xong tự đăng
```

- Mỗi video được khai báo **nội dung tổng hợp** (`containsSyntheticMedia`), không dành cho trẻ em, kèm hashtag.
- **Dự án API chưa qua kiểm duyệt của Google thì video bị giữ ở chế độ riêng tư**, dù chọn công khai.
  Vào YouTube Studio xem lại rồi công khai. Muốn đăng công khai tự động phải xin kiểm duyệt (audit) với Google.
- Ứng dụng OAuth ở trạng thái *Testing* thì phiên đăng nhập hết hạn sau 7 ngày: bấm Kết nối lại.
- Hạn mức mặc định khoảng 100 lần đăng/ngày. Kết quả (link, Studio) ghi vào `meta.json` và hiện trong Thư viện.
- Tự đăng bị bỏ qua nếu bước kiểm tra còn lỗi. Video đã đăng sẽ không đăng lại trừ khi thêm `--force`.
- `client_secret.json` và thư mục `.youtube\\` là thông tin đăng nhập: không chia sẻ, không commit.

## TikTok

Chưa tự động. API đăng của TikTok (Content Posting API) cần đăng ký ứng dụng nhà phát triển; chưa qua kiểm duyệt
thì chỉ đăng được ở chế độ riêng tư, tài khoản phải để riêng tư, tối đa 5 người dùng/ngày. Tự động hóa trang web
TikTok dễ bị khóa tài khoản nên tool không làm. Hiện đăng tay: lấy file `.mp4` và tiêu đề/hashtag trong Thư viện,
bật nhãn "AI-generated content".

## Facebook Page

Đăng tự động qua Graph API chính thức của Meta: Shorts thành **Reels**, video dài thành video thường, mặc định ở dạng **nháp**
để bạn xem lại trong Meta Business Suite rồi đăng/hẹn giờ. Mô tả kèm câu khai báo có dùng AI.

Thiết lập một lần cho mỗi chủ đề (bạn tự làm): tạo app ở developers.facebook.com, dùng Graph API Explorer lấy **Page access
token dài hạn** với quyền `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video`, rồi dán Page ID
+ token ở tab **Chủ đề chính → Facebook Page** (lưu ở `topics/<id>/facebook.json`, không lên git). Sau đó tab Duyệt có nút
**Đăng Facebook (nháp)** cho video đã duyệt và đã render bản cuối.

**Reels** (theo tài liệu Meta, đọc 20/12/2026):
- Tích **Tự đăng Shorts lên Page thành Reels NHÁP sau khi duyệt**: Shorts đã duyệt tự lên Page sau khi có bản render cuối.
- Reels luôn gửi `is_ai_generated=true` (nhãn AI của Meta) và câu khai báo trong chú thích; chú thích lấy từ bản viết
  riêng cho Reels (`social/reels.txt`, sản phẩm phụ) nếu có, bỏ hashtag riêng của YouTube như #shorts.
- Trước khi gửi, tool kiểm tra: 3-90 giây, 24-60 hình/giây (bản xem nhanh 12 hình/giây bị chặn), khung dọc tối thiểu
  540x960; và giới hạn 30 Reels qua API mỗi 24 giờ cho một Page. Sau khi gửi, tool hỏi trạng thái xử lý và kiểm tra bản
  quyền của Meta, ghi vào `meta.json`.
- Chưa tìm được trang chính thức của Meta xác nhận Page ở Việt Nam có được kiếm tiền từ Reels hay không: xem trong Meta
  Business Suite, mục Kiếm tiền của Page.
Dòng lệnh: `facebook_upload.py check <chủ đề>`, `facebook_upload.py upload <video> [--publish] [--dry-run]`.

## Logo kênh và nhãn AI

Tạo `lab\brand.json` (mẫu: `brand.example.json`), ví dụ `{"channel": "Tên kênh", "logo": "E:/.../logo.png"}`,
hoặc truyền `--channel` / `--logo` mỗi lần chạy. Logo nên vuông; được cắt tròn, đường kính 150 px, nền đặc.
Không có logo thì dùng chữ cái đầu tên kênh.

Logo nằm góc dưới-phải, phủ đúng chỗ dấu ✦ của Flow (tâm x=910, y=1762). Nếu Flow đổi vị trí dấu, sửa `#brand`
trong `compose.py`. Vì dấu ✦ bị phủ, video nào có ảnh/clip Flow sẽ tự hiện nhãn "Hình ảnh minh họa tạo bằng AI"
ở trên, và `meta.json` nhắc bật nhãn AI khi đăng (YouTube "Altered or synthetic content", TikTok "AI-generated").
Góc dưới-phải nằm cạnh nút bấm của TikTok/Shorts nên có thể bị che một phần khi xem trên app.

## Chạy lại từng bước

Các bước: `script → review → tts → media → compose → check → render → thumb → meta → publish`.

| Muốn | Lệnh |
|---|---|
| Biên tập lại kịch bản | xóa `review.json`, chạy `--only-stage review` rồi `--from-stage tts` |
| Sửa `script.json` bằng tay rồi làm lại giọng + video | `pipeline.py --slug <slug> --from-stage tts` |
| Tạo lại ảnh một cảnh | xóa `jobs\<slug>\img\scene-N.jpg`, chạy `--from-stage media` |
| Tự bỏ ảnh/clip vào thay | lưu `img\scene-N.jpg` hoặc `flow\scene-N.mp4`, chạy `--from-stage compose` |
| Chỉ dựng + render lại (đổi giao diện) | `pipeline.py --slug <slug> --from-stage compose` |
| Dùng script tự viết, bỏ qua Claude | `pipeline.py --script file.json --slug <slug>` |
| Render local thay vì Docker | thêm `--no-docker` |

Xóa `jobs\<slug>\audio\sN.mp3` nếu muốn đọc lại đúng cảnh N sau khi sửa text.

## Giọng đọc

| Chế độ (`--tts` / giao diện) | Ý nghĩa |
|---|---|
| `vieneu` (mặc định) | VieNeu-TTS v3 Turbo, offline trên CPU, ~20 giây cho cả video. Giọng mặc định **Thiện Minh** (`--vieneu-voice`). Tiếng Anh tự chuyển sang `auto`. |
| `auto` | Edge TTS trước; Edge từ chối 4 lần thì đọc lại **cả video** bằng VieNeu (tiếng Anh: Kokoro). |
| `edge` | Chỉ Edge (cần mạng, hay lỗi theo đợt), thử tới 8 lần. |
| `piper` | Piper offline, chất lượng thấp, chỉ để dự phòng cuối. |

VieNeu chạy trong venv riêng `lab\venv-vieneu` (Python 3.12, cài theo `requirements-vieneu.txt`; phải giữ
`tokenizers<1.0`). Mô hình (~580 MB) ở `%USERPROFILE%\.cache\huggingface`. 25 giọng có sẵn: danh sách ở
`voices\vieneu-voices.json`. Giấy phép Apache-2.0, cho dùng thương mại;
âm thanh có watermark ẩn đánh dấu giọng AI. Giọng đọc mỗi lần hơi khác nhau (mô hình có tính ngẫu nhiên).
Đổi giọng cho video cũ: chạy lại từ bước Giọng đọc.

Cài lại VieNeu nếu cần:

```powershell
E:\PYTHON\python.exe -m venv venv-vieneu
.\venv-vieneu\Scripts\python.exe -m pip install -r requirements-vieneu.txt
```

## Lưu ý

- Luôn xem video và kiểm tra sự thật trước khi đăng. Claude có thể viết sai.
- Tự động hóa giao diện web Flow có thể trái điều khoản Google; chạy vừa phải, tool không lách CAPTCHA.
- Mỗi lần chạy tạo một dự án mới trong Flow (xóa bớt trong Flow nếu nhiều).
- Giao diện Flow thay đổi thì bộ chọn nút trong `flow_client.py` có thể cần sửa.
- Edge TTS là dịch vụ không chính thức, hay lỗi 1006 theo đợt; chế độ `auto` tự chuyển sang Piper.
- Tắt telemetry của HyperFrames (`DO_NOT_TRACK`) đã được đặt trong script.

## Video 3D cắt lớp: âm thanh, ghép hình, card đồ họa

- Ngoại cảnh (`ambience.py`): tiếng gió, mưa, sóng, sấm, lửa do mã tổng hợp, tự nhỏ khi có lời đọc. Chỉ có khi cảnh
  có biển hoặc thời tiết xấu. Tắt: `--no-sfx`.
- Ghép hình (`ffrender.py`): video cắt lớp không in chữ nên ghép thẳng bằng ffmpeg (khoảng 4 phút cho video 11 phút,
  không zoom nhẹ). Lỗi thì tự quay về HyperFrames. Tắt: `VIDAT_FFMPEG_RENDER=0`.
- Cảnh 3D dựng bằng card đồ họa rời (tắt: `VIDAT_GPU=0`). `VIDAT_CODE3D_WORKERS` đặt số cảnh dựng cùng lúc (mặc định 3).
- Mã hóa bằng NVENC cần driver NVIDIA 610 trở lên; thấp hơn thì dùng `libx264`.
