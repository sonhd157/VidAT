"""Báo cáo tuần cho mọi kênh đã nối YouTube: lấy số liệu, gom việc cần bạn bấm. Không tự đổi gì trên YouTube.

Lượt xem/lượt thích lấy từ Data API (gần như tức thời); % xem, điểm bỏ đi, CTR lấy từ Analytics (trễ 2-3 ngày).
Hàng đợi qua đêm tự làm mỗi 7 ngày.

  python weekly.py [--offline]
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone

import topics as T
from storage import JOBS

REPORT = JOBS / "weekly-report.md"
STATE = JOBS / "weekly-state.json"


def stale(days: int = 7) -> bool:
    return not REPORT.exists() or datetime.fromtimestamp(REPORT.stat().st_mtime) < datetime.now() - timedelta(days=days)


def _j(f) -> dict:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def live(tid: str, ids: list[str]) -> dict[str, dict]:
    import youtube_upload as Y

    yt = Y.bound_service(tid)[0]
    out = {}
    for n in range(0, len(ids), 50):
        r = yt.videos().list(part="snippet,status,statistics", id=",".join(ids[n:n + 50])).execute()
        out.update({i["id"]: i for i in r.get("items", [])})
    return out


def channel(tid: str, cat: dict, before: dict, refresh: bool, log) -> tuple[list[str], list[str], dict]:
    """(đoạn báo cáo, việc cần bạn bấm, {video id: lượt xem})."""
    import analytics
    import growth
    import optimize
    import planner
    import review_desk as R

    name = cat.get("name", tid)
    lines, todo, views = [f"## {name}", ""], [], {}
    jobs = analytics.published_jobs(tid)
    by_id = {_j(d / "meta.json")["youtube"]["id"]: d for d in jobs}
    info = {}
    if refresh:
        for what, step in (("số liệu video", lambda: analytics.fetch(tid)),
                           ("tiến độ kiếm tiền", lambda: growth.fetch(tid, log=lambda m: None)),
                           ("đề xuất tối ưu", lambda: optimize.run(tid, log=log, fetch=False)),
                           ("bài học", lambda: analytics.stale(tid) and analytics.learn(tid, offline=True))):
            log(f"{name}: {what}...")
            try:
                step()
            except BaseException as e:  # noqa: BLE001  (một bước lỗi vẫn ra được báo cáo)
                lines.append(f"⚠ Chưa lấy được {what}: {str(e)[:200]}")
        try:
            info = live(tid, list(by_id))
        except BaseException as e:  # noqa: BLE001
            lines.append(f"⚠ Chưa đọc được kênh: {str(e)[:200]}")
    public = []
    unscheduled = []
    for vid, job in by_id.items():
        it = info.get(vid)
        if not it:
            continue
        st = it["status"]
        if st["privacyStatus"] == "public":
            n = int(it["statistics"].get("viewCount", 0))
            views[vid] = n
            s = _j(job / "stats.json")
            public.append((n, it["snippet"]["title"], n - before.get(vid, 0), s))
        elif st["privacyStatus"] == "private" and not st.get("publishAt"):
            unscheduled.append(it["snippet"]["title"])
    if public:
        lines += ["| Video | Lượt xem | Tăng từ lần trước | % xem trung bình | Tụt mạnh nhất |", "|---|---|---|---|---|"]
        for n, title, diff, s in sorted(public, key=lambda x: -x[0])[:12]:
            avp = (s.get("stats") or {}).get("averageViewPercentage")
            drop = s.get("drop")
            lines.append(f"| {title[:70].replace('|', '/')} | {n} | +{diff} | {f'{avp:.0f}%' if avp else '-'} | "
                         f"{'giây ' + str(drop['second']) if drop else '-'} |")
    else:
        lines.append("Chưa có video công khai nào đọc được.")
    waiting = [s for label, s in R.inbox(tid) if not label.startswith("[đã duyệt]")]
    if waiting:
        todo.append(f"{name}: {len(waiting)} video chờ bạn duyệt (tab Duyệt)")
    if unscheduled:
        todo.append(f"{name}: {len(unscheduled)} video riêng tư chưa hẹn giờ: " + "; ".join(t[:50] for t in unscheduled[:4]))
    n_opt = len(optimize.pending(tid))
    if n_opt:
        todo.append(f"{name}: {n_opt} đề xuất đổi tiêu đề/làm tiếp video thắng (tab Tối ưu)")
    plan = planner.load(tid)
    now = datetime.now(timezone(timedelta(hours=7))).isoformat()
    ahead = [i for i in plan.get("items", []) if i.get("status") == "planned" and i.get("publish", "") > now]
    if plan.get("items") and not plan.get("approved"):
        todo.append(f"{name}: kế hoạch nội dung chưa duyệt (tab Lịch nội dung)")
    if len(ahead) < 3:
        todo.append(f"{name}: lịch chỉ còn {len(ahead)} video chưa làm, nên lập thêm kế hoạch")
    ins = T.ASSETS / tid / "insights.md"
    if ins.exists():
        lessons = [l for l in ins.read_text(encoding="utf-8").splitlines() if l.startswith("- ")][:4]
        lines += ["", "**Bài học đang áp dụng cho video mới:**", *lessons]
    return lines + [""], todo, views


def build(refresh: bool = True, log=print) -> str:
    before = _j(STATE).get("views", {})
    body, todo, views = [], [], {}
    for t in T.load():
        if not t.get("youtube"):
            continue
        lines, td, v = channel(t["id"], t, before, refresh, log)
        body += lines
        todo += td
        views.update(v)
    head = [f"# Báo cáo tuần {date.today():%d/%m/%Y}", "", "## Việc cần bạn làm", ""]
    head += [f"- {x}" for x in todo] or ["Không có việc nào đang chờ."]
    md = "\n".join(head + [""] + body) + "\n"
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(md, encoding="utf-8")
    if views:
        STATE.write_text(json.dumps({"date": date.today().isoformat(), "views": views}), encoding="utf-8")
    return md


def last() -> str:
    return REPORT.read_text(encoding="utf-8") if REPORT.exists() else "Chưa có báo cáo. Bấm **Làm báo cáo tuần**."


if __name__ == "__main__":
    print(build(refresh="--offline" not in sys.argv))
