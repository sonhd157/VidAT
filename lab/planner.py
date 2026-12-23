"""Lịch nội dung theo series và mùa vụ: mỗi kênh có kế hoạch vài tuần, bạn duyệt một lần, hàng đợi qua đêm tự sản xuất
trước ngày đăng 2-4 ngày.

  python planner.py make <id chủ đề> [--weeks 4] [--launch]   # Claude lập kế hoạch -> topics/<id>/plan.json + plan.md
                                                   # --launch: kênh mới, ưu tiên chủ đề người xem đang tìm + cắt Shorts
  python planner.py show <id chủ đề>
  python planner.py approve <id chủ đề>            # duyệt kế hoạch (hàng đợi chỉ làm kế hoạch đã duyệt)
  python planner.py due <id chủ đề> [--ahead 4]    # các mục đến hạn sản xuất

Đầu vào cho Claude: định hướng kênh, video đã có (tránh trùng), bài học + video thắng từ số liệu kênh (đề xuất "phần 2"),
câu hỏi người xem (tab Bình luận), ý tưởng từ báo cáo ngách, mùa vụ/sự kiện trong khoảng kế hoạch, tiến độ kiếm tiền
(growth.py). Chế độ ra mắt thêm từ khóa thật từ gợi ý tìm kiếm YouTube.
Kế hoạch chỉ là gợi ý: bạn sửa/bỏ mục trước khi duyệt. Không bịa ngày lễ âm lịch ngoài bảng có sẵn bên dưới.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402

from storage import JOBS  # noqa: E402
from storage import ANALYSIS  # noqa: E402
LEAD_DAYS = 2  # sản xuất xong trước ngày đăng ít nhất 2 ngày (còn thời gian duyệt/sửa)

# Ngày cố định (dương lịch) + vài ngày âm lịch đã quy đổi chắc chắn. Không có trong bảng thì không đưa vào kế hoạch.
FIXED = [("01-01", "Tết Dương lịch"), ("03-08", "Quốc tế Phụ nữ 8/3"), ("04-30", "Lễ 30/4"), ("05-01", "Quốc tế Lao động"),
         ("06-01", "Quốc tế Thiếu nhi"), ("06-28", "Ngày Gia đình Việt Nam"), ("07-27", "Thương binh Liệt sĩ 27/7"),
         ("09-02", "Quốc khánh 2/9"), ("10-20", "Phụ nữ Việt Nam 20/10"),
         ("11-20", "Nhà giáo Việt Nam 20/11"), ("12-22", "Đông chí (khoảng 21-22/12)"), ("12-25", "Giáng sinh")]
LUNAR = [("2027-02-06", "Tết Nguyên đán 2027 (mùng 1; ông Công ông Táo 23 tháng Chạp là khoảng một tuần trước)"),
         ("2027-02-20", "Rằm tháng Giêng 2027"), ("2028-01-26", "Tết Nguyên đán 2028 (mùng 1)")]
SEASON = {12: "rét đậm miền Bắc, hanh khô; cuối năm, chuẩn bị Tết", 1: "rét đậm/rét hại miền Bắc; sát Tết",
          2: "Tết, đầu xuân; bắt đầu nồm ẩm miền Bắc", 3: "nồm ẩm, giao mùa (dễ ốm, trơn trượt)",
          4: "giao mùa, bắt đầu nóng", 5: "nắng nóng bắt đầu", 6: "nắng nóng gay gắt; hè (con cháu nghỉ học)",
          7: "nắng nóng, mưa giông; hè", 8: "mưa bão; tháng 7 âm lịch (Vu Lan)", 9: "mưa bão, chuyển thu",
          10: "thu, se lạnh miền Bắc", 11: "chớm đông, khô hanh"}


# kênh tiếng Anh (khán giả Mỹ/Anh/Canada/Úc, Bắc bán cầu là chính)
FIXED_EN = [("01-01", "New Year's Day"), ("02-14", "Valentine's Day"), ("10-01", "International Day of Older Persons"),
            ("10-31", "Halloween"), ("12-25", "Christmas"), ("12-31", "New Year's Eve")]
SEASON_EN = {12: "winter, cold and flu season, holidays", 1: "winter, cold and flu season, new-year resolutions",
             2: "late winter", 3: "early spring", 4: "spring", 5: "late spring", 6: "early summer, heat begins",
             7: "summer heat", 8: "summer heat, back-to-school", 9: "early autumn", 10: "autumn", 11: "late autumn, holidays begin"}


def nth_weekday(y: int, m: int, wd: int, n: int) -> date:
    """n-th weekday (0=Mon) of month; n=-1: last."""
    if n > 0:
        d = date(y, m, 1)
        d += timedelta(days=(wd - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    d = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - wd) % 7)


def events_en(y: int) -> list[tuple[date, str]]:
    labor = nth_weekday(y, 9, 0, 1)
    return [(date.fromisoformat(f"{y}-{md}"), n) for md, n in FIXED_EN] + [
        (nth_weekday(y, 5, 6, 2), "Mother's Day (US/Canada)"), (nth_weekday(y, 6, 6, 3), "Father's Day (US/UK/Canada)"),
        (labor + timedelta(days=6), "National Grandparents Day (US)"), (nth_weekday(y, 11, 3, 4), "Thanksgiving (US)")]


def plan_file(tid: str) -> Path:
    return T.ASSETS / tid / "plan.json"


def load(tid: str) -> dict:
    f = plan_file(tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save(tid: str, plan: dict) -> None:
    f = plan_file(tid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    (f.parent / "plan.md").write_text(to_md(plan), encoding="utf-8")


def season_context(start: date, end: date, lang: str = "vi") -> str:
    lines, seen = [], set()
    season = SEASON if lang == "vi" else SEASON_EN
    d = start
    while d <= end:
        if d.month not in seen:
            seen.add(d.month)
            lines.append(f"- Tháng {d.month}/{d.year}: {season[d.month]}")
        d += timedelta(days=1)
    cands = []
    for y in {start.year, end.year}:
        cands += [(date.fromisoformat(f"{y}-{md}"), n) for md, n in FIXED] if lang == "vi" else events_en(y)
    if lang == "vi":
        cands += [(date.fromisoformat(iso), n) for iso, n in LUNAR]
    ev = [(x, n) for x, n in cands if start - timedelta(days=3) <= x <= end + timedelta(days=21)]
    ev.sort()
    lines += [f"- {x:%d/%m/%Y} ({['T2','T3','T4','T5','T6','T7','CN'][x.weekday()]}): {n}" for x, n in ev]
    return "\n".join(lines) or "(không có sự kiện đáng kể)"


def winners(tid: str, n: int = 5) -> str:
    """Video đã đăng làm tốt nhất (theo % xem trung bình, rồi phút xem) -> gợi ý làm phần 2 / đào sâu."""
    try:
        import analytics

        rows = analytics.collect(tid)
    except Exception:  # noqa: BLE001
        rows = []
    if not rows:
        return "(kênh chưa có số liệu video đã đăng)"
    rows.sort(key=lambda r: (r["stats"].get("averageViewPercentage", 0), r["stats"].get("estimatedMinutesWatched", 0)),
              reverse=True)
    return "\n".join(f"- \"{r['title']}\" ({r['format']}): {r['stats'].get('views', 0)} lượt xem, xem trung bình "
                     f"{r['stats'].get('averageViewPercentage', 0):.0f}%" for r in rows[:n])


def comment_ideas(tid: str, n: int = 8) -> str:
    f = T.ASSETS / tid / "comment-ideas.json"
    if not f.exists():
        return "(chưa có)"
    ideas = json.loads(f.read_text(encoding="utf-8"))
    ideas = ideas.get("ideas", []) if isinstance(ideas, dict) else ideas
    return "\n".join(f"- {i.get('topic') or i.get('title')}: {i.get('why', '')[:120]}" for i in ideas[:n]) or "(chưa có)"


def niche_ideas(tid: str, n: int = 12) -> str:
    out = []
    for d in sorted(ANALYSIS.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True) if ANALYSIS.exists() else []:
        f, dj = d / "analysis.json", d / "data.json"
        if not f.exists():
            continue
        cat = None
        if dj.exists():
            j = json.loads(dj.read_text(encoding="utf-8"))
            cat = (j.get("category") or {}).get("id") if isinstance(j.get("category"), dict) else (j.get("meta") or {}).get("category")
        if cat not in (tid, None):
            continue
        for i in json.loads(f.read_text(encoding="utf-8")).get("ideas", []):
            name = i.get("topic") or i.get("title")
            if name and name not in out:
                out.append(name)
        if len(out) >= n:
            break
    return "\n".join(f"- {x}" for x in out[:n]) or "(chưa có báo cáo ngách)"


def demand(cat: dict, n: int = 30) -> str:
    """Cụm từ người xem đang gõ trên YouTube (gợi ý tìm kiếm công khai). Hạt giống: ý tưởng báo cáo ngách của kênh; chưa có
    thì các cụm trong định hướng kênh."""
    import niche

    hl = "en" if cat.get("lang") == "en" else "vi"
    seeds = [x.lstrip("- ").strip() for x in niche_ideas(cat["id"], 8).splitlines() if not x.startswith("(")]
    if not seeds:
        seeds = [x.strip() for x in re.split(r"[,.;:\n()]", cat.get("desc") or "") if 2 <= len(x.split()) <= 8][:8]
    seeds = seeds or [cat["name"]]
    out: list[str] = []
    tried: set[str] = set()
    for s in seeds[:12]:
        w = re.sub(r"[^\w\s]", " ", s.lower()).split()
        for q in (" ".join(w[:5]), " ".join(w[:4]), " ".join(w[:3])):  # tên ý tưởng dài ít khi khớp gợi ý: rút ngắn dần
            if not q or q in tried:
                continue
            tried.add(q)
            found = niche.suggest(q, hl)
            for kw in found:
                kw = kw.strip().lower()
                if kw and kw not in out:
                    out.append(kw)
            if len(found) >= 5:
                break
        if len(out) >= n:
            break
    return "\n".join(f"- {x}" for x in out[:n]) or "(không lấy được gợi ý tìm kiếm: dựa vào định hướng kênh)"


def progress_hint(tid: str) -> str:
    """Tóm tắt tiến độ kiếm tiền (nếu đã có số liệu) để kế hoạch nghiêng về video dài hay Shorts."""
    try:
        import growth

        h = growth.history(tid)
        if not h:
            return ""
        snap = h[-1]
        prog = growth.progress(snap)
        ads = next((t for t in prog if t["tier"] == "ads"), prog[-1])
        w = next(p for p in ads["paths"] if p["id"] == "watch")
        s = next(p for p in ads["paths"] if p["id"] == "shorts")
        tips = growth.advice(tid, snap, prog)
        return (f"\nTIẾN ĐỘ KIẾM TIỀN (số liệu thật {snap['date']}): {snap['subs']}/{ads['subs_goal']} người đăng ký, "
                f"giờ xem video dài {w['pct']:.0f}%, lượt xem Shorts {s['pct']:.0f}% ngưỡng chia sẻ doanh thu quảng cáo.\n"
                + "\n".join(f"- {x}" for x in tips) + "\n")
    except Exception:  # noqa: BLE001
        return ""


LAUNCH = """
KÊNH MỚI, CHẾ ĐỘ RA MẮT: mục tiêu những tuần đầu là người đăng ký đầu tiên và giờ xem đủ điều kiện kiếm tiền.
- Ưu tiên chủ đề người xem ĐANG TÌM (danh sách TỪ KHÓA bên dưới): tên video bám sát cụm từ người ta gõ, nội dung xem được
  quanh năm, không phụ thuộc tin nóng. Mùa vụ/sự kiện chỉ khi thật sát ngày.
- Video dài là chính (8-12 phút, mỗi video giải quyết trọn một câu hỏi để giữ người xem). Mỗi video dài sẽ tự cắt 3 Shorts
  dẫn về video đó, nên không lập mục "short" riêng trừ khi chủ đề thật sự ngắn.
- Một series trụ cột 4-5 tập rải trong 2 tuần đầu để người xem có lý do đăng ký; mỗi tập trả lời một câu hỏi tìm kiếm.
- Mỗi video một từ khóa chính KHÁC nhau, ghi vào "keyword" (chép đúng cụm từ trong danh sách nếu có).

TỪ KHÓA NGƯỜI XEM ĐANG TÌM (gợi ý tìm kiếm YouTube lấy hôm nay; bỏ qua cụm lạc đề hoặc không hợp định hướng kênh):
{demand}
"""


PROMPT = """Bạn là biên tập viên nội dung kênh YouTube "{channel}". Định hướng kênh: {desc}
KHÁN GIẢ (chủ kênh đặt, ưu tiên hơn mọi nguồn bên dưới): {audience}. Nếu ý tưởng, từ khóa, báo cáo ngách hay video cũ ghi
độ tuổi hoặc đối tượng khác (vd "sau tuổi 60" trong khi kênh nhắm từ 50), viết lại chủ đề theo khán giả này.
Hôm nay {today}. Hãy lập KẾ HOẠCH NỘI DUNG {weeks} tuần, mỗi khung giờ đăng dưới đây đúng MỘT video:
{slots}

Mục tiêu: người xem có lý do xem tiếp (series nhiều tập), nội dung đúng lúc (mùa vụ, sự kiện), và làm tiếp cái đã thắng.

MÙA VỤ / SỰ KIỆN trong khoảng này (chỉ dùng các mục này, không tự thêm ngày lễ khác):
{season}

VIDEO KÊNH ĐÃ CÓ (không làm trùng, chỉ làm "phần 2"/đào sâu khi có lý do):
{existing}

VIDEO ĐÃ ĐĂNG LÀM TỐT NHẤT (số liệu thật):
{winners}

BÀI HỌC TỪ SỐ LIỆU KÊNH:
{lessons}

CÂU HỎI CỦA NGƯỜI XEM (tab Bình luận):
{comments}

Ý TƯỞNG TỪ BÁO CÁO NGÁCH:
{niche}
{progress}{launch}
YÊU CẦU:
- 1-3 series, mỗi series 3-5 tập nối tiếp có logic (tập sau dựa trên tập trước), tên series ngắn dễ nhớ; phần còn lại là video
  lẻ theo mùa/sự kiện. Video về một ngày lễ phải đăng TRƯỚC ngày đó 3-10 ngày.
- Mỗi mục: chủ đề cụ thể (như tên video), định dạng "long" (video dài, ghi số phút 6-12) hoặc "short". {fmt_rule}
- "angle": góc nhìn/điểm khác biệt trong 1 câu. "reason": vì sao làm lúc này (mùa vụ, sự kiện, số liệu, câu hỏi người xem,
  ngách, từ khóa tìm kiếm). Không giật tít, không hứa hẹn quá mức, bám đúng định hướng kênh và quy tắc nhóm nội dung bên
  dưới. Không viện dẫn dữ liệu không có ở trên (vd "người xem hay hỏi" khi chưa có câu hỏi người xem).
- "next_hint" của tập trong series: một câu giới thiệu tập sau (để cuối video nhắc người xem xem tiếp); tập cuối để trống.
Chỉ trả JSON: {{"series": [{{"name": "...", "why": "..."}}], "items": [{{"slot": 1, "topic": "...", "format": "long",
"minutes": 8, "series": "tên series hoặc rỗng", "episode": 1, "angle": "...", "reason": "...", "next_hint": "...",
"keyword": "từ khóa chính hoặc rỗng"}}],
"notes": "nhận xét ngắn về kế hoạch"}}"""


FMT_RULE = {"long": "Kênh này ưu tiên video dài, Shorts sẽ được cắt từ video dài nên chỉ dùng \"short\" khi chủ đề thật "
                    "sự ngắn.",
            "short": "Kênh này chủ yếu làm Shorts (30-60 giây): dùng \"short\" là chính, \"long\" khi chủ đề cần giải thích "
                     "kỹ.",
            "mix": "Cân bằng video dài và Shorts theo chủ đề."}


def backlog_text(cat: dict) -> str:
    """Danh sách chủ đề chủ kênh tự chọn (topics.json: backlog): ưu tiên lấy từ đây, đủ độ lớn để làm video chính."""
    b = [str(x).strip() for x in (cat.get("backlog") or []) if str(x).strip()]
    if not b:
        return ""
    return ("\nDANH SÁCH CHỦ ĐỀ CHỦ KÊNH ĐÃ CHỌN (ưu tiên lấy từ đây, mỗi mục tối đa một video, bỏ mục đã có video; xen kẽ "
            "'Money Math' với video chính nếu kênh có hai dạng; viết lại tiêu đề cho hợp góc nhìn kênh):\n- " + "\n- ".join(b))


def make(tid: str, weeks: int = 4, log=print, launch: bool = False, prefer: str = "long") -> dict:
    import analyzer
    import dedupe
    import review_desk as R
    from analytics import insights_text

    cat = T.require(tid)
    sch = T.schedule(cat)
    per_week = max(1, len(sch["days"]))
    old = load(tid)
    keep = [i for i in old.get("items", []) if i.get("status") in ("queued", "made", "waiting")]  # đã sản xuất: giữ nguyên
    taken = {i["publish"][:16] for i in keep}
    slots = [s for s in R.free_slots(tid, per_week * weeks + len(keep)) if s[:16] not in taken][:per_week * weeks]
    short_slots: set[str] = set()  # khung lấy từ lịch Shorts riêng của kênh: mục ở đó bắt buộc là Short
    s_days = (sch.get("shorts") or {}).get("days") or []
    if prefer in ("short", "mix") and s_days:
        n = len(s_days) * weeks
        short_slots = set([s for s in R.free_slots(tid, n + len(keep), kind="short")
                           if s[:16] not in taken and s not in slots][:n])
        slots = sorted([*slots, *short_slots])
    if not slots:
        raise SystemExit("Không có khung giờ đăng trống (xem lịch đăng ở tab Chủ đề chính)")
    start, end = datetime.fromisoformat(slots[0]).date(), datetime.fromisoformat(slots[-1]).date()
    log(f"Lập kế hoạch {len(slots)} video ({start:%d/%m} - {end:%d/%m}) cho kênh '{cat['name']}'"
        + (" (chế độ ra mắt)" if launch else "") + "...")
    import groups

    launch_txt = LAUNCH.format(demand=demand(cat)) if launch else ""
    prompt = PROMPT.format(
        channel=cat.get("channel") or cat["name"], desc=(cat.get("desc") or cat["name"])[:900],
        audience=(cat.get("audience") or "theo định hướng kênh").strip()[:200],
        today=f"{date.today():%d/%m/%Y}", weeks=weeks,
        slots="\n".join(f"{k}. {R.slot_label(s)}" + (' (khung Shorts: format bắt buộc là "short")' if s in short_slots else "")
                        for k, s in enumerate(slots, 1)),
        season=season_context(start, end, cat.get("lang", "vi")) + ("\nMùa vụ/sự kiện riêng của nhóm nội dung kênh: " + __import__("groups").seasons(cat) if __import__("groups").seasons(cat) else ""),
        existing=dedupe.titles_for_prompt(tid) or "(chưa có)",
        winners=winners(tid), lessons=insights_text(tid, 1500) or "(chưa có)",
        comments=comment_ideas(tid), niche=niche_ideas(tid) + backlog_text(cat), progress=progress_hint(tid), launch=launch_txt,
        fmt_rule=FMT_RULE.get(prefer, FMT_RULE["long"]))
    import i18n

    prompt += groups.block(cat, "script") + i18n.viewer_note(cat.get("lang", "vi"))
    res = analyzer.ask_claude(prompt, timeout=900)
    items = []
    for it in res.get("items", []):
        try:
            k = int(it.get("slot", 0))
        except (TypeError, ValueError):
            continue
        topic = re.sub(r"\s+", " ", str(it.get("topic", ""))).strip()[:150]
        if not (1 <= k <= len(slots)) or not topic or any(x["publish"] == slots[k - 1] for x in items):
            continue
        fmt = "short" if str(it.get("format", "")).lower().startswith("short") else "long"
        try:
            minutes = max(3.0, min(12.0, float(it.get("minutes") or 8)))
        except (TypeError, ValueError):
            minutes = 8.0
        pub = slots[k - 1]
        if pub in short_slots:
            fmt = "short"
        item = {"id": f"p{datetime.fromisoformat(pub):%m%d}-{len(items) + 1:02d}", "publish": pub,
                "produce_by": (datetime.fromisoformat(pub) - timedelta(days=LEAD_DAYS)).date().isoformat(),
                "topic": topic, "format": fmt, "minutes": minutes if fmt == "long" else None,
                "series": str(it.get("series") or "").strip()[:60], "episode": it.get("episode") if it.get("series") else None,
                "angle": str(it.get("angle", "")).strip()[:240], "reason": str(it.get("reason", "")).strip()[:320],
                "next_hint": str(it.get("next_hint", "")).strip()[:200], "status": "planned", "slug": None,
                "keyword": str(it.get("keyword") or "").strip()[:80], "shorts_after": launch and fmt == "long"}
        near = dedupe.similar_titles(topic, tid)
        if near:
            item["dup"] = f"gần giống '{near[0][1][:60]}' ({near[0][2]:.0%})"
        items.append(item)
    # trùng nhau trong chính kế hoạch
    for a in items:
        for b in items:
            if a is not b and a["id"] < b["id"] and dedupe.tri_sim(a["topic"], b["topic"]) >= dedupe.TITLE_LIMIT:
                b["dup"] = f"gần giống mục {a['id']} trong kế hoạch"
    items.sort(key=lambda x: x["publish"])
    link_series(items)
    plan = {"category": tid, "created": datetime.now().isoformat(timespec="seconds"), "weeks": weeks, "launch": launch,
            "approved": None, "series": res.get("series", []), "notes": str(res.get("notes", ""))[:600],
            "items": keep + items}
    save(tid, plan)
    log(f"  {len(items)} mục, {len({i['series'] for i in items if i['series']})} series"
        + (f", {sum(1 for i in items if i.get('dup'))} mục có cảnh báo trùng" if any(i.get("dup") for i in items) else ""))
    return plan


def add_item(tid: str, topic: str, fmt: str = "long", minutes: float | None = 8, reason: str = "",
             series: str = "", angle: str = "") -> dict:
    """Thêm một mục vào lịch (vd 'phần 2' của video thắng) ở khung giờ trống gần nhất. Kế hoạch đã duyệt thì mục
    này được sản xuất như các mục khác; chưa duyệt thì chờ duyệt cùng kế hoạch."""
    import review_desk as R

    plan = load(tid) or {"category": tid, "created": datetime.now().isoformat(timespec="seconds"), "weeks": 0,
                         "approved": None, "series": [], "notes": "", "items": []}
    used = {i["publish"][:16] for i in plan["items"] if i.get("status") != "skipped"}
    slot = next((x for x in R.free_slots(tid, 30) if x[:16] not in used), None)
    if not slot:
        raise ValueError("Không còn khung giờ đăng trống trong 30 khung tới")
    fmt = "short" if fmt.startswith("short") else "long"
    item = {"id": f"p{datetime.fromisoformat(slot):%m%d}-{len(plan['items']) + 1:02d}", "publish": slot,
            "produce_by": (datetime.fromisoformat(slot) - timedelta(days=LEAD_DAYS)).date().isoformat(),
            "topic": topic.strip()[:200], "format": fmt, "minutes": (minutes or 8) if fmt == "long" else None,
            "series": series.strip()[:60], "episode": None, "angle": angle.strip()[:240], "reason": reason.strip()[:320],
            "next_hint": "", "status": "planned", "slug": None, "added": "tối ưu sau đăng"}
    plan["items"].append(item)
    plan["items"].sort(key=lambda x: x["publish"])
    link_series([i for i in plan["items"] if i["status"] != "skipped"])
    save(tid, plan)
    return item


def insert_now(tid: str, item_id: str | None = None, topic: str = "", fmt: str = "short",
               minutes: float | None = 8) -> tuple[dict, int]:
    """"Làm ngay": đưa một mục (có sẵn hoặc chủ đề mới) lên khung đăng trống gần nhất. Mục chưa làm đang giữ khung đó bị
    đẩy lùi sang khung kế tiếp (dây chuyền); mục đang làm/đã làm giữ nguyên. Trả (mục, số mục bị đẩy lùi)."""
    import review_desk as R

    plan = load(tid) or {"category": tid, "created": datetime.now().isoformat(timespec="seconds"), "weeks": 0,
                         "approved": None, "series": [], "notes": "", "items": []}
    if item_id:
        item = next((i for i in plan["items"] if i["id"] == item_id and i["status"] in ("planned", "failed")), None)
        if not item:
            raise ValueError("Mục này không còn ở trạng thái chờ làm, bấm Tải lại")
    else:
        topic = re.sub(r"\s+", " ", topic or "").strip()[:200]
        if not topic:
            raise ValueError("Nhập chủ đề mới hoặc chọn một mục trong kế hoạch")
        fmt = "short" if fmt.startswith("short") else "long"
        now = datetime.now()
        item = {"id": f"p{now:%m%d}-n{now:%H%M%S}", "topic": topic, "format": fmt,
                "minutes": float(minutes or 8) if fmt == "long" else None, "series": "", "episode": None, "angle": "",
                "reason": "chèn bằng Làm ngay", "next_hint": "", "slug": None, "added": "làm ngay"}

    def free(kind: str) -> list[str]:
        return R.free_slots(tid, 60, kind=kind)

    others = [i for i in plan["items"] if i is not item]
    used = {i["publish"][:16] for i in others if i["status"] not in ("planned", "skipped")}
    slot = next((s for s in free(item["format"]) if s[:16] not in used), None)
    if not slot:
        raise ValueError("Không còn khung giờ đăng trống (xem lịch đăng ở tab Chủ đề chính)")

    def put(i: dict, s: str) -> None:
        i["publish"] = s
        i["produce_by"] = (datetime.fromisoformat(s) - timedelta(days=LEAD_DAYS)).date().isoformat()

    put(item, slot)
    item["status"] = "planned"
    used.add(slot[:16])
    moved = 0
    for i in sorted((x for x in others if x["status"] == "planned"), key=lambda x: x["publish"]):
        if i["publish"][:16] in used:
            nxt = next((s for s in free(i["format"]) if s > i["publish"] and s[:16] not in used), None)
            if nxt:
                put(i, nxt)
                moved += 1
        used.add(i["publish"][:16])
    plan["items"] = sorted([*others, item], key=lambda x: x["publish"])
    link_series([i for i in plan["items"] if i["status"] != "skipped"])
    save(tid, plan)
    return item, moved


def restore(tid: str, ids: list[str]) -> tuple[int, int]:
    """Bật lại mục đã bỏ. Khung cũ đã qua hoặc đã có mục khác thì chuyển sang khung trống kế tiếp. Trả (số bật lại,
    số phải đổi ngày)."""
    import review_desk as R

    plan = load(tid)
    items = plan.get("items", [])
    back = sorted((i for i in items if i["id"] in (ids or []) and i["status"] == "skipped"), key=lambda x: x["publish"])
    used = {i["publish"][:16] for i in items if i["status"] != "skipped"}
    now = datetime.now().astimezone()
    moved = 0
    for i in back:
        if i["publish"][:16] in used or datetime.fromisoformat(i["publish"]) - now < timedelta(hours=2):
            slot = next((s for s in R.free_slots(tid, 60, kind=i["format"]) if s[:16] not in used), None)
            if not slot:
                continue  # hết khung trống: để nguyên trạng thái bỏ
            i["publish"] = slot
            i["produce_by"] = (datetime.fromisoformat(slot) - timedelta(days=LEAD_DAYS)).date().isoformat()
            moved += 1
        i["status"] = "planned"
        used.add(i["publish"][:16])
    done = sum(1 for i in back if i["status"] == "planned")
    if done:
        items.sort(key=lambda x: x["publish"])
        link_series([i for i in items if i["status"] != "skipped"])
        save(tid, plan)
    return done, moved


def tidy(tid: str, apply: bool = False, now: datetime | None = None) -> tuple[int, list[tuple[dict, str]]]:
    """Dọn lịch: xóa hẳn mục đã bỏ và dồn các mục chưa làm lên khung đăng trống sớm nhất, giữ nguyên thứ tự. Mục đang
    làm/đã làm giữ ngày. Khung mới cách ít nhất LEAD_DAYS ngày để còn kịp sản xuất (mục vốn đã gần hơn thì giữ ngày).
    apply=False chỉ xem trước. Trả (số mục xóa, [(mục, ngày đăng cũ)] của các mục đổi ngày)."""
    import review_desk as R

    plan = load(tid)
    items = plan.get("items", [])
    off = [i for i in items if i.get("status") == "skipped"]
    keep = [i for i in items if i.get("status") != "skipped"]
    move = sorted((i for i in keep if i.get("status") in ("planned", "failed")), key=lambda x: x["publish"])
    used = {i["publish"][:16] for i in keep if i not in move}
    now = now or datetime.now().astimezone()
    free = {k: R.free_slots(tid, 120, now=now + timedelta(days=LEAD_DAYS), kind=k) for k in {i["format"] for i in move}}
    moved: list[tuple[dict, str]] = []
    for i in move:
        old = i["publish"]
        slot = next((s for s in free[i["format"]] if s[:16] not in used), None)
        near = datetime.fromisoformat(old) - now >= timedelta(hours=2) and old[:16] not in used
        if slot is None or (near and old < slot):
            slot = old
        used.add(slot[:16])
        if slot != old:
            i["publish"] = slot
            i["produce_by"] = (datetime.fromisoformat(slot) - timedelta(days=LEAD_DAYS)).date().isoformat()
            moved.append((i, old))
    if apply and (off or moved):
        f = plan_file(tid)
        f.with_name("plan.truoc-don.json").write_bytes(f.read_bytes())  # lỡ tay thì còn bản trước khi dọn
        plan["items"] = sorted(keep, key=lambda x: x["publish"])
        link_series(plan["items"])
        save(tid, plan)
    return len(off), moved


def link_series(items: list[dict]) -> None:
    """Đánh lại số tập theo thứ tự ngày đăng; tập sau biết tên tập trước (cuối video nhắc xem tiếp)."""
    by: dict[str, list[dict]] = {}
    for i in sorted(items, key=lambda x: x["publish"]):
        if i.get("series"):
            by.setdefault(i["series"], []).append(i)
    for eps in by.values():
        for n, i in enumerate(eps, 1):
            i["episode"] = n
            i["next_topic"] = eps[n]["topic"] if n < len(eps) else None
            if n == len(eps):
                i["next_hint"] = ""


def to_md(plan: dict) -> str:
    import review_desk as R

    st = {"planned": "chờ làm", "queued": "đang làm", "made": "đã làm", "waiting": "chờ hình", "failed": "lỗi", "skipped": "bỏ"}
    lines = [f"# Kế hoạch nội dung ({len(plan.get('items', []))} video)", "",
             f"Lập lúc {plan.get('created', '')[:16].replace('T', ' ')}. "
             + (f"**Đã duyệt** {plan['approved'][:10]}." if plan.get("approved") else "**Chưa duyệt.**"), ""]
    if plan.get("series"):
        lines += ["## Series", ""] + [f"- **{s.get('name')}**: {s.get('why', '')}" for s in plan["series"]] + [""]
    if plan.get("notes"):
        lines += [f"> {plan['notes']}", ""]
    if plan.get("launch"):
        lines += ["**Chế độ ra mắt kênh:** chủ đề theo từ khóa người xem đang tìm; mỗi video dài tự cắt 3 Shorts.", ""]
    lines += ["## Lịch", "", "| Ngày đăng | Video | Series | Lý do | Trạng thái |", "|---|---|---|---|---|"]
    for i in plan.get("items", []):
        fmt = f"dài {i['minutes']:g}′" if i["format"] == "long" and i.get("minutes") else ("Short" if i["format"] == "short" else "dài")
        ser = f"{i['series']} #{i['episode']}" if i.get("series") else ""
        warn = f" ⚠ {i['dup']}" if i.get("dup") else ""
        warn += f" · từ khóa: *{i['keyword']}*" if i.get("keyword") else ""
        warn += " · +3 Shorts" if i.get("shorts_after") else ""
        lines.append(f"| {R.slot_label(i['publish'])} | **{i['topic']}** ({fmt}){warn} | {ser} | {i.get('reason', '')} | "
                     f"{st.get(i.get('status'), i.get('status'))} |")
    return "\n".join(lines) + "\n"


def approve(tid: str, drop: list[str] | None = None) -> dict:
    plan = load(tid)
    if not plan:
        raise SystemExit("Chưa có kế hoạch")
    for i in plan["items"]:
        if i["id"] in (drop or []) and i["status"] == "planned":
            i["status"] = "skipped"
    link_series([i for i in plan["items"] if i["status"] != "skipped"])
    plan["approved"] = datetime.now().isoformat(timespec="seconds")
    save(tid, plan)
    return plan


def due(tid: str, ahead: int = 4, now: datetime | None = None) -> list[dict]:
    """Mục chưa làm, kế hoạch đã duyệt, ngày đăng trong `ahead` ngày tới (cộng thời gian chờ duyệt), sớm nhất trước."""
    plan = load(tid)
    if not plan.get("approved"):
        return []
    now = now or datetime.now().astimezone()
    out = []
    for i in plan["items"]:
        if i["status"] != "planned":
            continue
        pub = datetime.fromisoformat(i["publish"])
        if pub - now <= timedelta(days=ahead + LEAD_DAYS) and pub > now:
            out.append(i)
    return sorted(out, key=lambda x: x["publish"])


def mark(tid: str, item_id: str, status: str, slug: str | None = None) -> None:
    plan = load(tid)
    for i in plan.get("items", []):
        if i["id"] == item_id:
            i["status"] = status
            if slug:
                i["slug"] = slug
    save(tid, plan)


def item_args(i: dict) -> list[str]:
    """Tham số pipeline cho một mục kế hoạch."""
    a = ["--format", i["format"]] + (["--minutes", f"{i['minutes']:g}"] if i["format"] == "long" and i.get("minutes") else [])
    a += ["--planned-slot", i["publish"], "--plan-item", i["id"]]
    angle = i.get("angle", "") + (f" (từ khóa tìm kiếm chính: {i['keyword']})" if i.get("keyword") else "")
    if angle.strip():
        a += ["--angle", angle.strip()]
    if i.get("shorts_after") and i["format"] == "long":
        a += ["--shorts-after"]
    if i.get("series"):
        a += ["--series", i["series"], "--episode", str(i.get("episode") or 1)]
        if i.get("next_topic"):
            a += ["--next-topic", i["next_topic"]]
    return a


def main() -> None:
    ap = argparse.ArgumentParser(description="Lịch nội dung theo series và mùa vụ")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("category")
    m.add_argument("--weeks", type=int, default=4)
    m.add_argument("--launch", action="store_true", help="kênh mới: chủ đề theo từ khóa đang được tìm, cắt Shorts")
    m.add_argument("--prefer", choices=list(FMT_RULE), default="long", help="định dạng ưu tiên")
    for c in ("show", "approve"):
        sub.add_parser(c).add_argument("category")
    d = sub.add_parser("due")
    d.add_argument("category")
    d.add_argument("--ahead", type=int, default=4)
    a = ap.parse_args()
    if a.cmd == "make":
        print(to_md(make(a.category, a.weeks, launch=a.launch, prefer=a.prefer)))
    elif a.cmd == "show":
        print(to_md(load(a.category)) if load(a.category) else "Chưa có kế hoạch")
    elif a.cmd == "approve":
        approve(a.category)
        print("Đã duyệt kế hoạch")
    elif a.cmd == "due":
        for i in due(a.category, a.ahead):
            print(i["id"], i["publish"], i["topic"])


if __name__ == "__main__":
    main()
