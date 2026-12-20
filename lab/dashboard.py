"""Bảng chi phí và hiệu quả: mỗi video (credit Flow, lượt gọi Claude, thời gian làm) đặt cạnh số liệu YouTube
(lượt xem, giờ xem, % xem, CTR, người đăng ký) để biết kiểu video nào đáng làm.

Chi phí lấy từ jobs/<video>/usage.json (video làm từ bản này trở đi); video cũ hơn thì ước tính từ số clip Flow (~).
Số liệu YouTube lấy từ stats.json (tab Thống kê -> Tải số liệu YouTube, hoặc python analytics.py fetch <chủ đề>).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import topics as T

JOBS = Path(__file__).resolve().parent / "jobs"
CLIP_CREDITS = 10  # Veo 3.1 Lite: 10 credit / clip 8 giây (ảnh Nano Banana: 0)

COLS = ["Video", "Ngày", "Loại", "Dài (phút)", "Credit Flow", "Gọi Claude", "Làm (phút)", "Trạng thái",
        "Lượt xem", "Giờ xem", "% xem TB", "CTR %", "+Đăng ký", "Xem / 10 credit"]


def _j(f: Path) -> dict:
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except Exception:  # noqa: BLE001
        return {}


def job_row(job: Path) -> dict:
    s, m, u, st = _j(job / "script.json"), _j(job / "meta.json"), _j(job / "usage.json"), _j(job / "stats.json")
    tm = _j(job / "timing.json")
    clips = len(list((job / "flow").glob("scene-*.mp4"))) if (job / "flow").exists() else 0
    imgs = len(list((job / "img").glob("scene-*.*"))) if (job / "img").exists() else 0
    credits = u.get("flow_credits")
    est = credits is None
    if est:
        credits = clips * CLIP_CREDITS
    fmt = "dài" if s.get("format") == "long" else "Shorts"
    visual = "clip Flow" if clips >= max(3, imgs) else ("ảnh Flow" if imgs else "đồ họa")
    stats = st.get("stats", st)
    views = stats.get("views")
    when = datetime.fromtimestamp((job / "script.json").stat().st_mtime) if (job / "script.json").exists() else None
    return {
        "slug": job.name, "title": m.get("title") or s.get("title") or job.name, "date": when,
        "kind": f"{fmt} · {visual}", "minutes": round((tm.get("total") or 0) / 60, 1),
        "credits": credits, "credits_est": est, "claude": u.get("claude_calls"),
        "work_min": round(sum((u.get("stage_seconds") or {}).values()) / 60) if u.get("stage_seconds") else None,
        "state": (m.get("youtube") and "đã đăng") or {"approved": "đã duyệt", "needs_fix": "cần sửa"}.get(
            (m.get("approval") or {}).get("status"), "chờ duyệt"),
        "views": views, "watch_h": round(stats["estimatedMinutesWatched"] / 60, 1) if stats.get("estimatedMinutesWatched") else None,
        "avg_pct": stats.get("averageViewPercentage"), "ctr": stats.get("videoThumbnailImpressionsClickRate"),
        "subs": stats.get("subscribersGained"),
    }


def rows(tid: str | None) -> list[dict]:
    out = []
    for job in sorted(p for p in JOBS.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
        if not (job / "script.json").exists():
            continue
        if tid and T.job_category(job) != tid:
            continue
        out.append(job_row(job))
    return sorted(out, key=lambda r: r["date"] or datetime.min, reverse=True)


def table(tid: str | None) -> list[list]:
    def f(x, suf=""):
        return "-" if x is None else f"{x}{suf}"
    data = []
    for r in rows(tid):
        per = round(r["views"] / max(1, r["credits"]) * 10) if r["views"] is not None and r["credits"] else None
        data.append([r["title"][:70], r["date"].strftime("%d/%m") if r["date"] else "-", r["kind"], r["minutes"],
                     ("~" if r["credits_est"] else "") + str(r["credits"]), f(r["claude"]), f(r["work_min"]), r["state"],
                     f(r["views"]), f(r["watch_h"]), f(r["avg_pct"]), f(r["ctr"]), f(r["subs"]),
                     "-" if per is None else (str(per) if r["credits"] else "∞ (0 credit)")])
    return data


def summary(tid: str | None) -> str:
    rs = rows(tid)
    if not rs:
        return "Chưa có video nào."
    groups: dict[str, list[dict]] = {}
    for r in rs:
        groups.setdefault(r["kind"], []).append(r)
    L = ["| Loại | Số video | Credit TB | Làm TB (phút) | Lượt xem TB | % xem TB |", "|---|---|---|---|---|---|"]
    for k, g in sorted(groups.items()):
        def avg(key):
            v = [x[key] for x in g if x[key] is not None]
            return round(sum(v) / len(v), 1) if v else "-"
        L.append(f"| {k} | {len(g)} | {avg('credits')} | {avg('work_min')} | {avg('views')} | {avg('avg_pct')} |")
    tot = sum(r["credits"] or 0 for r in rs)
    pub = [r for r in rs if r["views"] is not None]
    L += ["", f"Tổng credit Flow đã dùng (gồm ước tính ~): **{tot}**. Video có số liệu YouTube: **{len(pub)}/{len(rs)}**."]
    if len(pub) < 3:
        L.append("Cần ít nhất 3 video đã đăng có số liệu thì so sánh mới có ý nghĩa.")
    return "\n".join(L)
