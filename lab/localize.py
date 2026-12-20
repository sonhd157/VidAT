"""Bản tiếng Anh từ video tiếng Việt ĐÃ DUYỆT: chuyển thể (không dịch máy từng chữ), dùng lại ảnh/clip Flow (gần như
không tốn credit), giọng Anh (Edge, lỗi thì Kokoro offline), phụ đề, SEO, nguồn tiếng Anh; đăng lên kênh tiếng Anh riêng
(một chủ đề chính có ngôn ngữ "en").

  python localize.py <slug video gốc> --category <id chủ đề tiếng Anh> [--force] [--final]

Video mới: jobs/<slug>-en. Vào tab Duyệt của kênh tiếng Anh như mọi video khác (bạn cần đọc duyệt được tiếng Anh).
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402

from storage import JOBS  # noqa: E402

PROMPT = """Bạn là biên tập viên YouTube song ngữ. Chuyển thể video tiếng Việt dưới đây thành bản TIẾNG ANH cho khán giả nói
tiếng Anh (chủ yếu Mỹ/Anh/Canada/Úc; khán giả: {aud}). Kênh tiếng Anh: "{channel}" ({desc}).

ĐÂY LÀ CHUYỂN THỂ, không dịch từng chữ: câu ngắn, tự nhiên như người bản xứ nói to, đúng giọng điệu kênh.
GIỮ NGUYÊN: số cảnh, thứ tự cảnh, ý chính và MỌI khẳng định đã được kiểm chứng (không thêm khẳng định mới,
không bỏ lời khuyên an toàn). ĐỘ DÀI: mỗi cảnh có "target_words" = số từ tiếng Anh để đọc vừa đúng thời lượng bản gốc
(tiếng Anh đọc ít từ hơn tiếng Việt cho cùng thời gian); viết trong khoảng target_words ±15%, gọn ý, bỏ chữ thừa chứ không
bỏ ý an toàn. Lời phải KHỚP hình minh họa đã có (mô tả hình ở "image").
ĐỔI cho hợp khán giả quốc tế: số cấp cứu/đường dây Việt Nam -> số tương ứng địa phương (vd "911 in the US"); bỏ tham
chiếu chỉ có ở Việt Nam (tên cơ sở, quy định, thương hiệu, tiền tệ có thể quy đổi); món ăn Việt trong hình thì gọi tên chung dễ hiểu (vd "a bowl of warm
rice porridge") hoặc giải thích ngắn; đơn vị theo thói quen Mỹ khi tự nhiên (giữ số liệu gốc, có thể thêm quy đổi).
"highlight" là các từ có trong "text" mới. "big" ≤ 6 từ. "chapter" (nếu có) dịch ngắn gọn. "card" (nếu có) dịch mọi chữ,
giữ nguyên cấu trúc và số mục. Không giật tít, không hù dọa.

Kịch bản gốc (JSON):
{script}

Chỉ trả JSON: {{"title": "...", "description": "2-4 câu", "hashtags": ["#..."], "thumbnail_text": "2-5 từ",
"scenes": [{{"scene": 1, "text": "...", "big": "...", "highlight": ["..."], "chapter": "", "card": null}}],
"notes_vi": ["các chỗ đã đổi để hợp khán giả quốc tế, viết tiếng Việt cho người duyệt"]}}"""


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


EN_WPS = 2.45  # từ tiếng Anh mỗi giây (Edge en-US đọc ~2,6-2,8 từ/giây; chừa chỗ ngắt nghỉ)


def _targets(job: Path, script: dict) -> list[int]:
    """Số từ tiếng Anh mục tiêu mỗi cảnh, theo thời lượng đọc của bản gốc (timing.json); không có thì ~65% số từ gốc."""
    f = job / "timing.json"
    durs = [sc.get("dur", 0) for sc in json.loads(f.read_text(encoding="utf-8")).get("scenes", [])] if f.exists() else []
    out = []
    for k, sc in enumerate(script["scenes"]):
        d = durs[k] if k < len(durs) and durs[k] else 0
        out.append(max(6, round(d * EN_WPS)) if d else max(6, round(len(sc["text"].split()) * 0.65)))
    return out


def _slim(script: dict, targets: list[int] | None = None) -> dict:
    keep = ("text", "big", "highlight", "chapter", "card")
    return {"title": script.get("title"), "description": script.get("description"),
            "thumbnail_text": script.get("thumbnail_text"),
            "scenes": [{"scene": k, **{f: sc[f] for f in keep if sc.get(f)},
                        **({"target_words": targets[k - 1]} if targets else {}),
                        "image": (sc.get("image_prompt") or sc.get("flow_prompt") or "")[:300]}
                       for k, sc in enumerate(script["scenes"], 1)]}


def adapt(script: dict, cat: dict, targets: list[int] | None = None) -> dict:
    import analyzer

    res = analyzer.ask_claude(PROMPT.format(channel=cat.get("channel") or cat["name"], desc=(cat.get("desc") or "")[:400],
                                            aud=__import__("groups").audience(cat),
                                            script=json.dumps(_slim(script, targets), ensure_ascii=False, indent=1))
                              + __import__("groups").block(cat, "localize", "en"),
                              timeout=1200)
    scenes = res.get("scenes") or []
    if len(scenes) != len(script["scenes"]):
        raise SystemExit(f"Chuyển thể trả {len(scenes)} cảnh, bản gốc có {len(script['scenes'])} cảnh: chạy lại")
    out = copy.deepcopy(script)
    for sc, new in zip(out["scenes"], sorted(scenes, key=lambda x: int(x.get("scene", 0)))):
        if not str(new.get("text", "")).strip():
            raise SystemExit(f"Cảnh {new.get('scene')} thiếu lời tiếng Anh")
        sc["text"] = new["text"].strip()
        for f in ("big", "chapter"):
            if sc.get(f) or new.get(f):
                sc[f] = str(new.get(f) or "").strip()
        sc["highlight"] = [h for h in (new.get("highlight") or []) if h and h.lower() in sc["text"].lower()][:4]
        if sc.get("card") and isinstance(new.get("card"), dict):
            sc["card"] = {**sc["card"], **{k: v for k, v in new["card"].items() if k != "type"}}
    out.update({"title": str(res.get("title") or script["title"]).strip()[:100],
                "description": str(res.get("description") or "").strip(),
                "hashtags": [h if str(h).startswith("#") else "#" + str(h) for h in (res.get("hashtags") or [])][:8],
                "lang": "en"})
    if res.get("thumbnail_text"):
        out["thumbnail_text"] = str(res["thumbnail_text"]).strip()
    for k in ("hooks", "review", "reviewer_note"):  # của bản gốc; bản tiếng Anh tự biên tập lại
        out.pop(k, None)
    out["localized_from"] = {"lang": script.get("lang", "vi"), "title": script.get("title")}
    out["_notes_vi"] = [str(x) for x in (res.get("notes_vi") or [])][:10]
    return out


TIGHTEN = """Rút gọn lời đọc tiếng Anh của các cảnh video dưới đây cho vừa thời lượng (mỗi cảnh viết ĐÚNG khoảng
"target_words" từ, ±10%). Giữ nguyên ý chính, mọi lời khuyên an toàn và câu nhắc bắt buộc của nhóm nội dung; bỏ chữ thừa, gộp câu, nói
gọn tự nhiên như người bản xứ. "highlight" là 1-3 từ có trong text mới. Không thêm khẳng định mới.
{scenes}
Chỉ trả JSON: {{"scenes": [{{"scene": 1, "text": "...", "highlight": ["..."]}}]}}"""


def tighten(data: dict, targets: list[int], log=log) -> None:
    """Claude hay giữ số từ như bản tiếng Việt (tiếng Anh đọc chậm hơn trên mỗi từ): cảnh dài quá 20% thì viết gọn lại."""
    import analyzer

    over = [(k, sc) for k, sc in enumerate(data["scenes"], 1)
            if len(sc["text"].split()) > targets[k - 1] * 1.2 and not sc.get("card")]
    if not over:
        return
    log(f"  rút gọn {len(over)} cảnh cho vừa thời lượng bản gốc")
    rows = [{"scene": k, "target_words": targets[k - 1], "text": sc["text"]} for k, sc in over]
    res = analyzer.ask_claude(TIGHTEN.format(scenes=json.dumps(rows, ensure_ascii=False, indent=1)), timeout=600)
    got = {int(x.get("scene", 0)): x for x in res.get("scenes", []) if str(x.get("text", "")).strip()}
    for k, sc in over:
        new = got.get(k)
        if new and len(new["text"].split()) < len(sc["text"].split()):
            sc["text"] = new["text"].strip()
            sc["highlight"] = [h for h in (new.get("highlight") or []) if h and h.lower() in sc["text"].lower()][:3]


def localize(slug: str, category: str, force: bool = False, final: bool = False, log=log) -> str:
    import review_desk as R

    src = JOBS / slug
    if not (src / "script.json").exists():
        raise SystemExit(f"Không có video {slug}")
    script = json.loads((src / "script.json").read_text(encoding="utf-8"))
    if script.get("lang", "vi") != "vi":
        raise SystemExit("Video gốc phải là tiếng Việt")
    if not force and R.state(src) not in ("đã duyệt", "đã đăng"):
        raise SystemExit(f"Video gốc đang '{R.state(src)}': chỉ chuyển thể video ĐÃ DUYỆT (hoặc thêm --force)")
    cat = T.require(category)
    if cat.get("lang") != "en":
        raise SystemExit(f"Chủ đề '{category}' chưa đặt ngôn ngữ tiếng Anh (tab Chủ đề chính > Ngôn ngữ của kênh)")
    if T.job_category(src) == category:
        raise SystemExit("Bản tiếng Anh phải thuộc chủ đề (kênh) khác video gốc")
    new = f"{slug}-en"
    job = JOBS / new
    if T.job_category(job) not in (None, category):
        raise SystemExit(f"{new} đã thuộc chủ đề khác")
    job.mkdir(exist_ok=True)
    if force or not (job / "script.json").exists():
        for f in list(job.iterdir()):  # chuyển thể lại: bỏ mọi kết quả cũ (biên tập, giọng, SEO...), chỉ giữ hình
            if f.name not in ("img", "flow", "job.json"):
                shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)
        log(f"Chuyển thể sang tiếng Anh: \"{script['title']}\" (Claude, 1-4 phút)...")
        targets = _targets(src, script)
        data = adapt(script, cat, targets)
        tighten(data, targets, log)
        notes = data.pop("_notes_vi", [])
        (job / "script.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        (job / "localize.md").write_text(
            "# Bản tiếng Anh\n\n" + f"Chuyển thể từ `{slug}` (\"{script['title']}\").\n\n"
            + "".join(f"- {n}\n" for n in notes) + "\n"
            + "- [ ] Đã nghe/đọc bản tiếng Anh: tự nhiên, đúng nghĩa bản gốc, không thêm khẳng định mới\n",
            encoding="utf-8")
        log(f"  \"{data['title']}\" ({len(notes)} chỗ đổi cho khán giả quốc tế)")
    for d in ("img", "flow"):  # dùng lại hình/clip Flow của bản gốc: không tốn thêm credit
        if (src / d).exists() and not (job / d).exists():
            shutil.copytree(src / d, job / d)
    T.set_job_category(job, category)
    jf = job / "job.json"
    jd = json.loads(jf.read_text(encoding="utf-8")) if jf.exists() else {}
    jd["localized_from"] = slug
    jf.write_text(json.dumps(jd, ensure_ascii=False, indent=2), encoding="utf-8")
    sf = src / "job.json"
    sd = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}
    sd.setdefault("localized", {})["en"] = new
    sf.write_text(json.dumps(sd, ensure_ascii=False, indent=2), encoding="utf-8")
    src_opts = sd.get("opts") or {}
    cmd = [sys.executable, "-u", str(ROOT / "pipeline.py"), "--slug", new, "--category", category, "--from-stage", "review",
           "--lang", "en", "--tts", "auto", "--no-qa", "--format", script.get("format", "short")]
    if script.get("format") == "long":
        cmd += ["--minutes", str(src_opts.get("minutes") or 8), "--visual", script.get("visual", "image")]
    cmd += ["--final"] if final else ["--preview"]
    for k, flag in (("style", "--style"), ("transition", "--transition")):
        if src_opts.get(k):
            cmd += [flag, str(src_opts[k])]
    cmd.append("--no-flow")  # hình đã có từ bản gốc; cảnh thiếu dùng hình vẽ, không gọi Flow
    log("Dựng bản tiếng Anh: biên tập lại (tiếng Anh) -> giọng Anh -> dựng -> SEO tiếng Anh -> nguồn...")
    env = {**__import__("os").environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    r = subprocess.run(cmd, cwd=ROOT, env=env)
    if r.returncode:
        raise SystemExit(f"Dựng bản tiếng Anh lỗi (mã {r.returncode}); chạy lại từ Thư viện")
    return new


def main() -> None:
    ap = argparse.ArgumentParser(description="Bản tiếng Anh từ video tiếng Việt đã duyệt")
    ap.add_argument("slug")
    ap.add_argument("--category", required=True, help="id chủ đề chính tiếng Anh (kênh riêng)")
    ap.add_argument("--force", action="store_true", help="chuyển thể lại / cho phép video gốc chưa duyệt")
    ap.add_argument("--final", action="store_true", help="render bản cuối ngay (mặc định bản xem nhanh để duyệt)")
    a = ap.parse_args()
    print("Xong:", localize(a.slug, a.category, a.force, a.final))


if __name__ == "__main__":
    main()
