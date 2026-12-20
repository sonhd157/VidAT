"""SEO cho video YouTube (bước "seo" của pipeline) - chỉ dùng dữ liệu công khai, không API key, không thủ thuật cấm.

1. Nghiên cứu từ khóa: Claude đề xuất cụm người xem hay gõ -> gợi ý tìm kiếm YouTube (autocomplete, chứng minh có người
   tìm thật) -> 3 từ khóa ứng viên được tìm thử để xem đối thủ (tiêu đề, lượt xem, có bao nhiêu video khớp đúng cụm).
2. Claude chọn từ khóa chính (ưu tiên cụm có trong gợi ý, cạnh tranh vừa phải) và viết: 3 tiêu đề (từ khóa ở đầu, không
   giật tít, đúng nội dung), 2 dòng đầu mô tả (hiện trong kết quả tìm kiếm), tags (<= 500 ký tự), 3-5 hashtag, tên danh
   sách phát theo trụ cột nội dung.
3. Chấm điểm SEO (audit) cho metadata cuối cùng: độ dài tiêu đề, từ khóa trong tiêu đề/đầu mô tả, chương, hashtag, tags,
   phụ đề, thumbnail, danh sách phát. Hiện ở tab Duyệt.

Kết quả: seo.json (bước meta dùng). Khi đăng: tags, ngôn ngữ, phụ đề .srt (captions) và danh sách phát được gửi kèm.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

SEEDS_PROMPT = """Video YouTube tiếng {lang_name} "{title}" ({fmt}). Tóm tắt nội dung:
{summary}

Liệt kê 6 cụm từ khóa NGẮN (2-5 từ, viết thường, tiếng {lang_name}) mà khán giả mục tiêu ({audience}) thật sự gõ vào ô tìm
kiếm YouTube khi cần đúng nội dung này. Ưu tiên cụm cụ thể (vd "chống trượt nhà tắm cho người già") hơn cụm chung chung.
Chỉ trả JSON: {{"seeds": ["..."]}}"""

WRITE_PROMPT = """Bạn là chuyên gia SEO YouTube có đạo đức cho kênh "{channel}" ({audience}). Video ({fmt}, ngôn ngữ {lang_name}):
Tiêu đề hiện tại: "{title}"
Nội dung (đã kiểm chứng):
{summary}

DỮ LIỆU TÌM KIẾM THẬT
- Gợi ý tìm kiếm YouTube (autocomplete, có người tìm thật): {suggestions}
- Đối thủ cho các từ khóa ứng viên (tiêu đề | lượt xem | Shorts?): {competition}
{lessons}
Yêu cầu:
1) "primary_keyword": chọn 1 cụm từ khóa chính bao quát CHỦ ĐỀ CỦA CẢ VIDEO (không chọn cụm chỉ khớp một phần/một
   chương, vì tiêu đề hứa điều video không nói chủ yếu sẽ làm người xem bỏ đi), ƯU TIÊN cụm có trong gợi ý tìm kiếm, khớp đúng nội dung, cạnh tranh vừa
   phải (ít video khớp đúng cụm, hoặc video đầu không quá áp đảo). "secondary_keywords": 3-6 cụm phụ (từ gợi ý nếu được).
2) "titles": 3 tiêu đề khác kiểu, mỗi cái 40-70 ký tự, có từ khóa chính trong 40 ký tự đầu, hứa hẹn ĐÚNG giá trị video
   (không giật tít, không viết hoa toàn bộ, tối đa 1 dấu !, không hứa chữa khỏi bệnh). Tiêu đề 1 là tốt nhất.
3) "description_intro": 2 câu (tổng <= 200 ký tự) mở đầu mô tả: chứa từ khóa chính tự nhiên + lợi ích cụ thể.
4) "tags": 10-18 tag (từ khóa chính, phụ, biến thể không dấu nếu tiếng Việt, tên kênh), tổng <= 450 ký tự.
5) "hashtags": 3-5 hashtag NGẮN (<= 24 ký tự, #khongdau, không trùng lặp), cái đầu là quan trọng nhất.
6) "playlist": tên danh sách phát theo trụ cột nội dung (2-6 từ), dùng chung cho các video cùng nhóm.
   Danh sách đã có của kênh: {playlists}. Nếu video hợp với một danh sách trong đó thì dùng ĐÚNG tên đó, chỉ đặt tên mới
   khi là trụ cột nội dung khác hẳn.
7) "why": 1-2 câu giải thích chọn từ khóa (dựa trên dữ liệu trên).
Không nhồi từ khóa, không dùng tên kênh/thương hiệu khác. Chỉ trả JSON với đúng các khóa trên."""


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").replace("đ", "d").replace("Đ", "D"))
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn").lower()).strip()


def _summary(script: dict, limit: int = 2500) -> str:
    rows, n = [], 0
    for sc in script.get("scenes", []):
        t = (f"[{sc['chapter']}] " if sc.get("chapter") else "") + sc["text"]
        rows.append(t[:220])
        n += len(rows[-1])
        if n > limit:
            break
    return "\n".join(rows)


def research(script: dict, cat: dict | None, *, log, ask_claude) -> dict:
    from niche import suggest, yt_search

    lang = script.get("lang", "vi")
    lang_name = {"vi": "Việt", "en": "Anh"}.get(lang, lang)
    fmt = "video dài 16:9" if script.get("format") == "long" else "Shorts dọc"
    audience = ((cat or {}).get("desc") or "khán giả phổ thông")[:200]
    res = ask_claude(SEEDS_PROMPT.format(lang_name=lang_name, title=script.get("title", ""), fmt=fmt,
                                         summary=_summary(script, 1200), audience=audience), timeout=300)
    seeds = [s.strip().lower() for s in res.get("seeds", []) if s.strip()][:6]
    sugg: list[str] = []
    real: list[str] = []  # cụm do YouTube gợi ý (có người tìm thật), khác với cụm Claude tự nghĩ
    for s in seeds:
        got = [x.strip().lower() for x in suggest(s, lang) if x.strip()]
        for x in [s] + got:
            if x not in sugg:
                sugg.append(x)
            if x in got and x not in real:
                real.append(x)
    # bỏ gợi ý lạc đề (autocomplete trả cả "sổ đỏ", "phong thủy"...): giữ cụm có >= 2 từ trùng nội dung video
    vocab = set(norm(script.get("title", "") + " " + _summary(script, 4000) + " " + " ".join(seeds)).split())
    stop = {"cho", "va", "cua", "trong", "nhu", "the", "nao", "cach", "nhung", "khi", "de", "co", "la", "mot", "o"}
    def rel(k: str) -> int:
        return len({w for w in norm(k).split() if w not in stop} & vocab)
    real = [k for k in real if rel(k) >= 2]
    sugg = [k for k in sugg if k in seeds or rel(k) >= 2]
    # tìm thử 3 ứng viên: liên quan nhất, dài vừa (3-6 từ)
    log(f"  {len(seeds)} cụm hạt giống -> {len(sugg)} cụm liên quan ({len(real)} có trong gợi ý tìm kiếm)")
    cands: list[str] = []  # 3 cụm khác nhau (không lấy 3 biến thể của cùng một cụm)
    for k in sorted(real or sugg, key=lambda k: (-rel(k), not 3 <= len(k.split()) <= 6)):
        w = set(norm(k).split())
        if all(len(w & set(norm(c).split())) / max(1, len(w)) < 0.6 for c in cands):
            cands.append(k)
        if len(cands) == 3:
            break
    comp = {}
    for kw in cands:
        vids = yt_search(kw, 8)
        exact = sum(1 for v in vids if norm(kw) in norm(v["title"]))
        comp[kw] = {"exact_title_matches": exact,
                    "top": [f"{v['title'][:70]} | {v.get('views') or '?'} | {'S' if v.get('shorts') else 'V'}"
                            for v in vids[:5]]}
    return {"seeds": seeds, "suggestions": sugg[:40], "suggested_real": real[:40], "competition": comp}


def known_playlists(job: Path, cat: dict | None) -> list[str]:
    """Tên danh sách phát đã dùng trong chủ đề này (trên kênh + các video khác) để không đặt tên trùng ý."""
    names = list((cat or {}).get("playlists") or {})
    for f in job.parent.glob("*/seo.json"):
        if f.parent == job:
            continue
        try:
            jj = json.loads((f.parent / "job.json").read_text(encoding="utf-8")) if (f.parent / "job.json").exists() else {}
            if cat and jj.get("category") != cat.get("id"):
                continue
            n = json.loads(f.read_text(encoding="utf-8")).get("playlist")
        except Exception:  # noqa: BLE001
            continue
        if n and n not in names:
            names.append(n)
    return names


def optimize(job: Path, cat: dict | None, *, log, ask_claude, lessons: str = "") -> dict:
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    sf = job / "seo.json"
    old = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}
    if old.get("titles") and old.get("for_title") == script.get("title"):
        log("  đã có SEO cho tiêu đề này (xóa seo.json để làm lại)")
        return old
    log("Nghiên cứu từ khóa (gợi ý tìm kiếm + đối thủ trên YouTube)...")
    data = research(script, cat, log=log, ask_claude=ask_claude)
    lang = script.get("lang", "vi")
    res = ask_claude(WRITE_PROMPT.format(
        channel=(cat or {}).get("name", "của tôi"), audience=((cat or {}).get("desc") or "")[:200],
        fmt="video dài" if script.get("format") == "long" else "Shorts", lang_name={"vi": "Việt", "en": "Anh"}.get(lang, lang),
        title=script.get("title", ""), summary=_summary(script),
        suggestions="; ".join(data["suggested_real"] or data["suggestions"]) or "(không lấy được)",
        competition=json.dumps(data["competition"], ensure_ascii=False),
        lessons=("\n" + lessons + "\n") if lessons else "",
        playlists="; ".join(f'"{n}"' for n in known_playlists(job, cat)) or "(chưa có)"), timeout=600)
    titles = [re.sub(r"\s+", " ", t).strip()[:100] for t in res.get("titles", []) if t and t.strip()]
    tags, total = [], 0
    for t in [res.get("primary_keyword", "")] + list(res.get("tags", [])):
        t = re.sub(r"[<>#,]", "", str(t)).strip()
        if t and norm(t) not in [norm(x) for x in tags] and total + len(t) + 1 <= 480:
            tags.append(t)
            total += len(t) + 1
    hashtags = []
    for h in res.get("hashtags", []):
        h = "#" + re.sub(r"[^\w]", "", norm(str(h)).replace(" ", ""))
        if 2 < len(h) <= 25 and h not in hashtags:
            hashtags.append(h)
    playlist = str(res.get("playlist", "")).strip()[:60]
    jj = json.loads((job / "job.json").read_text(encoding="utf-8")) if (job / "job.json").exists() else {}
    if jj.get("parent"):  # Short cắt từ video dài: cùng danh sách phát với video gốc
        pf = job.parent / jj["parent"] / "seo.json"
        if pf.exists():
            playlist = json.loads(pf.read_text(encoding="utf-8")).get("playlist") or playlist
    if (jj.get("plan") or {}).get("series"):  # video thuộc series trong lịch nội dung: danh sách phát = tên series
        playlist = jj["plan"]["series"][:60]
    out = {"for_title": script.get("title"), "primary_keyword": str(res.get("primary_keyword", "")).strip(),
           "secondary_keywords": res.get("secondary_keywords", []), "titles": titles[:3],
           "description_intro": str(res.get("description_intro", "")).strip()[:300], "tags": tags,
           "hashtags": hashtags[:5], "playlist": playlist,
           "why": res.get("why", ""), "research": data}
    sf.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"  từ khóa chính: \"{out['primary_keyword']}\" | tiêu đề: {out['titles'][0] if out['titles'] else '-'}")
    return out


def audit(meta: dict, job: Path) -> dict:
    """Chấm điểm SEO metadata cuối cùng. Trả {"score": 0-100, "checks": [(ok, tên, chi tiết)]}."""
    seo = json.loads((job / "seo.json").read_text(encoding="utf-8")) if (job / "seo.json").exists() else {}
    kw = norm(seo.get("primary_keyword", ""))
    title, desc = meta.get("title", ""), meta.get("description", "")
    long = meta.get("format") == "long"
    tags = meta.get("tags", [])
    hs = meta.get("hashtags", [])
    letters = [c for c in title if c.isalpha()]
    caps = sum(c.isupper() for c in letters) / max(1, len(letters))
    checks = [
        (bool(kw), "Có từ khóa chính", seo.get("primary_keyword") or "chưa chạy bước SEO"),
        (30 <= len(title) <= 70, "Tiêu đề 30-70 ký tự", f"{len(title)} ký tự"),
        (bool(kw) and kw in norm(title), "Từ khóa chính trong tiêu đề",
         "ở 40 ký tự đầu" if kw and kw in norm(title[:45]) else "nên đưa lên đầu"),
        (bool(kw) and kw in norm(desc[:200]), "Từ khóa trong 2 dòng đầu mô tả", "hiện ở kết quả tìm kiếm"),
        (len(desc) >= 250, "Mô tả đủ dài (>= 250 ký tự)", f"{len(desc)} ký tự"),
        (caps < 0.3 and title.count("!") <= 1, "Tiêu đề không giật tít (viết hoa, dấu !)", ""),
        (1 <= len(hs) <= 5, "1-5 hashtag", f"{len(hs)} hashtag"),
        (5 <= len(tags) <= 20 and sum(len(t) + 1 for t in tags) <= 500, "Tags 5-20, tổng <= 500 ký tự",
         f"{len(tags)} tag"),
        ((job / "subtitles.srt").exists(), "Có phụ đề .srt (tải lên làm captions)", ""),
    ]
    if long:
        checks += [("00:00" in desc, "Mô tả có chương (00:00 ...)", ""),
                   (bool(meta.get("thumbnail")), "Có thumbnail riêng", "")]
    checks.append((bool(meta.get("playlist")), "Gán danh sách phát", meta.get("playlist", "")))
    score = round(100 * sum(1 for c in checks if c[0]) / len(checks))
    return {"score": score, "checks": checks}


def audit_md(meta: dict, job: Path) -> str:
    a = audit(meta, job)
    rows = [f"{'✅' if ok else '⚠️'} {name}" + (f" ({d})" if d else "") for ok, name, d in a["checks"]]
    return f"**Điểm SEO: {a['score']}/100**\n\n" + "\n\n".join(rows)
