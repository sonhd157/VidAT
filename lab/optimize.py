"""Tối ưu sau khi đăng: mốc 48 giờ (CTR thumbnail) và mốc 7 ngày (giữ chân người xem).

- 48 giờ (video dài): CTR thấp hơn mức thường của kênh -> Claude đề xuất 3 cặp tiêu đề + thumbnail mới (đã dựng sẵn ảnh).
  Bạn chọn một cặp ở tab Tối ưu, tool mới đổi trên YouTube. Chưa đủ lượt hiển thị thì chờ, quá 96 giờ thì thôi.
- 7 ngày: video giữ chân tốt hơn mức thường -> đề xuất cắt Shorts (video dài) và 'phần 2' vào lịch nội dung.
  Mọi thay đổi trên video đã đăng đều chờ bạn bấm.

Mức thường của kênh = trung vị các video khác cùng định dạng đủ dữ liệu; kênh chưa đủ video thì dùng ngưỡng tham khảo
trong ops.json (opt_ctr_floor, opt_avp_long, opt_avp_short), không phải số liệu thật.

  python optimize.py run [--category ID]
  python optimize.py show --category ID
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402

from storage import JOBS  # noqa: E402
MIN_IMPRESSIONS = 300
MIN_VIEWS_D7 = 50
DEFAULTS = {"opt_ctr_floor": 4.0, "opt_avp_long": 35.0, "opt_avp_short": 70.0}


def _j(f: Path) -> dict:
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}


def _w(f: Path, d: dict) -> None:
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def cfg() -> dict:
    import ops

    c = dict(DEFAULTS)
    c.update({k: v for k, v in ops.load_cfg().items() if k in DEFAULTS})
    return c


def opt_of(job: Path) -> dict:
    return _j(job / "job.json").get("opt", {})


def set_opt(job: Path, key: str, val: dict) -> None:
    jd = _j(job / "job.json")
    jd.setdefault("opt", {})[key] = val
    _w(job / "job.json", jd)


def fmt_of(job: Path) -> str:
    return _j(job / "script.json").get("format", "short")


def stats_of(job: Path) -> dict:
    return _j(job / "stats.json").get("stats", {})


def baseline(tid: str, job: Path, metric: str, min_key: str, min_val: float) -> tuple[float | None, int]:
    """Trung vị metric của các video KHÁC cùng chủ đề + định dạng, đủ dữ liệu."""
    import analytics

    vals = []
    for d in analytics.published_jobs(tid):
        if d == job or fmt_of(d) != fmt_of(job):
            continue
        st = stats_of(d)
        if st.get(metric) is not None and float(st.get(min_key) or 0) >= min_val:
            vals.append(float(st[metric]))
    return (statistics.median(vals), len(vals)) if len(vals) >= 2 else (None, len(vals))


SUGGEST = """Video YouTube {lang_name} của kênh "{channel}" đã đăng 2 ngày nhưng tỷ lệ bấm xem thumbnail (CTR) là {ctr:.1f}%,
thấp hơn mức thường {base:.1f}% ({base_src}).
Tiêu đề hiện tại: "{title}"
Chữ trên thumbnail hiện tại: "{thumb}"
Từ khóa chính (người xem tìm thật): "{kw}"
Nội dung các cảnh (số: lời đọc rút gọn; * = có ảnh dùng làm nền thumbnail được): {scenes}

Đề xuất 3 cặp tiêu đề + thumbnail MỚI, mỗi cặp một hướng khác nhau (lợi ích rõ ràng / đúng nỗi lo người xem / con số hoặc
kết quả cụ thể CÓ trong video). Tiêu đề <= 70 ký tự, có từ khóa chính hoặc biến thể gần, phải đúng nội dung video,
không giật tít, không hù dọa, không hứa chữa bệnh. Chữ thumbnail 2-5 từ, khác tiêu đề. Chọn số cảnh có ảnh hợp nhất.
Chỉ trả JSON: {{"options": [{{"title": "...", "thumb_text": "...", "scene": 3, "why": "lý do ngắn bằng tiếng Việt"}}]}}"""

PART2 = """Video "{title}" của kênh "{channel}" ({desc}) giữ chân người xem tốt hơn mức thường của kênh
(xem trung bình {avp:.0f}% so với {base:.0f}%). Lời đọc tóm tắt: {summary}
Đề xuất 2 chủ đề 'phần 2' {lang_name} đi sâu hoặc mở rộng đúng điều người xem vừa quan tâm (không lặp lại ý cũ),
mỗi chủ đề kèm góc nhìn và lý do ngắn bằng tiếng Việt.
Chỉ trả JSON: {{"part2": [{{"topic": "...", "angle": "...", "why": "..."}}]}}"""


def _thumbs(job: Path, tid: str, options: list[dict], log) -> None:
    """Dựng sẵn thumbnail cho từng đề xuất (ảnh cảnh còn trên máy trong 8 ngày đầu)."""
    import re

    import pipeline as P

    imgs = {int(re.search(r"\d+", p.stem).group()): p for p in (job / "img").glob("scene-*.jpg")} \
        if (job / "img").exists() else {}
    if not imgs:
        return
    brand = P.load_brand(SimpleNamespace(category=tid, channel=None, logo=None))
    out_dir = job / "opt"
    out_dir.mkdir(exist_ok=True)
    from playwright.sync_api import sync_playwright

    layouts = ["", "right", "band"]
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True)
        for k, o in enumerate(options):
            bg = imgs.get(int(o.get("scene") or 0)) or next(iter(imgs.values()))
            out = out_dir / f"thumb48-{k + 1}.jpg"
            try:
                P.render_thumb(bg, o["thumb_text"], layouts[k % 3], brand, out, b)
                o["thumb"] = f"opt/{out.name}"
            except Exception as e:  # noqa: BLE001
                log(f"    không dựng được thumbnail {k + 1}: {str(e)[:100]}")
        b.close()


def check_48h(job: Path, tid: str, cat: dict, now: datetime, log) -> str | None:
    from analyzer import ask_claude
    import i18n

    o = opt_of(job).get("h48", {})
    if o.get("status") in ("ok", "suggested", "applied", "skipped", "expired"):
        return None
    pub = _pub(job)
    age = now - pub
    if age < timedelta(hours=48):
        return None
    if fmt_of(job) != "long":
        set_opt(job, "h48", {"status": "ok", "note": "Shorts: CTR thumbnail ít ý nghĩa, bỏ qua"})
        return None
    st = stats_of(job)
    imp = float(st.get("videoThumbnailImpressions") or 0)
    ctr = st.get("videoThumbnailImpressionsClickRate")
    if ctr is None or imp < MIN_IMPRESSIONS:
        status = "expired" if age > timedelta(hours=96) else "wait"
        set_opt(job, "h48", {"status": status, "checked": now.isoformat(timespec="seconds"), "impressions": imp,
                             "note": f"mới {imp:.0f} lượt hiển thị (cần {MIN_IMPRESSIONS})"})
        return None
    ctr = float(ctr)
    base, n = baseline(tid, job, "videoThumbnailImpressionsClickRate", "videoThumbnailImpressions", MIN_IMPRESSIONS)
    base_src = f"trung vị {n} video khác của kênh"
    if base is None:
        base, base_src = cfg()["opt_ctr_floor"], "ngưỡng tham khảo vì kênh chưa đủ video, chỉnh trong ops.json"
    if ctr >= base * 0.85:
        set_opt(job, "h48", {"status": "ok", "ctr": ctr, "base": base, "base_src": base_src,
                             "checked": now.isoformat(timespec="seconds")})
        log(f"  {job.name}: CTR {ctr:.1f}% (mức thường {base:.1f}%) -> ổn")
        return None
    meta = _j(job / "meta.json")
    s = _j(job / "script.json")
    lang = s.get("lang", "vi")
    has_img = {int(p.stem.split("-")[1]) for p in (job / "img").glob("scene-*.jpg")} if (job / "img").exists() else set()
    scenes = "; ".join(f"{k}{'*' if k in has_img else ''}: {sc['text'][:90]}" for k, sc in enumerate(s["scenes"], 1))[:3500]
    tlist = json.loads((job / "thumbs.json").read_text(encoding="utf-8")) if (job / "thumbs.json").exists() else []
    res = ask_claude(SUGGEST.format(lang_name=i18n.LANG_NAME.get(lang, lang), channel=cat.get("channel") or cat["name"],
                                    ctr=ctr, base=base, base_src=base_src, title=meta.get("title", ""),
                                    thumb=(tlist[0]["text"] if tlist else s.get("thumbnail_text", "")),
                                    kw=_j(job / "seo.json").get("primary_keyword", ""), scenes=scenes), timeout=600)
    options = [x for x in res.get("options", []) if x.get("title") and x.get("thumb_text")][:3]
    for x in options:
        x["title"] = x["title"].strip()[:100]
    _thumbs(job, tid, options, log)
    set_opt(job, "h48", {"status": "suggested", "ctr": ctr, "base": base, "base_src": base_src,
                         "impressions": imp, "checked": now.isoformat(timespec="seconds"), "options": options})
    log(f"  {job.name}: CTR {ctr:.1f}% < mức thường {base:.1f}% -> {len(options)} đề xuất tiêu đề/thumbnail")
    return f"{meta.get('title', job.name)[:60]}: CTR {ctr:.1f}%, có {len(options)} đề xuất tiêu đề/thumbnail mới"


def check_7d(job: Path, tid: str, cat: dict, now: datetime, log) -> str | None:
    from analyzer import ask_claude
    import i18n

    o = opt_of(job).get("d7", {})
    if o.get("status"):
        return None
    if now - _pub(job) < timedelta(days=7):
        return None
    st = stats_of(job)
    views = float(st.get("views") or 0)
    avp = st.get("averageViewPercentage")
    if avp is None or views < MIN_VIEWS_D7:
        set_opt(job, "d7", {"status": "ok", "checked": now.isoformat(timespec="seconds"),
                            "note": f"chưa đủ dữ liệu ({views:.0f} lượt xem)"})
        return None
    avp = float(avp)
    fmt = fmt_of(job)
    base, n = baseline(tid, job, "averageViewPercentage", "views", MIN_VIEWS_D7)
    base_src = f"trung vị {n} video khác của kênh"
    if base is None:
        base = cfg()["opt_avp_long" if fmt == "long" else "opt_avp_short"]
        base_src = "ngưỡng tham khảo vì kênh chưa đủ video, chỉnh trong ops.json"
    rec = {"status": "ok", "avp": avp, "base": base, "base_src": base_src, "views": views,
           "checked": now.isoformat(timespec="seconds")}
    if avp < base * 1.1:
        set_opt(job, "d7", rec)
        log(f"  {job.name}: xem TB {avp:.0f}% (mức thường {base:.0f}%) -> không đề xuất thêm")
        return None
    s = _j(job / "script.json")
    meta = _j(job / "meta.json")
    lang = s.get("lang", "vi")
    res = ask_claude(PART2.format(title=meta.get("title", ""), channel=cat.get("channel") or cat["name"],
                                  desc=(cat.get("desc") or "")[:300], avp=avp, base=base,
                                  lang_name=i18n.LANG_NAME.get(lang, lang),
                                  summary=" ".join(sc["text"][:80] for sc in s["scenes"])[:2500]), timeout=600)
    rec["part2"] = [x for x in res.get("part2", []) if x.get("topic")][:2]
    children = [d for d in JOBS.iterdir() if d.is_dir() and _j(d / "job.json").get("parent") == job.name]
    rec["shorts"] = fmt == "long" and not children
    rec["status"] = "suggested"
    set_opt(job, "d7", rec)
    log(f"  {job.name}: xem TB {avp:.0f}% > mức thường {base:.0f}% -> đề xuất phần 2"
        + (" và cắt Shorts" if rec["shorts"] else ""))
    return f"{meta.get('title', job.name)[:60]}: giữ chân tốt ({avp:.0f}%), có đề xuất phần 2" \
        + (" + cắt Shorts" if rec["shorts"] else "")


def _pub(job: Path) -> datetime:
    import cleanup

    return cleanup.published_at(job)


def run(category: str | None = None, log=print, now: datetime | None = None, fetch: bool = True) -> list[str]:
    import analytics
    import ops

    now = now or datetime.now().astimezone()
    notes = []
    for cat in T.load():
        tid = cat["id"]
        if category and tid != category:
            continue
        jobs = [j for j in analytics.published_jobs(tid) if _pub(j) and _pub(j) <= now]
        todo = [j for j in jobs if opt_of(j).get("h48", {}).get("status") in (None, "wait")
                or not opt_of(j).get("d7", {}).get("status")]
        todo = [j for j in todo if now - _pub(j) >= timedelta(hours=48)]
        if not todo:
            continue
        if fetch:
            if not cat.get("youtube", {}).get("channel_id"):
                log(f"{cat['name']}: chưa kết nối kênh YouTube, bỏ qua tối ưu sau đăng")
                continue
            log(f"{cat['name']}: lấy số liệu YouTube cho {len(jobs)} video đã đăng")
            analytics.fetch(tid)
        for j in todo:
            for fn in (check_48h, check_7d):
                try:
                    n = fn(j, tid, cat, now, log)
                    if n:
                        notes.append(n)
                except Exception as e:  # noqa: BLE001
                    log(f"  {j.name}: lỗi {fn.__name__}: {str(e)[:160]}")
    if notes:
        ops.notify("Có đề xuất tối ưu video đã đăng", "\n".join(notes[:6]) + "\nMở tab Tối ưu để duyệt.", "ok")
    return notes


def pending(category: str | None) -> list[dict]:
    """Các đề xuất đang chờ bạn quyết định."""
    import analytics

    out = []
    for cat in T.load():
        if category and cat["id"] != category:
            continue
        for j in analytics.published_jobs(cat["id"]):
            o = opt_of(j)
            for key in ("h48", "d7"):
                if o.get(key, {}).get("status") == "suggested":
                    out.append({"slug": j.name, "kind": key, "title": _j(j / "meta.json").get("title", j.name),
                                **o[key]})
    return out


def apply_48h(slug: str, k: int) -> str:
    import youtube_upload as Y

    job = JOBS / slug
    o = opt_of(job).get("h48", {})
    opts = o.get("options", [])
    if o.get("status") != "suggested" or not (1 <= k <= len(opts)):
        raise ValueError("Không có đề xuất này")
    x = opts[k - 1]
    thumb = job / x["thumb"] if x.get("thumb") else None
    msg = Y.update_title_thumb(slug, x["title"], thumb if thumb and thumb.exists() else None)
    o.update(status="applied", applied=k, applied_at=datetime.now().isoformat(timespec="seconds"))
    set_opt(job, "h48", o)
    return msg


def skip(slug: str, kind: str) -> None:
    job = JOBS / slug
    o = opt_of(job).get(kind, {})
    o["status"] = "skipped" if kind == "h48" else "done"
    set_opt(job, kind, o)


def d7_shorts(slug: str) -> Path:
    """Chạy cắt Shorts ở nền; các Short vào tab Duyệt như video thường."""
    import subprocess

    job = JOBS / slug
    logf = job / "opt-shorts.log"
    subprocess.Popen([sys.executable, "-u", str(ROOT / "shorts_from_long.py"), slug], cwd=ROOT,
                     stdout=logf.open("w", encoding="utf-8"), stderr=subprocess.STDOUT,
                     env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    o = opt_of(job).get("d7", {})
    o["shorts_started"] = datetime.now().isoformat(timespec="seconds")
    o["shorts"] = False
    set_opt(job, "d7", o)
    return logf


def d7_part2(slug: str, k: int) -> dict:
    import planner

    job = JOBS / slug
    o = opt_of(job).get("d7", {})
    p = (o.get("part2") or [])[k - 1]
    tid = T.job_category(job)
    s = _j(job / "script.json")
    item = planner.add_item(tid, p["topic"], s.get("format", "long"), s.get("minutes") or 8,
                            reason=f"Phần 2 của '{_j(job / 'meta.json').get('title', slug)[:80]}': {p.get('why', '')}",
                            series=_j(job / "job.json").get("plan", {}).get("series", ""), angle=p.get("angle", ""))
    p["planned"] = item["id"]
    set_opt(job, "d7", o)
    return item


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Tối ưu video đã đăng (48 giờ / 7 ngày)")
    ap.add_argument("cmd", choices=["run", "show"])
    ap.add_argument("--category")
    a = ap.parse_args()
    if a.cmd == "run":
        run(a.category)
    else:
        print(json.dumps(pending(a.category), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
