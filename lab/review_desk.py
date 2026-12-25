"""Hộp duyệt: video làm xong chờ người duyệt -> tích đủ checklist -> duyệt (đăng riêng tư + hẹn giờ công khai theo lịch
của kênh) hoặc yêu cầu sửa (revise.py). Dùng chung cho giao diện (tab Duyệt) và dòng lệnh.

  python review_desk.py list <id chủ đề>
  python review_desk.py slots <id chủ đề>           # các khung giờ đăng sắp tới còn trống
  python review_desk.py approve <slug> --all-checked [--slot 2026-12-23T19:00:00+07:00]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402

from storage import JOBS  # noqa: E402
DAYS_VI = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]


def meta_of(job: Path) -> dict:
    f = job / "meta.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save_meta(job: Path, meta: dict) -> None:
    (job / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def state(job: Path) -> str:
    """chưa xong | chờ hình | chờ duyệt | cần sửa | đã duyệt | đã đăng"""
    meta = meta_of(job)
    if meta.get("youtube", {}).get("id"):  # kể cả khi video đã được dọn sau 8 ngày (chỉ còn hồ sơ chữ)
        return "đã đăng"
    if not (job / f"{job.name}.mp4").exists() or not meta:
        jf = job / "job.json"
        if jf.exists() and json.loads(jf.read_text(encoding="utf-8")).get("waiting_media"):
            return "chờ hình"  # Flow hết lượt/cần đăng nhập: hàng đợi sau làm tiếp (pipeline.py: chờ hình)
        return "chưa xong"
    st = meta.get("approval", {}).get("status")
    return {"approved": "đã duyệt", "needs_fix": "cần sửa"}.get(st, "chờ duyệt")


def jobs_of(cat: str | None) -> list[Path]:
    if not JOBS.exists():
        return []
    out = [d for d in JOBS.iterdir() if d.is_dir() and (d / "script.json").exists() and T.job_category(d) == cat]
    return sorted(out, key=lambda d: d.stat().st_mtime, reverse=True)


def inbox(cat: str | None) -> list[tuple[str, str]]:
    """(nhãn, slug) các video chờ duyệt / cần sửa / đã duyệt chưa đăng, mới nhất trước."""
    order = {"chờ duyệt": 0, "cần sửa": 1, "đã duyệt": 2}
    rows = [(state(d), d) for d in jobs_of(cat)]
    rows = [(s, d) for s, d in rows if s in order]
    rows.sort(key=lambda r: order[r[0]])
    return [(f"[{s}] {meta_of(d).get('title') or d.name}", d.name) for s, d in rows]


def checklist(job: Path) -> list[str]:
    """Các mục '- [ ] ...' trong review.md (biên tập) và qa.md (kiểm tra hình)."""
    items: list[str] = []
    for name in ("ads.md", "flow-issue.md", "localize.md", "review.md", "qa.md", "frames.md", "sources.md", "dup.md"):
        f = job / name
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                m = re.match(r"\s*-\s*\[[ xX]\]\s*(.+)", line)
                if m and m.group(1).strip() not in items:
                    items.append(m.group(1).strip())
    return items


def _tz(sched: dict) -> timezone:
    m = re.match(r"([+-])(\d\d):(\d\d)", sched.get("tz", "+07:00"))
    sign = -1 if m and m.group(1) == "-" else 1
    return timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))) if m else timezone(timedelta(hours=7))


def taken_slots(cat: str) -> set[str]:
    out = set()
    for d in jobs_of(cat):
        m = meta_of(d)
        for v in (m.get("approval", {}).get("slot"), m.get("youtube", {}).get("publish_at")):
            if v:
                out.add(v[:16])
    return out


def free_slots(cat: str, n: int = 6, now: datetime | None = None, kind: str = "long") -> list[str]:
    """n khung giờ đăng sắp tới còn trống theo lịch của kênh (cách hiện tại ít nhất 2 giờ).
    kind="short": dùng lịch Shorts riêng nếu kênh có (schedule.shorts), để Shorts không chiếm khung của video dài."""
    t = T.get(cat) or {}
    sch = T.schedule(t)
    tz = _tz(sch)
    if kind == "short" and (sch.get("shorts") or {}).get("days"):
        sch = {**sch, **sch["shorts"]}
    hh, mm = (int(x) for x in sch["time"].split(":"))
    now = (now or datetime.now(tz)).astimezone(tz)
    taken = taken_slots(cat)
    out, day = [], now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    for _ in range(120):
        if day.weekday() in sch["days"] and day - now >= timedelta(hours=2):
            iso = day.isoformat(timespec="seconds")
            if iso[:16] not in taken:
                out.append(iso)
                if len(out) >= n:
                    break
        day += timedelta(days=1)
    return out


def slots_for(job: Path, cat: str, n: int = 6) -> list[str]:
    """Khung giờ trống cho một video. Short cắt từ video dài chỉ nhận khung SAU giờ công khai của video gốc,
    để link "Xem video đầy đủ" không trỏ vào video còn riêng tư."""
    start = None
    jf = job / "job.json"
    parent = json.loads(jf.read_text(encoding="utf-8")).get("parent") if jf.exists() else None
    if parent:
        pm = meta_of(JOBS / parent)
        at = pm.get("youtube", {}).get("publish_at") or (pm.get("approval") or {}).get("slot")
        if at:
            when = datetime.fromisoformat(at.replace("Z", "+00:00"))
            if when > datetime.now(when.tzinfo):
                start = when
    return free_slots(cat, n, now=start, kind=kind_of(meta_of(job)))


def auto_slot(slug: str) -> str | None:
    """Giờ công khai tự chọn khi đăng mà không ghi giờ: khung trong lịch nội dung, không có thì khung trống gần nhất."""
    job = JOBS / slug
    cat = T.job_category(job)
    if not cat:
        return None
    return ((meta_of(job).get("approval") or {}).get("slot") or planned_slot(job, cat)
            or (slots_for(job, cat, 1) or [None])[0])


def kind_of(meta: dict) -> str:
    return "long" if meta.get("format") == "long" else "short"


def planned_slot(job: Path, cat: str) -> str | None:
    """Khung giờ đã định trong lịch nội dung (nếu còn trống và chưa qua)."""
    jf = job / "job.json"
    p = (json.loads(jf.read_text(encoding="utf-8")).get("plan") or {}) if jf.exists() else {}
    s = p.get("slot")
    if not s:
        return None
    try:
        when = datetime.fromisoformat(s)
    except ValueError:
        return None
    if when - datetime.now(when.tzinfo) < timedelta(hours=2):
        return None
    mine = {(meta_of(job).get("approval") or {}).get("slot", "")[:16]}
    return s if s[:16] not in (taken_slots(cat) - mine) else None


def slot_label(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{DAYS_VI[d.weekday()]} {d:%d/%m %H:%M}"


def approve(slug: str, checked: list[str], slot: str | None) -> str:
    """Duyệt: bắt buộc tích đủ checklist. Kênh đã kết nối -> tải lên riêng tư, hẹn giờ công khai đúng slot."""
    job = JOBS / slug
    import adsafe

    stop = adsafe.blocked(job)
    if stop:
        return "⛔ " + stop
    need = checklist(job)
    missing = [x for x in need if x not in (checked or [])]
    if missing:
        return f"⛔ Còn {len(missing)} mục chưa kiểm: " + "; ".join(missing[:3]) + ("…" if len(missing) > 3 else "")
    cat = T.job_category(job)
    if not cat:
        return "⛔ Video chưa gắn chủ đề chính."
    meta = meta_of(job)
    prev = meta.get("approval") or {}
    slot = slot or prev.get("slot") or planned_slot(job, cat) or (slots_for(job, cat, 1) or [None])[0]  # duyệt lại: giữ giờ cũ
    busy = prev.get("finalizing")
    if busy and (datetime.now() - datetime.fromisoformat(busy)).total_seconds() > 4 * 3600:
        busy = None  # cờ cũ (máy tắt giữa chừng): cho render lại
    meta["approval"] = {"status": "approved", "slot": slot, "checked": list(checked or []),
                        "at": datetime.now().isoformat(timespec="seconds"),
                        "history": meta.get("approval", {}).get("history", [])}
    if busy:
        meta["approval"]["finalizing"] = busy
    save_meta(job, meta)
    rj = job / "render.json"
    if rj.exists() and json.loads(rj.read_text(encoding="utf-8")).get("mode") == "preview":
        if busy:
            return "⏳ Đang render bản cuối cho video này, xong sẽ tự tải lên."
        import subprocess

        meta["approval"]["finalizing"] = datetime.now().isoformat(timespec="seconds")  # đặt trước khi chạy: chống bấm 2 lần
        save_meta(job, meta)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen([sys.executable, str(ROOT / "finalize.py"), slug], cwd=ROOT, creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        mins = "vài phút" if meta.get("format") != "long" else "khoảng 30-45 phút"
        return (f"✅ Đã duyệt, xếp lịch {slot_label(slot) if slot else '(chưa có lịch)'}. Đang render bản cuối 1080p "
                f"({mins}), xong sẽ tự tải lên riêng tư nếu kênh đã kết nối. Theo dõi: jobs/{slug}/finalize.log")
    t = T.get(cat)
    if not (t or {}).get("youtube"):
        return (f"✅ Đã duyệt, xếp lịch {slot_label(slot) if slot else '(chưa có lịch)'}. Kênh YouTube của chủ đề chưa kết "
                "nối nên chưa tải lên: kết nối ở tab Chủ đề chính rồi bấm Duyệt lại, hoặc tải tay." + after_approve(slug))
    jf = job / "job.json"
    parent = json.loads(jf.read_text(encoding="utf-8")).get("parent") if jf.exists() else None
    if parent:
        pm = meta_of(JOBS / parent)
        if not pm.get("youtube", {}).get("url"):
            return ("⛔ Đây là Short cắt từ video dài chưa đăng. Duyệt video gốc trước để Short có link 'Xem video đầy đủ' "
                    "(video này đã được đánh dấu duyệt, bấm Duyệt lại sau).")
        if pm["youtube"]["url"] not in meta.get("description", ""):
            import subprocess

            subprocess.run([sys.executable, str(ROOT / "pipeline.py"), "--slug", slug, "--only-stage", "meta"],
                           cwd=ROOT, capture_output=True)
            meta = meta_of(job)
            meta["approval"] = {"status": "approved", "slot": slot, "checked": list(checked or []),
                                "at": datetime.now().isoformat(timespec="seconds")}
            save_meta(job, meta)
    import youtube_upload as Y

    try:
        info = Y.upload(slug, privacy="private", publish_at=slot)
        msg = f"✅ Đã tải lên riêng tư, tự công khai {slot_label(slot)}: {info.get('url', '')}"
    except Y.NeedSetup as e:
        msg = f"⚠ Đã duyệt nhưng chưa tải lên được: {e}"
    except SystemExit as e:
        msg = f"⚠ Đã duyệt nhưng tải lên lỗi: {e}"
    return msg + after_approve(slug)


def after_approve(slug: str) -> str:
    """Việc tự làm sau khi duyệt, theo cấu hình kênh: sản phẩm phụ, gửi bài nháp lên website."""
    job = JOBS / slug
    tid = T.job_category(job)
    out = []
    try:  # ảnh/clip Flow đã được bạn duyệt -> thư viện kênh để dùng lại
        import library

        n = library.add(slug, log=lambda *_: None)
        if n:
            out.append(f"thêm {n} ảnh/clip vào thư viện kênh")
    except Exception as e:  # noqa: BLE001
        out.append(f"thư viện: {str(e)[:120]}")
    try:
        import byproducts as B

        if B.auto_enabled(tid):
            B.make_all(slug, log=lambda *_: None)
            out.append("đã làm sản phẩm phụ")
    except Exception as e:  # noqa: BLE001
        out.append(f"sản phẩm phụ lỗi: {str(e)[:120]}")
    try:
        import website as W

        if W.load_cfg(tid).get("auto"):
            i = W.publish(slug, log=lambda *_: None)
            out.append(f"bài nháp website: {i.get('url')}")
    except Exception as e:  # noqa: BLE001
        out.append(f"website: {str(e)[:120]}")
    try:  # Reels nháp lên Facebook Page: chỉ Shorts, chỉ bản render cuối, chỉ khi bạn bật
        import facebook_upload as FB

        m = meta_of(job)
        rj = job / "render.json"
        final = rj.exists() and json.loads(rj.read_text(encoding="utf-8")).get("mode") != "preview"
        if FB.load_cfg(tid).get("auto") and m.get("format") != "long" and final and not (m.get("facebook") or {}).get("id"):
            i = FB.upload(slug, publish=False)
            out.append(f"Reels nháp Facebook: id {i.get('id')}")
    except BaseException as e:  # noqa: BLE001  (SystemExit khi video chưa đạt yêu cầu Reels)
        out.append(f"Facebook: {str(e)[:160]}")
    return ("\n\n" + "; ".join(out)) if out else ""


def mark_fix(slug: str, note: str) -> None:
    job = JOBS / slug
    meta = meta_of(job)
    ap = meta.get("approval", {})
    hist = ap.get("history", []) + [{"at": datetime.now().isoformat(timespec="seconds"), "note": note}]
    meta["approval"] = {"status": "needs_fix", "note": note, "history": hist}
    save_meta(job, meta)


def reset_pending(slug: str) -> None:
    job = JOBS / slug
    meta = meta_of(job)
    ap = meta.get("approval", {})
    meta["approval"] = {"status": "pending", "history": ap.get("history", [])}
    save_meta(job, meta)


def main() -> None:
    ap = argparse.ArgumentParser(description="Hộp duyệt")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("category")
    sub.add_parser("slots").add_argument("category")
    a = sub.add_parser("approve")
    a.add_argument("slug")
    a.add_argument("--all-checked", action="store_true", help="xác nhận đã tự kiểm mọi mục trong checklist")
    a.add_argument("--slot")
    x = ap.parse_args()
    if x.cmd == "list":
        for lab, slug in inbox(x.category):
            print(f"{slug}: {lab}")
    elif x.cmd == "slots":
        for s in free_slots(x.category):
            print(s, "-", slot_label(s))
    else:
        print(approve(x.slug, checklist(JOBS / x.slug) if x.all_checked else [], x.slot))


if __name__ == "__main__":
    main()
