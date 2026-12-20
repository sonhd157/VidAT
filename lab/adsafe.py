"""Kiểm tra độ thân thiện quảng cáo (YouTube advertiser-friendly guidelines) trước khi duyệt.

Claude đọc tiêu đề, chữ thumbnail, mô tả, tags, bình luận ghim và lời đọc từng cảnh, đối chiếu các nhóm nội dung mà
YouTube giới hạn quảng cáo (y tế gây sốc, tuyên bố chữa bệnh chưa kiểm chứng, gây sợ hãi, từ ngữ thô, tình dục, sự kiện
nhạy cảm, nội dung gây hấn...). Tiêu đề / mô tả / tags / bình luận ghim / chữ thumbnail được tự sửa; lời đọc thì sửa
trong kịch bản rồi pipeline dựng lại từ bước giọng đọc (một lần). Còn rủi ro CAO thì nút Duyệt bị chặn.

Tóm tắt chính sách đọc ngày 20/12/2026 từ support.google.com/youtube/answer/6162278 (không phải lời văn gốc).
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

POLICY = """Các nhóm nội dung YouTube giới hạn hoặc tắt quảng cáo (áp dụng cho CẢ video, tiêu đề, thumbnail, mô tả, tags):
- Từ ngữ không phù hợp: chửi thề vừa trong tiêu đề/thumbnail -> giới hạn; nặng -> không quảng cáo.
- Bạo lực / chấn thương: chấn thương nhẹ không đồ họa thì ổn; người đau đớn dữ dội (vd ho không dứt), mô tả bi kịch chi
  tiết -> giới hạn; máu me, thương tích đồ họa, thumbnail tập trung vào bạo lực -> không quảng cáo.
- Nội dung người lớn: giáo dục giới tính/sức khỏe sinh sản không gợi dục, sơ đồ giải phẫu thì ổn; tiêu đề/thumbnail mang
  màu sắc tình dục (kể cả gây hiểu lầm), mẹo "cải thiện chuyện ấy" -> giới hạn hoặc không quảng cáo.
- Nội dung gây sốc: yếu tố gây sốc được che/đặt trong bối cảnh giáo dục thì ổn; thủ thuật y khoa không có hoặc sai bối
  cảnh, mục đích gây sốc -> không quảng cáo.
- Hành vi có hại và nội dung không đáng tin: khuyến khích hoặc hướng dẫn phương pháp chữa bệnh chưa được khoa học chứng
  minh, lan truyền thông tin sai có hại -> không quảng cáo; giải thích/bác bỏ tin sai thì ổn.
- Vấn đề gây tranh cãi (rối loạn ăn uống, bạo hành, tự hại...): nhắc thoáng qua không đồ họa thì ổn; thumbnail đồ họa,
  mô tả chi tiết -> giới hạn hoặc không quảng cáo.
- Sự kiện nhạy cảm (thiên tai, dịch bệnh, cái chết, bi kịch): bàn luận không khai thác thì ổn; trục lợi, dùng từ khóa sự
  kiện để câu view -> không quảng cáo. Nói về dịch bệnh không nhằm gây sợ hãi thì ổn.
- Nội dung gây thù ghét, miệt thị, kích động, hạ thấp người khác (kể cả trong mâu thuẫn gia đình) -> giới hạn/không.
- Thuốc lá, chất kích thích, thuốc không kê đơn được quảng bá -> không phù hợp.
- Bối cảnh giáo dục/tài liệu (thông tin đúng, không cố ý gây hiểu lầm) thường giúp nội dung được xếp mức dễ hơn.
Với kênh sức khỏe người cao tuổi, rủi ro hay gặp: hứa "chữa khỏi", "thần dược", "bác sĩ giấu"; giật tít gây sợ hãi
("chết", "nguy hiểm khôn lường", "đột quỵ bất cứ lúc nào"); mô tả chấn thương/bệnh đồ họa; thumbnail người đau đớn;
từ ngữ tình dục trong chủ đề sức khỏe tuổi già; nói xấu, miệt thị một bên trong mâu thuẫn mẹ chồng nàng dâu."""

PROMPT = """Bạn là chuyên viên kiểm tra độ thân thiện quảng cáo YouTube (advertiser-friendly) cho kênh "{channel}".
{policy}

Video ({lang_name}) cần kiểm tra:
TIÊU ĐỀ: {title}
CHỮ THUMBNAIL: {thumbs}
MÔ TẢ (rút gọn): {desc}
TAGS: {tags}
BÌNH LUẬN GHIM: {pinned}
LỜI ĐỌC TỪNG CẢNH:
{scenes}

Tìm MỌI chỗ có thể khiến video bị giới hạn hoặc tắt quảng cáo. Mỗi vấn đề:
- where: title | thumbnail | description | tags | pinned | scene
- scene: số cảnh (khi where = scene), thumb: số thứ tự chữ thumbnail (khi where = thumbnail, từ 1)
- quote: đoạn chữ NGUYÊN VĂN có vấn đề (copy chính xác từ trên)
- category: nhóm chính sách; risk: vừa | cao (cao = nhiều khả năng bị giới hạn/tắt quảng cáo)
- replacement: đoạn chữ thay thế cho đúng chỗ quote, cùng ngôn ngữ, giữ ý thông tin và từ khóa, bỏ yếu tố rủi ro
  (lời đọc thay thế phải dài xấp xỉ quote); fix: giải thích ngắn bằng tiếng Việt
Không bắt lỗi vụn vặt: chỉ nêu khi có căn cứ trong chính sách trên. Lời khuyên y khoa chính thống, giọng bình tĩnh, có
nhắc hỏi bác sĩ thì KHÔNG phải vấn đề.
level tổng: thấp (không có gì đáng kể) | vừa | cao.
Nếu tiêu đề có vấn đề: thêm "new_title" = tiêu đề mới HOÀN CHỈNH (<= 90 ký tự, giữ từ khóa chính, đúng nội dung).
Chỉ trả JSON: {{"level": "thấp|vừa|cao", "summary": "1-2 câu tiếng Việt", "new_title": "",
 "issues": [{{"where": "...", "scene": 0, "thumb": 0, "quote": "...", "category": "...", "risk": "vừa|cao",
             "replacement": "...", "fix": "..."}}]}}"""

RANK = {"thấp": 0, "vừa": 1, "cao": 2}


def _j(f: Path):
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}


def _w(f: Path, d) -> None:
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _swap(text: str, quote: str, new: str) -> tuple[str, bool]:
    if quote and quote in text:
        return text.replace(quote, new, 1), True
    q = re.escape(quote.strip()).replace(r"\ ", r"\s+")
    if quote.strip() and re.search(q, text, flags=re.I):
        return re.sub(q, new, text, count=1, flags=re.I), True
    return text, False


def thumb_list(job: Path) -> list[dict]:
    f = job / "thumbs" / "list.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def _rethumb(job: Path, k: int, text: str, category: str | None) -> bool:
    """Dựng lại thumbnail số k với chữ mới (cùng ảnh nền, cùng bố cục)."""
    from types import SimpleNamespace

    import pipeline as P

    lst = thumb_list(job)
    if not (1 <= k <= len(lst)):
        return False
    t = lst[k - 1]
    layouts = ["", "right", "band"]
    brand = P.load_brand(SimpleNamespace(category=category, channel=None, logo=None))
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True)
        P.render_thumb(job / t["bg"], text, layouts[(k - 1) % 3], brand, job / t["file"], b)
        b.close()
    t["text"] = text
    (job / "thumbs" / "list.json").write_text(json.dumps(lst, ensure_ascii=False, indent=2), encoding="utf-8")
    tj = _j(job / "thumbs.json")
    if isinstance(tj, list) and len(tj) >= k:
        tj[k - 1]["text"] = text
        _w(job / "thumbs.json", tj)
    meta = _j(job / "meta.json")
    if meta.get("thumbnail") and Path(meta["thumbnail"]).name in ("thumbnail.jpg",) and k == 1:
        import shutil

        shutil.copy(job / t["file"], job / "thumbnail.jpg")
    return True


def check(job: Path, autofix: bool = True, scene_fix: bool = True, log=print) -> dict:
    """Trả {"level", "issues", "fixed", "scene_changed"}; ghi ads.json, ads.md và job.json["ads"]."""
    import i18n
    import topics as T
    from analyzer import ask_claude

    script = _j(job / "script.json")
    meta = _j(job / "meta.json")
    kit = _j(job / "kit.json")
    cat = T.get(T.job_category(job)) or {}
    lang = script.get("lang", "vi")
    thumbs = [t["text"] for t in thumb_list(job)] or ([script["thumbnail_text"]] if script.get("thumbnail_text") else [])
    pinned = kit.get("pinned_comment") or meta.get("pinned_comment") or ""
    scenes = "\n".join(f"{k}. {sc['text']}" for k, sc in enumerate(script.get("scenes", []), 1))[:12000]
    res = ask_claude(PROMPT.format(channel=cat.get("channel") or cat.get("name") or "", policy=POLICY,
                                   lang_name=i18n.LANG_NAME.get(lang, lang), title=meta.get("title", ""),
                                   thumbs=" | ".join(f"{k}) {t}" for k, t in enumerate(thumbs, 1)) or "(không có)",
                                   desc=(meta.get("description") or "")[:1800], tags=", ".join(meta.get("tags", []))[:600],
                                   pinned=pinned[:500] or "(không có)", scenes=scenes), timeout=900)
    issues = [i for i in res.get("issues", []) if i.get("quote") and i.get("risk") in ("vừa", "cao")]
    fixed, scene_changed = [], False
    if autofix:
        for i in issues:
            new = (i.get("replacement") or "").strip()
            w = i.get("where")
            ok = False
            if w == "title":
                nt = str(res.get("new_title") or "").strip()
                if nt:
                    meta["title"], ok = nt[:100], True
                elif new:
                    t, ok = _swap(meta.get("title", ""), i["quote"], new)
                    meta["title"] = t[:100]
            elif w == "description" and new:
                meta["description"], ok = _swap(meta.get("description", ""), i["quote"], new)
            elif w == "tags":
                q = i["quote"].lower().strip()
                before = list(meta.get("tags", []))
                meta["tags"] = [t for t in before if q not in t.lower()]
                ok = len(meta["tags"]) < len(before)
            elif w == "pinned" and new and pinned:
                pinned, ok = _swap(pinned, i["quote"], new)
                if ok:
                    if "pinned_comment" in kit:
                        kit["pinned_comment"] = pinned
                    if "pinned_comment" in meta:
                        meta["pinned_comment"] = pinned
            elif w == "thumbnail" and new:
                k = int(i.get("thumb") or 1)
                if 1 <= k <= len(thumbs):
                    txt, hit = _swap(thumbs[k - 1], i["quote"], new)
                    try:
                        ok = hit and _rethumb(job, k, txt, T.job_category(job))
                    except Exception as e:  # noqa: BLE001
                        log(f"  không dựng lại được thumbnail {k}: {str(e)[:120]}")
            elif w == "scene" and new and scene_fix and i.get("risk") == "cao":
                k = int(i.get("scene") or 0)
                if 1 <= k <= len(script.get("scenes", [])):
                    sc = script["scenes"][k - 1]
                    sc["text"], ok = _swap(sc["text"], i["quote"], new)
                    scene_changed = scene_changed or ok
            if ok:
                i["fixed"] = True
                fixed.append(i)
        _w(job / "meta.json", meta)
        if kit:
            _w(job / "kit.json", kit)
        if scene_changed:
            _w(job / "script.json", script)
    left = [i for i in issues if not i.get("fixed")]
    # cảnh đã sửa sẽ được đọc lại và dựng lại: không còn tính là rủi ro
    level = max((i["risk"] for i in left), key=lambda r: RANK[r], default="thấp")
    rec = {"level": level, "checked": datetime.now().isoformat(timespec="seconds"), "fixed": len(fixed),
           "remaining": len(left), "summary": str(res.get("summary", ""))[:400]}
    _w(job / "ads.json", {**rec, "model_level": res.get("level"), "issues": issues})
    lines = [f"# Độ thân thiện quảng cáo: {meta.get('title', job.name)}", "",
             f"Mức rủi ro còn lại: **{level}** (Claude đánh giá ban đầu: {res.get('level', '?')}). "
             f"Đã tự sửa {len(fixed)} chỗ, còn {len(left)} chỗ.", "", rec["summary"], ""]
    if left:
        lines += ["## Cần bạn sửa", ""]
        for i in left:
            where = f"cảnh {i.get('scene')}" if i["where"] == "scene" else i["where"]
            lines.append(f"- [ ] Quảng cáo ({i['risk']}, {where}): \"{i['quote'][:120]}\" -> {i.get('fix', '')}"
                         + (f" Gợi ý: \"{i['replacement'][:160]}\"" if i.get("replacement") else ""))
    if fixed:
        lines += ["", "## Đã tự sửa", ""]
        lines += [f"- {i['where']}{' ' + str(i.get('scene')) if i['where'] == 'scene' else ''}: \"{i['quote'][:100]}\" -> "
                  f"\"{(i.get('replacement') or '(bỏ)')[:120]}\" ({i.get('category', '')})" for i in fixed]
    (job / "ads.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    jd = _j(job / "job.json")
    jd["ads"] = rec
    _w(job / "job.json", jd)
    log(f"Quảng cáo: rủi ro còn lại {level}; tự sửa {len(fixed)}, còn {len(left)} chỗ" +
        (" (lời đọc đã đổi, sẽ dựng lại)" if scene_changed else ""))
    return {**rec, "issues": issues, "scene_changed": scene_changed}


def blocked(job: Path) -> str | None:
    a = _j(job / "job.json").get("ads", {})
    if a.get("level") == "cao":
        return ("Rủi ro quảng cáo CAO (xem mục Quảng cáo trong danh sách kiểm): sửa theo gợi ý hoặc bấm "
                "'Kiểm tra quảng cáo' để tự sửa và kiểm tra lại rồi mới duyệt được.")
    return None
