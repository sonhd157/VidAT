"""Hàng đợi sản xuất: chạy lần lượt nhiều video (ví dụ qua đêm), mỗi video một job riêng.

Nguồn chủ đề:
  - file .txt: mỗi dòng một chủ đề (dòng bắt đầu bằng # bị bỏ qua)
  - báo cáo ngách/phân tích: --from-report analysis/<thư mục> --pick 1,3,5 (số thứ tự ý tưởng trong report.md)

Ví dụ:
  python batch.py topics.txt --category song-khoe-song-an -- --format long --minutes 8
  python batch.py --from-report analysis/niche-... --pick 1,2,4 --category song-khoe-song-an -- --format long

Mọi tham số sau dấu -- được chuyển nguyên cho pipeline.py. Video lỗi được ghi lại, hàng đợi chạy tiếp video sau.
Không đăng gì trừ khi bạn tự thêm --upload youtube (mặc định riêng tư).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def idea_args(idea: dict) -> list[str]:
    """Ý tưởng từ báo cáo ngách có sẵn định dạng/độ dài -> tham số pipeline tương ứng."""
    f = str(idea.get("format", "")).lower()
    if f.startswith("long"):
        try:
            m = max(1.0, min(12.0, float(idea.get("minutes") or 8)))
        except (TypeError, ValueError):
            m = 8.0
        return ["--format", "long", "--minutes", f"{m:g}"]
    return ["--format", "short"] if f.startswith("short") else []


def topics_from_report(folder: Path, picks: list[int]) -> list[tuple[str, list[str]]]:
    ideas = json.loads((folder / "analysis.json").read_text(encoding="utf-8")).get("ideas", [])
    out = []
    for n in picks:
        i = ideas[n - 1] if 1 <= n <= len(ideas) else {}
        name = i.get("topic") or i.get("title")
        if name:
            out.append((name, idea_args(i)))
        else:
            log(f"Bỏ qua ý tưởng #{n}: không có trong báo cáo ({len(ideas)} ý tưởng)")
    return out


def wait_until(hhmm: str) -> None:
    from datetime import timedelta

    h, m = (int(x) for x in hhmm.split(":"))
    now = datetime.now()
    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if at <= now:
        at += timedelta(days=1)
    log(f"Hẹn bắt đầu lúc {at:%H:%M %d/%m}, chờ {int((at - now).total_seconds() // 60)} phút...")
    time.sleep((at - now).total_seconds())


def main() -> None:
    argv = sys.argv[1:]
    extra: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description="Hàng đợi sản xuất nhiều video")
    ap.add_argument("file", nargs="?", help="file .txt, mỗi dòng một chủ đề")
    ap.add_argument("--from-report", help="thư mục báo cáo trong analysis/")
    ap.add_argument("--pick", default="", help="số thứ tự ý tưởng, vd 1,3,5")
    ap.add_argument("--category", required=True, help="id chủ đề chính (kênh)")
    ap.add_argument("--pause", type=int, default=60, help="nghỉ giữa hai video (giây), tránh dồn dập lên Flow")
    ap.add_argument("--allow-similar", action="store_true", help="vẫn làm chủ đề gần giống video đã có")
    ap.add_argument("--start-at", help="giờ bắt đầu HH:MM (vd 23:00) - chạy qua đêm")
    ap.add_argument("--topics-json", help="file JSON [{topic, args:[...]}] (giao diện dùng)")
    a = ap.parse_args(argv)

    if a.topics_json:
        topics = [(x["topic"], x.get("args", [])) for x in json.loads(Path(a.topics_json).read_text(encoding="utf-8"))]
    elif a.from_report:
        topics = topics_from_report(Path(a.from_report), [int(x) for x in a.pick.split(",") if x.strip().isdigit()])
    elif a.file:
        topics = [(l.strip(), []) for l in Path(a.file).read_text(encoding="utf-8").splitlines()
                  if l.strip() and not l.strip().startswith("#")]
    else:
        ap.error("cần file chủ đề, --from-report hoặc --topics-json")
    if not topics:
        sys.exit("Không có chủ đề nào để chạy.")

    if a.start_at:
        wait_until(a.start_at)
    sys.path.insert(0, str(ROOT))
    import topics as T

    if (T.get(a.category) or {}).get("youtube"):
        import analytics

        if analytics.stale(a.category):
            log("Cập nhật bài học từ số liệu kênh trước khi sản xuất...")
            try:
                analytics.learn(a.category)
            except BaseException as e:  # noqa: BLE001  (không có số liệu/không kết nối được: vẫn sản xuất)
                log(f"  bỏ qua bước học số liệu: {e}")
    results = []
    log(f"Hàng đợi {len(topics)} video, kênh '{a.category}', tham số thêm: {' '.join(extra) or '(mặc định)'}")
    import dedupe

    for i, (t, own) in enumerate(topics, 1):
        log(f"=== [{i}/{len(topics)}] {t}")
        near = dedupe.similar_titles(t, a.category)
        if near and not a.allow_similar:
            log(f"BỎ QUA: gần giống video đã có '{near[0][1][:60]}' ({near[0][2]:.0%}). Dùng --allow-similar nếu vẫn muốn làm.")
            results.append({"topic": t, "ok": False, "skipped": "trùng", "similar": near[0][0], "minutes": 0})
            continue
        t0 = time.time()
        own = [] if "--format" in extra else own  # tham số chung sau -- được ưu tiên
        r = subprocess.run([PY, "-u", str(ROOT / "pipeline.py"), t, "--category", a.category, *own, *extra], cwd=ROOT)
        ok = r.returncode == 0
        results.append({"topic": t, "ok": ok, "minutes": round((time.time() - t0) / 60, 1)})
        log(("XONG" if ok else f"LỖI (mã {r.returncode})") + f" sau {results[-1]['minutes']} phút")
        if i < len(topics):
            time.sleep(a.pause)
    out = ROOT / "jobs" / f"batch-{datetime.now():%Y%m%d-%H%M}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Hết hàng đợi: {sum(r['ok'] for r in results)}/{len(results)} thành công -> {out.name}")
    log("Việc của bạn: mở tab Duyệt, xem từng video, tích checklist rồi bấm Duyệt (tự xếp lịch đăng).")


if __name__ == "__main__":
    main()
