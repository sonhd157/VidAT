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


def topics_from_report(folder: Path, picks: list[int]) -> list[str]:
    ideas = json.loads((folder / "analysis.json").read_text(encoding="utf-8")).get("ideas", [])
    names = [i.get("topic") or i.get("title") for i in ideas]
    out = []
    for n in picks:
        if 1 <= n <= len(names) and names[n - 1]:
            out.append(names[n - 1])
        else:
            log(f"Bỏ qua ý tưởng #{n}: không có trong báo cáo ({len(names)} ý tưởng)")
    return out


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
    a = ap.parse_args(argv)

    if a.from_report:
        topics = topics_from_report(Path(a.from_report), [int(x) for x in a.pick.split(",") if x.strip().isdigit()])
    elif a.file:
        topics = [l.strip() for l in Path(a.file).read_text(encoding="utf-8").splitlines()
                  if l.strip() and not l.strip().startswith("#")]
    else:
        ap.error("cần file chủ đề hoặc --from-report")
    if not topics:
        sys.exit("Không có chủ đề nào để chạy.")

    results = []
    log(f"Hàng đợi {len(topics)} video, kênh '{a.category}', tham số thêm: {' '.join(extra) or '(mặc định)'}")
    for i, t in enumerate(topics, 1):
        log(f"=== [{i}/{len(topics)}] {t}")
        t0 = time.time()
        r = subprocess.run([PY, "-u", str(ROOT / "pipeline.py"), t, "--category", a.category, *extra], cwd=ROOT)
        ok = r.returncode == 0
        results.append({"topic": t, "ok": ok, "minutes": round((time.time() - t0) / 60, 1)})
        log(("XONG" if ok else f"LỖI (mã {r.returncode})") + f" sau {results[-1]['minutes']} phút")
        if i < len(topics):
            time.sleep(a.pause)
    out = ROOT / "jobs" / f"batch-{datetime.now():%Y%m%d-%H%M}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Hết hàng đợi: {sum(r['ok'] for r in results)}/{len(results)} thành công -> {out.name}")
    log("Việc của bạn: mở từng job, đọc review.md, xem video, rồi đăng.")


if __name__ == "__main__":
    main()
