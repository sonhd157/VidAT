# VidAT: chiến lược và lộ trình phát triển

Mục tiêu cuối: công cụ **tự tìm ngách tiềm năng** và **tự sản xuất video chất lượng, có giá trị thật** cho người xem.
Chủ kênh chỉ **duyệt và đăng**. Kênh đủ điều kiện kiếm tiền (quảng cáo, affiliate, hội viên) để nuôi chi phí AI.

> Các thông tin chính sách dưới đây được tổng hợp ngày 19/12/2026 từ tin tức và trang hỗ trợ, có thể đã thay đổi.
> Hãy kiểm tra lại trang chính thức của YouTube trước khi ra quyết định.

## 1. Điều kiện để kênh AI kiếm được tiền

| Chính sách | Ý nghĩa với VidAT | Tool đã làm gì |
|---|---|---|
| **Inauthentic content** (YPP, đổi tên từ "repetitious content" tháng 7/2025): tắt kiếm tiền nội dung *rập khuôn/hàng loạt*, *gây khó chịu, kém thỏa mãn*, và *nhân vật AI nói về chủ đề nhạy cảm* (sức khỏe, tài chính, pháp lý). Vi phạm có thể bị tắt kiếm tiền **cả kênh**. | Không được "một khuôn đúc nhiều video". Không dựng "bác sĩ AI". Cần dấu ấn biên tập của người. | Mỗi video có kịch bản, ví dụ, góc nhìn riêng. Prompt cấm xưng bác sĩ. Bước **biên tập/kiểm chứng** riêng. Người duyệt cuối cùng (review.md). |
| **Medical misinformation**: cấm nội dung trái khuyến cáo của cơ quan y tế (phòng bệnh, điều trị, phủ nhận). Vi phạm bị gậy cảnh cáo. | Ngách sức khỏe người cao tuổi là YMYL (ảnh hưởng sức khỏe, tiền bạc), phải bám khuyến cáo chính thống. | Prompt bắt theo WHO, Bộ Y tế, hội chuyên khoa; không chẩn đoán, không kê thuốc. Claude kiểm chứng lại, ghi nguồn vào mô tả, kèm câu miễn trừ. |
| **Khai báo nội dung tổng hợp** (Altered or synthetic content). | Bắt buộc với hình, clip, giọng đọc AI. | `containsSyntheticMedia: true` khi đăng qua API. Nhãn "Hình ảnh minh họa tạo bằng AI" trong video. Mô tả ghi rõ có dùng AI. |
| **Ngưỡng YPP** (kiểm tra trang chính thức 20/12/2026): đến 31/01/2027 là 1.000 người đăng ký + 4.000 giờ xem công khai/12 tháng hoặc 10 triệu lượt xem Shorts/90 ngày. **Kênh mới xin vào từ 01/02/2027: 1.000 người đăng ký + 8.000 giờ hoặc 20 triệu lượt xem Shorts**, và phải đăng đều (2 video dài hoặc 5 Shorts mỗi 90 ngày). Bậc đầu (hội viên, Super Thanks, Shopping) giữ 500 người đăng ký + 3.000 giờ hoặc 3 triệu lượt xem Shorts. | Kênh mới gần như chắc chắn xét theo ngưỡng mới. Video dài tích giờ xem nhanh hơn nhiều so với 20 triệu lượt xem Shorts. | Tab **Kiếm tiền** (`growth.py`, ngưỡng ở `ypp_rules.json`): tiến độ, ngày dự kiến đạt, gợi ý. Lịch nội dung có **chế độ ra mắt** (chủ đề theo từ khóa đang được tìm, mỗi video dài cắt 3 Shorts). |
| **YouTube Shopping Affiliate** (Việt Nam là một trong 6 thị trường đầu tiên, liên kết Shopee). | Gắn sản phẩm Shopee vào video và nhận hoa hồng (cần đạt điều kiện chương trình). | Mỗi video gợi ý nhóm sản phẩm phù hợp và an toàn (`affiliate_ideas`). Người duyệt tự chọn sản phẩm và công khai link. |

## 2. Quy trình hiện tại

```
Tìm ngách (niche.py)            gợi ý tìm kiếm YouTube + kết quả tìm kiếm + số sub kênh -> điểm cơ hội -> Claude: chiến lược + ý tưởng
  hoặc Phân tích (analyzer.py)  kênh đối thủ / website
        │ chọn ý tưởng
        ▼
script   Claude viết kịch bản (Shorts 9:16 hoặc video dài 16:9), dùng dàn nhân vật cố định + bài học số liệu của kênh,
         tránh lặp video đã có; chèn thẻ đồ họa thông tin; thử 3 câu mở đầu, giữ câu điểm cao nhất; so trùng -> dup.md
review   Claude biên tập + kiểm chứng: sửa cảnh sai/rủi ro/sáo rỗng, ghi review.md (checklist cho người duyệt)
tts      VieNeu đọc offline (giọng Thiện Minh hoặc giọng nhân bản của chủ kênh); chỉ đọc lại cảnh đổi lời
media    Google Flow: ảnh Nano Banana (0 credit) hoặc clip Veo 3.1 Lite (10 credit/8 giây), có ngân sách tổng; lỗi thì dùng ảnh thay
qa       Claude xem từng ảnh/clip: lỗi nặng -> tự tạo lại ảnh (0 credit) / đưa clip vào checklist duyệt
compose  âm thanh -14 LUFS + whoosh + nhạc tự giảm; HyperFrames: Ken Burns, chuyển cảnh, thẻ chương, phụ đề karaoke chữ lớn, logo kênh, nhãn AI, xuất subtitles.srt
check    hyperframes check (vùng an toàn, tương phản)
render   Docker -> MP4 1080p (hoặc bản xem nhanh 12 khung/giây; 1080p render ngầm khi bấm Duyệt)
thumb    3 thumbnail 1280x720 khác chữ/ảnh/bố cục (thử bằng Test & Compare trong YouTube Studio)
kit      link affiliate của chủ kênh khớp nội dung, bình luận ghim, bài cộng đồng, PDF quà tặng (video dài)
seo      từ khóa từ gợi ý tìm kiếm YouTube + đối thủ -> 3 tiêu đề, 2 câu đầu mô tả, tags, hashtag, danh sách phát
sources  Claude tìm trang chính thức cho các khẳng định chính, kiểm link -> mô tả có link nguồn thật, sources.md
meta     tiêu đề, mô tả có mốc chương, nguồn tham khảo, miễn trừ, khai báo AI, link video gốc (Shorts)
publish  (tùy chọn) đăng YouTube riêng tư, đúng kênh của chủ đề chính, đặt thumbnail, phụ đề .srt, danh sách phát
  ▼
Hộp duyệt  người duyệt tích checklist -> tải lên riêng tư + hẹn giờ công khai theo lịch kênh; hoặc "Yêu cầu sửa"
Hàng đợi   batch.py chạy qua đêm nhiều ý tưởng (+3 Shorts mỗi video dài), bỏ ý tưởng trùng; tự cập nhật bài học số liệu
Bình luận  đọc bình luận, Claude soạn trả lời (bạn tích rồi gửi), gom câu hỏi thành ý tưởng video
Thống kê   credit Flow / lượt gọi Claude / thời gian mỗi video cạnh lượt xem, giờ xem, CTR
Facebook   (tùy chọn) Reels / video lên Page của chủ đề, dạng nháp
```

## 3. Chi phí cho một video (đo thực tế ngày 19-20/12/2026, Ryzen 7 5800H, Docker 6,7 GB RAM)

| Loại | Credit Flow | Thời gian máy | Ghi chú |
|---|---|---|---|
| Shorts 30-45 giây, ảnh | 0 | khoảng 5-8 phút | |
| Video dài 8 phút 50 giây, 47 cảnh, ảnh + hiệu ứng ("Nhà an toàn cho ông bà") | 0 | khoảng 75 phút: kịch bản 3,5 + biên tập 1 + giọng 4,5 + 48 ảnh khoảng 23 + render 38 phút | Mức chi phí bền vững nhất |
| Video dài 4 phút 50 giây, 35 cảnh, 28 clip Veo 3.1 Lite + 7 ảnh ("Thư giãn trước khi ngủ") | 280 (10/clip; clip lỗi không bị trừ) | clip khoảng 1 phút/clip, cộng render khoảng 22 phút | Gói Pro còn 698/978 credit sau video này |

Kết luận: video **ảnh + hiệu ứng** làm sản phẩm chủ lực (không tốn credit, có thể sản xuất hàng loạt qua đêm bằng
`batch.py`). Clip Flow dành cho video "đinh", tức video cần chuyển động thật (bài tập, thư giãn), khoảng 2-3 video/tháng.

**Điểm nghẽn: render.** Docker Desktop chỉ có 6,7 GB RAM nên HyperFrames render 1 luồng, nhanh khoảng 4,4 lần thời lượng
video. `--workers 4` nhanh hơn nhưng cần lưu tạm khoảng 2,3 GB mỗi phút video (video 9 phút cần khoảng 21 GB). Nên dọn ổ E:
hoặc tăng RAM cho Docker (WSL 2: khóa `memory=` trong `%UserProfile%\.wslconfig`) nếu muốn render nhanh hơn.

## 4. Lộ trình đề xuất

**Đã làm (20/12/2026):** hàng đợi qua đêm + Hộp duyệt + lịch đăng + sửa theo ghi chú (mục 1), giọng nhân bản (2), QA hình
tự động (4), Shorts dẫn về video gốc (5), vòng phản hồi số liệu (6), affiliate có kiểm soát + PDF quà tặng (9, 10).
Thêm sau đó: SEO + danh sách phát (8), 3 thumbnail (7), âm thanh chuẩn, nhiều câu mở đầu, thẻ đồ họa thông tin, bản xem
nhanh, kiểm chứng nguồn, bình luận, bảng chi phí, chống lặp, Facebook Page.
Thêm ngày 20/12: vận hành tin cậy (kiểm tra trước giờ chạy, Flow lỗi thì dùng hình vẽ, thử lại bước hỏng, báo điện
thoại, sao lưu), lịch nội dung theo series và mùa vụ (chạy tự động mỗi đêm), bản tiếng Anh cho kênh quốc tế (11).
Thêm tiếp ngày 20/12: dọn dự án theo mốc 8 ngày sau đăng, render 4 luồng + chia đoạn, kiểm tra độ thân thiện quảng cáo
(chặn duyệt khi rủi ro cao), tối ưu sau đăng (48 giờ: tiêu đề/thumbnail; 7 ngày: phần 2, cắt Shorts), bộ nhân vật riêng
từng kênh làm ảnh tham chiếu trong Flow.
Còn lại: nhạc nền (3, cần bạn bỏ file nhạc vào `music/`), TikTok (12), ảnh tham chiếu cho clip video (hiện chỉ ảnh).

**Để làm sau (bạn đã chọn hoãn, 20/12/2026):**
- **Duyệt trên điện thoại qua Telegram:** bot Telegram riêng của bạn gửi bản xem nhanh 480p + tiêu đề, thumbnail, điểm SEO,
  checklist; bấm Duyệt (xếp lịch đăng) hoặc Sửa + ghi chú (tool tự sửa rồi gửi lại). Tool tự hỏi Telegram định kỳ, không
  mở cổng; chỉ nhận lệnh từ tài khoản của bạn. Video đi qua máy chủ Telegram: bạn chọn bật hay không.
- **Người dẫn chuyện cố định:** nhân vật hư cấu (vd "bác sĩ An", có nhãn AI) dựng từ ảnh chuẩn của bộ nhân vật, xuất hiện
  đầu/cuối video bằng clip Flow có lời thoại. Tốn 10-24 credit mỗi clip 8 giây; cần thử 1-2 clip xem tiếng Việt khớp môi
  thế nào trước. Không để nhân vật trông như bác sĩ thật hay đưa lời khuyên với tư cách chuyên gia.
- **Nhiều rãnh âm thanh trong một video** (tiếng Việt + tiếng Anh...): xem xét lại khi có kênh thật chạy một thời gian.
  Vướng chính: phụ đề, tiêu đề cảnh và thẻ thông tin đang **in cứng** vào hình bằng tiếng Việt, nên người nghe rãnh tiếng
  Anh vẫn thấy chữ Việt. Ba hướng: (A) render thêm một bản "sạch" không chữ in, phụ đề đưa sang CC từng ngôn ngữ (mất phụ
  đề karaoke, thẻ thông tin phải chuyển thành hình không chữ); (B) giữ cách hiện tại: mỗi ngôn ngữ một video riêng
  (`localize.py`, đã có); (C) kết hợp: bản sạch cho rãnh phụ, bản chính giữ chữ in. Chưa kiểm chứng API YouTube có cho
  tải rãnh âm thanh phụ hay chỉ làm trong YouTube Studio.
- **Cảnh quay thật của bạn** (đề xuất 20/12/2026, khi Flow hết lượt mà vẫn cần hình): bạn thả ảnh/clip tự quay (điện
  thoại, màn hình, tay làm mẫu...) vào thư mục của kênh; Claude xem vài khung hình của từng file, gắn nhãn người/bối
  cảnh/hành động rồi nạp vào thư viện kênh (`library.py`); bước media ưu tiên cảnh quay thật hơn Flow khi khớp nội dung.
  Lợi ích kép: không tốn lượt Flow và giảm rủi ro "inauthentic content" (YPP) vì video có phần do người thật làm. Cần quyết
  trước: có lọc mặt người qua đường, biển số không; kích thước tối đa mỗi file.
- **Phương án khác khi Flow hết lượt (chưa chọn):** Stable Diffusion chạy trên máy (GTX 1650 4 GB: chạy được bản nhẹ như SD 1.5,
  chất lượng thấp hơn Flow, chưa đo tốc độ trên máy này, nặng máy khi chạy cùng render); ảnh giấy phép mở (Wikimedia Commons,
  Openverse: miễn phí, phải ghi công từng ảnh và kiểm giấy phép, ít ảnh hợp người lớn tuổi Việt Nam).

### Ưu tiên 1: tự động hóa thật sự và tăng tính "authentic"
1. **Hàng đợi sản xuất ban đêm**: chọn 5-10 ý tưởng từ báo cáo ngách, tool chạy lần lượt qua đêm (Flow và render là
   phần lâu nhất). Sáng ra người duyệt chỉ xem `review.md` và video. Cần thêm `queue.py` và tab "Lịch sản xuất".
2. **Giọng của chính chủ kênh**: VieNeu nhân bản giọng từ đoạn ghi âm 3-8 giây (giọng của bạn, có đồng ý). Kênh có
   một giọng riêng nhất quán, giảm rủi ro bị coi là "inauthentic". Có thể thu âm thật câu mở đầu, câu kết cho mỗi video.
3. **Nhạc nền**: tải 10-20 bản nhạc không lời từ YouTube Audio Library (miễn phí, an toàn cho kiếm tiền) vào
   `music/<id chủ đề>/`. Tool đã hỗ trợ tự trộn và giảm âm nhạc khi có lời.
4. **QA hình ảnh tự động**: Claude xem từng ảnh/clip (đọc ảnh) để bắt lỗi AI: tay 6 ngón, chữ lạ, động tác sai, dụng
   cụ nguy hiểm. Ảnh lỗi thì tạo lại (0 credit). Ngách sức khỏe rất cần bước này.

### Ưu tiên 2: tăng trưởng
5. **Cắt Shorts từ video dài**: mỗi video dài tách 3-5 Shorts 9:16 (một mẹo/một động tác), dẫn về video gốc.
   Tận dụng ảnh và giọng đã có, gần như không tốn thêm credit.
6. **Vòng phản hồi số liệu**: đọc YouTube Analytics (giữ chân người xem, CTR, nguồn truy cập), đưa vào prompt (hook và
   tiêu đề nào giữ người xem tốt) để tối ưu dần từng kênh.
7. **2-3 phương án thumbnail** để dùng tính năng "Thử nghiệm & so sánh" của YouTube.
8. **Danh sách phát theo trụ cột** (ngủ, chân khỏe, dinh dưỡng, nhà an toàn) để tăng thời gian xem liên tiếp.

### Ưu tiên 3: kiếm tiền và mở rộng
9. **Gắn affiliate có kiểm soát**: từ `affiliate_ideas`, tool gợi ý từ khóa tìm sản phẩm Shopee. Người duyệt chọn sản
   phẩm có đánh giá tốt, ghi rõ "link tiếp thị liên kết". Tuyệt đối không thuốc, không thực phẩm chức năng.
10. **Sản phẩm số**: lịch tập 7 ngày, checklist nhà an toàn dạng PDF in được (dùng cho hội viên hoặc tặng kèm).
11. **Đa kênh / đa ngôn ngữ**: mỗi chủ đề chính một kênh (đã có). Phiên bản tiếng Anh cho thị trường RPM cao.
12. **TikTok**: cần ứng dụng đã qua kiểm duyệt Content Posting API mới đăng công khai được. Trước mắt đăng tay.

## 5. Rủi ro và cách giảm

| Rủi ro | Giảm thiểu |
|---|---|
| Thông tin y tế sai | Kiểm chứng 2 lớp (Claude viết rồi Claude biên tập) + checklist người duyệt + nguồn trong mô tả |
| Bị coi là nội dung hàng loạt | Không đăng dồn; mỗi video khác cấu trúc và ví dụ; giọng riêng; người biên tập thật |
| Giao diện Flow thay đổi làm hỏng tự động hóa | Lỗi thì tự dùng ảnh thay clip; `flow_client.py` gom bộ chọn ở một chỗ để sửa nhanh |
| Tài khoản Google bị hạn chế do tự động hóa web | Chạy vừa phải, không lách CAPTCHA, có ngân sách credit |
| Ảnh/clip AI có chi tiết sai | Bước qa (Claude xem từng hình, tự tạo lại ảnh lỗi) + checklist bắt buộc ở Hộp duyệt |
| Flow giới hạn lượt tạo ảnh theo ngày | Tool nhận ra "usage limit", dừng gọi Flow, dùng hình vẽ; chạy lại bước ảnh sau |
