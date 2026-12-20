"""Link tiếp thị liên kết đo được (tab Kiếm tiền): mỗi video, mỗi vị trí đặt link một link rút gọn tạo trên website của
bạn (công cụ MCP create_shortlink, đặc tả docs/website-mcp.md), đếm lượt bấm (get_link_stats) theo video, sản phẩm, vị trí.

- Chỉ rút gọn link affiliate BẠN đã khai báo cho kênh (tab Chủ đề chính); câu công khai luôn đi kèm ở mọi vị trí.
- Vị trí: mô tả video, bình luận ghim (bạn dán sau khi đăng), bài viết trên website.
- Website chưa có công cụ rút gọn, hoặc lỗi: dùng link gốc, không chặn sản xuất video.
- Website chỉ cần trả SỐ lượt bấm, không cần thông tin người bấm.
Sổ link: topics/<id>/links.json (không lên git).

  python links.py stats <id chủ đề> [--refresh]
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

import topics as T
from storage import JOBS

PLACEMENTS = {"description": "mô tả video", "pinned_comment": "bình luận ghim", "article": "bài viết website"}


def book_file(tid: str) -> Path:
    return T.ASSETS / tid / "links.json"


def book(tid: str) -> dict:
    f = book_file(tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _save(tid: str, b: dict) -> None:
    f = book_file(tid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")


def _key(slug: str, placement: str, name: str) -> str:
    import website

    return f"{slug}|{placement}|{website._slug(name)[:40]}"


def _client(tid: str, need: str):
    """MCP client nếu website của kênh có công cụ `need`, không thì None."""
    import website

    cfg = website.load_cfg(tid)
    if not cfg.get("url") or not cfg.get("token"):
        return None, cfg
    c, cfg = website.client(tid)
    return (c if cfg.get("tools", {}).get(need, need) in c.tools() else None), cfg


def shorten(tid: str | None, slug: str, items: list[dict], title: str = "", log=print) -> list[dict]:
    """Gắn link rút gọn theo vị trí cho từng link affiliate: item["short"] = {vị trí: url}. Lỗi thì giữ link gốc."""
    if not tid or not items:
        return items
    b = book(tid)
    todo = [(it, p) for it in items for p in PLACEMENTS if not (
        b.get(_key(slug, p, it["name"])) and b[_key(slug, p, it["name"])]["target"] == it["url"])]
    c = None
    if todo:
        try:
            c, cfg = _client(tid, "create_shortlink")
        except Exception as e:  # noqa: BLE001
            log(f"  chưa rút gọn được link (website: {str(e)[:120]}); dùng link gốc")
            c = None
        if c is None and not any(b.get(_key(slug, p, it["name"])) for it in items for p in PLACEMENTS):
            return items
    made = 0
    for it in items:
        it["short"] = {}
        for p in PLACEMENTS:
            k = _key(slug, p, it["name"])
            e = b.get(k)
            if not (e and e["target"] == it["url"]) and c is not None:
                try:
                    r = c.call("create_shortlink", {
                        "target_url": it["url"], "title": f"{it['name']} | {title or slug}"[:150],
                        "campaign": {"channel": tid, "video": slug, "placement": p, "product": it["name"]}})
                except Exception as ex:  # noqa: BLE001
                    log(f"  không tạo được link rút gọn ({str(ex)[:120]}); dùng link gốc")
                    c = None
                    continue
                if not r.get("short_url"):
                    continue
                e = b[k] = {"id": str(r.get("id") or r["short_url"]), "short_url": r["short_url"], "target": it["url"],
                            "video": slug, "placement": p, "product": it["name"], "created": date.today().isoformat(),
                            "clicks": 0}
                made += 1
            if e and e["target"] == it["url"]:
                it["short"][p] = e["short_url"]
    _save(tid, b)
    if made:
        log(f"  {made} link rút gọn mới (đo lượt bấm theo vị trí đặt link)")
    return items


def url_for(item: dict, placement: str) -> str:
    return (item.get("short") or {}).get(placement) or item["url"]


def refresh(tid: str, log=print) -> int:
    """Lấy lượt bấm mới nhất từ website, lưu lịch sử theo ngày."""
    b = book(tid)
    if not b:
        return 0
    c, _ = _client(tid, "get_link_stats")
    if c is None:
        raise RuntimeError("Website của kênh chưa có công cụ get_link_stats (xem docs/website-mcp.md)")
    ids = [e["id"] for e in b.values()]
    got = {}
    for i in range(0, len(ids), 100):
        r = c.call("get_link_stats", {"ids": ids[i:i + 100]})
        got.update({str(x.get("id")): x for x in r.get("links", [])})
    today = date.today().isoformat()
    n = 0
    for e in b.values():
        x = got.get(e["id"])
        if x is None:
            continue
        e["clicks"] = int(x.get("clicks") or 0)
        e.setdefault("history", {})[today] = e["clicks"]
        e["history"] = dict(sorted(e["history"].items())[-120:])
        n += 1
    _save(tid, b)
    (T.ASSETS / tid / "links-checked.txt").write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    log(f"  cập nhật lượt bấm của {n}/{len(b)} link")
    return n


def stale(tid: str, days: int = 7) -> bool:
    f = T.ASSETS / tid / "links-checked.txt"
    if not book(tid):
        return False
    return not f.exists() or (datetime.now() - datetime.fromisoformat(f.read_text(encoding="utf-8").strip())).days >= days


def _views(slug: str) -> int | None:
    f = JOBS / slug / "stats.json"
    if not f.exists():
        return None
    return (json.loads(f.read_text(encoding="utf-8")).get("stats") or {}).get("views")


def missing_products(tid: str) -> list[tuple[str, int]]:
    """Loại sản phẩm kịch bản các video hay nhắc tới mà bạn CHƯA có link khớp (gợi ý nên tìm link của bạn cho nhóm nào)."""
    import monetize

    links = (T.get(tid) or {}).get("affiliate_links") or []
    cnt: Counter = Counter()
    for d in JOBS.iterdir() if JOBS.exists() else []:
        sf = d / "script.json"
        if not d.is_dir() or not sf.exists() or T.job_category(d) != tid:
            continue
        for p in json.loads(sf.read_text(encoding="utf-8")).get("products") or []:
            if not monetize.match_affiliates({"scenes": [], "products": [p]}, links):
                cnt[str(p).strip().lower()[:60]] += 1
    return cnt.most_common(8)


def report_md(tid: str) -> str:
    import groups

    cat = T.require(tid)
    ok, note = groups.affiliate(cat)
    if not ok:
        return "Nhóm nội dung của kênh này không gắn link bán hàng/affiliate." + (f" {note}" if note else "")
    b = book(tid)
    lines = []
    if not b:
        lines.append("Chưa có link rút gọn nào. Khi website của kênh có công cụ `create_shortlink`, bước kit tự tạo link "
                     "riêng cho mỗi video và vị trí (mô tả, bình luận ghim, bài viết) để đếm lượt bấm.")
    else:
        chk = T.ASSETS / tid / "links-checked.txt"
        total = sum(e.get("clicks", 0) for e in b.values())
        lines.append(f"**{total} lượt bấm** trên {len(b)} link" + (f" (cập nhật {chk.read_text(encoding='utf-8')[:16].replace('T', ' ')})"
                                                                 if chk.exists() else " (chưa lấy số liệu)"))
        by_p, by_prod, by_vid = Counter(), Counter(), Counter()
        for e in b.values():
            by_p[e["placement"]] += e.get("clicks", 0)
            by_prod[e["product"]] += e.get("clicks", 0)
            by_vid[e["video"]] += e.get("clicks", 0)
        lines += ["", "| Vị trí | Lượt bấm | Tỉ lệ |", "|---|---|---|"]
        lines += [f"| {PLACEMENTS.get(p, p)} | {n} | {100 * n / total:.0f}% |" if total else f"| {PLACEMENTS.get(p, p)} | 0 | - |"
                  for p, n in by_p.most_common()]
        lines += ["", "| Sản phẩm | Lượt bấm |", "|---|---|"] + [f"| {p} | {n} |" for p, n in by_prod.most_common(10)]
        lines += ["", "| Video | Lượt bấm | Lượt xem | Bấm / 1.000 lượt xem |", "|---|---|---|---|"]
        for v, n in by_vid.most_common(10):
            views = _views(v)
            rate = f"{1000 * n / views:.1f}" if views else "-"
            lines.append(f"| {v} | {n} | {views if views is not None else '-'} | {rate} |")
        tips = []
        if total:
            p, n = by_p.most_common(1)[0]
            tips.append(f"Vị trí hiệu quả nhất: **{PLACEMENTS.get(p, p)}** ({100 * n / total:.0f}% lượt bấm).")
            best = [x for x, k in by_prod.most_common(3) if k]
            if best:
                tips.append("Sản phẩm được bấm nhiều: " + ", ".join(best) + ". Video mới cùng chủ đề nên nhắc tự nhiên tới "
                            "nhóm sản phẩm này (chỉ khi thật sự hữu ích cho người xem).")
        old = defaultdict(int)
        for e in b.values():
            if (date.today() - date.fromisoformat(e["created"])).days >= 14:
                old[e["product"]] += e.get("clicks", 0)
        dead = [p for p, n in old.items() if n == 0]
        if dead:
            tips.append("Đã gắn từ 14 ngày, chưa ai bấm: " + ", ".join(dead[:5]) + ". Xem lại: sản phẩm có đúng nhu cầu người "
                        "xem video đó không, từ khóa ghép link có quá rộng không.")
        if tips:
            lines += ["", "**Gợi ý:**"] + [f"- {t}" for t in tips]
    miss = missing_products(tid)
    if miss:
        lines += ["", "**Video của kênh hay nhắc tới nhưng bạn chưa có link:** "
                  + ", ".join(f"{p} ({n} video)" for p, n in miss)
                  + ". Nếu bạn có link tiếp thị của mình cho nhóm này, thêm ở tab Chủ đề chính."]
    return "\n".join(lines)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 3 or sys.argv[1] != "stats":
        print(__doc__)
        return
    if "--refresh" in sys.argv:
        refresh(sys.argv[2])
    print(report_md(sys.argv[2]))


if __name__ == "__main__":
    main()
