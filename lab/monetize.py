"""Bộ kiếm tiền cho từng video (bước "kit" của pipeline):

1. Affiliate: so lời đọc với danh sách link tiếp thị liên kết BẠN tự khai báo cho kênh (topics: affiliate_links), chỉ
   chèn link thật của bạn, kèm câu công khai "link tiếp thị liên kết". Không tự bịa sản phẩm/link.
2. Bình luận ghim + bài đăng cộng đồng soạn sẵn (Claude), để tăng tương tác.
3. Video dài: tài liệu PDF in được (checklist/tóm tắt chữ to cho người lớn tuổi) làm quà tặng người xem; bạn tự tải lên
   Google Drive/bài đăng cộng đồng rồi dán link.
4. Shorts cắt từ video dài: mô tả có dòng "Xem video đầy đủ" (link tự điền khi video gốc đã đăng).

Kết quả: kit.json, checklist.pdf (video dài); meta.json được bổ sung ở bước meta.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
from pathlib import Path

DISCLOSURE = "Link tiếp thị liên kết: kênh có thể nhận hoa hồng nhỏ nếu bạn mua qua link, giá không đổi với bạn."

KIT_PROMPT = """Bạn hỗ trợ kênh YouTube "{channel}" ({desc}). Video: "{title}".
Lời đọc (tóm tắt theo cảnh):
{body}

Viết bằng {lang_name}, đúng nội dung đã kiểm chứng ở trên (không thêm khẳng định mới), đúng giọng điệu kênh:{rules}
1) "pinned_comment": bình luận ghim 1-2 câu: một câu hỏi mời người xem kể trải nghiệm/góp ý (không xin like/sub kiểu
   rập khuôn).
2) "community_post": bài đăng cộng đồng 2-4 câu giới thiệu video, có 1 câu hỏi bình chọn kèm 2-4 lựa chọn ngắn
   ("poll": ["..."]).
3) "handout": tài liệu in 1 trang cho người xem{big}: "title", "intro" (1 câu),
   "sections": [{{"heading": "...", "items": ["việc cụ thể, ngắn, tích được"]}}] (2-5 phần, tổng 8-16 mục),
   "note" (1 câu: câu nhắc bắt buộc của nhóm nếu có, không thì một lời khuyên hữu ích).
Chỉ trả JSON: {{"pinned_comment": "...", "community_post": "...", "poll": ["..."], "handout": {{...}}}}
"""


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def match_affiliates(script: dict, links: list[dict], limit: int = 5) -> list[dict]:
    """Link của bạn có từ khóa xuất hiện trong lời đọc/gợi ý sản phẩm của video."""
    text = _norm(" ".join([sc.get("text", "") for sc in script.get("scenes", [])] + list(script.get("products") or [])))
    out = []
    for ln in links or []:
        kws = [k.strip() for k in re.split(r"[,;]", ln.get("keywords") or ln.get("name", "")) if k.strip()]
        if ln.get("url") and any(re.search(r"\b" + re.escape(_norm(k)) + r"\b", text) for k in kws):
            out.append({"name": ln["name"], "url": ln["url"]})
    return out[:limit]


def handout_html(h: dict, channel: str, logo: str | None, lang: str = "vi") -> str:
    from i18n import t as tr

    e = html.escape
    secs = "".join(
        f"<h2>{e(s.get('heading', ''))}</h2><ul>" + "".join(f"<li><span class='box'></span>{e(i)}</li>"
                                                            for i in s.get("items", [])) + "</ul>"
        for s in h.get("sections", []))
    lg = f"<img class='logo' src='{Path(logo).resolve().as_uri()}'>" if logo and Path(logo).exists() else ""
    return f"""<!doctype html><html lang="{lang}"><meta charset="utf-8"><style>
@page {{ size: A4; margin: 14mm 16mm; }}
body {{ font-family: 'Segoe UI', Arial, sans-serif; color:#1d2433; font-size: 15pt; line-height: 1.45; }}
header {{ display:flex; align-items:center; gap:14px; border-bottom:3px solid #e8a33d; padding-bottom:8px; }}
.logo {{ width:58px; height:58px; border-radius:50%; object-fit:cover; }}
h1 {{ font-size: 23pt; margin:0; }} .ch {{ color:#6b7385; font-size: 12pt; }}
.intro {{ margin: 10px 0 2px; }} h2 {{ font-size: 16.5pt; margin: 14px 0 4px; color:#8a4b08; }}
ul {{ list-style:none; padding-left:0; margin:0; }} li {{ display:flex; gap:10px; margin: 5px 0; page-break-inside: avoid; }}
.box {{ flex: 0 0 18px; height:18px; border:2px solid #1d2433; border-radius:3px; margin-top:5px; }}
.note {{ margin-top:16px; padding:8px 12px; background:#fff4e2; border-radius:8px; font-size: 13pt; }}
footer {{ margin-top: 12px; color:#6b7385; font-size: 10.5pt; }}
</style><body><header>{lg}<div><h1>{e(h.get('title', ''))}</h1><div class="ch">{e(channel)}</div></div></header>
<p class="intro">{e(h.get('intro', ''))}</p>{secs}<div class="note">{e(h.get('note', ''))}</div>
<footer>{e(tr(lang, "handout_footer", ch=channel))}</footer>
</body></html>"""


def make_pdf(html_text: str, out: Path) -> bool:
    from playwright.sync_api import sync_playwright

    src = out.with_suffix(".html")
    src.write_text(html_text, encoding="utf-8")
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page()
        pg.goto(src.resolve().as_uri())
        pg.pdf(path=str(out), format="A4", print_background=True)
        b.close()
    src.unlink(missing_ok=True)
    return out.exists()


def build_kit(job: Path, cat: dict | None, *, log, ask_claude) -> dict:
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    kf = job / "kit.json"
    kit = json.loads(kf.read_text(encoding="utf-8")) if kf.exists() else {}
    cat = cat or {}
    ok_aff, _ = __import__("groups").affiliate(cat)
    kit["affiliate"] = match_affiliates(script, cat.get("affiliate_links") or []) if ok_aff else []
    if not ok_aff and cat.get("affiliate_links"):
        log("  nhóm nội dung của kênh không gắn bán hàng: bỏ qua link affiliate")
    if kit["affiliate"]:
        log(f"  affiliate: {len(kit['affiliate'])} link của bạn khớp nội dung")
        import affiliate
        import links

        kit["affiliate"] = affiliate.with_codes(cat.get("id"), job.name, kit["affiliate"])
        kit["affiliate"] = links.shorten(cat.get("id"), job.name, kit["affiliate"], script.get("title", ""), log=log)
    elif script.get("products"):
        log("  chưa có link affiliate nào khớp (khai báo link ở tab Chủ đề chính > Kiếm tiền)")
    long = script.get("format") == "long"
    if not kit.get("pinned_comment") or (long and not kit.get("handout")):
        body = "\n".join(f"{k}. {sc['text'][:240]}" for k, sc in enumerate(script["scenes"], 1))[:9000]
        res = ask_claude(KIT_PROMPT.format(channel=cat.get("channel") or cat.get("name") or "của tôi",
                                           desc=(cat.get("desc") or "")[:300], title=script.get("title", ""), body=body,
                                           rules=__import__("groups").block(cat, "kit", script.get("lang", "vi")),
                                           big=" (chữ to, người lớn tuổi đọc được)" if __import__("groups").senior(cat) else "",
                                           lang_name=__import__("i18n").LANG_NAME.get(script.get("lang", "vi"), "tiếng Việt")),
                         timeout=900)
        kit.update({k: res.get(k) for k in ("pinned_comment", "community_post", "poll", "handout") if res.get(k)})
    if long and kit.get("handout") and not (job / "checklist.pdf").exists():
        try:
            if make_pdf(handout_html(kit["handout"], cat.get("channel") or cat.get("name") or "", cat.get("logo"),
                                     script.get("lang", "vi")),
                        job / "checklist.pdf"):
                kit["pdf"] = "checklist.pdf"
                log("  tài liệu in -> checklist.pdf (tự tải lên Google Drive/bài cộng đồng rồi dán link vào mô tả)")
        except Exception as e:  # noqa: BLE001
            log(f"  không tạo được PDF: {e}")
    elif (job / "checklist.pdf").exists():
        kit["pdf"] = "checklist.pdf"
    kf.write_text(json.dumps(kit, ensure_ascii=False, indent=2), encoding="utf-8")
    return kit


def description_extras(job: Path, kit: dict, parent_url: str | None, parent_title: str | None) -> str:
    """Đoạn thêm vào cuối mô tả: link video gốc (Shorts), link affiliate của bạn + công khai."""
    from i18n import job_lang, t as tr

    lg = job_lang(job)
    parts = []
    if parent_url:
        parts.append(tr(lg, "full_video", title=parent_title or "", url=parent_url).replace("  ", " "))
    if kit.get("affiliate"):
        from links import url_for

        parts.append(tr(lg, "products") + "\n" + "\n".join(f"- {a['name']}: {url_for(a, 'description')}" for a in kit["affiliate"])
                     + "\n" + tr(lg, "disclosure"))
    return "\n\n".join(parts)
