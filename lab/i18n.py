"""Chữ cố định người xem thấy, theo ngôn ngữ video (vi/en). Ghi chú cho người duyệt luôn bằng tiếng Việt."""
from __future__ import annotations

import json
from pathlib import Path

LANG_NAME = {"vi": "tiếng Việt", "en": "tiếng Anh"}

S = {
    "chapters": {"vi": "Nội dung chính:", "en": "Chapters:"},
    "sources": {"vi": "Nguồn tham khảo:", "en": "Sources:"},
    "refs": {"vi": "Tham khảo: ", "en": "References: "},
    "ai_note": {"vi": "Nội dung có sử dụng AI hỗ trợ ({parts}).", "en": "Made with AI assistance ({parts})."},
    "parts": {"vi": "kịch bản, giọng đọc tổng hợp", "en": "script, synthetic voice"},
    "parts_flow": {"vi": ", hình ảnh/video tạo bằng Google Flow", "en": ", images/video generated with Google Flow"},
    "series": {"vi": "📺 Series \"{name}\" - tập {ep}. Xem trọn series trong danh sách phát cùng tên trên kênh.",
               "en": "📺 Series \"{name}\" - episode {ep}. Watch the whole series in the playlist of the same name."},
    "next_ep": {"vi": " Tập sau: \"{t}\"", "en": " Next episode: \"{t}\""},
    "full_video": {"vi": "▶ Xem video đầy đủ: {title} {url}", "en": "▶ Watch the full video: {title} {url}"},
    "products": {"vi": "🛒 Sản phẩm nhắc trong video:", "en": "🛒 Products mentioned in this video:"},
    "disclosure": {"vi": "Link tiếp thị liên kết: kênh có thể nhận hoa hồng nhỏ nếu bạn mua qua link, giá không đổi với bạn. "
                         "Chỉ là gợi ý tham khảo, không thay lời khuyên của bác sĩ.",
                   "en": "Affiliate links: the channel may earn a small commission if you buy through them, at no extra cost "
                         "to you. Suggestions only, not a substitute for advice from your doctor."},
    "handout_footer": {"vi": "Tài liệu tham khảo miễn phí từ kênh {ch}. Nội dung có AI hỗ trợ biên soạn và đã được biên tập.",
                       "en": "Free handout from {ch}. Drafted with AI assistance and edited."},
    "ai_label": {"vi": "Hình ảnh minh họa tạo bằng AI", "en": "AI-generated visuals"},
    "do": {"vi": "Nên", "en": "Do"},
    "dont": {"vi": "Tránh", "en": "Avoid"},
    "source": {"vi": "Nguồn", "en": "Source"},
    "part": {"vi": "PHẦN", "en": "PART"},
}


def t(lang: str | None, key: str, **kw) -> str:
    d = S[key]
    s = d.get(lang or "vi") or d["vi"]
    return s.format(**kw) if kw else s


def job_lang(job: Path) -> str:
    f = job / "script.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("lang", "vi") if f.exists() else "vi"
    except (ValueError, OSError):
        return "vi"


def viewer_note(lang: str | None) -> str:
    """Thêm vào cuối prompt Claude khi video không phải tiếng Việt."""
    if (lang or "vi") == "vi":
        return ""
    return ("\n\nNGÔN NGỮ VIDEO: " + LANG_NAME.get(lang, lang) + " (khán giả nói tiếng Anh, chủ yếu Mỹ/Anh/Canada/Úc). "
            "Mọi chữ NGƯỜI XEM thấy (lời đọc, tiêu đề, chữ trên hình/thumbnail, mô tả, bình luận ghim, bài đăng, tài liệu in, "
            "câu miễn trừ) phải viết bằng tiếng Anh tự nhiên như người bản xứ. Ghi chú cho NGƯỜI DUYỆT (lý do, vấn đề, "
            "cách sửa, tóm tắt) vẫn viết tiếng Việt.")
