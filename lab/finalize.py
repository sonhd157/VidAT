"""Sau khi duyệt bản xem nhanh: render bản cuối (1080p, 30 hình/giây) rồi tải lên YouTube riêng tư, hẹn giờ đúng khung.

Chạy ngầm do tab Duyệt gọi (review_desk.approve). Log: jobs/<video>/finalize.log
    python finalize.py <slug>
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import review_desk as R  # noqa: E402


def main() -> None:
    slug = sys.argv[1]
    job = R.JOBS / slug
    logf = job / "finalize.log"

    def log(msg: str) -> None:
        with logf.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%H:%M:%S}] {msg}\n")

    log("Render bản cuối...")
    r = subprocess.run([sys.executable, "-u", str(ROOT / "pipeline.py"), "--slug", slug, "--only-stage", "render", "--final"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    log(r.stdout[-1500:] + r.stderr[-800:])
    meta = R.meta_of(job)
    meta.get("approval", {}).pop("finalizing", None)
    R.save_meta(job, meta)
    rj = job / "render.json"
    if r.returncode or not rj.exists() or json.loads(rj.read_text(encoding="utf-8")).get("mode") != "final":
        log("LỖI: render bản cuối không thành công, video vẫn ở trạng thái đã duyệt. Bấm Duyệt lại để thử lại.")
        return
    log("Bản cuối xong, tải lên...")
    msg = R.approve(slug, (meta.get("approval") or {}).get("checked") or R.checklist(job), (meta.get("approval") or {}).get("slot"))
    log(msg)


if __name__ == "__main__":
    main()
