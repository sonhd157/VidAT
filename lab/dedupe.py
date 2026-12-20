"""Chống nội dung lặp lại: YouTube (7/2026) siết "nội dung lặp lại, sản xuất hàng loạt". Trước và sau khi viết kịch bản,
so với các video đã có cùng chủ đề chính:

- tiêu đề/ý tưởng mới giống tiêu đề cũ (so trigram ký tự) -> hàng đợi bỏ qua, tạo tay thì cảnh báo;
- lời thoại mới trùng cụm 3 từ với video cũ (Jaccard) -> ghi dup.md vào checklist duyệt;
- kịch bản mới được nhắc danh sách video đã có để chọn góc nhìn, ví dụ khác.
Short cắt từ video dài không bị so với video gốc của nó.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import topics as T

JOBS = Path(__file__).resolve().parent / "jobs"
TITLE_LIMIT = 0.6    # hệ số Dice trigram tiêu đề/ý tưởng (đo: cùng đề tài 0.66-0.79, đề tài khác < 0.45)
TEXT_LIMIT = 0.12    # Jaccard cụm 3 từ của lời thoại (kịch bản khác nhau cùng đề tài thường < 0.05)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^a-z0-9 ]+", " ", re.sub(r"\s+", " ", s)).strip()


def trigrams(s: str) -> set[str]:
    s = f"  {norm(s)}  "
    return {s[i:i + 3] for i in range(len(s) - 2)}


def tri_sim(a: str, b: str) -> float:
    x, y = trigrams(a), trigrams(b)
    return 2 * len(x & y) / (len(x) + len(y)) if x and y else 0.0


def shingles(text: str, n: int = 3) -> set[str]:
    w = norm(text).split()
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / max(1, len(a | b)) if a and b else 0.0


def existing(tid: str | None, exclude: str | None = None) -> list[dict]:
    out = []
    if not JOBS.exists():
        return out
    ex_parent = None
    if exclude and (JOBS / exclude / "job.json").exists():
        ex_parent = json.loads((JOBS / exclude / "job.json").read_text(encoding="utf-8")).get("parent")
    for job in JOBS.iterdir():
        if not job.is_dir() or job.name in (exclude, ex_parent) or job.name.startswith(("_", ".")):
            continue
        sf = job / "script.json"
        if not sf.exists() or (tid and T.job_category(job) != tid):
            continue
        jd = json.loads((job / "job.json").read_text(encoding="utf-8")) if (job / "job.json").exists() else {}
        if exclude and jd.get("parent") == exclude:
            continue  # Short con của chính video này
        try:
            s = json.loads(sf.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        title = s.get("title", "")
        mf = job / "meta.json"
        if mf.exists():
            title = json.loads(mf.read_text(encoding="utf-8")).get("title") or title
        out.append({"slug": job.name, "title": title, "text": " ".join(x["text"] for x in s.get("scenes", []))})
    return out


def similar_titles(topic: str, tid: str | None, exclude: str | None = None) -> list[tuple[str, str, float]]:
    hits = [(e["slug"], e["title"], round(tri_sim(topic, e["title"]), 2)) for e in existing(tid, exclude)]
    return sorted([h for h in hits if h[2] >= TITLE_LIMIT], key=lambda h: -h[2])


def similar_scripts(script: dict, tid: str | None, exclude: str | None) -> list[tuple[str, str, float]]:
    mine = shingles(" ".join(x["text"] for x in script.get("scenes", [])))
    hits = [(e["slug"], e["title"], round(jaccard(mine, shingles(e["text"])), 3)) for e in existing(tid, exclude)]
    return sorted(hits, key=lambda h: -h[2])


def titles_for_prompt(tid: str | None, exclude: str | None = None, limit: int = 40) -> str:
    ts = [e["title"] for e in existing(tid, exclude)][:limit]
    return "; ".join(f'"{t}"' for t in ts)


def check_script(job: Path, script: dict, tid: str | None, log) -> None:
    hits = similar_scripts(script, tid, job.name)
    top = [h for h in hits if h[2] >= TEXT_LIMIT]
    f = job / "dup.md"
    if not top:
        f.unlink(missing_ok=True)
        if hits:
            log(f"  chống lặp: giống nhất '{hits[0][1][:50]}' ({hits[0][2]:.0%} cụm từ) - ổn")
        return
    L = ["# Chống nội dung lặp lại", ""]
    for slug, title, sc in top[:3]:
        L.append(f"- [ ] Lời thoại trùng {sc:.0%} cụm từ với video \"{title}\" ({slug}): đổi góc nhìn, ví dụ, cách mở đầu "
                 "cho khác hẳn (YouTube hạn chế kiếm tiền với nội dung lặp lại)")
    f.write_text("\n".join(L) + "\n", encoding="utf-8")
    log(f"  ⚠ chống lặp: trùng {top[0][2]:.0%} cụm từ với '{top[0][1][:50]}' -> dup.md (checklist duyệt)")
