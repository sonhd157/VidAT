"""Tiến độ bật kiếm tiền YouTube của từng kênh (tab Kiếm tiền).

- Ngưỡng ở ypp_rules.json (có ngày hiệu lực + link nguồn); tool tự chọn ngưỡng theo ngày dự kiến nộp đơn.
- Số liệu thật: người đăng ký (YouTube Data API), giờ xem video dài 365 ngày và lượt xem Shorts 90 ngày (YouTube
  Analytics, theo creatorContentType). Đây là ƯỚC TÍNH: YouTube chỉ tính giờ xem "đủ điều kiện" của video công khai.
- Lưu lịch sử mỗi lần cập nhật ở topics/<id>/growth.json -> tốc độ 28 ngày -> ngày dự kiến đạt + gợi ý nên làm gì.

  python growth.py update <id chủ đề>     # lấy số liệu từ YouTube
  python growth.py show <id chủ đề>
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import topics as T

ROOT = Path(__file__).resolve().parent
RULES = ROOT / "ypp_rules.json"


def rules() -> dict:
    return json.loads(RULES.read_text(encoding="utf-8"))


def tiers_for(day: date) -> list[dict]:
    d = day.isoformat()
    return [t for t in rules()["tiers"] if t["from"] <= d <= t.get("until", "9999-12-31")]


def hist_file(tid: str) -> Path:
    return T.ASSETS / tid / "growth.json"


def history(tid: str) -> list[dict]:
    f = hist_file(tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def stale(tid: str, days: int = 7) -> bool:
    h = history(tid)
    return not h or (date.today() - date.fromisoformat(h[-1]["date"])).days >= days


def _save(tid: str, snap: dict) -> None:
    h = [x for x in history(tid) if x["date"] != snap["date"]] + [snap]
    f = hist_file(tid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(sorted(h, key=lambda x: x["date"])[-400:], ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- lấy số liệu
def fetch(tid: str, log=print) -> dict:
    import youtube_upload as Y
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    yt, cat, title = Y.bound_service(tid)
    ch = yt.channels().list(part="statistics", mine=True).execute()["items"][0]["statistics"]
    ya = build("youtubeAnalytics", "v2", credentials=Y.credentials(tid), cache_discovery=False)
    today = date.today()

    def by_type(days: int, metrics: str) -> dict:
        q = dict(ids="channel==MINE", startDate=(today - timedelta(days=days)).isoformat(), endDate=today.isoformat(),
                 metrics=metrics, dimensions="creatorContentType")
        try:
            r = ya.reports().query(**q).execute()
        except HttpError as e:
            Y.check_api(e)
            log(f"  Analytics không trả theo loại nội dung ({e.status_code}); dùng tổng kênh")
            q.pop("dimensions")
            r = ya.reports().query(**q).execute()
            return {"ALL": dict(zip([h["name"] for h in r["columnHeaders"]], (r.get("rows") or [[0] * 9])[0]))}
        names = [h["name"] for h in r["columnHeaders"]]
        return {row[0]: dict(zip(names, row)) for row in r.get("rows", [])}

    y365 = by_type(365, "estimatedMinutesWatched,views")
    d90 = by_type(90, "views")
    d28 = by_type(28, "estimatedMinutesWatched,views,subscribersGained,subscribersLost")
    long_min = sum(v.get("estimatedMinutesWatched", 0) for k, v in y365.items() if k not in ("SHORTS",))
    snap = {"date": today.isoformat(), "fetched": datetime.now().isoformat(timespec="seconds"), "channel": title,
            "subs": int(ch.get("subscriberCount", 0)), "videos": int(ch.get("videoCount", 0)),
            "watch_hours_365": round(long_min / 60, 1),
            "shorts_views_90": int((d90.get("SHORTS") or {}).get("views", 0)),
            "subs_28": int(sum(v.get("subscribersGained", 0) - v.get("subscribersLost", 0) for v in d28.values())),
            "watch_hours_28": round(sum(v.get("estimatedMinutesWatched", 0) for k, v in d28.items() if k != "SHORTS") / 60, 1),
            "shorts_views_28": int((d28.get("SHORTS") or {}).get("views", 0)),
            "split": "ALL" not in y365}
    _save(tid, snap)
    log(f"  {title}: {snap['subs']} người đăng ký, {snap['watch_hours_365']} giờ xem video dài/365 ngày, "
        f"{_n(snap['shorts_views_90'])} lượt xem Shorts/90 ngày")
    return snap


# ---------------------------------------------------------------- tính tiến độ
def _eta(need: float, per_day: float) -> date | None:
    if need <= 0:
        return date.today()
    if per_day <= 0:
        return None
    return date.today() + timedelta(days=int(need / per_day) + 1)


def progress(snap: dict, apply_day: date | None = None) -> list[dict]:
    """Từng bậc, từng con đường: % đạt, còn thiếu, ngày dự kiến đạt theo tốc độ 28 ngày qua."""
    out = []
    if apply_day is None:  # kênh chưa vào chương trình: xét theo ngưỡng tại ngày dự kiến nộp đơn (sớm nhất là hôm nay)
        apply_day = date.today()
        firsts = [p for t in tiers_for(apply_day) for p in [t] if t["id"] == "ads"]
        if firsts and firsts[0].get("until") and snap["subs"] < firsts[0]["subs"]:
            apply_day = date.fromisoformat(firsts[0]["until"]) + timedelta(days=1)  # chưa kịp đủ trước hạn: ngưỡng mới
    for t in tiers_for(apply_day):
        sub_need = t["subs"] - snap["subs"]
        sub_eta = _eta(sub_need, snap.get("subs_28", 0) / 28)
        paths = []
        for p in t["paths"]:
            if p["id"] == "watch":
                have, goal, rate = snap["watch_hours_365"], p["hours"], snap.get("watch_hours_28", 0) / 28
            else:
                have, goal, rate = snap["shorts_views_90"], p["views"], snap.get("shorts_views_28", 0) / 28
            need_day = goal / p["days"]  # cửa sổ trượt: phải giữ được tốc độ này suốt cả cửa sổ
            if p["days"] <= 120:  # cửa sổ ngắn (Shorts 90 ngày): cộng dồn tuyến tính sẽ sai -> so tốc độ
                eta = date.today() + timedelta(days=p["days"]) if rate >= need_day else None
                if have >= goal:
                    eta = date.today()
            else:
                eta = _eta(goal - have, rate)
            both = None if eta is None or sub_eta is None else max(eta, sub_eta)
            paths.append({"id": p["id"], "have": have, "goal": goal, "pct": min(100.0, 100 * have / goal), "eta": both,
                          "rate": rate, "need_day": need_day, "days": p["days"]})
        best = min((p for p in paths if p["eta"]), key=lambda p: p["eta"], default=None)
        out.append({"tier": t["id"], "name": t["name"], "subs": snap["subs"], "subs_goal": t["subs"],
                    "subs_pct": min(100.0, 100 * snap["subs"] / t["subs"]), "paths": paths, "best": best})
    return out


def advice(tid: str, snap: dict, prog: list[dict]) -> list[str]:
    """Gợi ý cụ thể, không cần gọi Claude: dựa trên con đường gần nhất và video kéo giờ xem tốt nhất."""
    from analytics import published_jobs

    tips = []
    ads = next((p for p in prog if p["tier"] == "ads"), None)
    if snap["videos"] == 0:
        return ["Kênh chưa có video công khai: duyệt và đăng 2-3 video dài trong tuần đầu, mỗi video dài cắt 2-3 Shorts."]
    if ads:
        w = next(p for p in ads["paths"] if p["id"] == "watch")
        s = next(p for p in ads["paths"] if p["id"] == "shorts")
        if w["pct"] >= s["pct"]:
            tips.append(f"Con đường gần nhất là GIỜ XEM ({w['pct']:.0f}%): ưu tiên video dài 8-12 phút, chỉ Shorts mới không "
                        "cộng giờ xem; dùng Shorts để kéo người đăng ký và dẫn về video dài.")
        else:
            tips.append(f"Con đường gần nhất là LƯỢT XEM SHORTS ({s['pct']:.0f}%): tăng nhịp Shorts (cắt từ video dài, "
                        "không tốn credit), giữ video dài cho người đăng ký trung thành.")
    if snap.get("subs_28", 0) <= 0:
        tips.append("28 ngày qua người đăng ký không tăng: xem lại câu mở đầu, thumbnail (tab Tối ưu) và lời mời xem tập sau.")
    best = []
    for job in published_jobs(tid):
        f = job / "stats.json"
        if f.exists():
            st = json.loads(f.read_text(encoding="utf-8")).get("stats", {})
            best.append((st.get("estimatedMinutesWatched", 0), job.name, st.get("averageViewPercentage")))
    best.sort(reverse=True)
    if best and best[0][0]:
        m, slug, pct = best[0]
        tips.append(f"Video kéo giờ xem nhất: {slug} ({m / 60:.0f} giờ, xem TB {pct}%). Làm 'phần 2' hoặc series từ video "
                    "này (tab Tối ưu có sẵn đề xuất).")
    import audit

    a = audit.load(tid)
    near = any(t["subs_pct"] >= 60 for t in prog)
    if near and (not a or (date.today() - date.fromisoformat(a["date"][:10])).days > 30):
        tips.append("Kênh đang tiến gần ngưỡng: chạy **Kiểm tra rập khuôn** (bên dưới) trước khi nộp đơn; YouTube từ chối "
                    "kênh có video cùng một khuôn.")
    elif a.get("risk") == "cao":
        tips.append("Lần kiểm tra rập khuôn gần nhất báo rủi ro CAO: sửa các khuôn lặp trước khi nộp đơn.")
    if len(history(tid)) >= 2:
        h = history(tid)
        if h[-1]["videos"] - h[0]["videos"] < 2 and (date.fromisoformat(h[-1]["date"]) - date.fromisoformat(h[0]["date"])).days >= 30:
            tips.append("Ít hơn 2 video mới trong 30 ngày: từ 01/02/2027 kênh cần 2 video dài hoặc 5 Shorts mỗi 90 ngày để "
                        "được coi là còn hoạt động; bật hàng đợi qua đêm theo lịch nội dung.")
    return tips


def report_md(tid: str) -> str:
    cat = T.require(tid)
    h = history(tid)
    r = rules()
    if not h:
        return (f"Kênh **{cat['name']}** chưa có số liệu. Kết nối kênh YouTube rồi bấm **Cập nhật số liệu**.\n\n"
                + _rules_md(r))
    snap = h[-1]
    prog = progress(snap)
    lines = [f"### {snap['channel']} (cập nhật {snap['fetched'][:16].replace('T', ' ')})",
             f"{_n(snap['subs'])} người đăng ký · {snap['videos']} video · {_n(snap['watch_hours_365'])} giờ xem video dài "
             f"(365 ngày) · {_n(snap['shorts_views_90'])} lượt xem Shorts (90 ngày)"
             + ("" if snap.get("split") else " · *(YouTube chưa tách giờ xem theo loại nội dung: số giờ có thể gồm cả Shorts)*")]
    for t in prog:
        lines.append(f"\n**{t['name']}**  \nNgười đăng ký: {_bar(t['subs_pct'])} {_n(t['subs'])}/{_n(t['subs_goal'])}")
        for p in t["paths"]:
            label = "Giờ xem video dài" if p["id"] == "watch" else "Lượt xem Shorts"
            if p["eta"]:
                eta = p["eta"].strftime("%d/%m/%Y")
            elif p["days"] <= 120:
                eta = (f"cần trung bình {_n(round(p['need_day']))}/ngày, hiện {_n(round(p['rate']))}/ngày "
                       f"(gấp {_n(round(p['need_day'] / max(p['rate'], 1)))} lần)")
            else:
                eta = "chưa ước tính được (28 ngày qua chưa tăng)"
            lines.append(f"- {label}: {_bar(p['pct'])} {_n(p['have'])}/{_n(p['goal'])} · dự kiến đạt: {eta}")
    tips = advice(tid, snap, prog)
    if tips:
        lines.append("\n**Nên làm tiếp:**\n" + "\n".join(f"- {x}" for x in tips))
    return "\n".join(lines) + "\n\n" + _rules_md(r)


def _n(x: float) -> str:
    """Số kiểu Việt: 1.234.567 (thập phân dùng dấu phẩy)."""
    t = f"{x:,.1f}" if isinstance(x, float) and x % 1 else f"{x:,.0f}"
    return t.replace(",", "_").replace(".", ",").replace("_", ".")


def _bar(pct: float) -> str:
    n = int(round(pct / 10))
    return "▰" * n + "▱" * (10 - n) + f" {pct:.0f}%"


def _rules_md(r: dict) -> str:
    return (f"<details><summary>Điều kiện (kiểm tra {r['checked']})</summary>\n\n{r['note']}\n\n{r['counts']}\n\n"
            + "\n".join(f"- {x}" for x in r["other"]) + "\n\nNguồn: " + ", ".join(r["sources"]) + "\n</details>")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 3:
        print(__doc__)
        return
    if sys.argv[1] == "update":
        fetch(sys.argv[2])
    print(report_md(sys.argv[2]))


if __name__ == "__main__":
    main()
