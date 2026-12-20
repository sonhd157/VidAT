"""Dọn dữ liệu VidAT: chỉ trong thư mục dự án lab và thư mục lưu dữ liệu đã đặt ở Cài đặt (vd ổ ngoài), không đụng
file nào khác.

Quy tắc:
- Video đã đăng: xóa ngay file trung gian không còn cần (dự án dựng, ảnh kiểm tra, ảnh chụp lỗi Flow).
- Video đã đăng từ 8 ngày (sau mốc tối ưu 7 ngày): xóa hẳn video và mọi file media (MP4, âm thanh, ảnh, clip),
  chỉ giữ hồ sơ chữ vài KB (script/meta/số liệu .json, .md, .srt) để chống trùng, học từ số liệu, trả lời bình luận,
  cắt Shorts và lập kế hoạch vẫn chạy được.
- Video làm dở (không ra được MP4) không ai đụng tới 8 ngày: xóa cả thư mục.
- Video chờ duyệt / cần sửa / đã duyệt chưa đăng: không bao giờ tự xóa.
- Nhật ký hàng đợi cũ hơn 8 ngày: xóa; app.log quá 5 MB: giữ 1 MB cuối.
- File tạm trong thư mục dữ liệu (tmp: file tạm của ffmpeg/npx/Claude, bộ nhớ đệm video của giao diện) cũ hơn 1 ngày.

  python cleanup.py            # xem trước, không xóa gì
  python cleanup.py --apply    # dọn thật
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
import storage  # noqa: E402
from storage import JOBS  # noqa: E402

ARCHIVE_DAYS = 8  # mốc tối ưu 7 ngày + 1
KEEP_SUFFIX = {".json", ".md", ".srt", ".txt"}
KEEP_DIRS = {"site", "social"}  # sản phẩm phụ (bài web, carousel, podcast, gói mạng xã hội): không bao giờ tự dọn
INTERMEDIATE = ("project", "qa", "flow-debug")
TMP_DAYS = 1


def roots() -> list[Path]:
    """Các thư mục được phép dọn: thư mục dự án + thư mục dữ liệu đã đặt (nếu có)."""
    out = [ROOT]
    d = storage.configured()
    if d and d.exists():
        out.append(d.resolve())
    return out


def _inside(p: Path) -> bool:
    """Chỉ đụng vào đường dẫn thật nằm trong thư mục dự án hoặc thư mục dữ liệu, không theo liên kết/junction ra ngoài."""
    try:
        if p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()):
            return False
        r = p.resolve()
        return any(r != base and r.is_relative_to(base) for base in roots())
    except OSError:
        return False


def _size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file() and not f.is_symlink())


def _remove(p: Path, apply: bool) -> int:
    if not p.exists() or not _inside(p):
        return 0
    n = _size(p)
    if apply:
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)
    return n


def _json(f: Path) -> dict:
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.astimezone()


def published_at(job: Path) -> datetime | None:
    """Lúc video lên sóng: giờ hẹn đăng nếu có, không thì lúc tải lên."""
    yt = _json(job / "meta.json").get("youtube", {})
    if not yt.get("id"):
        return None
    return _parse(yt.get("publish_at")) or _parse(yt.get("uploaded"))


def last_touch(job: Path) -> datetime:
    ts = [f.stat().st_mtime for f in job.iterdir()] or [job.stat().st_mtime]
    return datetime.fromtimestamp(max(ts)).astimezone()


def _busy() -> set[str]:
    """Slug đang được hàng đợi xử lý (không dọn)."""
    lock = _json(JOBS / ".batch.json")
    return {lock["current"]} if lock.get("current") else set()


def plan(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now().astimezone()
    out: list[dict] = []
    if not JOBS.exists():
        return out
    busy = _busy()
    for job in sorted(d for d in JOBS.iterdir() if d.is_dir() and not d.name.startswith(".")):
        if job.name in busy or not _inside(job):
            continue
        meta = _json(job / "meta.json")
        jd = _json(job / "job.json")
        pub = published_at(job)
        if pub:
            age = now - pub
            if age >= timedelta(days=ARCHIVE_DAYS):
                if jd.get("archived"):
                    continue
                files = [f for f in job.iterdir() if (f.is_dir() and f.name not in KEEP_DIRS)
                         or (f.is_file() and f.suffix.lower() not in KEEP_SUFFIX)]
                if files:
                    out.append({"slug": job.name, "action": "archive", "paths": files,
                                "why": f"đã đăng {age.days} ngày: xóa video và media, giữ hồ sơ chữ",
                                "title": meta.get("title", job.name)})
            elif age >= timedelta(0):
                files = [job / d for d in INTERMEDIATE if (job / d).exists()]
                if files:
                    out.append({"slug": job.name, "action": "intermediate", "paths": files,
                                "why": "đã đăng: xóa file dựng trung gian", "title": meta.get("title", job.name)})
            continue
        done = (job / f"{job.name}.mp4").exists() and meta
        if not done and now - last_touch(job) >= timedelta(days=ARCHIVE_DAYS):
            out.append({"slug": job.name, "action": "delete", "paths": [job],
                        "why": f"làm dở, {(now - last_touch(job)).days} ngày không ai đụng tới",
                        "title": meta.get("title") or job.name})
    if storage.TMP and storage.TMP.exists():
        for f in storage.TMP.iterdir():
            try:
                newest = max([f.stat().st_mtime] + ([x.stat().st_mtime for x in f.rglob("*")] if f.is_dir() else []))
            except OSError:
                continue
            if now - datetime.fromtimestamp(newest).astimezone() >= timedelta(days=TMP_DAYS):
                out.append({"slug": "", "action": "tmp", "paths": [f], "why": "file tạm cũ", "title": f"tmp\\{f.name}"})
    for f in JOBS.glob("batch-*.log"):
        if now - datetime.fromtimestamp(f.stat().st_mtime).astimezone() >= timedelta(days=ARCHIVE_DAYS):
            out.append({"slug": "", "action": "log", "paths": [f], "why": "nhật ký hàng đợi cũ", "title": f.name})
    return out


def run(apply: bool = False, log=print, now: datetime | None = None) -> dict:
    ok, why = storage.status()
    if not ok:
        log("Không dọn được: " + why.replace("`", ""))
        return {"items": [], "freed": 0}
    log("Dọn trong: " + ", ".join(str(r) for r in roots()))
    items = plan(now)
    freed = 0
    for it in items:
        n = sum(_remove(p, apply) for p in it["paths"])
        freed += n
        it["bytes"] = n
        if apply and it["action"] == "archive":
            jf = JOBS / it["slug"] / "job.json"
            jd = _json(jf)
            jd["archived"] = {"at": datetime.now().isoformat(timespec="seconds"), "freed_mb": round(n / 2**20, 1)}
            jf.write_text(json.dumps(jd, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"{'Đã xóa' if apply else 'Sẽ xóa'} {n / 2**20:7.1f} MB  {it['title'][:60]} ({it['why']})")
    app_log = ROOT / "app.log"
    if app_log.exists() and app_log.stat().st_size > 5 * 2**20:
        if apply:
            tail = app_log.read_bytes()[-2**20:]
            app_log.write_bytes(tail)
        log(f"{'Đã rút gọn' if apply else 'Sẽ rút gọn'} app.log (giữ 1 MB cuối)")
    if not items:
        log("Không có gì cần dọn.")
    elif apply:
        try:
            import ops
            ops.event("ok", "Dọn dự án", f"giải phóng {freed / 2**30:.2f} GB ({len(items)} mục)")
        except Exception:  # noqa: BLE001
            pass
    log(f"Tổng: {freed / 2**30:.2f} GB {'đã giải phóng' if apply else 'có thể giải phóng'}")
    return {"items": items, "freed": freed}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Dọn thư mục dự án VidAT")
    ap.add_argument("--apply", action="store_true", help="dọn thật (mặc định chỉ xem trước)")
    a = ap.parse_args()
    run(apply=a.apply)


if __name__ == "__main__":
    main()
