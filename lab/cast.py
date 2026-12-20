"""Bộ nhân vật cố định của từng kênh (chủ đề chính), dùng làm ảnh tham chiếu khi Flow tạo ảnh cảnh.

Mỗi kênh có bộ riêng, KHÔNG dùng chung giữa các kênh:
- Ảnh chuẩn lưu ở topics/<id>/cast/<nhân vật>.jpg, thông tin ở topics/<id>/cast/cast.json.
- Trên Flow, ảnh chuẩn nằm trong một dự án riêng tên "VidAT cast <id>". Khi tạo ảnh cảnh, tool lấy ảnh tham chiếu từ
  đúng dự án của kênh đó qua mục "Add ingredients" (không tải file lên).
- Bộ nhân vật phải được bạn duyệt rồi mới được dùng.

  python cast.py make <id chủ đề>      # tạo ảnh chuẩn trên Flow (mỗi ảnh như một ảnh thường, hiện 0 credit)
  python cast.py approve <id chủ đề>
  python cast.py show <id chủ đề>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402

MAX_REFS = 3

PARSE = """Đoạn mô tả bản sắc hình ảnh của kênh "{channel}":
{cast}

Tách thành phong cách chung và danh sách nhân vật cố định (chỉ nhân vật có tên trong đoạn trên, tối đa 6).
Mỗi nhân vật: key (không dấu, chữ thường, gạch nối), name (tên đúng như trong đoạn, tiếng Anh nếu đoạn viết tiếng Anh),
aliases (các cách gọi khác có thể xuất hiện trong prompt, vd "Grandmother Lan", "Lan", "grandma"), look (ngoại hình,
tuổi, tóc, trang phục; tiếng Anh, chi tiết đủ để vẽ lại giống hệt).
Chỉ trả JSON: {{"style": "...", "characters": [{{"key": "...", "name": "...", "aliases": ["..."], "look": "..."}}]}}"""

SHEET = ("{style} Character reference portrait of {name}: {look}. Full body and clear face, standing, three-quarter "
         "front view, gentle friendly expression, plain soft warm background, even lighting, no other people, "
         "no text, no logo.")


def cast_dir(tid: str) -> Path:
    return T.ASSETS / tid / "cast"


def load(tid: str) -> dict:
    f = cast_dir(tid) / "cast.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save(tid: str, d: dict) -> None:
    cast_dir(tid).mkdir(parents=True, exist_ok=True)
    (cast_dir(tid) / "cast.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def project_name(tid: str) -> str:
    return f"VidAT cast {tid}"


def parse(tid: str) -> dict:
    from analyzer import ask_claude

    cat = T.require(tid)
    if not cat.get("cast"):
        raise SystemExit(f"Chủ đề '{cat['name']}' chưa có mô tả nhân vật/phong cách (trường cast).")
    res = ask_claude(PARSE.format(channel=cat.get("channel") or cat["name"], cast=cat["cast"]), timeout=600)
    chars = []
    for c in res.get("characters", [])[:6]:
        key = re.sub(r"[^a-z0-9-]+", "-", T.slugify(c.get("key") or c.get("name", ""))).strip("-")
        if key and c.get("look"):
            chars.append({"key": key, "name": c["name"].strip(), "look": c["look"].strip(),
                          "aliases": [a for a in c.get("aliases", []) if a][:6]})
    return {"style": str(res.get("style", "")).strip(), "characters": chars}


def make(tid: str, only: list[str] | None = None, headless: bool = True, log=print) -> dict:
    """Tạo (hoặc tạo lại một số) ảnh chuẩn nhân vật trong dự án Flow riêng của kênh. Kết quả chờ bạn duyệt."""
    from flow_client import FlowSession

    cat = T.require(tid)
    d = load(tid)
    if not d.get("characters") or not only:
        parsed = parse(tid)
        old = {c["key"]: c for c in d.get("characters", [])}
        for c in parsed["characters"]:
            c.update({k: v for k, v in old.get(c["key"], {}).items() if k in ("file", "title")})
        d.update(parsed)
    d.update(category=tid, project_name=project_name(tid))
    todo = [c for c in d["characters"] if not only or c["key"] in only]
    if not todo:
        raise SystemExit("Không có nhân vật nào để tạo")
    out_dir = cast_dir(tid)
    out_dir.mkdir(parents=True, exist_ok=True)
    with FlowSession(headless=headless, aspect="9:16") as fs:
        if d.get("project_url"):
            fs.open_project(d["project_url"])
        else:
            d["project_url"] = fs.new_project()
            fs.rename_project(d["project_name"])
            save(tid, d)  # nhớ dự án ngay: lỗi giữa chừng thì lần sau dùng lại, không tạo dự án trùng tên
        for c in todo:
            out = out_dir / f"{c['key']}.jpg"
            log(f"Nhân vật {c['name']}")
            fs.make_image(SHEET.format(style=d.get("style", ""), name=c["name"], look=c["look"]), out)
            c["file"] = out.name
            try:  # tên Flow tự đặt cho ảnh (đọc ảnh mới nhất trong bảng Add ingredients) để sau này gắn làm tham chiếu
                c["title"] = fs.newest_title(d["project_name"]).rstrip("…").strip() or fs.last_title or ""
            except Exception:  # noqa: BLE001
                c["title"] = fs.last_title or ""
            fs.back_to_project()
            c["made"] = datetime.now().isoformat(timespec="seconds")
            d["approved"] = None
            save(tid, d)
            if not c["title"]:
                log(f"  chưa đọc được tên ảnh trên Flow cho {c['name']}: khi tạo cảnh sẽ không gắn được ảnh này")
    d["approved"] = None
    d["made"] = datetime.now().isoformat(timespec="seconds")
    save(tid, d)
    log(f"Đã tạo {len(todo)} ảnh nhân vật cho '{cat['name']}'. Xem và duyệt ở tab Chủ đề chính.")
    return d


def approve(tid: str) -> dict:
    d = load(tid)
    if not d.get("characters"):
        raise SystemExit("Chưa có bộ nhân vật")
    missing = [c["name"] for c in d["characters"] if not c.get("title") or not (cast_dir(tid) / c.get("file", "-")).exists()]
    if missing:
        raise SystemExit("Còn nhân vật chưa có ảnh trên Flow: " + ", ".join(missing))
    d["approved"] = datetime.now().isoformat(timespec="seconds")
    save(tid, d)
    return d


def refs_for(tid: str | None, prompt: str) -> tuple[str | None, list[str]]:
    """(tên dự án nhân vật của ĐÚNG kênh này, tên ảnh chuẩn của các nhân vật được nhắc trong prompt). Chưa duyệt -> rỗng."""
    if not tid:
        return None, []
    d = load(tid)
    if not d.get("approved") or d.get("category") != tid or d.get("project_name") != project_name(tid):
        return None, []
    low = prompt.lower()
    hits = []
    for c in d.get("characters", []):
        names = [c["name"], *c.get("aliases", [])]
        if c.get("title") and any(re.search(r"\b" + re.escape(n.lower()) + r"\b", low) for n in names if len(n) > 2):
            hits.append(c["title"])
    return d["project_name"], hits[:MAX_REFS]


def ref_images(tid: str | None, prompt: str) -> list[Path]:
    """Ảnh chuẩn trên máy của các nhân vật trong prompt (bước kiểm tra hình so sánh với ảnh này)."""
    if not tid:
        return []
    d = load(tid)
    if not d.get("approved"):
        return []
    low = prompt.lower()
    out = []
    for c in d.get("characters", []):
        names = [c["name"], *c.get("aliases", [])]
        f = cast_dir(tid) / c.get("file", "-")
        if f.exists() and any(re.search(r"\b" + re.escape(n.lower()) + r"\b", low) for n in names if len(n) > 2):
            out.append(f)
    return out[:MAX_REFS]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Bộ nhân vật cố định theo kênh")
    ap.add_argument("cmd", choices=["make", "approve", "show", "parse"])
    ap.add_argument("category")
    ap.add_argument("--only", help="key nhân vật cần tạo lại, cách nhau dấu phẩy")
    ap.add_argument("--show-browser", action="store_true")
    a = ap.parse_args()
    if a.cmd == "make":
        make(a.category, [x for x in (a.only or "").split(",") if x] or None, headless=not a.show_browser)
    elif a.cmd == "approve":
        approve(a.category)
        print("Đã duyệt bộ nhân vật")
    elif a.cmd == "parse":
        print(json.dumps(parse(a.category), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(load(a.category), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
