#!/usr/bin/env python
"""Tìm ngách tiềm năng: mở rộng từ khóa bằng gợi ý tìm kiếm YouTube, đo cung/cầu từ kết quả tìm kiếm công khai,
rồi để Claude Code tổng hợp thành chiến lược kênh + danh sách ý tưởng có chấm điểm.

Không cần API key, không đăng nhập: chỉ đọc dữ liệu công khai (gợi ý tìm kiếm, tiêu đề, lượt xem, số người đăng ký).

Dùng:
  venv\\Scripts\\python.exe niche.py "sức khỏe người cao tuổi, ông bà cháu" --category song-khoe-song-an
  venv\\Scripts\\python.exe niche.py --category song-khoe-song-an          # lấy hạt giống từ định hướng chủ đề
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402
from analyzer import ask_claude, slugify  # noqa: E402

from storage import ANALYSIS as OUT  # noqa: E402
YTDLP = [sys.executable, "-m", "yt_dlp"]
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


def num(x) -> str:
    return f"{x:,}".replace(",", ".") if isinstance(x, int) else "?"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------------------------------------------------------------- thu thập
def suggest(q: str, hl: str = "vi", ds: str = "yt") -> list[str]:
    """Gợi ý tìm kiếm công khai cho một cụm từ: ds="yt" là YouTube, ds="" là Google tìm kiếm web."""
    url = ("https://suggestqueries.google.com/complete/search?"
           + urllib.parse.urlencode({"client": "firefox", **({"ds": ds} if ds else {}), "hl": hl, "q": q}))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        return [s for s in data[1] if isinstance(s, str)]
    except Exception:  # noqa: BLE001
        return []


def expand(seeds: list[str], hl: str, per_seed: int) -> list[str]:
    """Hạt giống + gợi ý (kể cả biến thể 'seed a/b/c...') -> danh sách từ khóa không trùng."""
    out: list[str] = []
    for seed in seeds:
        found = suggest(seed, hl)
        sfx = (" for beginners", " how to", " tips", " explained") if hl == "en" else (" là gì", " như thế nào",
                                                                                     " cho người mới", " mỗi ngày")
        for suffix in sfx:
            if len(found) >= per_seed * 2:
                break
            found += suggest(seed + suffix, hl)
        for kw in [seed] + found:
            kw = kw.strip().lower()
            if kw and kw not in out:
                out.append(kw)
                if sum(1 for x in out if x.startswith(seed.lower()[:6])) > per_seed:
                    break
    return out


def yt_search(kw: str, n: int) -> list[dict]:
    r = subprocess.run(YTDLP + ["--flat-playlist", "-J", "--no-warnings", f"ytsearch{n}:{kw}"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    try:
        ents = json.loads(r.stdout).get("entries") or []
    except Exception:  # noqa: BLE001
        return []
    vids = []
    for e in ents:
        if not e or not e.get("id"):
            continue
        vids.append({"id": e["id"], "title": e.get("title") or "", "views": e.get("view_count"),
                     "duration": e.get("duration"), "channel": e.get("channel") or e.get("uploader") or "",
                     "channel_id": e.get("channel_id") or "", "shorts": "/shorts/" in (e.get("url") or "")})
    return vids


def channel_subs(cid: str) -> int | None:
    """Số người đăng ký đọc từ trang kênh công khai (yt-dlp chế độ nhanh không trả số này)."""
    try:
        req = urllib.request.Request(f"https://www.youtube.com/channel/{cid}?hl=en&gl=US",
                                     headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
        with urllib.request.urlopen(req, timeout=20) as r:
            html = r.read().decode("utf-8", "replace")
        m = re.search(r"([\d.,]+)\s*([KMB]?) subscribers", html)
        if not m:
            return None
        v = float(m.group(1).replace(",", ""))
        return int(v * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)])
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- chấm điểm
def keyword_stats(kw: str, vids: list[dict], subs: dict[str, int | None]) -> dict:
    views = [v["views"] for v in vids if isinstance(v.get("views"), int)]
    longv = [v for v in vids if (v.get("duration") or 0) >= 480]
    wins, big = [], 0
    for v in vids:
        s = subs.get(v["channel_id"])
        if s is None or not isinstance(v.get("views"), int):
            continue
        if s >= 500_000:
            big += 1
        if s < 100_000 and v["views"] >= max(20_000, 2 * s):  # kênh nhỏ mà video vẫn nổ: ngách còn cửa
            wins.append(v)
    med = statistics.median(views) if views else 0
    p75 = sorted(views)[int(len(views) * 0.75)] if views else 0
    n = max(1, len(vids))
    demand = math.log10(med + 10)
    win_share = len(wins) / n
    big_share = big / n
    score = round(demand * (0.6 + 1.6 * win_share) * (1 - 0.45 * big_share) * 10, 1)
    return {"keyword": kw, "results": len(vids), "median_views": int(med), "p75_views": int(p75),
            "long_share": round(len(longv) / n, 2), "channels": len({v["channel_id"] for v in vids}),
            "big_channel_share": round(big_share, 2), "small_channel_wins": len(wins), "score": score,
            "top": sorted(vids, key=lambda v: v.get("views") or 0, reverse=True)[:6],
            "wins": sorted(wins, key=lambda v: v.get("views") or 0, reverse=True)[:4]}


# ---------------------------------------------------------------- Claude
PROMPT = """Bạn là chiến lược gia nội dung YouTube cho thị trường {lang_name}. Dưới đây là dữ liệu CÔNG KHAI thu thập tự động
(gợi ý tìm kiếm YouTube + kết quả tìm kiếm: lượt xem, độ dài, số người đăng ký kênh). "score" là điểm cơ hội thô
(cầu cao, có kênh nhỏ vẫn thắng, ít kênh lớn chiếm chỗ). Chủ đề hạt giống: {seeds}.
{mine}

Mục tiêu của chủ kênh: kênh bền vững, video CÓ GIÁ TRỊ THẬT cho người xem, đủ điều kiện kiếm tiền YouTube (quảng cáo,
YouTube Shopping/affiliate Shopee, hội viên), quy trình sản xuất tự động bằng AI (kịch bản Claude, giọng đọc tổng hợp,
hình/clip AI) và người duyệt trước khi đăng. Lưu ý chính sách: nội dung "inauthentic" (hàng loạt, rập khuôn) bị tắt
kiếm tiền; nhân vật AI đóng vai chuyên gia (y tế, tài chính, pháp lý) đưa lời khuyên không được kiếm tiền; nhóm nhạy cảm
(sức khỏe, tài chính, tin tức, pháp luật, trẻ em) có quy định chặt hơn; phải khai báo nội dung tổng hợp trông như thật.

Chỉ trả về MỘT đối tượng JSON (không markdown):
{{"summary": "3-4 câu kết luận",
 "niches": [{{"name": "...", "why": "dựa trên số liệu nào", "audience": "...", "demand": "cao/vừa/thấp",
             "competition": "cao/vừa/thấp", "monetization": "quảng cáo/affiliate/... và vì sao", "risk": "...",
             "score": 1-10}}],
 "recommended": {{"niche": "...", "positioning": "khác biệt so với kênh hiện có", "pillars": ["3-5 trụ cột nội dung"],
                 "formats": [{{"type": "video dài 16:9 | Shorts 9:16", "length": "...", "cadence": "...", "role": "..."}}],
                 "voice": "giọng điệu", "visual": "phong cách hình ảnh"}},
 "monetization_plan": ["các bước theo mốc (0-1000 sub, sau YPP...) cụ thể cho ngách này"],
 "affiliate_categories": ["nhóm sản phẩm phù hợp, an toàn, có ích thật cho khán giả"],
 "risks": ["chính sách / đạo đức / pháp lý cần tránh"],
 "ideas": [{{"title": "...", "format": "long|short", "minutes": 0.5-12, "pillar": "...", "hook": "câu mở đầu",
            "angle": "giá trị riêng", "keyword": "từ khóa trong dữ liệu", "score": 1-10}}]}}
Viết {n_ideas} ý tưởng, xếp theo score giảm dần. Không bịa số liệu ngoài dữ liệu. Không sao chép tiêu đề của người khác.

<data>
{data}
</data>"""


def report_md(meta: dict, stats: list[dict], a: dict) -> str:
    L = [f"# Tìm ngách: {meta['seeds']}", "",
         f"Thời điểm: {meta['time']}  ", f"Từ khóa đã đo: {len(stats)}  "]
    if meta.get("category_name"):
        L.append(f"Chủ đề chính: **{meta['category_name']}**  ")
    L += ["", "## Kết luận", a.get("summary", ""), "", "## Các ngách", ""]
    for x in a.get("niches", []):
        L.append(f"- **{x.get('name')}** (điểm {x.get('score')}; cầu {x.get('demand')}, cạnh tranh {x.get('competition')}): "
                 f"{x.get('why', '')} Kiếm tiền: {x.get('monetization', '')}. Rủi ro: {x.get('risk', '')}")
    r = a.get("recommended") or {}
    if r:
        L += ["", f"## Đề xuất: {r.get('niche', '')}", "", f"Định vị: {r.get('positioning', '')}", "",
              "Trụ cột: " + "; ".join(r.get("pillars", [])), "",
              f"Giọng điệu: {r.get('voice', '')}  ", f"Hình ảnh: {r.get('visual', '')}", "", "Định dạng:"]
        L += [f"- {f.get('type')}: {f.get('length')}, {f.get('cadence')} ({f.get('role')})" for f in r.get("formats", [])]
    for key, title in (("monetization_plan", "Kế hoạch kiếm tiền"), ("affiliate_categories", "Nhóm sản phẩm affiliate"),
                       ("risks", "Rủi ro cần tránh")):
        if a.get(key):
            L += ["", f"## {title}", ""] + [f"- {x}" for x in a[key]]
    L += ["", "## Ý tưởng video", ""]
    for k, it in enumerate(a.get("ideas", []), 1):
        L.append(f"{k}. **{it.get('title')}** ({'dài' if it.get('format') == 'long' else 'Shorts'}, ~{it.get('minutes')} phút, "
                 f"điểm {it.get('score')})")
        L.append(f"   - Hook: {it.get('hook', '')}")
        L.append(f"   - Giá trị riêng: {it.get('angle', '')} (trụ cột: {it.get('pillar', '')}; từ khóa: {it.get('keyword', '')})")
    L += ["", "## Số liệu từ khóa", "", "| Từ khóa | Điểm | Lượt xem trung vị | Kênh nhỏ thắng | Kênh lớn | Video dài |",
          "|---|---|---|---|---|---|"]
    for s in sorted(stats, key=lambda s: s["score"], reverse=True):
        L.append(f"| {s['keyword']} | {s['score']} | {num(s['median_views'])} | {s['small_channel_wins']} | "
                 f"{int(s['big_channel_share'] * 100)}% | {int(s['long_share'] * 100)}% |")
    L += ["", "_Số liệu lấy từ kết quả tìm kiếm công khai tại thời điểm chạy, chỉ mang tính tham khảo._"]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seeds", nargs="?", help="các chủ đề hạt giống, cách nhau bằng dấu phẩy")
    ap.add_argument("--category", help="id chủ đề chính (lấy định hướng làm ngữ cảnh/hạt giống)")
    ap.add_argument("--lang", choices=["vi", "en"], default="vi")
    ap.add_argument("--keywords", type=int, default=14, help="số từ khóa tối đa đem đo")
    ap.add_argument("--per-keyword", type=int, default=20, help="số kết quả tìm kiếm mỗi từ khóa")
    ap.add_argument("--ideas", type=int, default=24)
    args = ap.parse_args()

    cat = T.get(args.category)
    if args.category and not cat:
        raise SystemExit(f"Không có chủ đề chính '{args.category}'")
    seeds = [s.strip() for s in (args.seeds or "").split(",") if s.strip()]
    if not seeds and cat:
        seeds = [cat["name"]] + [s.strip() for s in re.split(r"[;,.]", cat.get("desc", "")) if 3 < len(s.strip()) < 40][:3]
    if not seeds:
        ap.error("cần hạt giống hoặc --category")

    log(f"Mở rộng từ khóa từ {len(seeds)} hạt giống...")
    kws = expand(seeds, args.lang, per_seed=max(3, args.keywords // max(1, len(seeds))))[: args.keywords]
    log(f"  {len(kws)} từ khóa: {', '.join(kws)}")
    results: dict[str, list[dict]] = {}
    with ThreadPoolExecutor(4) as ex:
        for kw, vids in zip(kws, ex.map(lambda k: yt_search(k, args.per_keyword), kws)):
            results[kw] = vids
            log(f"  '{kw}': {len(vids)} video")
    cids = {}
    for vids in results.values():
        for v in vids:
            if v["channel_id"]:
                cids[v["channel_id"]] = cids.get(v["channel_id"], 0) + (v.get("views") or 0)
    top_cids = sorted(cids, key=cids.get, reverse=True)[:60]
    log(f"Đọc số người đăng ký của {len(top_cids)} kênh...")
    with ThreadPoolExecutor(6) as ex:
        subs = dict(zip(top_cids, ex.map(channel_subs, top_cids)))
    stats = [keyword_stats(kw, vids, subs) for kw, vids in results.items() if vids]
    if not stats:
        raise SystemExit("Không lấy được kết quả tìm kiếm nào (mạng/yt-dlp).")

    compact = [{k: s[k] for k in ("keyword", "score", "median_views", "p75_views", "long_share", "channels",
                                  "big_channel_share", "small_channel_wins")}
               | {"top": [f"{v['title'][:90]} | {num(v.get('views'))} lượt | {round((v.get('duration') or 0) / 60, 1)} phút | "
                          f"{v['channel'][:30]} ({num(subs.get(v['channel_id']))} sub)" for v in s["top"]]}
               for s in sorted(stats, key=lambda s: s["score"], reverse=True)]
    mine = ""
    if cat:
        mine = f"Kênh của chủ kênh: \"{cat['name']}\"." + (f" Định hướng: {cat['desc']}" if cat.get("desc") else "")
        from analytics import insights_text

        lessons = insights_text(cat["id"], 1800)
        if lessons:
            mine += "\n" + lessons + "\nƯu tiên ý tưởng giống video đã tốt của kênh, tránh kiểu đã kém."
    prompt = PROMPT.format(lang_name={"vi": "Việt Nam", "en": "quốc tế (tiếng Anh)"}[args.lang], seeds=", ".join(seeds),
                           mine=mine, n_ideas=args.ideas, data=json.dumps(compact, ensure_ascii=False, indent=1))
    log("Claude Code đang tổng hợp chiến lược ngách...")
    OUT.mkdir(exist_ok=True)
    analysis = ask_claude(prompt, timeout=900)

    stamp = time.strftime("%Y%m%d-%H%M")
    out = OUT / f"niche-{slugify(seeds[0])[:30]}-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    meta = {"kind": "niche", "seeds": ", ".join(seeds), "time": time.strftime("%Y-%m-%d %H:%M"), "keywords": kws,
            "category": cat["id"] if cat else None, "category_name": cat["name"] if cat else None}
    (out / "data.json").write_text(json.dumps({"meta": meta, "stats": stats, "subs": subs}, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    (out / "analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report_md(meta, stats, analysis), encoding="utf-8")
    log(f"Báo cáo: {out / 'report.md'} ({len(analysis.get('ideas', []))} ý tưởng)")


if __name__ == "__main__":
    main()
