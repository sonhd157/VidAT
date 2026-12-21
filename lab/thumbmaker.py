"""Tạo thumbnail riêng cho một video (tùy chọn ở tab Duyệt): Claude nghĩ 3 ý tưởng (chữ ngắn, con số lớn, hình nền),
Flow vẽ ảnh nền (tùy chọn) hoặc tool tự vẽ nền bằng đồ họa theo màu kênh, rồi dựng ra JPG 1280x720.
Kiểu đầu tiên thành thumbnail chính (meta.json "thumbnail") và được tải lên cùng video khi duyệt.

  python thumbmaker.py <slug> [--flow] [--note "ý muốn thêm"] [--n 3]

Quy tắc giữ nguyên: không dựng mặt người thật, không logo/thương hiệu khác, không bịa số liệu (con số lớn phải có trong
kịch bản), logo kênh ở góc dưới-phải. Flow lỗi/hết lượt thì dùng nền đồ họa, không dừng.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import review_desk as R  # noqa: E402
import topics as T  # noqa: E402

PROMPT = """Bạn thiết kế thumbnail YouTube (1280x720) cho kênh "{channel}". Video: "{title}" ({lang_name}).
Thumbnail hiện tại: "{cur}".
Mô tả kênh và quy tắc: {profile}
Tóm tắt nội dung (lời đọc các cảnh đầu, số liệu có trong video): {digest}
{note}
Đề xuất {n} thumbnail KHÁC NHAU về ý tưởng, mỗi cái gồm:
- "text": 2-4 từ {lang_name}, đọc được ở cỡ ảnh nhỏ trên điện thoại, gợi tò mò hoặc lợi ích rõ, KHÔNG giật tít/hù dọa/hứa điều video không có.
- "big": (tùy chọn) MỘT con số hoặc cụm ngắn thật lớn (vd "-89%", "$210K", "25 YEARS"). BẮT BUỘC có trong số liệu của video; không có thì để "".
- "deco": một trong "crash" (đường giảm đỏ), "rise" (đường tăng), "burst" (tia sáng), "none".
- "visual": cảnh nền bằng tiếng Anh cho họa sĩ AI: MỘT chủ thể mạnh, bố cục để TRỐNG nửa trái cho chữ, hợp phong cách kênh.
  Không chữ, không logo/thương hiệu, không mặt người thật, không đồ hiện đại sai thời đại.
- "why": 1 câu tiếng Việt vì sao ý này thu hút.
Ba ý phải khác góc (con số gây sốc / câu hỏi / hình ảnh biểu tượng). "big" và "text" KHÔNG lặp lại nhau (big là con số, text là phần còn lại của câu).
Chỉ trả JSON: {{"concepts": [{{"text": "...", "big": "", "deco": "crash", "visual": "...", "why": "..."}}]}}"""

HTML = """<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@800;900&family=Be+Vietnam+Pro:wght@800;900&display=swap" rel="stylesheet">
<style>*{margin:0;padding:0;box-sizing:border-box}
:root{--ac:__AC__;--gr:__GR__}
body{width:1280px;height:720px;overflow:hidden;font-family:__FONT__,Arial,sans-serif;background:var(--gr);position:relative}
.bg{position:absolute;inset:0;width:1280px;height:720px;object-fit:cover}
.code{position:absolute;inset:0;background:radial-gradient(ellipse 60% 80% at 78% 45%,__ACA__ 0%,transparent 70%),
linear-gradient(135deg,var(--gr) 0%,__GR2__ 100%)}
.sh{position:absolute;inset:0;background:linear-gradient(90deg,__GRA__ .92) 0%,__GRA__ .72) 40%,__GRA__ 0) 68%)}
.deco{position:absolute;right:40px;top:90px;width:640px;height:520px}
.t{position:absolute;left:56px;top:50%;transform:translateY(-50%);width:700px;color:#fff;font-weight:900;text-transform:uppercase;
text-shadow:0 6px 24px rgba(0,0,0,.65);line-height:1.02}
.big{font-size:__BFS__px;color:var(--ac);letter-spacing:-2px;line-height:.95;margin-bottom:14px}
.big.neg{color:#ff4d4f}
.txt{font-size:__FS__px}
.bar{display:block;width:130px;height:12px;border-radius:6px;background:var(--ac);margin-top:26px}
.lg{position:absolute;left:1096px;top:533px;width:128px;height:128px;border-radius:50%;overflow:hidden;
border:4px solid rgba(255,255,255,.9);background:#fff}.lg img{width:100%;height:100%;object-fit:cover}
.ch{position:absolute;left:56px;top:34px;font-size:26px;font-weight:800;letter-spacing:4px;color:var(--ac);text-transform:uppercase;opacity:.95}
</style></head><body>__BG__<div class="ch">__CH__</div>__DECO__<div class="t">__BIG____TXT__<span class="bar"></span></div>__LOGO__</body></html>"""


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def _mix(hexc: str, k: float, to=(0, 0, 0)) -> str:
    h = hexc.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % tuple(int(c + (t - c) * k) for c, t in zip((r, g, b), to))


def _rgba(hexc: str, a: str) -> str:
    h = hexc.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a}"


def _deco(kind: str, ac: str) -> str:
    """Hình trang trí vẽ bằng code khi không có ảnh nền (đường giảm/tăng, tia sáng)."""
    if kind == "crash":
        pts, col = "20,60 110,40 190,95 260,70 330,160 400,140 470,300 540,270 620,480", "#ff4d4f"
        tip = '<polygon points="640,500 585,452 628,430" fill="#ff4d4f"/>'
    elif kind == "rise":
        pts, col = "20,480 110,450 190,470 260,380 330,400 400,260 470,280 540,130 620,40", ac
        tip = f'<polygon points="640,20 585,40 622,80" fill="{ac}"/>'
    elif kind == "burst":
        rays = "".join(f'<line x1="320" y1="260" x2="{320 + 300 * __import__("math").cos(a / 12 * 6.2832):.0f}" '
                       f'y2="{260 + 300 * __import__("math").sin(a / 12 * 6.2832):.0f}" stroke="{ac}" stroke-width="10" '
                       f'stroke-linecap="round" opacity=".55"/>' for a in range(12))
        return f'<svg class="deco" viewBox="0 0 640 520">{rays}<circle cx="320" cy="260" r="70" fill="{ac}"/></svg>'
    else:
        return ""
    return (f'<svg class="deco" viewBox="0 0 660 520"><polyline points="{pts}" fill="none" stroke="{col}" stroke-width="22" '
            f'stroke-linecap="round" stroke-linejoin="round" style="filter:drop-shadow(0 8px 18px rgba(0,0,0,.55))"/>{tip}</svg>')


def render(concept: dict, bg: Path | None, brand: dict, lang: str, out: Path, browser) -> None:
    from html import escape as esc

    ac = brand.get("accent") or "#ffc53d"
    gr = brand.get("ground") or "#0a1224"
    words = (concept.get("text") or "").strip()
    n = len(words)
    fs = 104 if n <= 14 else 88 if n <= 22 else 74 if n <= 32 else 62
    big = (concept.get("big") or "").strip()
    bfs = 190 if len(big) <= 4 else 150 if len(big) <= 6 else 118 if len(big) <= 9 else 92
    neg = big.startswith("-") or big.startswith("−") or "fall" in big.lower()
    html = (HTML.replace("__AC__", ac).replace("__GR__", gr).replace("__GR2__", _mix(gr, 0.45, (0, 0, 0)))
            .replace("__ACA__", _rgba(ac, ".28)")).replace("__GRA__", _rgba(gr, ""))
            .replace("__FONT__", "'Inter'" if lang == "en" else "'Be Vietnam Pro'")
            .replace("__BG__", f'<img class="bg" src="{bg.resolve().as_uri()}"><div class="sh"></div>' if bg
                     else '<div class="code"></div>')
            .replace("__DECO__", "" if bg else _deco(concept.get("deco", "none"), ac))
            .replace("__BIG__", f'<div class="big{" neg" if neg else ""}">{esc(big)}</div>' if big else "")
            .replace("__BFS__", str(bfs)).replace("__FS__", str(fs)).replace("__TXT__", f'<div class="txt">{esc(words)}</div>')
            .replace("__CH__", esc(brand.get("channel") or ""))
            .replace("__LOGO__", f'<div class="lg"><img src="{Path(brand["logo"]).resolve().as_uri()}"></div>'
                     if brand.get("logo") else ""))
    page = out.with_suffix(".html")
    page.write_text(html, encoding="utf-8")
    pg = browser.new_page(viewport={"width": 1280, "height": 720})
    pg.goto(page.resolve().as_uri())
    pg.wait_for_timeout(1500)
    pg.screenshot(path=str(out), type="jpeg", quality=92)
    pg.close()
    page.unlink(missing_ok=True)


def _digest(script: dict) -> str:
    sc = script.get("scenes", [])
    head = " ".join(s.get("text", "") for s in sc[:6])[:900]
    nums = sorted({m for s in sc for m in re.findall(r"[$€£]?\d[\d,.]*\s?(?:%|k|K|million|billion|years?|x)?", s.get("text", ""))
                   if len(m) > 1})[:40]
    return f"{head} | Số liệu: {', '.join(nums)}"


def _flow_backgrounds(job: Path, script: dict, concepts: list[dict], want: int) -> dict[int, Path]:
    """Tạo ảnh nền trên Flow cho các ý tưởng đầu (ảnh 0 credit nhưng có hạn mức ngày). Lỗi: trả những ảnh đã có."""
    from pipeline import resource_lock
    from flow_client import FlowSession

    got: dict[int, Path] = {}
    style = script.get("style", "")
    (job / "thumbs").mkdir(exist_ok=True)
    try:
        with resource_lock("flow"):
            with FlowSession(headless=False, max_credits_per_item=30, aspect="16:9", budget=60) as fs:
                fs.new_project()
                for k, c in enumerate(concepts[:want]):
                    out = job / "thumbs" / f"custom-bg-{k + 1}.jpg"
                    prompt = (f"{style} {c.get('visual', '')} Wide cinematic 16:9 YouTube thumbnail background, dramatic lighting, "
                              "high contrast, strong single focal subject on the right side, left third empty and darker for text. "
                              "No text, no letters, no logos, no watermarks, no real people's faces.").strip()
                    try:
                        fs.make_image(prompt, out)
                        got[k] = out
                    except Exception as e:  # noqa: BLE001
                        log(f"  ảnh nền {k + 1} lỗi: {str(e).splitlines()[0][:120]}")
                        break
    except Exception as e:  # noqa: BLE001
        log(f"Flow không dùng được ({str(e).splitlines()[0][:160]}), phần còn lại dùng nền đồ họa")
    return got


def make(slug: str, use_flow: bool = False, note: str = "", n: int = 3) -> list[dict]:
    from analyzer import ask_claude
    from i18n import LANG_NAME
    from pipeline import load_brand
    from playwright.sync_api import sync_playwright

    job = R.JOBS / slug
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    cat = T.get(T.job_category(job))
    lang = script.get("lang", "vi")
    meta = R.meta_of(job)
    args = argparse.Namespace(category=cat["id"] if cat else None, channel=None, logo=None)
    brand = load_brand(args)
    log("Claude nghĩ ý tưởng thumbnail...")
    res = ask_claude(PROMPT.format(
        channel=brand.get("channel") or (cat or {}).get("name", ""), title=meta.get("title") or script.get("title", ""),
        lang_name=LANG_NAME.get(lang, lang), cur=script.get("thumbnail_text") or "", n=n,
        profile=((cat or {}).get("profile") or (cat or {}).get("desc") or "")[:1800], digest=_digest(script),
        note=f"Ý muốn thêm của người duyệt: {note}\n" if note.strip() else ""), timeout=400)
    concepts = [c for c in res.get("concepts", []) if isinstance(c, dict) and c.get("text")][:n]
    if not concepts:
        raise SystemExit("Claude không trả ý tưởng nào, thử lại.")
    spoken = " ".join(s.get("text", "") for s in script.get("scenes", [])).lower().replace(",", "")
    for c in concepts:  # chống bịa số: con số lớn phải có trong lời đọc hoặc chữ đồ họa của video
        big = (c.get("big") or "").strip()
        digits = re.sub(r"\D", "", big)
        if big and digits and digits not in re.sub(r"[^\d]", "", spoken) and digits not in json.dumps(script, ensure_ascii=False):
            log(f"  bỏ con số lớn '{big}' (không thấy trong kịch bản)")
            c["big"] = ""
    bgs = _flow_backgrounds(job, script, concepts, 2) if use_flow else {}
    (job / "thumbs").mkdir(exist_ok=True)
    outs = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True)
        for k, c in enumerate(concepts):
            out = job / "thumbs" / f"custom-{k + 1}.jpg"
            render(c, bgs.get(k), brand, lang, out, b)
            outs.append({"file": f"thumbs/{out.name}", "text": " ".join(filter(None, [c.get("big"), c["text"]])),
                         "bg": str(bgs[k].relative_to(job)) if k in bgs else "", "why": c.get("why", ""), "custom": True})
            log(f"  thumbnail {k + 1}: {outs[-1]['text']} ({'Flow' if k in bgs else 'đồ họa'})")
        b.close()
    old = [t for t in (meta.get("thumbnails") or []) if not t.get("custom")]
    lst = outs + old
    (job / "thumbs" / "list.json").write_text(json.dumps(lst, ensure_ascii=False, indent=2), encoding="utf-8")
    import shutil

    shutil.copy(job / outs[0]["file"], job / "thumbnail.jpg")
    meta = R.meta_of(job)
    meta["thumbnail"] = "thumbnail.jpg"
    meta["thumbnails"] = lst
    R.save_meta(job, meta)
    log(f"Xong: {len(outs)} thumbnail riêng; kiểu 1 là thumbnail chính, sẽ tải lên cùng video khi duyệt "
        "(đổi kiểu ở ô chọn Thumbnail chính trong tab Duyệt)")
    return outs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("--flow", action="store_true", help="vẽ ảnh nền bằng Flow (không thì nền đồ họa)")
    ap.add_argument("--note", default="")
    ap.add_argument("--n", type=int, default=3)
    a = ap.parse_args()
    make(a.slug, a.flow, a.note, max(1, min(a.n, 3)))


if __name__ == "__main__":
    main()
