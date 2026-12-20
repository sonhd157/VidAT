"""Cụm bài SEO cho website riêng (tab Website): kéo người đọc từ Google về website và về video của kênh.

Một CỤM = 1 bài trụ cột (tổng quan) + 6-10 bài vệ tinh (mỗi bài trả lời trọn một câu hỏi người ta tìm), liên kết nội bộ
qua lại, nhúng video YouTube đã đăng của kênh, dữ liệu có cấu trúc JSON-LD (Article, VideoObject, FAQPage).

  plan   : gợi ý tìm kiếm Google + YouTube cho chủ đề -> Claude chia cụm, gắn video đã đăng phù hợp
  write  : mỗi bài một lần gọi Claude. Nhóm cần kiểm chứng chặt (content_groups.json): Claude tìm và mở trang chính thức
           (WebSearch/WebFetch), tool tự mở lại từng link, link chết bị loại.
  publish: tạo NHÁP từng bài qua MCP (website.py) -> có URL thật -> lượt 2 thay [[id|chữ neo]] bằng link nội bộ thật.
           Không tự xuất bản, không xóa bài; đăng lại thì cập nhật bài cũ.
Dữ liệu: topics/<id>/seo-site/<cụm>/cluster.json, <bài>.json, <bài>.html (mở hoặc đăng tay được). Không lên git.

  python seo_site.py plan <id chủ đề> "chủ đề cụm" [--n 8]
  python seo_site.py write <id chủ đề> <cụm> [--only <bài>] [--force]
  python seo_site.py publish <id chủ đề> <cụm> [--dry-run]
  python seo_site.py show <id chủ đề> [<cụm>]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import topics as T
from storage import JOBS

SAFE = r"<(?!/?(h2|h3|p|ul|ol|li|strong|em|table|thead|tbody|tr|th|td|blockquote)\b)[^>]*>"
LINK = re.compile(r"\[\[([a-z0-9-]+)\|([^\]]+)\]\]")
VID = re.compile(r"\[\[video:([^\]]+)\]\]")


def root(tid: str) -> Path:
    return T.ASSETS / tid / "seo-site"


def _j(f: Path) -> dict:
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _w(f: Path, d: dict) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _slug(text: str) -> str:
    import website

    return website._slug(text)


def clusters(tid: str) -> list[dict]:
    d = root(tid)
    out = [_j(f) for f in sorted(d.glob("*/cluster.json"))] if d.exists() else []
    return sorted(out, key=lambda c: c.get("created", ""), reverse=True)


def load(tid: str, cid: str) -> dict:
    c = _j(root(tid) / cid / "cluster.json")
    if not c:
        raise SystemExit(f"Không có cụm bài '{cid}'")
    return c


def save(tid: str, c: dict) -> None:
    _w(root(tid) / c["id"] / "cluster.json", c)


# ---------------------------------------------------------------- dữ liệu đầu vào
def videos(tid: str) -> list[dict]:
    """Video đã tải lên YouTube của kênh (có link để nhúng)."""
    out = []
    for d in sorted(JOBS.iterdir()) if JOBS.exists() else []:
        m = _j(d / "meta.json")
        yt = m.get("youtube") or {}
        if not d.is_dir() or not yt.get("id") or T.job_category(d) != tid:
            continue
        s = _j(d / "script.json")
        out.append({"slug": d.name, "title": m.get("title") or s.get("title", ""), "id": yt["id"],
                    "url": yt.get("url") or f"https://youtu.be/{yt['id']}",
                    "date": yt.get("publish_at") or yt.get("uploaded") or "",
                    "desc": (m.get("description") or s.get("description") or "")[:400],
                    "format": m.get("format") or s.get("format") or "", "keyword": _j(d / "seo.json").get("primary_keyword")})
    return out


def demand(topic: str, lang: str = "vi", n: int = 50) -> list[str]:
    """Cụm từ người ta đang gõ trên Google và YouTube cho chủ đề (gợi ý tìm kiếm công khai)."""
    import niche

    hl = "en" if lang == "en" else "vi"
    w = topic.lower().split()
    wins = [" ".join(w[i:i + k]) for k in (4, 3) for i in range(0, max(1, len(w) - k + 1))]  # chủ đề dài ít khi có gợi ý
    core = " ".join(w[:4])
    qs = list(dict.fromkeys([topic.lower()] + wins + ([f"{core} {x}" for x in ("là gì", "như thế nào", "cách")] if hl == "vi"
                                                     else [f"{x} {core}" for x in ("what is", "how to", "best")])))
    out: list[str] = []
    for q in qs:
        for ds in ("", "yt"):
            for kw in niche.suggest(q, hl, ds):
                kw = kw.strip().lower()
                if kw and kw not in out:
                    out.append(kw)
        if len(out) >= n:
            break
    return out[:n]


# ---------------------------------------------------------------- lập cụm
PLAN = """Bạn là biên tập viên SEO cho website của kênh video "{channel}". Định hướng kênh: {desc}
Lập một CỤM BÀI VIẾT về chủ đề "{topic}" để người đọc tìm thấy qua Google rồi xem tiếp video của kênh:
- 1 bài TRỤ CỘT: tổng quan cả chủ đề, 1800-2500 từ, trả lời câu hỏi rộng nhất.
- {n} bài VỆ TINH: mỗi bài trả lời trọn MỘT câu hỏi cụ thể người ta tìm, 900-1400 từ.

CỤM TỪ NGƯỜI TA ĐANG TÌM (gợi ý tìm kiếm Google và YouTube lấy hôm nay; bỏ cụm lạc đề, cụm tên thương hiệu/sản phẩm cụ thể):
{demand}

VIDEO ĐÃ ĐĂNG CỦA KÊNH (gắn vào bài liên quan nhất qua "videos" = slug; mỗi video tối đa 2 bài; không hợp thì bỏ):
{videos}

BÀI ĐÃ CÓ TRONG CÁC CỤM KHÁC (không viết trùng):
{existing}

YÊU CẦU:
- Mỗi bài một từ khóa chính KHÁC nhau (chép đúng cụm trong danh sách nếu có), ý định tìm kiếm: "info" (tìm hiểu),
  "howto" (hướng dẫn), "compare" (so sánh/chọn). Tiêu đề tự nhiên, không giật tít, không hứa hẹn quá mức.
- "outline": 4-7 tiêu đề mục (H2). "faq": 3-5 câu hỏi người ta thật sự hỏi quanh từ khóa đó.
- "links": id các bài khác trong cụm nên liên kết tới: bài vệ tinh luôn có id bài trụ cột + 1-2 vệ tinh gần nghĩa.
- "id": chữ thường không dấu nối bằng gạch ngang, ngắn (vd "canxi-cho-nguoi-gia").
{rules}
Chỉ trả JSON: {{"name": "tên cụm ngắn", "pillar": {{"id": "...", "title": "...", "keyword": "...", "intent": "info",
"outline": ["..."], "faq": ["..."], "links": [], "videos": []}}, "articles": [{{"id": "...", "title": "...",
"keyword": "...", "intent": "howto", "outline": ["..."], "faq": ["..."], "links": ["..."], "videos": ["..."]}}],
"notes": "nhận xét ngắn: vì sao chia như vậy, bài nào nên viết trước"}}"""


def plan(tid: str, topic: str, n: int = 8, log=print) -> dict:
    import analyzer
    import groups

    cat = T.require(tid)
    lang = cat.get("lang", "vi")
    log(f"Lấy gợi ý tìm kiếm Google + YouTube cho '{topic}'...")
    kws = demand(topic, lang)
    vids = videos(tid)
    old = [a for c in clusters(tid) for a in [c["pillar"], *c["articles"]]]
    log(f"  {len(kws)} cụm từ, {len(vids)} video đã đăng; Claude chia cụm bài (1-3 phút)...")
    res = analyzer.ask_claude(PLAN.format(
        channel=cat.get("channel") or cat["name"], desc=(cat.get("desc") or cat["name"])[:600], topic=topic, n=n,
        demand="\n".join(f"- {k}" for k in kws) or "(không lấy được gợi ý: dựa vào hiểu biết về chủ đề)",
        videos="\n".join(f"- {v['slug']}: {v['title']}" for v in vids) or "(kênh chưa có video đã đăng)",
        existing="\n".join(f"- {a['title']}" for a in old) or "(chưa có)",
        rules=groups.block(cat, "script")), timeout=900)
    known = {v["slug"] for v in vids}
    ids: set[str] = set()

    def clean(a: dict, kind: str) -> dict | None:
        title = re.sub(r"\s+", " ", str(a.get("title", ""))).strip()[:150]
        if not title:
            return None
        aid = _slug(str(a.get("id") or title))[:60]
        while aid in ids:
            aid += "-2"
        ids.add(aid)
        return {"id": aid, "kind": kind, "title": title, "keyword": str(a.get("keyword") or "").strip()[:80],
                "intent": str(a.get("intent") or "info")[:10], "outline": [str(x)[:120] for x in a.get("outline", [])][:8],
                "faq": [str(x)[:160] for x in a.get("faq", [])][:6], "links": [_slug(str(x)) for x in a.get("links", [])],
                "videos": [x for x in a.get("videos", []) if x in known][:2], "status": "planned"}

    pillar = clean(res.get("pillar") or {}, "pillar")
    if not pillar:
        raise RuntimeError("Claude không trả bài trụ cột")
    arts = [x for x in (clean(a, "support") for a in res.get("articles", [])) if x][:12]
    for a in arts:  # vệ tinh luôn trỏ về trụ cột; chỉ giữ link tới bài có trong cụm
        a["links"] = [pillar["id"]] + [x for x in a["links"] if x in ids and x not in (a["id"], pillar["id"])][:3]
    pillar["links"] = [a["id"] for a in arts]
    cid = _slug(str(res.get("name") or topic))[:50]
    while (root(tid) / cid).exists():
        cid += "-2"
    c = {"id": cid, "name": str(res.get("name") or topic)[:80], "topic": topic, "category": tid, "lang": lang,
         "created": datetime.now().isoformat(timespec="seconds"), "demand": kws, "notes": str(res.get("notes", ""))[:600],
         "pillar": pillar, "articles": arts}
    save(tid, c)
    log(f"  cụm '{c['name']}' ({cid}): 1 trụ cột + {len(arts)} vệ tinh")
    return c


# ---------------------------------------------------------------- viết bài
WRITE = """Viết bài cho website của kênh video "{channel}" (định hướng: {desc}). Ngôn ngữ: {lang_name}.
Bài {kind}: "{title}". Từ khóa chính: "{keyword}" (có trong tiêu đề SEO, đoạn mở đầu, 1-2 tiêu đề mục; tự nhiên, không
nhồi). Ý định người tìm: {intent}. Độ dài: {words} từ.
Dàn ý gợi ý (được chỉnh cho mạch lạc):
{outline}
Câu hỏi thường gặp cần trả lời: {faq}

LIÊN KẾT NỘI BỘ: bài thuộc cụm "{cluster}". Chèn 2-6 liên kết TRONG CÂU bằng cú pháp [[id|chữ neo tự nhiên]] tới các bài:
{links}
{video_note}
{verify}
{rules}
Viết như một biên tập viên có hiểu biết: mở đầu trả lời ngay câu hỏi chính, ví dụ cụ thể, bước làm rõ ràng, không lan man,
không dùng câu sáo rỗng. Không bịa số liệu, nghiên cứu, tên chuyên gia, trích dẫn. Không chèn link ngoài vào thân bài
(nguồn ghi riêng ở "sources").
"html" chỉ dùng thẻ h2, h3, p, ul, ol, li, strong, em, table/tr/th/td, blockquote; không có h1, không có tiêu đề bài.
Không viết mục câu hỏi thường gặp trong "html" (tool tự dựng từ "faq").
Chỉ trả JSON: {{"seo_title": "<= 60 ký tự", "seo_description": "<= 155 ký tự", "excerpt": "1-2 câu", "html": "...",
"faq": [{{"q": "...", "a": "2-4 câu"}}], "tags": ["..."], "sources": [{{"name": "...", "url": "https://..."}}]}}"""

VERIFY = {
    "strict": "KIỂM CHỨNG CHẶT: dùng WebSearch và WebFetch tìm TRANG CHÍNH THỨC ({prefer}); mỗi lời khuyên/số liệu quan "
              "trọng phải khớp trang đã mở. \"sources\": chỉ URL bạn đã thực sự mở được bằng WebFetch (3-6 nguồn). Điều "
              "chưa kiểm chứng được thì không viết.",
    "basic": "Không bịa số liệu. \"sources\": chỉ ghi nguồn khi chắc chắn URL tồn tại, không chắc thì để [].",
    "none": "Nội dung sáng tạo/giải trí: \"sources\" để [] trừ khi có nguồn thật.",
}


def _all(c: dict) -> list[dict]:
    return [c["pillar"], *c["articles"]]


def write(tid: str, cid: str, only: str | None = None, force: bool = False, log=print) -> dict:
    import analyzer
    import groups
    import i18n
    import sources

    cat = T.require(tid)
    c = load(tid, cid)
    d = root(tid) / cid
    lv = groups.verify(cat)
    prefer = "; ".join(g.get("sources_hint", "") for g in groups.groups_of(cat) if g.get("sources_hint")) or "trang chính thức"
    vids = {v["slug"]: v for v in videos(tid)}
    titles = {a["id"]: a["title"] for a in _all(c)}
    todo = [a for a in _all(c) if (only is None or a["id"] == only) and (force or a["status"] == "planned")]
    for k, a in enumerate(todo, 1):
        log(f"[{k}/{len(todo)}] Viết '{a['title']}'" + (" (tìm nguồn chính thức, 2-6 phút)" if lv == "strict" else " (1-3 phút)"))
        vs = [vids[s] for s in a.get("videos", []) if s in vids]
        prompt = WRITE.format(
            channel=cat.get("channel") or cat["name"], desc=(cat.get("desc") or "")[:400],
            lang_name=i18n.LANG_NAME.get(c.get("lang", "vi"), "tiếng Việt"),
            kind="TRỤ CỘT (tổng quan cả chủ đề)" if a["kind"] == "pillar" else "VỆ TINH (trả lời trọn một câu hỏi)",
            title=a["title"], keyword=a["keyword"] or a["title"], intent={"info": "tìm hiểu", "howto": "làm theo hướng dẫn",
                                                                           "compare": "so sánh để chọn"}.get(a["intent"], a["intent"]),
            words="1800-2500" if a["kind"] == "pillar" else "900-1400",
            outline="\n".join(f"- {x}" for x in a["outline"]) or "(tự lập)", faq="; ".join(a["faq"]) or "(tự chọn 3-4 câu)",
            cluster=c["name"], links="\n".join(f"- {x}: {titles[x]}" for x in a["links"] if x in titles) or "(không có)",
            video_note=("VIDEO CỦA KÊNH sẽ được nhúng vào bài: đặt dấu [[video:SLUG]] trên một dòng riêng ở chỗ hợp nhất "
                        "(thường sau đoạn mở đầu), kèm một câu giới thiệu tự nhiên ngay trước:\n"
                        + "\n".join(f"- {v['slug']}: {v['title']}" for v in vs)) if vs else "",
            verify=VERIFY[lv].format(prefer=prefer), rules=groups.block(cat, "script"))
        try:
            res = sources._ask(prompt, d, timeout=1500) if lv == "strict" else analyzer.ask_claude(prompt, timeout=900)
        except Exception as e:  # noqa: BLE001
            log(f"  lỗi ({str(e)[:160]}); bỏ qua bài này, chạy lại sau")
            continue
        srcs = []
        for s in res.get("sources", []):
            u = str(s.get("url") or "")
            if u.startswith("http") and sources.url_alive(u) is not False and u not in [x["url"] for x in srcs]:
                srcs.append({"name": str(s.get("name") or u)[:120], "url": u})
        body = re.sub(SAFE, "", str(res.get("html", "")))
        art = {"id": a["id"], "title": a["title"], "seo_title": str(res.get("seo_title") or a["title"])[:70],
               "seo_description": str(res.get("seo_description") or "")[:170], "excerpt": str(res.get("excerpt") or "")[:300],
               "html": body, "faq": [{"q": str(x.get("q", ""))[:200], "a": str(x.get("a", ""))[:800]}
                                     for x in res.get("faq", []) if x.get("q") and x.get("a")][:6],
               "tags": [str(x)[:40] for x in res.get("tags", [])][:10], "sources": srcs,
               "dropped_sources": len(res.get("sources", [])) - len(srcs), "written": datetime.now().isoformat(timespec="seconds")}
        _w(d / f"{a['id']}.json", art)
        a["status"] = "written"
        a["words"] = len(re.sub(r"<[^>]+>", " ", body).split())
        save(tid, c)
        log(f"  {a['words']} từ, {len(art['faq'])} câu hỏi, {len(srcs)} nguồn có link thật"
            + (f" ({art['dropped_sources']} link chết bị loại)" if art["dropped_sources"] else ""))
    export(tid, cid)
    return c


# ---------------------------------------------------------------- dựng bài hoàn chỉnh
def _embed(v: dict) -> str:
    return (f'<figure class="video"><iframe src="https://www.youtube-nocookie.com/embed/{html.escape(v["id"])}" '
            f'title="{html.escape(v["title"])}" width="560" height="315" loading="lazy" allowfullscreen '
            f'allow="accelerometer; encrypted-media; gyroscope; picture-in-picture"></iframe>'
            f'<figcaption><a href="{html.escape(v["url"])}">{html.escape(v["title"])}</a></figcaption></figure>')


def video_ld(v: dict, channel: str = "") -> dict:
    ld = {"@context": "https://schema.org", "@type": "VideoObject", "name": v["title"][:100],
          "description": (v.get("desc") or v["title"])[:300],
          "thumbnailUrl": [f"https://i.ytimg.com/vi/{v['id']}/hqdefault.jpg"],
          "embedUrl": f"https://www.youtube.com/embed/{v['id']}", "url": v["url"]}
    if v.get("date"):
        ld["uploadDate"] = v["date"] if "+" in v["date"] or v["date"].endswith("Z") else v["date"] + "+07:00"
    if channel:
        ld["publisher"] = {"@type": "Organization", "name": channel}
    return ld


def render(tid: str, c: dict, a: dict, urls: dict[str, str] | None = None) -> dict:
    """Bài hoàn chỉnh để đăng: liên kết nội bộ (URL thật nếu đã có), video nhúng, FAQ, nguồn, nhãn AI, JSON-LD."""
    import groups
    from i18n import t as tr

    cat = T.require(tid)
    lg = c.get("lang", "vi")
    art = _j(root(tid) / c["id"] / f"{a['id']}.json")
    urls = urls or {}
    titles = {x["id"]: x["title"] for x in _all(c)}
    vids = {v["slug"]: v for v in videos(tid)}
    e = html.escape
    body = art["html"]
    linked = set(m.group(1) for m in LINK.finditer(body))
    if a["kind"] == "support" and c["pillar"]["id"] not in linked:
        body += f'\n<p>{"Xem tổng quan" if lg == "vi" else "Overview"}: [[{c["pillar"]["id"]}|{c["pillar"]["title"]}]]</p>'
    if a["kind"] == "pillar":
        miss = [x for x in a["links"] if x not in linked and x in titles]
        if miss:
            body += (f'\n<h2>{"Đọc thêm trong chủ đề này" if lg == "vi" else "More in this topic"}</h2>\n<ul>'
                     + "".join(f"<li>[[{x}|{titles[x]}]]</li>" for x in miss) + "</ul>")
    body = LINK.sub(lambda m: f'<a href="{e(urls[m.group(1)])}">{m.group(2)}</a>' if urls.get(m.group(1)) else m.group(2), body)
    used = []

    def vid(m):
        v = vids.get(m.group(1).strip())
        if not v or v["slug"] in used:
            return ""
        used.append(v["slug"])
        return _embed(v)

    body = VID.sub(vid, body)
    body = re.sub(r"<p>\s*</p>", "", body)
    rest = [vids[s] for s in a.get("videos", []) if s in vids and s not in used]
    if rest:  # Claude không đặt chỗ: nhúng sau đoạn mở đầu
        block = "\n".join(_embed(v) for v in rest)
        i = body.find("<h2")
        body = (body[:i] + block + "\n" + body[i:]) if i > 0 else (block + "\n" + body)
        used += [v["slug"] for v in rest]
    if art["faq"]:
        body += f'\n<h2>{"Câu hỏi thường gặp" if lg == "vi" else "FAQ"}</h2>\n' + "\n".join(
            f"<h3>{e(f['q'])}</h3>\n<p>{e(f['a'])}</p>" for f in art["faq"])
    if art["sources"]:
        body += f"\n<h2>{e(tr(lg, 'sources').rstrip(':'))}</h2>\n<ul>" + "".join(
            f'<li><a href="{e(s["url"])}" rel="nofollow noopener">{e(s["name"])}</a></li>' for s in art["sources"]) + "</ul>"
    must = groups.disclaimer(cat, lg)
    if must:
        body += f"\n<p><em>{e(must)}</em></p>"
    body += f"\n<p><small>{e('Bài viết được soạn với sự hỗ trợ của AI.' if lg == 'vi' else 'Written with AI assistance.')}</small></p>"
    channel = cat.get("channel") or cat["name"]
    ld = [{"@context": "https://schema.org", "@type": "Article", "headline": art["seo_title"][:110],
           "description": art["seo_description"], "inLanguage": lg, "keywords": a.get("keyword") or "",
           "author": {"@type": "Organization", "name": channel}}]
    if urls.get(a["id"]):
        ld[0]["mainEntityOfPage"] = urls[a["id"]]
    ld += [video_ld(vids[s], channel) for s in used]
    if art["faq"]:
        ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": f["q"], "acceptedAnswer": {"@type": "Answer", "text": f["a"]}} for f in art["faq"]]})
    first = vids[used[0]] if used else None
    return {"title": a["title"], "slug": a["id"], "content": body, "content_format": "html", "excerpt": art["excerpt"],
            "tags": art["tags"], "seo": {"title": art["seo_title"], "description": art["seo_description"],
                                         "keywords": [k for k in [a.get("keyword")] if k]},
            "video": {"youtube_url": first["url"] if first else None, "facebook_url": None}, "jsonld": ld,
            "status": "draft", "source": {"tool": "VidAT", "cluster": c["id"], "article": a["id"], "ai_assisted": True}}


def export(tid: str, cid: str) -> Path:
    c = load(tid, cid)
    d = root(tid) / cid
    urls = {a["id"]: (a.get("website") or {}).get("url") or f"{a['id']}.html" for a in _all(c) if a["status"] != "planned"}
    for a in _all(c):
        if a["status"] == "planned":
            continue
        p = render(tid, c, a, urls)
        ld = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in p["jsonld"])
        (d / f"{a['id']}.html").write_text(
            f"<!doctype html><html lang=\"{c.get('lang', 'vi')}\"><meta charset=\"utf-8\"><title>{html.escape(p['seo']['title'])}"
            f"</title><meta name=\"description\" content=\"{html.escape(p['seo']['description'])}\">{ld}<body>"
            f"<h1>{html.escape(p['title'])}</h1>\n{p['content']}</body></html>", encoding="utf-8")
    return d


# ---------------------------------------------------------------- đăng nháp
def publish(tid: str, cid: str, dry_run: bool = False, log=print) -> dict:
    import website

    c = load(tid, cid)
    ready = [a for a in _all(c) if a["status"] != "planned"]
    if not ready:
        raise SystemExit("Chưa có bài nào viết xong (bấm Viết bài trước).")
    cfg = website.load_cfg(tid)
    for a in ready:
        old = (a.get("website") or {}).get("site")
        if old and cfg.get("url") and old != cfg["url"]:
            raise RuntimeError(f"Bài '{a['title']}' đã gửi lên website khác ({old}); không đăng sang website khác.")
    if dry_run:
        for a in ready:
            p = render(tid, c, a)
            log(f"- {a['title']}: {len(p['content'])} ký tự, {len(p['jsonld'])} khối JSON-LD "
                f"({', '.join(x['@type'] for x in p['jsonld'])}), {len(LINK.findall(_j(root(tid) / cid / (a['id'] + '.json'))['html']))} liên kết nội bộ")
        log(f"(thử khô) -> {cfg.get('url') or '(kênh chưa khai báo website)'}; không gửi gì")
        return c
    cl, cfg = website.client(tid)
    log(f"Gửi {len(ready)} bài nháp lên {cfg['url']} (chuyên mục {cfg.get('category') or 'mặc định'})")

    import hashlib

    def digest(p: dict) -> str:
        return hashlib.sha1(json.dumps(p, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]

    locked: set[str] = set()
    for a in ready:  # bài bạn đã xuất bản (hoặc đã xóa) trên website: không tự sửa / tạo lại nháp
        w = a.get("website") or {}
        if w.get("id"):
            st = website.live_status(cl, w["id"])
            if st not in (None, "draft", "unknown"):
                locked.add(a["id"])
                w["status"] = st
            elif st is None:
                a["website"] = {}

    def send(a: dict, urls: dict) -> str:
        """Gửi bài nếu nội dung khác lần gửi trước. Trả 'tạo' / 'cập nhật' / '' (không đổi)."""
        if a["id"] in locked:
            return ""
        post = {**render(tid, c, a, urls), "category": cfg.get("category") or None}
        w = a.get("website") or {}
        h = digest(post)
        if w.get("id") and w.get("hash") == h:
            return ""
        if w.get("id"):
            r = cl.call("update_post", {"id": w["id"], **{k: v for k, v in post.items() if k != "status"}})
        else:
            r = cl.call("create_post", post)
        a["website"] = {"id": str(r.get("id") or w.get("id")), "url": r.get("url") or w.get("url"),
                        "status": r.get("status", "draft"), "site": cfg["url"], "hash": h,
                        "updated": datetime.now().isoformat(timespec="seconds")}
        a["status"] = "sent"
        save(tid, c)
        return "cập nhật" if w.get("id") else "tạo"

    urls = {a["id"]: (a.get("website") or {}).get("url") for a in ready}
    for a in ready:
        how = send(a, urls)
        urls[a["id"]] = (a.get("website") or {}).get("url")
        if how:
            log(f"  {how} nháp: {a['title']} -> {a['website']['url']}")
        elif a["id"] in locked:
            log(f"  giữ nguyên (bạn đã xuất bản): {a['title']}")
    # lượt 2: bài gửi trước chưa biết URL của bài gửi sau -> gửi lại bài nào có liên kết nội bộ thay đổi
    again = [a for a in ready if send(a, urls)]
    log(f"  cập nhật liên kết nội bộ cho {len(again)} bài")
    if locked:
        log(f"  {len(locked)} bài đã xuất bản không được tự sửa; liên kết tới bài mới thêm bằng tay nếu cần")
    export(tid, cid)
    log("✅ Xong. Bài ở dạng NHÁP: duyệt và xuất bản trên website. Sau khi xuất bản, kiểm tra dữ liệu có cấu trúc bằng "
        "Rich Results Test của Google.")
    return c


# ---------------------------------------------------------------- hiển thị
def to_md(c: dict) -> str:
    st = {"planned": "chưa viết", "written": "đã viết", "sent": "đã gửi nháp"}
    lines = [f"### Cụm: {c['name']} (`{c['id']}`)", f"Chủ đề: {c['topic']} · lập {c['created'][:16].replace('T', ' ')}", ""]
    if c.get("notes"):
        lines += [f"> {c['notes']}", ""]
    lines += ["| Bài | Từ khóa | Video nhúng | Trạng thái |", "|---|---|---|---|"]
    for a in _all(c):
        w = a.get("website") or {}
        stt = st.get(a["status"], a["status"]) + (f" ([xem]({w['url']}))" if w.get("url") else "")
        stt += f", {a['words']} từ" if a.get("words") else ""
        lines.append(f"| {'**TRỤ CỘT** ' if a['kind'] == 'pillar' else ''}{a['title']} | {a['keyword']} | "
                     f"{', '.join(a.get('videos', [])) or '-'} | {stt} |")
    return "\n".join(lines)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Cụm bài SEO cho website riêng")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("category")
    p.add_argument("topic")
    p.add_argument("--n", type=int, default=8)
    w = sub.add_parser("write")
    w.add_argument("category")
    w.add_argument("cluster")
    w.add_argument("--only")
    w.add_argument("--force", action="store_true")
    u = sub.add_parser("publish")
    u.add_argument("category")
    u.add_argument("cluster")
    u.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("show")
    s.add_argument("category")
    s.add_argument("cluster", nargs="?")
    a = ap.parse_args()
    try:
        if a.cmd == "plan":
            print(to_md(plan(a.category, a.topic, a.n)))
        elif a.cmd == "write":
            print(to_md(write(a.category, a.cluster, a.only, a.force)))
        elif a.cmd == "publish":
            print(to_md(publish(a.category, a.cluster, a.dry_run)))
        elif a.cluster:
            print(to_md(load(a.category, a.cluster)))
        else:
            for c in clusters(a.category):
                print(f"{c['id']}: {c['name']} ({1 + len(c['articles'])} bài)")
    except Exception as e:  # noqa: BLE001
        import website

        if isinstance(e, website.NeedSetup):
            print(f"⚠ {e}")
            sys.exit(2)
        raise


if __name__ == "__main__":
    main()
