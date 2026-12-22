"""Danh mục "chủ đề chính": mỗi chủ đề có mô tả (ngách, khán giả, giọng điệu), tên kênh + logo hiển thị trong
video, và một kênh YouTube riêng (token OAuth riêng).

- topics.json            : danh sách chủ đề
- topics/<id>/logo.*     : logo của chủ đề
- .youtube/<id>.json     : token YouTube của chủ đề (giữ kín)
- jobs/<slug>/job.json   : {"category": "<id>"} - video thuộc chủ đề nào

Một video chỉ được đăng lên kênh YouTube đã kết nối của đúng chủ đề của nó.
"""
from __future__ import annotations

import json
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILE = ROOT / "topics.json"
ASSETS = ROOT / "topics"
TOKENS = ROOT / ".youtube"
from storage import JOBS  # noqa: E402


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:40] or "chu-de"


def load() -> list[dict]:
    if not FILE.exists():
        return []
    return json.loads(FILE.read_text(encoding="utf-8")).get("topics", [])


def _save(items: list[dict]) -> None:
    FILE.write_text(json.dumps({"topics": items}, ensure_ascii=False, indent=2), encoding="utf-8")


def get(tid: str | None) -> dict | None:
    return next((t for t in load() if t["id"] == tid), None) if tid else None


def require(tid: str | None) -> dict:
    t = get(tid)
    if not t:
        raise SystemExit(f"Không có chủ đề chính '{tid}'. Xem danh sách: python topics.py list")
    return t


def upsert(name: str, desc: str = "", channel: str = "", logo: str | None = None, tid: str | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("Chủ đề cần có tên")
    items = load()
    cur = next((t for t in items if t["id"] == tid), None) if tid else None
    if cur is None:
        base, n = slugify(name), 2
        tid = base
        while any(t["id"] == tid for t in items):
            tid, n = f"{base}-{n}", n + 1
        cur = {"id": tid, "created": datetime.now().isoformat(timespec="seconds")}
        items.append(cur)
    cur.update({"name": name, "desc": (desc or "").strip(), "channel": (channel or "").strip()})
    if logo:
        src = Path(logo)
        d = ASSETS / cur["id"]
        d.mkdir(parents=True, exist_ok=True)
        dest = d / f"logo{src.suffix.lower()}"
        if src.resolve() != dest.resolve():
            for old in d.glob("logo.*"):
                old.unlink()
            shutil.copy(src, dest)
        cur["logo"] = str(dest)
    _save(items)
    return cur


def remove(tid: str) -> None:
    items = [t for t in load() if t["id"] != tid]
    _save(items)
    tok = token_path(tid)
    if tok.exists():
        tok.unlink()
    shutil.rmtree(ASSETS / tid, ignore_errors=True)


def update_fields(tid: str, **fields) -> dict:
    """Ghi thêm thuộc tính cho chủ đề (lịch đăng, dàn nhân vật, giọng kênh...). Giá trị None thì xóa khóa đó."""
    items = load()
    cur = next((t for t in items if t["id"] == tid), None)
    if cur is None:
        raise ValueError(f"Không có chủ đề {tid}")
    for k, v in fields.items():
        if v is None:
            cur.pop(k, None)
        else:
            cur[k] = v
    _save(items)
    return cur


def media_switches(t: dict | None) -> dict:
    """Công tắc nguồn hình của kênh: flow (ảnh/clip Google Flow, mặc định BẬT) và code3d (cảnh Claude vẽ bằng code,
    explainer.py, mặc định TẮT vì tốn thêm lượt Claude). Video mới kế thừa hai giá trị này, tạo video có thể đổi riêng."""
    t = t or {}
    return {"flow": t.get("flow") is not False, "code3d": t.get("code3d") is True,
            "code_style": t.get("code_style") or "auto", "code_style2": t.get("code_style2") or "none",
            "hybrid": bool(t.get("hybrid"))}


DEFAULT_SCHEDULE = {"days": [1, 4], "time": "19:00", "tz": "+07:00"}  # thứ Ba, thứ Sáu 19:00 giờ Việt Nam


def schedule(t: dict) -> dict:
    return {**DEFAULT_SCHEDULE, **(t.get("schedule") or {})}


def set_youtube(tid: str, channel_id: str, channel_title: str) -> None:
    items = load()
    for t in items:
        if t["id"] == tid:
            t["youtube"] = {"channel_id": channel_id, "channel_title": channel_title,
                            "connected": datetime.now().isoformat(timespec="seconds")}
    _save(items)


def token_path(tid: str) -> Path:
    return TOKENS / f"{tid}.json"


def channel_owner(channel_id: str, except_tid: str | None = None) -> dict | None:
    return next((t for t in load() if t.get("youtube", {}).get("channel_id") == channel_id and t["id"] != except_tid), None)


# ---------------------------------------------------------------- video <-> chủ đề
def job_category(job: Path) -> str | None:
    f = job / "job.json"
    return json.loads(f.read_text(encoding="utf-8")).get("category") if f.exists() else None


def set_job_category(job: Path, tid: str) -> None:
    f = job / "job.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    meta = job / "meta.json"
    if d.get("category") and d["category"] != tid and meta.exists() and \
            json.loads(meta.read_text(encoding="utf-8")).get("youtube"):
        raise ValueError("Video đã đăng lên kênh của chủ đề cũ, không đổi chủ đề được")
    d["category"] = tid
    job.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def label(t: dict) -> str:
    yt = t.get("youtube", {}).get("channel_title")
    return f"{t['name']}" + (f"  ·  YouTube: {yt}" if yt else "  ·  chưa kết nối YouTube")


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Quản lý chủ đề chính")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    a = sub.add_parser("add")
    a.add_argument("name")
    a.add_argument("--desc", default="")
    a.add_argument("--channel", default="", help="tên kênh hiển thị trong video")
    a.add_argument("--logo")
    r = sub.add_parser("remove")
    r.add_argument("id")
    s = sub.add_parser("assign", help="gắn một video có sẵn vào chủ đề")
    s.add_argument("slug")
    s.add_argument("id")
    args = ap.parse_args()
    if args.cmd == "list":
        for t in load():
            print(f"{t['id']:<24} {label(t)}")
    elif args.cmd == "add":
        print("Đã lưu:", upsert(args.name, args.desc, args.channel, args.logo)["id"])
    elif args.cmd == "remove":
        remove(args.id)
        print("Đã xóa", args.id)
    elif args.cmd == "assign":
        require(args.id)
        set_job_category(JOBS / args.slug, args.id)
        print(f"{args.slug} -> {args.id}")


if __name__ == "__main__":
    main()
