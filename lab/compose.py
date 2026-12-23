"""Dựng index.html HyperFrames: Shorts dọc 9:16 hoặc video dài ngang 16:9 (thẻ chương, phụ đề 1 dòng chữ lớn dễ đọc
cho người lớn tuổi). Nền ảnh/clip toàn khung, phụ đề theo cụm từ ở vùng dưới, tiêu đề cảnh ở trên, nhiều phong cách
phụ đề, chuyển cảnh và chuyển động máy quay. Xuất kèm subtitles.srt.

Tham khảo registry HyperFrames: caption-pill-karaoke, caption-highlight, caption-kinetic-slam,
organic-light-leak-overlay, transitions-push/scale/light (viết lại gọn trong một timeline GSAP).

Thời điểm từng từ: dò khoảng lặng của từng cảnh (ffmpeg silencedetect) rồi khớp các cụm câu (tách theo dấu
câu) vào các đoạn có tiếng; trong mỗi cụm chia theo độ dài từ. Không cần ASR.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

W, H = 1080, 1920
XFADE = 0.45  # giây chồng hình khi chuyển cảnh

# ---------------------------------------------------------------- phong cách
STYLES = {
    # name: (số từ tối đa mỗi cụm, mô tả)
    "karaoke": (4, "Chữ trắng viền đen, từ đang đọc đổi màu nhấn và nảy lên (kiểu CapCut)"),
    "pill": (5, "Hộp bo tròn nền tối, từ đang đọc có nền màu nhấn (kiểu TikTok highlight)"),
    "bold": (2, "1-2 từ cỡ lớn đập vào luân phiên trái/phải (kinetic slam)"),
    "minimal": (6, "Chữ thanh, hiện dần từng từ, gạch chân từ đang đọc (lower-third tinh gọn)"),
}
TRANSITIONS = ["fade", "push", "zoom", "flash", "leak", "slide"]
TRANSITIONS_LONG = ["fade", "leak", "zoom", "fade", "slide", "leak"]  # video dài: nhịp êm, không chớp
MOVES = ["zoom-in", "pan-left", "zoom-out", "pan-up", "pan-right", "zoom-in"]
PUNCT = re.compile(r"[,.;:!?…]+[\"')\]]*$")


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---------------------------------------------------------------- thẻ đồ họa thông tin
def clean_card(c) -> dict | None:
    """Thẻ đồ họa thông tin hợp lệ (checklist/steps/compare/stat), cắt ngắn để vừa khung; sai dạng -> bỏ."""
    if not isinstance(c, dict) or c.get("type") not in ("checklist", "steps", "compare", "stat"):
        return None
    short = lambda x, n=60: re.sub(r"\s+", " ", str(x)).strip()[:n]  # noqa: E731
    out = {"type": c["type"], "title": short(c.get("title", ""), 48)}
    if c["type"] == "compare":
        do = [short(x) for x in c.get("do", []) if str(x).strip()][:3]
        dont = [short(x) for x in c.get("dont", []) if str(x).strip()][:3]
        if not do or not dont:
            return None
        out.update(do=do, dont=dont)
    elif c["type"] == "stat":
        if not str(c.get("value", "")).strip():
            return None
        out.update(value=short(c["value"], 12), label=short(c.get("label", ""), 80), source=short(c.get("source", ""), 60))
    else:
        items = [short(x) for x in c.get("items", []) if str(x).strip()][:5]
        if len(items) < 2:
            return None
        out["items"] = items
    return out


def _num(v: float, lang: str = "en") -> str:
    s = f"{v:,.2f}".rstrip("0").rstrip(".") if abs(v) < 100000 or v != int(v) else f"{int(v):,}"
    return s.replace(",", "\u0001").replace(".", "," if lang == "vi" else ".").replace("\u0001", "." if lang == "vi" else ",")


def _money(v: float, unit: str, lang: str = "en") -> str:
    """Giá trị kèm đơn vị: $, €, £ đứng trước; còn lại (%, ly, năm...) đứng sau."""
    u = esc(unit or "")
    return f"{u}{_num(v, lang)}" if u in ("$", "€", "£") else f"{_num(v, lang)}{(' ' + u) if u and u != '%' else u}"


def _line_svg(i: int, c: dict, lang: str, long: bool) -> str:
    """Biểu đồ đường vẽ dần: đoạn đi xuống màu đỏ, đi lên màu nhấn; điểm cao nhất/thấp nhất ghi giá trị."""
    pts = c["points"]
    W, H = (1000, 480) if long else (1000, 640)
    fs, fx = (34, 30) if long else (46, 40)
    ml, mr, mt, mb = (50, 50, 60, 70) if long else (50, 50, 80, 90)
    lo, hi = min(p["y"] for p in pts), max(p["y"] for p in pts)
    lo = min(lo, 0)
    span = (hi - lo) or 1
    xs = [ml + (W - ml - mr) * k / max(1, len(pts) - 1) for k in range(len(pts))]
    ys = [H - mb - (H - mb - mt) * (p["y"] - lo) / span for p in pts]
    out = [f'<svg class="mline" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg">',
           f'<line x1="{ml}" y1="{H - mb}" x2="{W - mr}" y2="{H - mb}" stroke="rgba(255,255,255,.28)" stroke-width="3"/>']
    for k in range(len(pts) - 1):
        col = "#E5484D" if pts[k + 1]["y"] < pts[k]["y"] else "var(--accent)"
        out.append(f'<path id="a{i}s{k}" d="M{xs[k]:.1f} {ys[k]:.1f} L{xs[k + 1]:.1f} {ys[k + 1]:.1f}" fill="none" stroke="{col}" '
                   f'stroke-width="{9 if long else 11}" stroke-linecap="round" pathLength="1" stroke-dasharray="1" stroke-dashoffset="1"/>')
    for k, p in enumerate(pts):
        up = k == 0 or p["y"] >= pts[k - 1]["y"]
        col = "var(--accent)" if up else "#E5484D"
        anchor = "start" if k == 0 else "end" if k == len(pts) - 1 else "middle"
        trough = 0 < k < len(pts) - 1 and p["y"] < pts[k - 1]["y"] and pts[k + 1]["y"] > p["y"]
        tx, ty = (xs[k] + (30 if long else 36), ys[k] + (12 if long else 15)) if trough else (xs[k], ys[k] - (22 if long else 28))
        if trough:
            anchor = "start"  # đáy: giá trị nằm bên phải điểm, không đè trục
        out.append(f'<g id="a{i}r{k}" opacity="0"><circle cx="{xs[k]:.1f}" cy="{ys[k]:.1f}" r="{12 if long else 15}" fill="{col}"/>'
                   f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}" font-size="{fs}" font-weight="900" fill="#fff">'
                   f'{_money(p["y"], c.get("unit", ""), lang)}</text>'
                   f'<text x="{xs[k]:.1f}" y="{H - mb + (48 if long else 60)}" text-anchor="{anchor}" font-size="{fx}" font-weight="700" '
                   f'fill="#C9D3E0">{esc(p["x"])}</text></g>')
    out.append("</svg>")
    return "".join(out)


def card_html(i: int, c: dict, s: float, md: float, track: int, z: int, lang: str = "vi", lower: bool = False,
              long: bool = True, back: str = "", theme: tuple[bool, str] = (False, "#070B1C")) -> str:
    """Thẻ đồ họa (card trong kịch bản) và cảnh đồ họa chuyển động (mg của motion.py) dùng chung khung này."""
    from i18n import t as tr

    t = c["type"]
    title = f'<div class="ctl">{esc(c.get("title", ""))}</div>' if c.get("title") else ""
    if t == "compare":
        col = lambda cls, head, xs, mark: (f'<div class="ccol {cls}"><div class="chd">{mark} {head}</div>'  # noqa: E731
                                           + "".join(f'<div class="cit" id="a{i}x{cls}{k}">{esc(x)}</div>' for k, x in enumerate(xs))
                                           + "</div>")
        inner = (f'<div class="ccmp">{col("do", tr(lang, "do"), c["do"], "✓")}'
                 f'{col("dont", tr(lang, "dont"), c["dont"], "✕")}</div>')
    elif t == "stat":
        src = f'<div class="csrc">{tr(lang, "source")}: {esc(c["source"])}</div>' if c.get("source") else ""
        inner = (f'<div class="cstat"><div class="cval" id="a{i}v">{esc(c["value"])}</div>'
                 f'<div class="clab" id="a{i}l">{esc(c.get("label", ""))}</div>{src}</div>')
    elif t == "kinetic":
        em = (c.get("em") or "").lower()
        rows = []
        for k, ln in enumerate(c["lines"]):
            ws = "".join(f'<span class="kw{" em" if em and _norm(w) == _norm(em) else ""}">{esc(w)}</span> ' for w in ln.split())
            rows.append(f'<div class="kln" id="a{i}r{k}">{ws}</div>')
        inner = '<div class="mkin">' + "".join(rows) + "</div>"
    elif t == "quote":
        by = f'<div class="qby" id="a{i}b">— {esc(c["by"])}</div>' if c.get("by") else ""
        ws = "".join(f'<span class="qw">{esc(w)}</span> ' for w in c["text"].split())
        inner = f'<div class="mquote"><div class="qmark" id="a{i}m">“</div><div class="qtx">{ws}</div>{by}</div>'
    elif t == "question":
        inner = (f'<div class="mques"><div class="qbig" id="a{i}m">?</div>'
                 f'<div class="qtx" id="a{i}t">{esc(c["text"])}</div></div>')
    elif t == "keyword":
        sub = f'<div class="ksub" id="a{i}t">{esc(c["sub"])}</div>' if c.get("sub") else ""
        inner = (f'<div class="mkey"><div class="kword" id="a{i}m">{esc(c["word"])}</div>'
                 f'<div class="kline" id="a{i}u"></div>{sub}</div>')
    elif t == "icons":
        inner = '<div class="micons">' + "".join(
            f'<div class="ico" id="a{i}r{k}"><div class="ie">{esc(x["icon"])}</div><div class="il">{esc(x["label"])}</div></div>'
            for k, x in enumerate(c["items"])) + "</div>"
    elif t == "timeline":
        inner = (f'<div class="mtime"><div class="tbar" id="a{i}u"></div>' + "".join(
            f'<div class="tit" id="a{i}r{k}"><span class="tdot"></span><span class="twhen">{esc(x["when"])}</span>'
            f'<span class="twhat">{esc(x["what"])}</span></div>' for k, x in enumerate(c["items"])) + "</div>")
    elif t == "bars":
        top = max(x["value"] for x in c["items"]) or 1
        unit = esc(c.get("unit", ""))
        fmt = lambda v: (f"{v:g}".replace(".", ",") if lang == "vi" else f"{v:g}")  # noqa: E731
        inner = '<div class="mbars">' + "".join(
            f'<div class="brow" id="a{i}r{k}"><div class="blab">{esc(x["label"])}</div><div class="btrack">'
            f'<div class="bfill" style="width:{max(4, 100 * x["value"] / top):.1f}%"></div></div>'
            f'<div class="bval">{_money(x["value"], c.get("unit", ""), lang)}</div></div>' for k, x in enumerate(c["items"])) + "</div>"
    elif t == "columns":
        top = max(x["value"] for x in c["items"]) or 1
        inner = '<div class="mcols">' + "".join(
            f'<div class="col{" down" if x.get("down") else ""}" id="a{i}r{k}"><div class="cv">{_money(x["value"], c.get("unit", ""), lang)}</div>'
            f'<div class="cbar"><div class="cfill" style="height:{max(3, 100 * x["value"] / top):.1f}%"></div></div>'
            f'<div class="cl">{esc(x["label"])}</div></div>' for k, x in enumerate(c["items"])) + "</div>"
    elif t == "line":
        inner = _line_svg(i, c, lang, long)
    else:
        rows = []
        for k, x in enumerate(c["items"]):
            mark = f'<span class="cnum">{k + 1}</span>' if t == "steps" else '<span class="cchk">✓</span>'
            rows.append(f'<div class="crow" id="a{i}r{k}">{mark}<span class="ctx">{esc(x)}</span></div>')
        inner = f'<div class="clist {t}">' + "".join(rows) + "</div>"
    center = " center" if t in ("kinetic", "quote", "question", "keyword") else ""
    rows_n = len(c.get("do", [])) + len(c.get("dont", [])) if t == "compare" else len(c.get("items", []))
    if (t == "compare" and rows_n > 4) or (t in ("checklist", "steps", "timeline") and rows_n >= 4) \
            or len(c.get("title", "")) > 24:
        center += " dense"  # nhiều ý / tiêu đề dài: chữ nhỏ hơn để không chạm vùng phụ đề
    bg = f' bg{int(c.get("bg", 0)) % 4}'
    if lower:
        center += " lower"  # cảnh có thẻ chương ở trên: hạ khung thẻ xuống để không đè nhau
    under, look = "", ""
    if back:  # đồ họa đè lên ảnh của cảnh: ảnh làm mờ + tấm phủ theo phong cách
        bg += " over lite" if theme[0] else " over"
        look = f";--panel:{theme[1]}"
        under = f'<img class="cbg" id="a{i}bg" src="{back}" alt="" /><div class="cscrim"></div><div class="cfoot"></div>'
    return (f'<div id="a{i}" class="bg card{bg} clip" style="z-index:{z};opacity:0{look}" data-start="{s}" data-duration="{md}" '
            f'data-track-index="{track}">{under}<div class="cglow"></div><div class="cpanel{center}">{title}{inner}</div></div>')


def _norm(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower())


def _cue_times(texts: list[str], s: float, md: float, wt: list, text: str, hold: float = 0.0) -> list[float]:
    """Thời điểm hiện từng ý: ý nào có từ khớp lời đọc thì hiện đúng lúc đọc tới, còn lại chia đều trong 75% đầu cảnh."""
    words = [_norm(w) for w in text.split()]
    n = len(texts)
    span = max(1.2, md * 0.75 - 0.6)
    last, at_list = s + 0.5, []
    for k, tx in enumerate(texts):
        at = s + 0.6 + span * k / max(1, n)
        key = [_norm(w) for w in tx.split() if len(_norm(w)) > 2]
        for j in range(min(len(words), len(wt))):  # dò cụm 2 từ đầu tiên của ý trong lời đọc
            if key and words[j] == key[0] and (len(key) < 2 or words[j + 1:j + 2] == key[1:2]):
                cand = s + wt[j][0] - 0.15
                if cand > last:
                    at = cand
                    break
        at = max(at, last + 0.25, s + hold + 0.5 if hold else 0)
        at_list.append(at)
        last = at
    return at_list


def card_js(i: int, c: dict, s: float, md: float, wt: list, text: str, hold: float = 0.0) -> list[str]:
    """hold: số giây để ảnh nền rõ nét trước khi bảng trượt vào (đồ họa đè lên ảnh của cảnh)."""
    t = c["type"]
    t0 = s + hold  # lúc bảng bắt đầu hiện
    js = [f"tl.fromTo('#a{i} .cglow', {{scale:1, rotation:0}}, {{scale:1.15, rotation:8, duration:{md:.2f}, ease:'sine.inOut'}}, {s});"]
    if hold:
        js.append(f"tl.fromTo('#a{i}bg', {{filter:'blur(0px)'}}, {{filter:'blur(5px)', duration:0.6, ease:'sine.inOut'}}, {t0:.3f});")
        js.append(f"tl.fromTo('#a{i} .cscrim', {{opacity:0}}, {{opacity:0.66, duration:0.6, ease:'sine.inOut'}}, {t0:.3f});")
        js.append(f"tl.fromTo('#a{i} .cpanel', {{x:-80, opacity:0}}, {{x:0, opacity:1, duration:0.55, ease:'power3.out'}}, {t0 + 0.1:.3f});")
    if c.get("title"):
        js.append(f"tl.fromTo('#a{i} .ctl', {{y:30, opacity:0}}, {{y:0, opacity:1, duration:0.45, ease:'power3.out'}}, {t0 + 0.15:.3f});")
    if t == "stat":
        js.append(f"tl.fromTo('#a{i}v', {{scale:0.4, opacity:0}}, {{scale:1, opacity:1, duration:0.6, ease:'back.out(1.7)'}}, {t0 + 0.4:.3f});")
        js.append(f"tl.fromTo('#a{i}l', {{y:24, opacity:0}}, {{y:0, opacity:1, duration:0.45, ease:'power2.out'}}, {t0 + 0.9:.3f});")
        return js
    if t == "quote":
        js.append(f"tl.fromTo('#a{i}m', {{scale:2.2, opacity:0, rotation:-12}}, {{scale:1, opacity:1, rotation:0, duration:0.6, ease:'back.out(1.8)'}}, {s + 0.2:.3f});")
        js.append(f"tl.fromTo('#a{i} .qw', {{y:26, opacity:0}}, {{y:0, opacity:1, duration:0.35, ease:'power2.out', "
                  f"stagger:{min(0.18, max(0.05, md * 0.5 / max(1, len(c['text'].split())))):.3f}}}, {s + 0.5:.3f});")
        if c.get("by"):
            js.append(f"tl.fromTo('#a{i}b', {{x:40, opacity:0}}, {{x:0, opacity:1, duration:0.5, ease:'power2.out'}}, {s + min(md * 0.7, 3.0):.3f});")
        return js
    if t == "question":
        js.append(f"tl.fromTo('#a{i}m', {{scale:0, rotation:-90, opacity:0}}, {{scale:1, rotation:0, opacity:1, duration:0.7, ease:'back.out(2)'}}, {s + 0.15:.3f});")
        js.append(f"tl.to('#a{i}m', {{rotation:8, yoyo:true, repeat:{max(1, int(md / 0.9))}, duration:0.45, ease:'sine.inOut'}}, {s + 0.9:.3f});")
        js.append(f"tl.fromTo('#a{i}t', {{y:40, opacity:0}}, {{y:0, opacity:1, duration:0.55, ease:'power3.out'}}, {s + 0.55:.3f});")
        return js
    if t == "keyword":
        js.append(f"tl.fromTo('#a{i}m', {{scale:1.5, opacity:0, filter:'blur(16px)'}}, {{scale:1, opacity:1, filter:'blur(0px)', duration:0.6, ease:'power3.out'}}, {s + 0.15:.3f});")
        js.append(f"tl.fromTo('#a{i}u', {{scaleX:0}}, {{scaleX:1, duration:0.5, ease:'power2.out'}}, {s + 0.6:.3f});")
        if c.get("sub"):
            js.append(f"tl.fromTo('#a{i}t', {{y:30, opacity:0}}, {{y:0, opacity:1, duration:0.5, ease:'power2.out'}}, {s + 0.9:.3f});")
        js.append(f"tl.fromTo('#a{i}m', {{scale:1}}, {{scale:1.04, duration:{max(1.0, md - 0.8):.2f}, ease:'none'}}, {s + 0.75:.3f});")
        return js
    if t == "compare":
        ids = [f"#a{i}xdo{k}" for k in range(len(c["do"]))] + [f"#a{i}xdont{k}" for k in range(len(c["dont"]))]
        texts = c["do"] + c["dont"]
    elif t == "kinetic":
        ids = [f"#a{i}r{k}" for k in range(len(c["lines"]))]
        texts = c["lines"]
    elif t == "icons":
        ids = [f"#a{i}r{k}" for k in range(len(c["items"]))]
        texts = [x["label"] for x in c["items"]]
    elif t == "timeline":
        ids = [f"#a{i}r{k}" for k in range(len(c["items"]))]
        texts = [x["what"] for x in c["items"]]
        js.append(f"tl.fromTo('#a{i}u', {{scaleY:0}}, {{scaleY:1, duration:{min(1.6, md * 0.5):.2f}, ease:'power1.inOut'}}, {t0 + 0.3:.3f});")
    elif t in ("bars", "columns"):
        ids = [f"#a{i}r{k}" for k in range(len(c["items"]))]
        texts = [x["label"] for x in c["items"]]
    elif t == "line":
        ids = [f"#a{i}r{k}" for k in range(len(c["points"]))]
        texts = [p["x"] for p in c["points"]]
        at_list = _cue_times(texts, s, md, wt, text, hold)
        for k in range(len(c["points"]) - 1):  # đoạn k vẽ từ điểm k tới điểm k+1
            a0, a1 = at_list[k], at_list[k + 1]
            js.append(f"tl.to('#a{i}s{k}', {{strokeDashoffset:0, duration:{max(0.6, min(2.2, a1 - a0)):.2f}, ease:'power1.inOut'}}, {a0 + 0.15:.3f});")
        for sel, at in zip(ids, at_list):
            js.append(f"tl.to('{sel}', {{opacity:1, duration:0.4, ease:'power2.out'}}, {at:.3f});")
        return js
    else:
        ids = [f"#a{i}r{k}" for k in range(len(c["items"]))]
        texts = c["items"]
    for sel, at in zip(ids, _cue_times(texts, s, md, wt, text, hold)):
        if t == "kinetic":
            js.append(f"tl.fromTo('{sel} .kw', {{yPercent:120, opacity:0}}, {{yPercent:0, opacity:1, duration:0.4, ease:'power3.out', stagger:0.06}}, {at:.3f});")
            js.append(f"tl.fromTo('{sel} .em', {{scale:1}}, {{scale:1.12, duration:0.25, yoyo:true, repeat:1, ease:'power2.out'}}, {at + 0.45:.3f});")
        elif t == "icons":
            js.append(f"tl.fromTo('{sel}', {{scale:0.3, opacity:0, y:40}}, {{scale:1, opacity:1, y:0, duration:0.5, ease:'back.out(2)'}}, {at:.3f});")
            js.append(f"tl.fromTo('{sel} .ie', {{rotation:-15}}, {{rotation:0, duration:0.6, ease:'elastic.out(1,0.4)'}}, {at + 0.1:.3f});")
        elif t == "timeline":
            js.append(f"tl.fromTo('{sel}', {{x:-50, opacity:0}}, {{x:0, opacity:1, duration:0.45, ease:'power3.out'}}, {at:.3f});")
            js.append(f"tl.fromTo('{sel} .tdot', {{scale:0}}, {{scale:1, duration:0.35, ease:'back.out(2.6)'}}, {at + 0.05:.3f});")
        elif t == "columns":
            js.append(f"tl.fromTo('{sel}', {{opacity:0}}, {{opacity:1, duration:0.3}}, {at:.3f});")
            js.append(f"tl.fromTo('{sel} .cfill', {{scaleY:0}}, {{scaleY:1, duration:0.9, ease:'power3.out'}}, {at + 0.05:.3f});")
            js.append(f"tl.fromTo('{sel} .cv', {{y:30, opacity:0}}, {{y:0, opacity:1, duration:0.4, ease:'power2.out'}}, {at + 0.55:.3f});")
        elif t == "bars":
            js.append(f"tl.fromTo('{sel}', {{opacity:0, y:20}}, {{opacity:1, y:0, duration:0.35, ease:'power2.out'}}, {at:.3f});")
            js.append(f"tl.fromTo('{sel} .bfill', {{scaleX:0}}, {{scaleX:1, duration:0.8, ease:'power3.out'}}, {at + 0.1:.3f});")
            js.append(f"tl.fromTo('{sel} .bval', {{opacity:0}}, {{opacity:1, duration:0.3}}, {at + 0.6:.3f});")
        else:
            js.append(f"tl.fromTo('{sel}', {{x:-60, opacity:0}}, {{x:0, opacity:1, duration:0.4, ease:'power3.out'}}, {at:.3f});")
            if t in ("checklist", "steps"):
                js.append(f"tl.fromTo('{sel} span:first-child', {{scale:0}}, {{scale:1, duration:0.35, ease:'back.out(2.4)'}}, {at + 0.12:.3f});")
    return js


# ---------------------------------------------------------------- căn thời gian
def speech_segments(audio: Path, dur: float) -> list[tuple[float, float]]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(audio), "-af", "silencedetect=noise=-36dB:d=0.12",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    sil, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: ([\d.]+)", line)
        if m:
            start = float(m.group(1))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            sil.append((start, float(m.group(1))))
            start = None
    if start is not None:
        sil.append((start, dur))
    segs, t = [], 0.0
    for a, b in sil:
        if a - t > 0.05:
            segs.append((t, a))
        t = b
    if dur - t > 0.05:
        segs.append((t, dur))
    return segs or [(0.0, dur)]


def word_times(words: list[str], audio: Path, dur: float) -> list[tuple[float, float]]:
    """(start, end) từng từ, tính từ đầu cảnh."""
    segs = speech_segments(audio, dur)
    phrases, cur = [], []
    for k, w in enumerate(words):
        cur.append(k)
        if PUNCT.search(w):
            phrases.append(cur)
            cur = []
    if cur:
        phrases.append(cur)
    spans: list[tuple[float, float]]
    if 1 < len(phrases) <= len(segs):
        gaps = sorted(range(len(segs) - 1), key=lambda g: segs[g + 1][0] - segs[g][1], reverse=True)[:len(phrases) - 1]
        cuts = sorted(gaps)
        spans, first = [], 0
        for c in cuts + [len(segs) - 1]:
            spans.append((segs[first][0], segs[c][1]))
            first = c + 1
    else:
        spans = [(segs[0][0], segs[-1][1])]
        phrases = [list(range(len(words)))]
    out: list[tuple[float, float]] = [(0.0, 0.0)] * len(words)
    for idx, (a, b) in zip(phrases, spans):
        wts = [len(re.sub(r"\W", "", words[k])) + 1.5 for k in idx]
        tot, acc = sum(wts), 0.0
        for k, wt in zip(idx, wts):
            s = a + (b - a) * acc / tot
            acc += wt
            out[k] = (s, a + (b - a) * acc / tot)
    return out


def group_words(words: list[str], max_words: int, max_chars: int = 24) -> list[list[int]]:
    groups, cur, chars = [], [], 0
    for k, w in enumerate(words):
        if cur and (len(cur) >= max_words or chars + len(w) > max_chars):
            groups.append(cur)
            cur, chars = [], 0
        cur.append(k)
        chars += len(w) + 1
        # phụ đề rời (dòng dài): dấu phẩy chỉ ngắt khi dòng đã hơn nửa, hết câu thì luôn ngắt
        if max_words >= 14 and chars < max_chars * 0.55 and not re.search(r"[.!?…][\"'”’)]*$", w):
            continue
        if PUNCT.search(w) and (len(cur) >= 2 or max_words <= 2):
            groups.append(cur)
            cur, chars = [], 0
    if cur:
        if groups and len(cur) == 1 and len(groups[-1]) < max_words:
            groups[-1].extend(cur)  # tránh cụm 1 từ lẻ loi ở cuối câu
        else:
            groups.append(cur)
    return groups


def is_hl(word: str, highlight: list[str]) -> bool:
    w = re.sub(r"[^\w]", "", word.lower())
    return bool(w) and any(w in [re.sub(r"[^\w]", "", x) for x in h.lower().split()] for h in highlight)


# ---------------------------------------------------------------- dựng
def srt_time(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{int(t % 60):02d},{int(round(t % 1 * 1000)) % 1000:03d}"


def build(job: Path, proj: Path, script: dict, timing: dict, args, brand: dict, art_for, log, clean: bool = False) -> str:
    """clean=True (3D cắt lớp): hình toàn khung, không in tiêu đề, thẻ chương, phụ đề vào hình; phụ đề chỉ ra subtitles.srt."""
    import styles as ST
    style = getattr(args, "style", None) or "karaoke"
    if style not in STYLES:
        style = "karaoke"
    long = script.get("format") == "long"
    W, H = (1920, 1080) if long else (1080, 1920)
    max_words = 9 if long and style != "bold" else STYLES[style][0]
    max_chars = 42 if long else 24
    if clean:  # phụ đề rời: cụm dài hơn, đỡ nháy
        max_words, max_chars = 14, 80
    trans_list = TRANSITIONS_LONG if long else TRANSITIONS
    zoom = 1.07 if long else 1.12
    trans_mode = getattr(args, "transition", None) or "mix"
    if clean and trans_mode == "mix":
        trans_mode = "fade"  # cùng một mô hình: mờ chồng cho liền mạch
    cues: list[tuple[float, float, str]] = []
    chap_no = 0
    scenes, tms = script["scenes"], timing["scenes"]
    n = len(scenes)
    total = timing["total"]
    html: list[str] = []
    js: list[str] = []

    uses_media = False
    for i, (sc, tm) in enumerate(zip(scenes, tms)):
        s = tm["start"]
        nxt = tms[i + 1]["start"] if i + 1 < n else total
        last = i == n - 1
        media_end = total if last else min(total, nxt + XFADE)
        md = round(media_end - s, 3)
        track = 2 if i % 2 == 0 else 8
        kind, src, inner = art_for(i, sc)
        z = 10  # cùng lớp: thứ tự DOM giữ cảnh sau đè cảnh trước; không bao giờ vượt lớp phụ đề/chương (40+)
        if kind == "card":
            cd = sc.get("card") or sc.get("ov") or sc.get("mg")
            uses_media = uses_media or bool(src)
            html.append(card_html(i, cd, s, md, track, 41, script.get("lang", "vi"),
                                  lower=bool(long and i > 0 and (sc.get("chapter") or "").strip()), long=long, back=src,
                                  theme=ST.overlay_theme(getattr(args, "code_style", None))))  # trên lớp tối (40), dưới phụ đề/tiêu đề (50)
            if src:
                js.append(f"tl.fromTo('#a{i}bg', {{scale:1.08}}, {{scale:1.16, duration:{md:.2f}, ease:'none'}}, {s});")
            js.append(f"tl.fromTo('#a{i}', {{opacity:0}}, {{opacity:1, duration:{XFADE}, ease:'sine.inOut'}}, {s - 0.05:.3f});")
            if not last:
                js.append(f"tl.to('#a{i}', {{opacity:0, duration:{XFADE}, ease:'sine.inOut'}}, {nxt - 0.05:.3f});")
            hold = round(min(3.5, md * 0.4), 2) if src and not sc.get("card") else 0.0  # cho xem ảnh trước
            js.extend(card_js(i, cd, s, md, word_times(sc["text"].split(), job / "audio" / f"s{i}.mp3", tm["dur"]),
                              sc["text"], hold))
        elif kind in ("video", "img", "code"):
            uses_media = True
            tag = (f'<video id="a{i}" class="bg clip" style="z-index:{z}" data-start="{s}" data-duration="{md}" '
                   f'data-track-index="{track}" src="{src}" muted playsinline></video>') if kind != "img" else \
                  (f'<img id="a{i}" class="bg clip" style="z-index:{z}" data-start="{s}" data-duration="{md}" '
                   f'data-track-index="{track}" src="{src}" alt="" />')
            html.append(tag)
            move = MOVES[i % len(MOVES)]
            z1, pan = zoom, (2 if long else 3)
            z0 = 1.0
            if kind == "video" and long:
                # clip Veo 16:9 có chữ "Veo" sát góc dưới-phải (~1882,1049): luôn phóng >= 1.10 để góc đó nằm ngoài khung
                z0, z1 = 1.10, 1.13
            frm, to = {
                "zoom-in": (f"scale:{z0}", f"scale:{z1}"), "zoom-out": (f"scale:{z1 + 0.02}", f"scale:{z0}"),
                "pan-left": (f"scale:{z1}, xPercent:{pan}", f"scale:{z1}, xPercent:-{pan}"),
                "pan-right": (f"scale:{z1}, xPercent:-{pan}", f"scale:{z1}, xPercent:{pan}"),
                "pan-up": (f"scale:{z1}, yPercent:{pan * 0.8}", f"scale:{z1}, yPercent:-{pan * 0.8}"),
            }[move]
            if kind != "code":  # cảnh code đã tự chuyển động; phóng/lia sẽ đẩy hình vào vùng tiêu đề và phụ đề
                js.append(f"tl.fromTo('#a{i}', {{{frm}}}, {{{to}, duration:{md:.2f}, ease:'none'}}, {s});")
        else:
            html.append(f'<div id="a{i}" class="bgart clip" style="z-index:{z}" data-start="{s}" data-duration="{md}" '
                        f'data-track-index="{track}"><svg viewBox="0 0 640 360" xmlns="http://www.w3.org/2000/svg">'
                        f'{inner}</svg></div>')
            js.append(f"tl.fromTo('#a{i} svg', {{scale:0.9, rotation:-2}}, {{scale:1.04, rotation:2, duration:{md:.2f}, "
                      f"ease:'sine.inOut'}}, {s});")

        # chuyển cảnh vào cảnh i (từ cảnh i-1); thẻ đồ họa tự mờ vào
        if i > 0 and kind != "card":
            t = trans_list[(i - 1) % len(trans_list)] if trans_mode == "mix" else trans_mode
            at = s - 0.05
            if t == "fade":
                js.append(f"tl.fromTo('#a{i}', {{opacity:0}}, {{opacity:1, duration:{XFADE}, ease:'sine.inOut'}}, {at});")
            elif t == "push":
                js.append(f"tl.fromTo('#a{i}', {{y:{H}}}, {{y:0, duration:{XFADE}, ease:'power3.inOut'}}, {at});")
                js.append(f"tl.to('#a{i - 1}', {{y:-{int(H * 0.29)}, duration:{XFADE}, ease:'power3.inOut'}}, {at});")
            elif t == "slide":
                js.append(f"tl.fromTo('#a{i}', {{x:{W}}}, {{x:0, duration:{XFADE}, ease:'power3.inOut'}}, {at});")
                js.append(f"tl.to('#a{i - 1}', {{x:-{int(W * 0.35)}, duration:{XFADE}, ease:'power3.inOut'}}, {at});")
            elif t == "zoom":
                js.append(f"tl.fromTo('#a{i}', {{opacity:0, filter:'blur(18px)'}}, {{opacity:1, filter:'blur(0px)', "
                          f"duration:{XFADE}, ease:'power2.out'}}, {at});")
                js.append(f"tl.to('#a{i - 1}', {{filter:'blur(14px)', duration:{XFADE}, ease:'power2.in'}}, {at});")
            elif t == "flash":
                js.append(f"tl.fromTo('#a{i}', {{opacity:0}}, {{opacity:1, duration:0.12}}, {s + 0.05});")
                js.append(f"tl.fromTo('#flash', {{opacity:0}}, {{opacity:0.9, duration:0.12, ease:'power2.in'}}, {s - 0.08});")
                js.append(f"tl.to('#flash', {{opacity:0, duration:0.35, ease:'power2.out'}}, {s + 0.06});")
            elif t == "leak":
                js.append(f"tl.fromTo('#a{i}', {{opacity:0}}, {{opacity:1, duration:{XFADE + 0.1}, ease:'sine.inOut'}}, {at});")
                js.append(f"tl.fromTo('#leak', {{opacity:0, xPercent:-15}}, {{opacity:0.85, xPercent:5, duration:0.45, "
                          f"ease:'sine.out'}}, {s - 0.3});")
                js.append(f"tl.to('#leak', {{opacity:0, xPercent:15, duration:0.6, ease:'sine.in'}}, {s + 0.15});")

        # thẻ chương (video dài): "PHẦN n" + tên chương, trượt vào rồi lui
        chap = (sc.get("chapter") or "").strip()
        if long and chap and i > 0 and not clean:
            chap_no += 1
            cd = round(min(3.6, max(1.6, (nxt if not last else total) - s - 0.3)), 3)
            html.append(f'<div id="ch{i}" class="chap clip"{" style=\"top:20px\"" if kind in ("card", "code") else ""} data-start="{s + 0.15:.3f}" data-duration="{cd}" data-track-index="12">'
                        f'<span class="cn">{__import__("i18n").t(script.get("lang", "vi"), "part")} {chap_no}</span><span class="ctitle">{esc(chap)}</span></div>')
            js.append(f"tl.fromTo('#ch{i}', {{xPercent:-115, opacity:0}}, {{xPercent:0, opacity:1, duration:0.6, "
                      f"ease:'power3.out'}}, {s + 0.2:.3f});")
            js.append(f"tl.fromTo('#ch{i} .ctitle', {{y:30, opacity:0}}, {{y:0, opacity:1, duration:0.5, ease:'power2.out'}}, "
                      f"{s + 0.45:.3f});")
            js.append(f"tl.to('#ch{i}', {{xPercent:-115, opacity:0, duration:0.45, ease:'power2.in'}}, {s + 0.15 + cd - 0.5:.3f});")

        # tiêu đề cảnh (chữ lớn phía trên); thẻ đồ họa đã có tiêu đề riêng
        big = "" if clean or kind == "card" or (kind == "code" and long and chap and i > 0) else (sc.get("big") or "").strip()
        incode = " incode" if kind == "code" else ""  # tiêu đề/phụ đề nằm ngoài dải hình của cảnh code
        if big:
            kd = round((nxt if not last else total) - s, 3)
            html.append(f'<div id="k{i}" class="kick clip{incode}" data-start="{s}" data-duration="{kd}" data-track-index="1">'
                        f'<span class="kt">{esc(big)}</span><span class="kbar"></span></div>')
            js.append(f"tl.fromTo('#k{i} .kt', {{yPercent:110, opacity:0}}, {{yPercent:0, opacity:1, duration:0.5, "
                      f"ease:'power3.out'}}, {s + 0.05});")
            js.append(f"tl.fromTo('#k{i} .kbar', {{scaleX:0}}, {{scaleX:1, duration:0.5, ease:'power2.out'}}, {s + 0.25});")
            if not last:
                js.append(f"tl.to('#k{i}', {{opacity:0, y:-20, duration:0.2}}, {nxt - 0.22:.3f});")

        # phụ đề theo cụm
        words = sc["text"].split()
        wt = word_times(words, job / "audio" / f"s{i}.mp3", tm["dur"])
        groups = group_words(words, max_words, max_chars)
        hl = sc.get("highlight", [])
        for g, idx in enumerate(groups):
            g0 = s + wt[idx[0]][0] - 0.06
            g1 = s + (wt[groups[g + 1][0]][0] - 0.06 if g + 1 < len(groups) else min(tm["dur"] + 0.15, wt[idx[-1]][1] + 0.5))
            gid = f"c{i}g{g}"
            spans = []
            for k in idx:
                cls = "w hl" if is_hl(words[k], hl) else "w"
                spans.append(f'<span class="{cls}" id="{gid}w{k}">{esc(words[k])}</span>')
            gd = round(max(0.2, g1 - g0), 3)
            cues.append((g0 + 0.06, g0 + gd, " ".join(words[k] for k in idx)))
            if clean:
                continue
            html.append(f'<div id="{gid}" class="cap clip{incode}" data-start="{g0:.3f}" data-duration="{gd}" data-track-index="3">'
                        f'<div class="capin">{" ".join(spans)}</div></div>')
            side = -1 if g % 2 == 0 else 1
            if style == "bold":
                js.append(f"tl.fromTo('#{gid} .capin', {{scale:1.6, opacity:0, xPercent:{side * 12}, rotation:{side * 4}}}, "
                          f"{{scale:1, opacity:1, xPercent:0, rotation:0, duration:0.22, ease:'back.out(2)'}}, {g0:.3f});")
            elif style == "minimal":
                js.append(f"tl.fromTo('#{gid} .capin', {{y:24, opacity:0}}, {{y:0, opacity:1, duration:0.25, "
                          f"ease:'power2.out'}}, {g0:.3f});")
            else:
                js.append(f"tl.fromTo('#{gid} .capin', {{scale:0.82, opacity:0, y:18}}, {{scale:1, opacity:1, y:0, "
                          f"duration:0.2, ease:'back.out(1.8)'}}, {g0:.3f});")
            for k in idx:
                ws = s + wt[k][0]
                sel = f"#{gid}w{k}"
                if style == "karaoke":
                    js.append(f"tl.fromTo('{sel}', {{color:'#ffffff', scale:1}}, {{color:'#ffb703', scale:1.08, "
                              f"duration:0.1, ease:'power2.out'}}, {ws:.3f});")
                    js.append(f"tl.to('{sel}', {{scale:1, color: '{'#ffb703' if is_hl(words[k], hl) else '#ffffff'}', "
                              f"duration:0.15}}, {s + wt[k][1]:.3f});")
                elif style == "pill":
                    js.append(f"tl.fromTo('{sel}', {{backgroundColor:'rgba(255,183,3,0)', color:'#ffffff'}}, "
                              f"{{backgroundColor:'rgba(255,183,3,1)', color:'#111111', duration:0.08}}, {ws:.3f});")
                    js.append(f"tl.to('{sel}', {{backgroundColor:'rgba(255,183,3,0)', color:'{'#ffb703' if is_hl(words[k], hl) else '#ffffff'}', duration:0.12}}, "
                              f"{s + wt[k][1]:.3f});")
                elif style == "minimal":
                    js.append(f"tl.fromTo('{sel}', {{opacity:0.62}}, {{opacity:1, duration:0.12}}, {ws:.3f});")
                    js.append(f"tl.fromTo('{sel}', {{'--u':0}}, {{'--u':1, duration:0.15}}, {ws:.3f});")
                    js.append(f"tl.to('{sel}', {{'--u':0, duration:0.15}}, {s + wt[k][1]:.3f});")
                # bold: cả cụm hiện cùng lúc, không cần tô từng từ

    # nền tĩnh dự phòng, lớp chuyển cảnh, thanh tiến độ, logo, nhãn AI
    body = [f'<div id="flash" class="clip" data-start="0" data-duration="{total}" data-track-index="9"></div>',
            f'<div id="leak" class="clip" data-start="0" data-duration="{total}" data-track-index="10"></div>',
            f'<div id="topshade" class="clip" data-start="0" data-duration="{total}" data-track-index="5"></div>',
            f'<div id="botshade" class="clip" data-start="0" data-duration="{total}" data-track-index="5"></div>',
            ]
    if clean:
        body = body[:2]  # không có chữ nên không cần dải tối trên, dưới
    if not long:  # thanh tiến độ chỉ hợp với Shorts
        body.append(f'<div id="progress" class="clip" data-start="0" data-duration="{total}" data-track-index="11"></div>')
        js.append(f"tl.fromTo('#progress', {{scaleX:0}}, {{scaleX:1, duration:{total}, ease:'none'}}, 0);")
    # phụ đề .srt (đăng kèm YouTube: dễ xem cho người nghe kém, tốt cho tìm kiếm)
    srt = [f"{k}\n{srt_time(a)} --> {srt_time(b)}\n{t}\n" for k, (a, b, t) in enumerate(cues, 1)]
    (job / "subtitles.srt").write_text("\n".join(srt), encoding="utf-8")
    if brand.get("html"):
        body.append(brand["html"].replace("__TOTAL__", f"{total}"))
    if uses_media:
        label = __import__("i18n").t(script.get("lang", getattr(args, "lang", "vi")), "ai_label")
        body.append(f'<div id="ailabel" class="clip" data-start="0" data-duration="{total}" data-track-index="7">{label}</div>')
    html = body + html

    layout = LANDSCAPE_CSS if long else PORTRAIT_CSS
    import groups as G
    import topics as T

    if not G.senior(T.get(getattr(args, "category", None))):  # chữ phụ đề cỡ lớn chỉ dành cho kênh khán giả lớn tuổi
        layout = re.sub(r"(\.capin \{ font-size:)(\d+)px", lambda m: f"{m.group(1)}{round(int(m.group(2)) * 0.88)}px", layout)
    return recolor((TEMPLATE.replace("__LAYOUT__", layout)
            .replace("__RES__", "landscape" if long else "portrait").replace("__W__", str(W)).replace("__H__", str(H))
            .replace("__TOTAL__", f"{total}").replace("__BODY__", "\n      ".join(html))
            .replace("__JS__", "\n      ".join(js)).replace("__STYLE__", style)), brand)


def _hex(v, default: str) -> str:
    v = str(v or "").strip()
    return v if re.fullmatch(r"#[0-9a-fA-F]{6}", v) else default


def recolor(html: str, brand: dict) -> str:
    """Bảng màu riêng của kênh (chủ đề chính: trường accent = màu nhấn, ground = màu nền tối). Không đặt thì giữ mặc định."""
    acc, gnd = _hex(brand.get("accent"), "#ffb703"), _hex(brand.get("ground"), "#0b1020")
    if (acc.lower(), gnd.lower()) == ("#ffb703", "#0b1020"):
        return html

    def mix(a: str, b: str, k: float) -> str:  # a pha k phần b
        x, y = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
        return "#" + "".join(f"{round(p + (q - p) * k):02x}" for p, q in zip(x, y))

    r, g, b = (int(acc[i:i + 2], 16) for i in (1, 3, 5))
    for old, new in (("#ffb703", acc), ("255,183,3", f"{r},{g},{b}"), ("#1b2a5c", mix(gnd, "#ffffff", 0.16)),
                     ("#1d2b5c", mix(gnd, "#ffffff", 0.16)), ("#0d1430", mix(gnd, "#000000", 0.2)),
                     ("#070b1c", mix(gnd, "#000000", 0.45)), ("#0b1020", gnd)):
        html = html.replace(old, new)
    return html


TEMPLATE = """<!doctype html>
<html lang="vi" data-resolution="__RES__">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=__W__, height=__H__" />
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@500;700;800;900&display=swap" rel="stylesheet" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
      :root { --ground:#0b1020; --ink:#fff; --accent:#ffb703; --font:"Be Vietnam Pro", Arial, sans-serif; }
      * { margin:0; padding:0; box-sizing:border-box; }
      html, body { width:__W__px; height:__H__px; overflow:hidden; background:var(--ground); }
      #root { position:relative; width:100%; height:100%; font-family:var(--font); color:var(--ink); overflow:hidden;
              background: radial-gradient(120% 80% at 50% 20%, #1b2a5c 0%, #0b1020 70%); }
      .bg { position:absolute; left:0; top:0; width:__W__px; height:__H__px; object-fit:cover; transform-origin:50% 50%; }
      .bgart { position:absolute; left:0; top:0; width:__W__px; height:__H__px; display:flex; align-items:center;
               justify-content:center; background: radial-gradient(120% 80% at 50% 35%, #1b2a5c 0%, #0b1020 70%); }
      #flash { position:absolute; inset:0; background:#fff; opacity:0; z-index:30; }
      #leak { position:absolute; inset:-15%; opacity:0; z-index:31; mix-blend-mode:screen; filter:blur(30px);
              background: radial-gradient(ellipse 45% 70% at 15% 55%, rgba(255,214,150,.95), transparent 60%),
                          radial-gradient(ellipse 50% 60% at 80% 35%, rgba(255,90,60,.7), transparent 70%); }
      .card { position:absolute; inset:0; overflow:hidden;
              background:radial-gradient(120% 90% at 20% 15%, #1d2b5c 0%, #0d1430 55%, #070b1c 100%); }
      .card .cglow { position:absolute; width:900px; height:900px; right:-260px; top:-300px; border-radius:50%;
              background:radial-gradient(circle, rgba(255,183,3,.22) 0%, rgba(255,183,3,0) 65%); }
      .card .cpanel { position:absolute; color:#fff; }
      .card .ctl { font-weight:900; color:var(--accent); line-height:1.1; margin-bottom:28px; }
      .card .crow { display:flex; align-items:center; gap:24px; background:rgba(255,255,255,.07);
              border-radius:18px; padding:14px 26px; margin-bottom:16px; font-weight:700; line-height:1.18; }
      .card .cchk, .card .cnum { flex:0 0 auto; display:inline-flex; align-items:center; justify-content:center;
              border-radius:50%; background:var(--accent); color:#111; font-weight:900; }
      .card .ccmp { display:flex; gap:28px; }
      .card .ccol { flex:1; border-radius:22px; padding:20px 24px; }
      .card .ccol.do { background:rgba(46,204,113,.16); border:3px solid rgba(46,204,113,.75); }
      .card .ccol.dont { background:rgba(231,76,60,.16); border:3px solid rgba(231,76,60,.75); }
      .card .chd { font-weight:900; margin-bottom:12px; }
      .card .ccol.do .chd { color:#5be38f; } .card .ccol.dont .chd { color:#ff7a6b; }
      .card .cit { font-weight:700; line-height:1.2; margin-bottom:12px; }
      .card .cstat { text-align:left; }
      .card .cval { font-weight:900; color:var(--accent); line-height:1; }
      .card .clab { font-weight:800; line-height:1.2; margin-top:14px; }
      .card .csrc { font-weight:600; opacity:.75; margin-top:22px; }
      .card.bg1 { background:radial-gradient(120% 90% at 80% 20%, #3a1d5c 0%, #1a0f33 55%, #0a0618 100%); }
      .card.bg2 { background:radial-gradient(120% 90% at 30% 80%, #0f4a4a 0%, #0a2630 55%, #050f18 100%); }
      .card.bg3 { background:linear-gradient(160deg, #3b1f12 0%, #1d1020 55%, #0b0814 100%); }
      .card.bg1 .cglow { left:-260px; right:auto; background:radial-gradient(circle, rgba(196,120,255,.22) 0%, rgba(196,120,255,0) 65%); }
      .card.bg2 .cglow { top:auto; bottom:-300px; background:radial-gradient(circle, rgba(80,220,200,.2) 0%, rgba(80,220,200,0) 65%); }
      .card.bg3 .cglow { background:radial-gradient(circle, rgba(255,120,80,.22) 0%, rgba(255,120,80,0) 65%); }
      .card .cpanel.center { display:flex; flex-direction:column; align-items:center; justify-content:center; text-align:center; }
      .card .kln { font-weight:900; line-height:1.12; overflow:hidden; padding:4px 0; }
      .card .kw { display:inline-block; } .card .kw.em { color:var(--accent); }
      .card .qmark { font-weight:900; color:var(--accent); line-height:.8; font-family:Georgia, serif; }
      .card .qtx { font-weight:800; line-height:1.25; } .card .qw { display:inline-block; }
      .card .qby { font-weight:700; color:var(--accent); margin-top:26px; opacity:.9; }
      .card .qbig { font-weight:900; color:var(--accent); line-height:1; text-shadow:0 12px 50px rgba(0,0,0,.5); }
      .card .mques .qtx { margin-top:18px; }
      .card .kword { font-weight:900; line-height:1.05; text-transform:uppercase; color:#fff; text-shadow:0 10px 40px rgba(0,0,0,.5); }
      .card .kline { height:12px; border-radius:6px; background:var(--accent); margin:44px auto 22px; transform-origin:50% 50%; }
      .card .ksub { font-weight:700; line-height:1.25; opacity:.92; }
      .card .micons { display:flex; flex-wrap:wrap; justify-content:center; }
      .card .ico { display:flex; flex-direction:column; align-items:center; background:rgba(255,255,255,.07);
              border-radius:28px; text-align:center; }
      .card .ie { line-height:1; }  /* emoji: renderer có sẵn Noto Color Emoji, Chrome tự dùng */
      .card .il { font-weight:800; line-height:1.15; }
      .card .mtime { position:relative; }
      .card .tbar { position:absolute; top:10px; bottom:10px; border-radius:4px; background:rgba(255,255,255,.25); transform-origin:50% 0; }
      .card .tit { position:relative; display:flex; align-items:baseline; }
      .card .tdot { position:absolute; border-radius:50%; background:var(--accent); box-shadow:0 0 0 8px rgba(255,183,3,.2); }
      .card .twhen { flex:0 0 auto; font-weight:900; color:var(--accent); }
      .card .twhat { font-weight:700; line-height:1.2; }
      .card .brow { display:grid; align-items:center; }
      .card .blab { font-weight:700; line-height:1.15; }
      .card .btrack { background:rgba(255,255,255,.08); border-radius:12px; overflow:hidden; }
      .card .bfill { height:100%; border-radius:12px; background:linear-gradient(90deg, var(--accent), #ff8a3d); transform-origin:0 50%; }
      .card .bval { font-weight:900; color:var(--accent); white-space:nowrap; }
      .card .mline { width:100%; height:auto; display:block; overflow:visible; }
      .card .mcols { display:flex; align-items:flex-end; justify-content:center; gap:36px; }
      .card .col { flex:1; display:flex; flex-direction:column; align-items:center; max-width:340px; }
      .card .cv { font-weight:900; color:#fff; line-height:1.1; margin-bottom:12px; }
      .card .cbar { width:100%; background:rgba(255,255,255,.06); border-radius:14px 14px 0 0; display:flex; align-items:flex-end; }
      .card .cfill { width:100%; border-radius:14px 14px 0 0; background:linear-gradient(0deg, #ff8a3d, var(--accent)); transform-origin:50% 100%; }
      .card .col.down .cfill { background:linear-gradient(0deg, #a3252b, #E5484D); }
      .card .cl { font-weight:800; color:#C9D3E0; line-height:1.15; margin-top:14px; text-align:center; }
      .card.over { background:#0b1020; }
      .card .cbg { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; filter:blur(5px); }
      .card .cscrim { position:absolute; inset:0; background:var(--panel); opacity:.66; }
      .card.over .cglow { display:none; }
      .card .cfoot { position:absolute; left:0; right:0; bottom:0; height:34%;  /* phụ đề trắng đọc được cả khi ảnh còn rõ */
              background:linear-gradient(to top, rgba(5,8,20,.78) 0%, rgba(5,8,20,.6) 45%, rgba(5,8,20,0) 100%); }
      .card.lite { --accent:#A9480F; }
      .card.lite .crow, .card.lite .ico { background:rgba(255,252,246,.86); }
      .card.lite .cpanel, .card.lite .kword, .card.lite .cv, .card.lite .cl { color:#33241A; text-shadow:none; }
      .card.lite .btrack, .card.lite .cbar { background:rgba(74,46,22,.10); }
      .card.lite .cchk, .card.lite .cnum { color:#fff; }
      .card.lite .tbar { background:rgba(74,46,22,.25); }
      .card.lite .mline text { fill:#33241A; }
      .card.lite .mline line { stroke:rgba(74,46,22,.4); }
      .card.lite .ccol.do .chd { color:#1E7A46; } .card.lite .ccol.dont .chd { color:#B42318; }
      .kick { position:absolute; z-index:50; overflow:hidden; padding-top:10px; padding-bottom:22px; }
      .kick .kt { display:block; font-weight:900; line-height:1.08; letter-spacing:-0.01em;
                  color:#fff; text-shadow:0 6px 30px rgba(0,0,0,.6); }
      .kick .kbar { position:absolute; left:0; bottom:0; border-radius:6px; background:var(--accent); transform-origin:0 50%; }
      .cap { position:absolute; z-index:50; overflow:visible;
             display:flex; align-items:flex-end; justify-content:center; text-align:center; }
      .capin { display:inline-block; line-height:1.18; }
      .w { display:inline-block; margin:0 0.07em; }
      .style-karaoke .capin { font-weight:900; color:#fff; -webkit-text-stroke:3px #000; paint-order:stroke fill;
             text-shadow:0 6px 0 rgba(0,0,0,.55); }
      .style-karaoke .w.hl { color:var(--accent); }
      .style-pill .capin { font-weight:800; color:#fff; background:rgba(10,12,24,.82);
             padding:14px 22px; border-radius:26px; box-shadow:0 10px 40px rgba(0,0,0,.45); }
      .style-pill .w { padding:2px 10px; border-radius:12px; }
      .style-pill .w.hl { color:var(--accent); }
      .style-bold .capin { font-weight:900; text-transform:uppercase; color:#fff; line-height:1.02;
             -webkit-text-stroke:4px #000; paint-order:stroke fill; text-shadow:0 10px 0 rgba(0,0,0,.5); }
      .style-bold .w.hl { color:var(--accent); }
      .style-minimal .capin { font-weight:800; color:#fff; padding:10px 18px; border-radius:18px;
             background:rgba(5,8,20,.38); text-shadow:0 2px 3px rgba(0,0,0,.9), 0 4px 24px rgba(0,0,0,.85); }
      .style-minimal .w { --u:0; background:linear-gradient(var(--accent),var(--accent)) no-repeat 0 100% /
             calc(var(--u) * 100%) 6px; padding-bottom:6px; }
      .style-minimal .w.hl { color:var(--accent); }
      #brand { position:absolute; border-radius:50%; overflow:hidden; z-index:80; background:#0b1020;
               box-shadow:0 6px 22px rgba(0,0,0,.55); border:4px solid rgba(255,255,255,.85); }
      #brand img { width:100%; height:100%; object-fit:cover; display:block; }
      #brand.mono { background:var(--accent); color:#0b1020; font-weight:800; display:flex; align-items:center; justify-content:center; }
      #ailabel { position:absolute; z-index:80; padding:5px 16px; border-radius:999px; font-weight:600; color:#fff;
                 background:rgba(0,0,0,.45); border:1px solid rgba(255,255,255,.35); }
__LAYOUT__
    </style>
  </head>
  <body>
    <div id="root" class="style-__STYLE__" data-composition-id="main" data-start="0" data-duration="__TOTAL__" data-width="__W__" data-height="__H__">
      __BODY__
      <audio id="voice" src="assets/narration.mp3" data-start="0" data-duration="__TOTAL__" data-track-index="4"></audio>
    </div>
    <script>
      window.__timelines = window.__timelines || {};
      const tl = gsap.timeline({ paused: true });
      __JS__
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


# Shorts 9:16: chữ trong vùng an toàn chung TikTok/Reels/Shorts (y <= 1248, x 120-780 vì cột nút bên phải)
PORTRAIT_CSS = """
      .bgart svg { width:900px; height:506px; margin-top:-120px; }
      .card .cpanel { left:110px; top:430px; width:690px; }  /* trên phụ đề (y 1018), tránh cột nút bên phải */
      .card .ctl { font-size:62px; } .card .crow { font-size:42px; } .card .cchk, .card .cnum { width:58px; height:58px; font-size:34px; }
      .card .ccmp { flex-direction:column; gap:18px; } .card .chd { font-size:42px; } .card .cit { font-size:38px; }
      .card .cval { font-size:200px; } .card .clab { font-size:52px; } .card .csrc { font-size:30px; }
      .card .cpanel.center { top:330px; height:640px; }
      .card .kln { font-size:84px; } .card .qmark { font-size:200px; height:120px; } .card .qtx { font-size:60px; }
      .card .qby { font-size:40px; } .card .qbig { font-size:300px; } .card .mques .qtx { font-size:66px; }
      .card .kword { font-size:120px; } .card .kline { width:180px; } .card .ksub { font-size:48px; }
      .card .micons { gap:24px; } .card .ico { width:320px; padding:28px 18px; } .card .ie { font-size:120px; }
      .card .il { font-size:42px; margin-top:16px; }
      .card .tbar { left:21px; width:8px; } .card .tit { padding-left:70px; margin-bottom:34px; flex-direction:column; }
      .card .tdot { left:10px; top:14px; width:30px; height:30px; } .card .twhen { font-size:38px; } .card .twhat { font-size:46px; }
      .card .brow { grid-template-columns:1fr; gap:10px; margin-bottom:30px; } .card .blab { font-size:40px; }
      .card .btrack { height:52px; } .card .bval { font-size:44px; }
      .card .cbar { height:430px; } .card .cv { font-size:50px; } .card .cl { font-size:38px; } .card .mcols { gap:22px; }
      .card .dense .ctl { font-size:52px; } .card .dense .cit { font-size:32px; margin-bottom:6px; }
      .card .dense .chd { font-size:36px; margin-bottom:6px; } .card .dense .ccol { padding:14px 22px; }
      .card .dense .crow { font-size:38px; padding:10px 22px; margin-bottom:12px; } .card .dense .twhat { font-size:40px; }
      #topshade { position:absolute; left:0; top:0; width:1080px; height:720px; z-index:40; pointer-events:none;
                  background:linear-gradient(to bottom, rgba(5,8,20,.72) 0%, rgba(5,8,20,.45) 45%, rgba(5,8,20,0) 100%); }
      #botshade { position:absolute; left:0; bottom:0; width:1080px; height:860px; z-index:40; pointer-events:none;
                  background:linear-gradient(to top, rgba(5,8,20,.55) 0%, rgba(5,8,20,.5) 40%, rgba(5,8,20,0) 100%); }
      #progress { position:absolute; left:0; top:0; width:1080px; height:10px; background:var(--accent); z-index:70;
                  transform-origin:0 50%; }
      .kick { top:372px; left:120px; right:200px; }
      .kick .kt { font-size:80px; }
      .kick .kbar { width:150px; height:12px; }
      .cap { left:130px; width:630px; top:1018px; height:222px; }
      .style-karaoke .capin { font-size:68px; }
      .style-pill .capin { font-size:54px; }
      .style-bold .capin { font-size:96px; -webkit-text-stroke:4px #000; }
      .style-minimal .capin { font-size:58px; }
      /* logo kênh: tâm (910,1762), đường kính 150px: phủ vùng dấu ✦ của Flow */
      #brand { left:835px; top:1687px; width:150px; height:150px; }
      #brand.mono { font-size:76px; }
      #ailabel { right:28px; top:28px; font-size:28px; }
      .kick.incode { top:200px; }  /* cảnh code vẽ ở y 440-1180 (explainer.BANDS) */
      .cap.incode { top:1200px; align-items:flex-start; }
"""

# Video dài 16:9: phụ đề 1 dòng chữ lớn ở đáy (kênh khán giả lớn tuổi giữ cỡ này, kênh khác nhỏ hơn 12%), thẻ chương bên trái, logo góc dưới-phải
LANDSCAPE_CSS = """
      .bgart svg { width:1200px; height:675px; margin-top:-80px; }
      .card .cpanel { left:170px; top:120px; width:1500px; }  /* trên phụ đề (y 806) */
      .card .ctl { font-size:76px; } .card .crow { font-size:52px; } .card .cchk, .card .cnum { width:68px; height:68px; font-size:38px; }
      .card .chd { font-size:54px; } .card .cit { font-size:48px; }
      .card .cval { font-size:220px; } .card .clab { font-size:58px; max-width:1300px; } .card .csrc { font-size:30px; }
      .card .cpanel.center { left:120px; width:1680px; top:90px; height:660px; }
      .card .cpanel.lower:not(.center) { top:250px; }  /* thẻ chương nằm ở y 20-210 */
      .card .cpanel.lower.center { top:260px; height:520px; }
      .card .kln { font-size:104px; } .card .qmark { font-size:220px; height:130px; } .card .qtx { font-size:68px; max-width:1400px; }
      .card .qby { font-size:42px; } .card .qbig { font-size:300px; } .card .mques .qtx { font-size:76px; }
      .card .kword { font-size:150px; } .card .kline { width:220px; } .card .ksub { font-size:56px; max-width:1300px; }
      .card .micons { gap:36px; flex-wrap:nowrap; } .card .ico { width:340px; padding:34px 20px; } .card .ie { font-size:140px; }
      .card .il { font-size:46px; margin-top:18px; }
      .card .tbar { left:25px; width:10px; } .card .tit { padding-left:90px; margin-bottom:34px; gap:36px; }
      .card .tdot { left:12px; top:16px; width:36px; height:36px; } .card .twhen { font-size:50px; min-width:260px; } .card .twhat { font-size:54px; }
      .card .brow { grid-template-columns:360px 1fr 260px; gap:28px; margin-bottom:34px; } .card .blab { font-size:48px; }
      .card .btrack { height:64px; } .card .bval { font-size:52px; }
      .card .cbar { height:420px; } .card .cv { font-size:62px; } .card .cl { font-size:44px; } .card .col { max-width:460px; }
      #topshade { position:absolute; left:0; top:0; width:1920px; height:340px; z-index:40; pointer-events:none;
                  background:linear-gradient(to bottom, rgba(5,8,20,.55) 0%, rgba(5,8,20,0) 100%); }
      #botshade { position:absolute; left:0; bottom:0; width:1920px; height:430px; z-index:40; pointer-events:none;
                  background:linear-gradient(to top, rgba(5,8,20,.78) 0%, rgba(5,8,20,.42) 50%, rgba(5,8,20,0) 100%); }
      .kick { top:64px; left:90px; right:520px; }
      .kick .kt { font-size:62px; }
      .kick .kbar { width:120px; height:9px; }
      .cap { left:200px; width:1460px; top:806px; height:200px; }  /* chừa góc phải cho logo */
      .style-karaoke .capin { font-size:62px; }
      .style-pill .capin { font-size:54px; }
      .style-bold .capin { font-size:84px; }
      .style-minimal .capin { font-size:54px; }
      .chap { position:absolute; left:0; top:330px; z-index:55; padding:26px 64px 30px 90px; min-width:760px; max-width:1300px;
              background:linear-gradient(90deg, rgba(8,12,28,.92) 0%, rgba(8,12,28,.82) 75%, rgba(8,12,28,0) 100%);
              border-left:12px solid var(--accent); }
      .chap .cn { display:block; font-size:34px; font-weight:800; letter-spacing:.16em; color:var(--accent); }
      .chap .ctitle { display:block; font-size:78px; font-weight:900; line-height:1.08; color:#fff; margin-top:6px; }
      #brand { left:1704px; top:824px; width:164px; height:164px; }  /* tâm ~(1786,906): phủ dấu ✦ của ảnh Flow 16:9 (~1740,895) cả khi zoom/lia */
      #brand.mono { font-size:80px; }
      #ailabel { right:24px; top:24px; font-size:24px; }
      .kick.incode { top:40px; }  /* cảnh code vẽ ở y 240-840 (explainer.BANDS) */
      .cap.incode { top:862px; height:190px; align-items:flex-start; }
"""
