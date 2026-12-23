"""Phong cách hình cho cảnh code (explainer.py): chọn theo kênh (topics.json `code_style`) hoặc từng video (--code-style).

Thêm phong cách: thêm một mục vào STYLES rồi chạy `explainer.py --gallery <id>` để xem thử.
- card: màu tấm nền của khung vẽ (kiểu nền sáng/màu nằm gọn trong một tấm bo góc giữa video); None = hòa vào nền tối.
- prompt: chỉ dẫn vẽ gửi cho Claude. Kiểu 3D có thêm `fallback` (chỉ dẫn 2D cùng tông, dùng khi cảnh 3D lỗi).
"""
from __future__ import annotations

import re

AUTO = "auto"
NONE = "none"  # không dùng phong cách phụ
MAX_SECOND_RATIO = 0.5  # phong cách phụ (cảnh số liệu) không được chiếm quá nửa video
AUTO_NAME = "Tự chọn (nền tối, Claude chọn kiểu từng cảnh)"


def _s(name: str, dim: str, fit: str, prompt: str, card: str | None = None, fallback: str = "") -> dict:
    return {"name": name, "dim": dim, "fit": fit, "prompt": prompt, "card": card, "fallback": fallback}


STYLES: dict[str, dict] = {
    # ---------------- 2D
    "finance": _s("Biểu đồ tài chính", "2D", "tài chính, đầu tư, kinh doanh, kinh tế",
                  "Bảng phân tích nền tối: lưới mảnh mờ, đường/cột phát sáng nhẹ, số liệu to đậm trong nhãn bo góc, xanh lá = tăng, "
                  "đỏ = giảm, màu nhấn cho điểm quan trọng. Gọn, chính xác, không trang trí thừa."),
    "flat": _s("Hoạt họa phẳng", "2D", "đa dụng: giáo dục, đời sống, sản phẩm, kỹ năng",
               "Flat design: mảng màu đặc tươi, không viền, góc bo tròn lớn, bóng đổ phẳng một hướng, biểu tượng và nhân vật hình học đơn giản, "
               "phần tử nảy vào mềm (Easing đàn hồi)."),
    "paper": _s("Vẽ tay trên giấy", "2D", "kể chuyện, đời sống, sức khỏe, gia đình",
                "Sổ tay vẽ bằng bút mực trên giấy kem: nét mực đậm #2B2B2B hơi run (SK.drawMarkerStroke với progress để nét được vẽ ra), "
                "tô màu sáp/màu nước nhạt, chữ màu mực đậm (KHÔNG dùng chữ trắng), gạch chân và khoanh tròn điểm chính.", card="#F4EDDD"),
    "chalk": _s("Bảng phấn", "2D", "dạy học, toán, khoa học, ngoại ngữ",
                "Bảng phấn xanh đậm: mọi nét bằng phấn trắng và phấn màu (SK.drawChalkStroke theo progress), công thức/sơ đồ được viết dần, "
                "mũi tên tay, vài hạt bụi phấn.", card="#1F3B30"),
    "whiteboard": _s("Bảng trắng bút dạ", "2D", "giải thích, quy trình, khởi nghiệp, công việc",
                     "Bảng trắng: nét bút dạ đen dày được vẽ ra dần, thêm đỏ/xanh dương/xanh lá để nhấn, người que, ô và mũi tên, "
                     "chữ màu đen đậm (KHÔNG dùng chữ trắng).", card="#F7F8FA"),
    "blueprint": _s("Bản vẽ kỹ thuật", "2D", "công nghệ, kỹ thuật, xây dựng, xe, cơ chế",
                    "Blueprint: nền xanh bản vẽ, lưới ô mờ, nét trắng và xanh nhạt mảnh, hình cắt/sơ đồ cấu tạo, đường ghi chú có chấm đầu, "
                    "nét vẽ chạy dần như máy vẽ. KHÔNG ghi số kích thước bịa.", card="#123A6B"),
    "collage": _s("Cắt dán tư liệu cổ", "2D", "lịch sử, khủng hoảng, tiểu sử, điều tra",
                  "Cắt dán báo cũ trên giấy ngả vàng: mảnh giấy rách mép lệch góc, ảnh bóng đen (silhouette) người và công trình, hạt chấm in "
                  "(SK.drawHalftoneDots), dây chỉ đỏ nối (SK.drawRedYarn), băng dính, chữ mực nâu đen đậm (KHÔNG dùng chữ trắng trên giấy).",
                  card="#D9C7A0"),
    "neon": _s("Neon công nghệ", "2D", "công nghệ, AI, game, tương lai",
               "Nét neon phát sáng (ctx.shadowBlur, shadowColor) xanh cyan, hồng và tím trên nền tối, lưới phối cảnh ở đáy, hình đường nét, "
               "hạt sáng chạy theo đường nối, chữ sáng rõ."),
    "watercolor": _s("Màu nước nhẹ nhàng", "2D", "người lớn tuổi, sức khỏe, tâm lý, thiên nhiên",
                     "Tranh màu nước êm dịu trên giấy sáng ấm: mảng loang mềm (SK.drawWatercolorWash), cây lá, nhà cửa, con người nét tròn "
                     "thân thiện, chuyển động chậm, chữ to màu nâu đậm (KHÔNG dùng chữ trắng), ít chi tiết.", card="#FBF5EC"),
    "comic": _s("Truyện tranh", "2D", "giải trí, sự thật thú vị, khán giả trẻ",
                "Truyện tranh pop art: viền đen dày, màu rực, chấm halftone, khung truyện, bong bóng thoại, tia nổ khi có con số chính, "
                "nhân vật biểu cảm mạnh, phần tử bật vào nhanh.", card="#FFD84D"),
    # ---------------- 3D
    "iso3d": _s("3D đẳng cự", "3D", "kinh doanh, quy trình, thành phố, hệ thống",
                "Mô hình isometric: camera orthographic nhìn chéo (three({orthographic:true, cameraPos:[10,9,10], lookAt:[0,0,0]})), "
                "các khối hộp màu pastel đậm trên bệ, đường nối giữa các khối, từng khối mọc lên lần lượt.",
                fallback="Hình khối isometric vẽ bằng Canvas 2D (mặt trên sáng, hai mặt bên tối), màu pastel đậm."),
    "clay3d": _s("3D đất sét", "3D", "đời sống, sức khỏe, gia đình, trẻ em",
                 "Đồ chơi đất sét: khối cầu/trụ/hộp bo tròn, roughness cao (0.85), metalness 0, màu kẹo tươi, vật thể và nhân vật tròn trịa "
                 "nảy nhẹ, ánh sáng mềm, camera gần chính diện.",
                 fallback="Hình tròn trịa kiểu đất sét vẽ Canvas 2D có đổ bóng mềm, màu kẹo tươi."),
    "data3d": _s("3D biểu đồ dữ liệu", "3D", "tài chính, thống kê, so sánh, bảng xếp hạng",
                 "Dữ liệu 3D: cột/khối/đồng xu xếp chồng có độ cao theo số trong lời đọc, sàn lưới mờ, camera quay chậm quanh, "
                 "cột quan trọng phát sáng (emissive) bằng màu nhấn, nhãn số viết 2D sau g.render().",
                 fallback="Biểu đồ cột nổi khối vẽ Canvas 2D, cột quan trọng phát sáng."),
    "lowpoly3d": _s("3D low-poly", "3D", "du lịch, địa lý, thiên nhiên, lịch sử",
                    "Thế giới low-poly: núi, cây, nhà, đảo từ hình ít mặt (flatShading: true, IcosahedronGeometry/ConeGeometry/BoxGeometry), "
                    "màu đất tự nhiên, camera lia chậm quanh cảnh.",
                    fallback="Cảnh đa giác phẳng (low-poly) vẽ Canvas 2D, màu đất tự nhiên."),
    "cutaway3d": _s("3D công trình cắt lớp", "3D", "kiến trúc, lịch sử công trình, lâu đài, hải đăng, hầm, kỹ thuật",
                    "Mô hình công trình thật theo số liệu đo đạc, dùng chung cho cả video, cắt lớp để thấy bên trong (cutaway.py lo toàn bộ, "
                    "không qua lời nhắc vẽ từng cảnh).", fallback="Hình cắt công trình vẽ Canvas 2D, mặt cắt tô đỏ gạch."),
    "holo3d": _s("3D hologram", "3D", "khoa học, công nghệ, y học, vũ trụ",
                 "Hologram: khung dây (wireframe) và hạt sáng màu cyan/tím (MeshBasicMaterial trong suốt, emissive), vòng quỹ đạo quay, "
                 "vật thể trung tâm xoay chậm, đường quét sáng.",
                 fallback="Khung dây phát sáng kiểu hologram vẽ Canvas 2D (shadowBlur), cyan/tím."),
}


# Mô tả ảnh Flow theo phong cách 2D (kiểu 3D và "auto": giữ nguyên phong cách hình của kênh)
FLOW = {
    "finance": "Clean modern editorial illustration, dark navy background, soft glowing green and amber accents, precise flat shapes",
    "flat": "Flat vector illustration, bright solid colors, no outlines, big rounded shapes, simple one-direction shadows",
    "paper": "Hand-drawn ink sketch on cream notebook paper, slightly wobbly dark lines, light crayon and watercolor fills",
    "chalk": "Chalk drawing on a dark green blackboard, white and pastel chalk strokes, visible chalk dust texture",
    "whiteboard": "Whiteboard marker drawing on a clean white board, bold black lines with red, blue and green accents",
    "blueprint": "Technical blueprint drawing, deep blue background, thin white and light blue line art, faint grid",
    "collage": "Vintage paper collage, aged yellowed newsprint, torn paper cutouts, halftone print dots, dark brown ink, red thread accents, newsprint shown as blank texture with no readable text",
    "neon": "Neon line art, glowing cyan, pink and violet strokes on a very dark background, perspective grid",
    "watercolor": "Warm hand-painted storybook illustration, soft watercolor texture, gentle light, clean uncluttered composition",
    "comic": "Pop art comic panel, thick black outlines, vivid flat colors, halftone dots",
}
LITE = ("paper", "whiteboard", "collage", "watercolor", "comic")  # nền đồ họa đè lên ảnh: sáng, chữ đậm


# từ cho biết một vế đang tả chất liệu/ánh sáng (bỏ khi đổi phong cách); vế tả bối cảnh, bố cục thì giữ
MEDIUM = re.compile(r"paint|illustrat|watercolou?r|sketch|drawing|render|photo|texture|film grain|lighting|light\b|tones?\b|"
                    r"palette|oil|cinematic|style", re.I)


def image_style(base: str, sid: str | None) -> str:
    """Phong cách gửi cho Flow: theo phong cách đã chọn, vẫn giữ bối cảnh, bố cục và nhân vật của kênh (base)."""
    want = FLOW.get(sid or "")
    if not want or base.startswith(want):
        return base
    k = min((base.find(m) for m in ("Recurring", "No recurring") if m in base), default=len(base))
    head, tail = base[:k], base[k:]
    keep = [c.strip(" .") for c in re.split(r"[,.](?![^()]*\))", head) if c.strip(" .") and not MEDIUM.search(c)]
    scene = (", ".join(keep) + ". ") if keep else ""
    return f"{want}. {scene}{tail}".strip()


def overlay_theme(sid: str | None) -> tuple[bool, str]:
    """(nền sáng?, màu tấm phủ) cho đồ họa đè lên ảnh."""
    if sid in LITE:
        return True, STYLES[sid]["card"] or "#FBF5EC"
    return False, "#070B1C"


def get(sid: str | None) -> dict | None:
    """None = tự chọn (auto hoặc id lạ)."""
    return STYLES.get(sid or "")


def ids() -> list[str]:
    return [AUTO, *STYLES]


def choices2() -> list[tuple[str, str]]:
    """Lựa chọn cho phong cách phụ."""
    return [("Không dùng (cả video một phong cách)", NONE)] + [c for c in choices()[1:] if c[1] != "cutaway3d"]  # cắt lớp dùng cho cả video


def choices() -> list[tuple[str, str]]:
    """[(nhãn hiển thị, id)] cho giao diện."""
    return [(AUTO_NAME, AUTO)] + [(f"{s['dim']} · {s['name']}: {s['fit']}", k) for k, s in STYLES.items()]
