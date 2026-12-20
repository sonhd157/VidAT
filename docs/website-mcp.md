# Đặc tả MCP cho website riêng (VidAT đăng bài)

VidAT là **MCP client**. Website của bạn cung cấp một **MCP server** qua HTTP để VidAT gửi bài viết, ảnh, âm thanh.
Mỗi kênh trong VidAT khai báo một website + một chuyên mục; kênh chỉ đăng vào đúng site/chuyên mục đã gắn.

## Kết nối
- Giao thức: MCP **Streamable HTTP** (JSON-RPC 2.0, `POST` vào một endpoint, vd `https://example.com/mcp`).
  Server trả `application/json` hoặc `text/event-stream` (VidAT đọc được cả hai).
- Xác thực: header `Authorization: Bearer <token>`. Token do website cấp riêng cho VidAT, chỉ có quyền đăng/sửa bài
  và tải media. VidAT lưu token trong `lab/topics/<id-kênh>/website.json` (không đưa lên git).
- Nếu server trả header `Mcp-Session-Id` khi `initialize`, VidAT gửi lại header đó ở các lần gọi sau.
- Trình tự: `initialize` → `notifications/initialized` → `tools/list` (kiểm tra) → `tools/call`.

## Công cụ cần có
Tên mặc định dưới đây. Nếu website dùng tên khác, khai báo bảng ánh xạ trong cấu hình kênh, vd
`{"create_post": "posts_create"}`.

Kết quả mỗi công cụ trả trong `result.structuredContent` (khuyên dùng) hoặc một phần tử `content[].type == "text"`
chứa JSON. Lỗi trả `result.isError = true` kèm thông báo.

### `list_categories`
- Vào: `{}`
- Ra: `{"categories": [{"id": "suc-khoe", "name": "Sức khỏe", "parent": null}]}`

### `upload_media`
- Vào: `{"filename": "cover.jpg", "mime": "image/jpeg", "data_base64": "...", "alt": "mô tả ảnh"}`
  (ảnh tối đa ~5 MB; MP3 podcast có thể vài chục MB, nên cho phép ít nhất 50 MB hoặc hỗ trợ `url` thay `data_base64`)
- Ra: `{"id": "m123", "url": "https://example.com/media/cover.jpg"}`

### `create_post`
- Vào:
  ```json
  {"title": "...", "slug": "...", "content": "<html bài viết>", "content_format": "html",
   "excerpt": "...", "cover_media_id": "m123", "tags": ["..."], "category": "suc-khoe",
   "seo": {"title": "...", "description": "...", "keywords": ["..."]},
   "video": {"youtube_url": "https://youtu.be/...", "facebook_url": null},
   "audio_media_id": null,
   "status": "draft",
   "source": {"tool": "VidAT", "job": "<slug>", "ai_assisted": true}}
  ```
  - `status`: VidAT luôn gửi `"draft"`; bạn duyệt và xuất bản trên website.
  - `content` đã có nhãn "Nội dung có AI hỗ trợ" và câu nhắc bắt buộc của nhóm nội dung (nếu có).
- Ra: `{"id": "p456", "url": "https://example.com/bai-viet/...", "status": "draft"}`

### `update_post`
- Vào: `{"id": "p456", ...các trường cần đổi như create_post}`
- Ra: như `create_post`.

### `get_post`
- Vào: `{"id": "p456"}`
- Ra: `{"id": "p456", "url": "...", "status": "draft|published", "title": "..."}`

## Hành vi của VidAT
- Đăng lần đầu: `create_post`; đăng lại cùng video: `update_post` theo id đã lưu (không tạo bài trùng).
- Không bao giờ tự xuất bản; không xóa bài.
- Kết quả lưu ở `meta.json` của video: `"website": {"id", "url", "status", "site", "updated"}`.
- Khi website chưa sẵn sàng: VidAT vẫn xuất bài ra thư mục `site/` của video (`article.html`, `article.md`,
  `post.json`) để bạn đăng tay.

## Thử nhanh không cần website thật
```powershell
cd E:\DEV\VidAT\lab
.\venv\Scripts\python.exe tools\mock_site_mcp.py --port 8765 --token thu-nghiem
```
Rồi khai báo kênh: URL `http://127.0.0.1:8765/mcp`, token `thu-nghiem`. Bài "đăng" vào máy chủ giả lập được ghi ở
`lab/tools/mock_site_data/`.
