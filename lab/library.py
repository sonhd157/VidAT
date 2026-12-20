"""Thư viện ảnh/clip của từng kênh: dùng lại ảnh, clip Flow đã được duyệt thay vì tạo mới.

- Nạp vào: khi bạn DUYỆT một video (review_desk.after_approve), ảnh/clip Flow của các cảnh được QA chấm ổn được chép vào
  library/<id kênh>/ (thư mục dữ liệu, không bị dọn tự động khi video bị dọn sau 8 ngày).
- Dùng lại (bước media, trước khi gọi Flow): mỗi cảnh lọc vài ứng viên gần nghĩa nhất (so lời đọc + mô tả hình), một lần
  gọi Claude chọn ứng viên THẬT SỰ khớp (người, bối cảnh, hành động) hoặc bỏ. Ảnh dùng lại được cắt khung khác đi một
  chút; cảnh dùng lại vẫn qua bước QA như ảnh mới (QA chấm lỗi thì tạo lại bằng Flow).
- Chống rập khuôn: mỗi ảnh/clip dùng tối đa MAX_USES lần, không dùng lại trong REST_DAYS ngày, mỗi video dùng lại tối
  đa MAX_SHARE số cảnh có hình. Chỉ dùng trong cùng kênh (nhân vật, phong cách riêng từng kênh), cùng chiều khung hình.
- Ảnh Flow không tốn credit nhưng có giới hạn lượt/ngày; clip tốn credit. Thư viện tiết kiệm cả hai.

  python library.py add <slug>          # nạp ảnh/clip của một video đã duyệt
  python library.py backfill <id kênh>  # nạp từ mọi video đã duyệt của kênh
  python library.py show <id kênh>
"""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

import topics as T
from storage import JOBS, LIBRARY

MAX_USES = 3        # một ảnh/clip xuất hiện tối đa ở 3 video (kể cả video gốc)
REST_DAYS = 14      # không dùng lại trong 14 ngày kể từ lần dùng gần nhất
MAX_SHARE = 0.35    # mỗi video dùng lại tối đa 35% số cảnh có hình
MAX_GB = 4.0        # mỗi kênh giữ tối đa ~4 GB, vượt thì bỏ mục cũ ít dùng
IMG_EXT = (".jpg", ".png", ".webp")


def lib_dir(tid: str) -> Path:
    return LIBRARY / tid


def _index_file(tid: str) -> Path:
    return lib_dir(tid) / "index.json"


def index(tid: str) -> list[dict]:
    f = _index_file(tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def _save(tid: str, items: list[dict]) -> None:
    f = _index_file(tid)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def _j(f: Path) -> dict:
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _sha(f: Path) -> str:
    h = hashlib.sha1()
    with f.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _orient(f: Path, kind: str) -> str:
    if kind == "image":
        from PIL import Image

        w, h = Image.open(f).size
    else:
        import subprocess

        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", str(f)], capture_output=True, text=True)
        w, h = (int(x) for x in (r.stdout.strip() or "16,9").split(",")[:2])
    return "portrait" if h > w else "landscape"


# ---------------------------------------------------------------- nạp vào
def add(slug: str, log=print) -> int:
    """Nạp ảnh/clip Flow của video đã duyệt (cảnh QA chấm ổn/nhẹ; không lấy cảnh vốn lấy từ thư viện)."""
    job = JOBS / slug
    tid = T.job_category(job)
    if not tid:
        return 0
    if (_j(job / "meta.json").get("approval") or {}).get("status") != "approved":
        log("  thư viện: chỉ nạp ảnh của video đã duyệt")
        return 0
    script = _j(job / "script.json")
    reused = {int(k) for k in (_j(job / "job.json").get("library") or {})}
    bad = {v.get("scene") for v in (_j(job / "qa.json").get("files") or {}).values() if v.get("verdict") == "bad"}
    items = index(tid)
    known = {x["sha"] for x in items}
    style = script.get("style", "")
    n = 0
    for i, sc in enumerate(script.get("scenes", []), 1):
        if i in reused or i in bad:
            continue
        cands = [("video", job / "flow" / f"scene-{i}.mp4")] + [("image", job / "img" / f"scene-{i}{e}") for e in IMG_EXT]
        for kind, f in cands:
            if not f.exists():
                continue
            sha = _sha(f)
            if sha in known:
                break
            dst = lib_dir(tid) / f"{sha}{f.suffix}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
            items.append({"id": sha, "sha": sha, "file": dst.name, "kind": kind, "orient": _orient(f, kind),
                          "prompt": (sc.get("flow_prompt") if kind == "video" else sc.get("image_prompt")) or "",
                          "text": sc.get("text", "")[:400], "style": style[:200], "source": slug, "scene": i,
                          "added": datetime.now().isoformat(timespec="seconds"),
                          "uses": [{"job": slug, "scene": i, "at": datetime.now().isoformat(timespec="seconds")}]})
            known.add(sha)
            n += 1
            break
    _trim(tid, items)
    _save(tid, items)
    if n:
        log(f"  thư viện kênh: +{n} ảnh/clip (tổng {len(items)})")
    return n


def _trim(tid: str, items: list[dict]) -> None:
    """Giữ dung lượng thư viện dưới MAX_GB: bỏ mục hết lượt dùng trước, rồi mục cũ nhất."""
    d = lib_dir(tid)
    size = sum((d / x["file"]).stat().st_size for x in items if (d / x["file"]).exists())
    if size <= MAX_GB * 1e9:
        return
    order = sorted(items, key=lambda x: (len(x["uses"]) < MAX_USES, x["added"]))
    for x in order:
        if size <= MAX_GB * 0.9e9:
            break
        f = d / x["file"]
        if f.exists():
            size -= f.stat().st_size
            f.unlink()
        items.remove(x)


def backfill(tid: str, log=print) -> int:
    n = 0
    for d in sorted(JOBS.iterdir()) if JOBS.exists() else []:
        if d.is_dir() and T.job_category(d) == tid and (_j(d / "meta.json").get("approval") or {}).get("status") == "approved":
            n += add(d.name, log=lambda *_: None)
    log(f"Đã nạp {n} ảnh/clip vào thư viện kênh {tid} (tổng {len(index(tid))})")
    return n


# ---------------------------------------------------------------- dùng lại
def _available(x: dict, slug: str, now: datetime) -> bool:
    if len(x["uses"]) >= MAX_USES or any(u["job"] == slug for u in x["uses"]):
        return False
    last = max(datetime.fromisoformat(u["at"]) for u in x["uses"])
    return now - last >= timedelta(days=REST_DAYS)


PICK = """Bạn chọn ảnh/clip có sẵn trong thư viện của kênh để dùng lại cho video mới, thay vì tạo hình mới.
Người xem nhìn hình trong lúc nghe lời đọc: hình phải MINH HỌA ĐÚNG điều lời đọc đang nói. Với từng ứng viên, xét 3 điều:
- "person": người trong hình khớp người cảnh cần (cùng giới, độ tuổi, số người; cảnh không có người thì hình cũng không
  có người làm việc khác). Tên nhân vật khác nhau nhưng cùng ngoại hình thì vẫn khớp.
- "place": cùng bối cảnh (phòng tắm khác phòng bếp, phòng ngủ khác phòng khách, ngày khác đêm).
- "action": thể hiện đúng hành động hoặc đồ vật CHÍNH mà lời đọc nhắc tới (lời đọc nói thở đặt tay lên bụng mà hình là
  bàn đầu giường thì sai).
"score" 0-10: mức người xem thấy hình hợp lời đọc. Chỉ đưa vào kết quả ứng viên tốt nhất của mỗi cảnh; cảnh không có
ứng viên đạt cả 3 điều thì bỏ qua. Mỗi id chỉ dùng cho tối đa một cảnh. Không chắc thì không chọn.

CÁC CẢNH CẦN HÌNH (số cảnh, lời đọc, mô tả hình định tạo) và ứng viên của từng cảnh:
{scenes}

Chỉ trả JSON: {{"pick": [{{"scene": 3, "id": "...", "person": true, "place": true, "action": true, "score": 9,
"why": "..."}}]}}"""


def reuse(job: Path, script: dict, log=print, ask=None, clips: bool | None = None) -> dict[int, str]:
    """Trước khi gọi Flow: chép ảnh/clip phù hợp từ thư viện vào img/ hoặc flow/ của video. Trả {cảnh: id}."""
    import dedupe

    tid = T.job_category(job)
    cat = T.get(tid) or {}
    if not tid or cat.get("library") is False:
        return {}
    items = index(tid)
    if not items:
        return {}
    now = datetime.now()
    orient = "landscape" if script.get("format") == "long" else "portrait"
    video_mode = script.get("visual") == "video" if clips is None else clips
    need = []
    for i, sc in enumerate(script.get("scenes", []), 1):
        if sc.get("card"):
            continue
        has = any((job / "img" / f"scene-{i}{e}").exists() for e in IMG_EXT) or (job / "flow" / f"scene-{i}.mp4").exists()
        kind = "video" if (video_mode and sc.get("flow_prompt")) else ("image" if sc.get("image_prompt") else None)
        if kind and not has:
            need.append((i, kind, sc))
    media_scenes = sum(1 for sc in script.get("scenes", []) if not sc.get("card") and (sc.get("image_prompt") or sc.get("flow_prompt")))
    budget = int(media_scenes * MAX_SHARE)
    if not need or budget < 1:
        return {}
    pool = [x for x in items if x["orient"] == orient and _available(x, job.name, now) and (lib_dir(tid) / x["file"]).exists()]
    blocks, cand_ids = [], {}
    for i, kind, sc in need:
        want = sc.get("flow_prompt") if kind == "video" else sc.get("image_prompt")
        scored = sorted(((0.6 * dedupe.tri_sim(want, x["prompt"]) + 0.4 * dedupe.tri_sim(sc.get("text", ""), x["text"]), x)
                         for x in pool if x["kind"] == kind), key=lambda t: t[0], reverse=True)
        top = [x for s, x in scored[:5] if s >= 0.22]
        if not top:
            continue
        cand_ids[i] = {x["id"] for x in top}
        blocks.append(f"Cảnh {i}: lời đọc \"{sc.get('text', '')[:300]}\"\n  hình định tạo: {want[:300]}\n"
                      + "\n".join(f"  - id {x['id']}: hình có sẵn \"{x['prompt'][:300]}\" (lời đọc gốc: \"{x['text'][:160]}\")"
                                  for x in top))
    if not blocks:
        return {}
    if ask is None:
        from analyzer import ask_claude as ask
    try:
        res = ask(PICK.format(scenes="\n\n".join(blocks)), timeout=600)
    except Exception as e:  # noqa: BLE001
        log(f"  thư viện: chưa chọn được ({str(e)[:120]}); tạo mới bằng Flow")
        return {}
    by_id = {x["id"]: x for x in pool}
    done: dict[int, str] = {}
    used: set[str] = set()
    for p in res.get("pick", []):
        try:
            i = int(p.get("scene"))
        except (TypeError, ValueError):
            continue
        x = by_id.get(str(p.get("id")))
        try:
            score = float(p.get("score") or 0)
        except (TypeError, ValueError):
            score = 0
        if not all(p.get(k) is True for k in ("person", "place", "action")) or score < 8:
            continue
        if not x or i in done or x["id"] in used or x["id"] not in cand_ids.get(i, set()) or len(done) >= budget:
            continue
        src = lib_dir(tid) / x["file"]
        if x["kind"] == "image":
            dst = job / "img" / f"scene-{i}.jpg"
            _variant(src, dst, f"{job.name}:{i}")
        else:
            dst = job / "flow" / f"scene-{i}.mp4"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        done[i] = x["id"]
        used.add(x["id"])
        x["uses"].append({"job": job.name, "scene": i, "at": now.isoformat(timespec="seconds")})
    if done:
        _save(tid, items)
        jf = job / "job.json"
        d = _j(jf)
        d["library"] = {**(d.get("library") or {}), **{str(k): v for k, v in done.items()}}
        jf.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        n_vid = sum(1 for v in done.values() if by_id[v]["kind"] == "video")
        __import__("usage").note(library_images=len(done) - n_vid, library_clips=n_vid)
        log(f"  thư viện kênh: dùng lại {len(done)} cảnh ({n_vid} clip) thay vì tạo mới: cảnh {sorted(done)}")
    return done


def _variant(src: Path, dst: Path, seed: str) -> None:
    """Cắt khung khác đi một chút (giữ 90-94% khung, lệch về một góc) để ảnh dùng lại không y hệt lần trước."""
    from PIL import Image

    rnd = random.Random(seed)
    im = Image.open(src).convert("RGB")
    w, h = im.size
    k = rnd.uniform(0.90, 0.94)
    cw, ch = int(w * k), int(h * k)
    x0, y0 = rnd.randint(0, w - cw), rnd.randint(0, h - ch)
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.LANCZOS).save(dst, quality=92)


# ---------------------------------------------------------------- xem
def stats(tid: str) -> dict:
    items = index(tid)
    d = lib_dir(tid)
    reuses = sum(max(0, len(x["uses"]) - 1) for x in items)
    return {"items": len(items), "images": sum(1 for x in items if x["kind"] == "image"),
            "clips": sum(1 for x in items if x["kind"] == "video"), "reuses": reuses,
            "clip_reuses": sum(max(0, len(x["uses"]) - 1) for x in items if x["kind"] == "video"),
            "gb": sum((d / x["file"]).stat().st_size for x in items if (d / x["file"]).exists()) / 1e9}


def report_md(tid: str) -> str:
    s = stats(tid)
    if not s["items"]:
        return ("Thư viện kênh trống. Ảnh/clip được nạp khi bạn duyệt video (hoặc bấm **Nạp từ video đã duyệt**).")
    return (f"**{s['items']}** mục ({s['images']} ảnh, {s['clips']} clip, {s['gb']:.2f} GB). Đã dùng lại **{s['reuses']}** "
            f"lần, trong đó {s['clip_reuses']} lần là clip (mỗi lần tiết kiệm credit của một clip). Quy tắc: mỗi mục tối đa "
            f"{MAX_USES} video, nghỉ {REST_DAYS} ngày giữa hai lần dùng, mỗi video dùng lại tối đa {int(MAX_SHARE * 100)}% "
            f"số cảnh.")


def gallery(tid: str, n: int = 40) -> list[tuple[str, str]]:
    d = lib_dir(tid)
    rows = sorted(index(tid), key=lambda x: (len(x["uses"]), x["added"]), reverse=True)
    return [(str(d / x["file"]), f"{len(x['uses'])} lần · {x['prompt'][:60]}") for x in rows
            if x["kind"] == "image" and (d / x["file"]).exists()][:n]


def remove(tid: str, ids: list[str]) -> int:
    items = index(tid)
    keep = [x for x in items if x["id"] not in ids]
    for x in items:
        if x["id"] in ids:
            (lib_dir(tid) / x["file"]).unlink(missing_ok=True)
    _save(tid, keep)
    return len(items) - len(keep)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 3:
        print(__doc__)
        return
    cmd, arg = sys.argv[1], sys.argv[2]
    if cmd == "add":
        add(arg)
    elif cmd == "backfill":
        backfill(arg)
    elif cmd == "show":
        print(report_md(arg))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
