"""Vòng phản hồi từ số liệu kênh: đọc YouTube Analytics (API chính thức, miễn phí, dùng chung lần kết nối kênh) cho các
video tool đã đăng, tìm cảnh khiến người xem bỏ đi, rồi Claude rút ra "bài học" lưu ở topics/<id>/insights.md.
Bước viết kịch bản và tìm ngách tự đọc file này để làm video sau tốt hơn.

  python analytics.py fetch <id chủ đề>     # lấy số liệu -> jobs/<slug>/stats.json
  python analytics.py learn <id chủ đề>     # fetch + Claude tổng hợp bài học -> topics/<id>/insights.md
  python analytics.py learn <id> --offline  # chỉ tổng hợp từ stats.json đã có (không gọi API)

Cần kết nối lại kênh một lần sau khi cập nhật (thêm quyền đọc Analytics, chỉ đọc).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402

from storage import JOBS  # noqa: E402
MIN_VIDEOS = 3  # ít hơn thì chưa đủ để rút bài học
MIN_VIEWS = 30  # video ít lượt xem hơn thì % xem chỉ là ngẫu nhiên, không tính

BASE_METRICS = "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained"
REACH_METRICS = "videoThumbnailImpressions,videoThumbnailImpressionsClickRate"


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def published_jobs(tid: str) -> list[Path]:
    out = []
    for d in JOBS.iterdir() if JOBS.exists() else []:
        m = d / "meta.json"
        if d.is_dir() and m.exists() and T.job_category(d) == tid:
            yt = json.loads(m.read_text(encoding="utf-8")).get("youtube", {})
            if yt.get("id"):
                out.append(d)
    return out


def drop_scene(job: Path, curve: list[tuple[float, float]]) -> dict | None:
    """Điểm tụt người xem mạnh nhất (bỏ 5% đầu) -> cảnh tương ứng theo timing.json."""
    tf = job / "timing.json"
    if len(curve) < 5 or not tf.exists():
        return None
    timing = json.loads(tf.read_text(encoding="utf-8"))
    total = timing.get("total") or 1
    worst, at = 0.0, None
    for (x0, y0), (x1, y1) in zip(curve, curve[1:]):
        if x0 >= 0.05 and y0 - y1 > worst:
            worst, at = y0 - y1, x1
    if at is None:
        return None
    sec = at * total
    idx = max((i for i, s in enumerate(timing["scenes"]) if s["start"] <= sec), default=0)
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    sc = script["scenes"][idx]
    return {"second": round(sec), "drop": round(worst, 3), "scene": idx + 1, "text": sc["text"][:200]}


def fetch(tid: str) -> list[dict]:
    import youtube_upload as Y
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    Y.bound_service(tid)  # kiểm tra token đúng kênh của chủ đề
    ya = build("youtubeAnalytics", "v2", credentials=Y.credentials(tid), cache_discovery=False)
    jobs = published_jobs(tid)
    if not jobs:
        log("Chưa có video nào của chủ đề này đã đăng qua tool.")
        return []
    end = date.today().isoformat()
    rows = []
    for job in jobs:
        meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
        vid = meta["youtube"]["id"]
        start = (meta["youtube"].get("uploaded") or "2020-01-01")[:10]
        q = dict(ids="channel==MINE", startDate=start, endDate=end, filters=f"video=={vid}")
        stats = {}
        for metrics in (BASE_METRICS + "," + REACH_METRICS, BASE_METRICS):
            try:
                r = ya.reports().query(metrics=metrics, **q).execute()
                if r.get("rows"):
                    stats = dict(zip([h["name"] for h in r["columnHeaders"]], r["rows"][0]))
                break
            except HttpError as e:
                Y.check_api(e)  # dừng ngay, không ghi số 0 giả vào stats.json
                if metrics == BASE_METRICS:
                    log(f"  {job.name}: lỗi Analytics ({e.status_code})")
        curve = []
        try:
            r = ya.reports().query(metrics="audienceWatchRatio", dimensions="elapsedVideoTimeRatio", **q).execute()
            curve = [(float(a), float(b)) for a, b in r.get("rows", [])]
        except HttpError:
            pass
        rec = {"slug": job.name, "video_id": vid, "fetched": datetime.now().isoformat(timespec="seconds"),
               "stats": stats, "retention": curve, "drop": drop_scene(job, curve)}
        (job / "stats.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        rows.append(rec)
        log(f"  {job.name}: {stats.get('views', 0)} view, xem TB {stats.get('averageViewPercentage', '?')}%")
    return rows


def collect(tid: str) -> list[dict]:
    """Ghép số liệu + đặc điểm video (định dạng, độ dài, câu mở đầu, tiêu đề) để Claude so sánh."""
    out = []
    for job in published_jobs(tid):
        sf = job / "stats.json"
        if not sf.exists():
            continue
        st = json.loads(sf.read_text(encoding="utf-8"))
        script = json.loads((job / "script.json").read_text(encoding="utf-8"))
        meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
        timing = json.loads((job / "timing.json").read_text(encoding="utf-8")) if (job / "timing.json").exists() else {}
        out.append({"slug": job.name, "title": meta.get("title"), "format": script.get("format", "short"),
                    "visual": script.get("visual", "image"), "seconds": round(timing.get("total", 0)),
                    "hook": script["scenes"][0]["text"][:220] if script.get("scenes") else "",
                    "scenes": len(script.get("scenes", [])), "published": meta["youtube"].get("uploaded", "")[:10],
                    "stats": st.get("stats", {}), "biggest_drop": st.get("drop")})
    return out


LEARN_PROMPT = """Bạn là chuyên gia tăng trưởng kênh YouTube "{channel}" ({desc}).
Dưới đây là số liệu thật của {n} video kênh đã đăng (views, phút xem, % xem trung bình, CTR thumbnail nếu có, điểm người
xem bỏ đi nhiều nhất kèm lời đọc ở cảnh đó):

{data}

Bài học cũ (nếu có, cập nhật/loại bỏ nếu số liệu mới mâu thuẫn):
{old}

Hãy rút ra TỐI ĐA 8 bài học CỤ THỂ, có căn cứ từ số liệu trên (nêu video/con số làm căn cứ), áp dụng được ngay cho video
sau: kiểu câu mở đầu, độ dài, nhịp cảnh, chủ đề con, kiểu tiêu đề/thumbnail, định dạng (Shorts/dài, ảnh/clip).
Không bịa xu hướng không có trong số liệu; số video ít thì nói rõ mức độ chắc chắn thấp. Viết tiếng Việt.
Chỉ trả JSON: {{"lessons": ["..."], "next_topics": ["3-5 chủ đề nên làm tiếp, dựa trên video tốt nhất"],
 "avoid": ["điều nên tránh"], "confidence": "thấp|vừa|cao"}}
"""


def learn(tid: str, offline: bool = False) -> Path | None:
    from analyzer import ask_claude

    cat = T.require(tid)
    if not offline:
        fetch(tid)
    data = [d for d in collect(tid) if (d["stats"].get("views") or 0) >= MIN_VIEWS]  # không để Claude đoán khi chưa có số
    if len(data) < MIN_VIDEOS:
        log(f"Mới có {len(data)} video đủ {MIN_VIEWS} lượt xem; cần ít nhất {MIN_VIDEOS} video để rút bài học.")
        return None
    out = T.ASSETS / tid / "insights.md"
    old = out.read_text(encoding="utf-8") if out.exists() else "(chưa có)"
    log(f"Claude tổng hợp bài học từ {len(data)} video...")
    res = ask_claude(LEARN_PROMPT.format(channel=cat["name"], desc=cat.get("desc", "")[:300], n=len(data),
                                         data=json.dumps(data, ensure_ascii=False, indent=1), old=old[:3000]),
                     timeout=900)
    md = [f"# Bài học từ số liệu kênh ({date.today():%d/%m/%Y}, {len(data)} video, độ tin cậy: "
          f"{res.get('confidence', '?')})", "", "## Áp dụng cho video sau", ""]
    md += [f"- {x}" for x in res.get("lessons", [])]
    if res.get("avoid"):
        md += ["", "## Nên tránh", ""] + [f"- {x}" for x in res["avoid"]]
    if res.get("next_topics"):
        md += ["", "## Chủ đề nên làm tiếp", ""] + [f"- {x}" for x in res["next_topics"]]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md) + "\n", encoding="utf-8")
    T.update_fields(tid, insights_at=datetime.now().isoformat(timespec="seconds"))
    log(f"Bài học -> {out}")
    return out


def insights_text(tid: str | None, limit: int = 2500) -> str:
    """Đoạn chèn vào prompt viết kịch bản/tìm ngách ('' nếu chưa có)."""
    if not tid:
        return ""
    f = T.ASSETS / tid / "insights.md"
    if not f.exists():
        return ""
    body = f.read_text(encoding="utf-8")
    body = body.split("## Chủ đề nên làm tiếp")[0].strip()
    return ("Bài học rút từ số liệu thật của kênh (ưu tiên áp dụng, trừ khi trái an toàn/sự thật):\n" + body)[:limit]


def stale(tid: str, days: int = 7) -> bool:
    t = T.get(tid) or {}
    at = t.get("insights_at")
    return not at or datetime.fromisoformat(at) < datetime.now() - timedelta(days=days)


def main() -> None:
    ap = argparse.ArgumentParser(description="Số liệu kênh YouTube -> bài học cho video sau")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch").add_argument("category")
    a = sub.add_parser("learn")
    a.add_argument("category")
    a.add_argument("--offline", action="store_true")
    x = ap.parse_args()
    import youtube_upload as Y

    try:
        if x.cmd == "fetch":
            fetch(x.category)
        else:
            learn(x.category, x.offline)
    except Y.NeedSetup as e:
        sys.exit(f"⚠ {e}")


if __name__ == "__main__":
    main()
