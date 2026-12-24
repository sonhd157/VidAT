"""Bản ngôn ngữ kia (Việt -> Anh, Anh -> Việt) từ video ĐÃ DUYỆT: chuyển thể (không dịch máy từng chữ), dùng lại ảnh/clip
Flow (gần như không tốn credit), giọng đọc, phụ đề, SEO, nguồn theo ngôn ngữ mới; đăng lên một kênh khác (chủ đề chính có
ngôn ngữ đó). Chỉ cần phụ đề, không cần video mới: dùng subs.py.

  python localize.py <slug video gốc> --category <id chủ đề của ngôn ngữ kia> [--force] [--final]

Video mới: jobs/<slug>-en hoặc -vi. Vào tab Duyệt của kênh đó như mọi video khác.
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

PROMPT = """Bạn là biên tập viên YouTube song ngữ. Chuyển thể video {src} dưới đây thành bản {dst} cho khán giả
{people} (khán giả: {aud}). Kênh {dst}: "{channel}" ({desc}).

ĐÂY LÀ CHUYỂN THỂ, không dịch từng chữ: câu ngắn, tự nhiên như người bản xứ nói to, đúng giọng điệu kênh.
GIỮ NGUYÊN: số cảnh, thứ tự cảnh, ý chính và MỌI khẳng định đã được kiểm chứng (không thêm khẳng định mới,
không bỏ lời khuyên an toàn). ĐỘ DÀI: mỗi cảnh có "target_words" = số từ {dst} (đếm theo khoảng trắng) để đọc vừa đúng
thời lượng bản gốc; viết trong khoảng target_words ±15%, gọn ý, bỏ chữ thừa chứ không
bỏ ý an toàn. Lời phải KHỚP hình minh họa đã có (mô tả hình ở "image").
{change}
"highlight" là các từ có trong "text" mới. "big" ≤ 6 từ. "chapter" (nếu có) dịch ngắn gọn. "card" (nếu có) dịch mọi chữ,
giữ nguyên cấu trúc và số mục. Không giật tít, không hù dọa.

Kịch bản gốc (JSON):
{script}

Chỉ trả JSON: {{"title": "...", "description": "2-4 câu", "hashtags": ["#..."], "thumbnail_text": "2-5 từ",
"scenes": [{{"scene": 1, "text": "...", "big": "...", "highlight": ["..."], "chapter": "", "card": null}}],
"notes_vi": ["các chỗ đã đổi để hợp khán giả mới, viết tiếng Việt cho người duyệt"]}}"""

NAME = {"vi": "tiếng Việt", "en": "tiếng Anh"}
PEOPLE = {"en": "nói tiếng Anh, chủ yếu Mỹ/Anh/Canada/Úc", "vi": "người Việt"}
CHANGE = {
    "en": """ĐỔI cho hợp khán giả quốc tế: số cấp cứu/đường dây Việt Nam -> số tương ứng địa phương (vd "911 in the US"); bỏ tham
chiếu chỉ có ở Việt Nam (tên cơ sở, quy định, thương hiệu, tiền tệ có thể quy đổi); món ăn Việt trong hình thì gọi tên chung dễ hiểu (vd "a bowl of warm
rice porridge") hoặc giải thích ngắn; đơn vị theo thói quen Mỹ khi tự nhiên (giữ số liệu gốc, có thể thêm quy đổi).""",
    "vi": """ĐỔI cho hợp khán giả Việt Nam: số cấp cứu nước ngoài -> 115; đơn vị feet/inch/pound/°F -> mét/cm/kg/°C (làm tròn, giữ đúng độ
lớn); số tiền giữ USD như bản gốc, chỉ thêm "đô la", KHÔNG tự bịa tỷ giá; khái niệm chỉ có ở nước ngoài (vd 401(k), Medicare, S&P 500) giữ tên và giải
thích ngắn ngay trong câu; không biến quy định nước ngoài thành quy định Việt Nam. Tên riêng giữ nguyên. Số thập phân viết dấu phẩy.""",
}


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


WPS = {"en": 2.45, "vi": 3.8}  # từ mỗi giây: Edge en-US ~2,6-2,8 trừ chỗ ngắt nghỉ; VieNeu đo trên video đã làm (từ = tiếng, tách theo khoảng trắng)


def _targets(job: Path, script: dict, lang: str = "en") -> list[int]:
    """Số từ mục tiêu mỗi cảnh theo thời lượng đọc của bản gốc (timing.json); không có thì suy từ số từ gốc."""
    ratio = WPS[lang] / WPS["vi" if lang == "en" else "en"]
    f = job / "timing.json"
    durs = [sc.get("dur", 0) for sc in json.loads(f.read_text(encoding="utf-8")).get("scenes", [])] if f.exists() else []
    out = []
    for k, sc in enumerate(script["scenes"]):
        d = durs[k] if k < len(durs) and durs[k] else 0
        out.append(max(6, round(d * WPS[lang])) if d else max(6, round(len(sc["text"].split()) * ratio)))
    return out


def _slim(script: dict, targets: list[int] | None = None) -> dict:
    keep = ("text", "big", "highlight", "chapter", "card")
    return {"title": script.get("title"), "description": script.get("description"),
            "thumbnail_text": script.get("thumbnail_text"),
            "scenes": [{"scene": k, **{f: sc[f] for f in keep if sc.get(f)},
                        **({"target_words": targets[k - 1]} if targets else {}),
                        "image": (sc.get("image_prompt") or sc.get("flow_prompt") or "")[:300]}
                       for k, sc in enumerate(script["scenes"], 1)]}


def adapt(script: dict, cat: dict, targets: list[int] | None = None, lang: str = "en") -> dict:
    import analyzer

    src = script.get("lang", "vi")
    res = analyzer.ask_claude(PROMPT.format(channel=cat.get("channel") or cat["name"], desc=(cat.get("desc") or "")[:400],
                                            aud=__import__("groups").audience(cat),
                                            src=NAME[src], dst=NAME[lang].upper(), people=PEOPLE[lang], change=CHANGE[lang],
                                            script=json.dumps(_slim(script, targets), ensure_ascii=False, indent=1))
                              + __import__("groups").block(cat, "localize", lang),
                              timeout=1200)
    scenes = res.get("scenes") or []
    if len(scenes) != len(script["scenes"]):
        raise SystemExit(f"Chuyển thể trả {len(scenes)} cảnh, bản gốc có {len(script['scenes'])} cảnh: chạy lại")
    out = copy.deepcopy(script)
    for sc, new in zip(out["scenes"], sorted(scenes, key=lambda x: int(x.get("scene", 0)))):
        if not str(new.get("text", "")).strip():
            raise SystemExit(f"Cảnh {new.get('scene')} thiếu lời {NAME[lang]}")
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
                "lang": lang})
    if res.get("thumbnail_text"):
        out["thumbnail_text"] = str(res["thumbnail_text"]).strip()
    for k in ("hooks", "review", "reviewer_note"):  # của bản gốc; bản mới tự biên tập lại
        out.pop(k, None)
    out["localized_from"] = {"lang": script.get("lang", "vi"), "title": script.get("title")}
    out["_notes_vi"] = [str(x) for x in (res.get("notes_vi") or [])][:10]
    return out


TIGHTEN = """Rút gọn lời đọc {lang} của các cảnh video dưới đây cho vừa thời lượng (mỗi cảnh viết ĐÚNG khoảng
"target_words" từ, ±10%). Giữ nguyên ý chính, mọi lời khuyên an toàn và câu nhắc bắt buộc của nhóm nội dung; bỏ chữ thừa, gộp câu, nói
gọn tự nhiên như người bản xứ. "highlight" là 1-3 từ có trong text mới. Không thêm khẳng định mới.
{scenes}
Chỉ trả JSON: {{"scenes": [{{"scene": 1, "text": "...", "highlight": ["..."]}}]}}"""


def tighten(data: dict, targets: list[int], log=log) -> None:
    """Claude hay giữ số từ như bản gốc: cảnh dài quá 20% so với thời lượng thì viết gọn lại."""
    import analyzer

    over = [(k, sc) for k, sc in enumerate(data["scenes"], 1)
            if len(sc["text"].split()) > targets[k - 1] * 1.2 and not sc.get("card")]
    if not over:
        return
    log(f"  rút gọn {len(over)} cảnh cho vừa thời lượng bản gốc")
    rows = [{"scene": k, "target_words": targets[k - 1], "text": sc["text"]} for k, sc in over]
    res = analyzer.ask_claude(TIGHTEN.format(lang=NAME[data.get("lang", "en")], scenes=json.dumps(rows, ensure_ascii=False, indent=1)), timeout=600)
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
    src_lang = script.get("lang", "vi")
    lang = "vi" if src_lang == "en" else "en"
    if not force and R.state(src) not in ("đã duyệt", "đã đăng"):
        raise SystemExit(f"Video gốc đang '{R.state(src)}': chỉ chuyển thể video ĐÃ DUYỆT (hoặc thêm --force)")
    cat = T.require(category)
    if (cat.get("lang") or "vi") != lang:
        raise SystemExit(f"Video gốc là {NAME[src_lang]} nên cần kênh {NAME[lang]}; chủ đề '{category}' không phải (tab Chủ đề chính > Ngôn ngữ của kênh)")
    if T.job_category(src) == category:
        raise SystemExit("Bản chuyển thể phải thuộc chủ đề (kênh) khác video gốc")
    new = f"{slug}-{lang}"
    job = JOBS / new
    if T.job_category(job) not in (None, category):
        raise SystemExit(f"{new} đã thuộc chủ đề khác")
    job.mkdir(exist_ok=True)
    if force or not (job / "script.json").exists():
        for f in list(job.iterdir()):  # chuyển thể lại: bỏ mọi kết quả cũ (biên tập, giọng, SEO...), chỉ giữ hình
            if f.name not in ("img", "flow", "job.json"):
                shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)
        log(f"Chuyển thể sang {NAME[lang]}: \"{script['title']}\" (Claude, 1-4 phút)...")
        targets = _targets(src, script, lang)
        data = adapt(script, cat, targets, lang)
        tighten(data, targets, log)
        notes = data.pop("_notes_vi", [])
        (job / "script.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        (job / "localize.md").write_text(
            f"# Bản {NAME[lang]}\n\n" + f"Chuyển thể từ `{slug}` (\"{script['title']}\").\n\n"
            + "".join(f"- {n}\n" for n in notes) + "\n"
            + f"- [ ] Đã nghe/đọc bản {NAME[lang]}: tự nhiên, đúng nghĩa bản gốc, không thêm khẳng định mới\n",
            encoding="utf-8")
        log(f"  \"{data['title']}\" ({len(notes)} chỗ đổi cho khán giả mới)")
    for d in ("img", "flow"):  # dùng lại hình/clip Flow của bản gốc: không tốn thêm credit
        if (src / d).exists() and not (job / d).exists():
            shutil.copytree(src / d, job / d)
    cut3d = (src / "dossier.json").exists()
    if cut3d:  # 3D cắt lớp: cùng công trình thì dùng lại hồ sơ và mô hình, chỉ lên lại cú máy theo lời mới
        shutil.copy(src / "dossier.json", job / "dossier.json")
        (job / "code3d").mkdir(exist_ok=True)
        for n in ("model.js", "model.json", "model-check.jpg"):
            if (src / "code3d" / n).exists():
                shutil.copy(src / "code3d" / n, job / "code3d" / n)
    T.set_job_category(job, category)
    jf = job / "job.json"
    jd = json.loads(jf.read_text(encoding="utf-8")) if jf.exists() else {}
    jd["localized_from"] = slug
    jf.write_text(json.dumps(jd, ensure_ascii=False, indent=2), encoding="utf-8")
    sf = src / "job.json"
    sd = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}
    sd.setdefault("localized", {})[lang] = new
    sf.write_text(json.dumps(sd, ensure_ascii=False, indent=2), encoding="utf-8")
    src_opts = sd.get("opts") or {}
    cmd = [sys.executable, "-u", str(ROOT / "pipeline.py"), "--slug", new, "--category", category, "--from-stage", "review",
           "--lang", lang, "--tts", "auto" if lang == "en" else "vieneu", "--no-qa", "--format", script.get("format", "short")]
    if script.get("format") == "long":
        cmd += ["--minutes", str(src_opts.get("minutes") or 8), "--visual", script.get("visual", "image")]
    cmd += ["--final"] if final else ["--preview"]
    for k, flag in (("style", "--style"), ("transition", "--transition")):
        if src_opts.get(k):
            cmd += [flag, str(src_opts[k])]
    if cut3d or not src_opts.get("no_code3d", True):  # video gốc có cảnh code: vẽ lại theo ngôn ngữ mới, cùng phong cách
        cmd += ["--code3d", "--code-style", "cutaway3d" if cut3d else src_opts.get("code_style") or "auto"]
        if src_opts.get("code_style2") and not cut3d:
            cmd += ["--code-style2", src_opts["code_style2"]]
    cmd.append("--no-flow")  # hình đã có từ bản gốc; cảnh thiếu dùng đồ họa, không gọi Flow
    log(f"Dựng bản {NAME[lang]}: biên tập lại -> giọng đọc -> dựng -> SEO -> nguồn...")
    env = {**__import__("os").environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    r = subprocess.run(cmd, cwd=ROOT, env=env)
    if r.returncode:
        raise SystemExit(f"Dựng bản {NAME[lang]} lỗi (mã {r.returncode}); chạy lại từ Thư viện")
    return new


def main() -> None:
    ap = argparse.ArgumentParser(description="Bản tiếng Anh/tiếng Việt từ video đã duyệt")
    ap.add_argument("slug")
    ap.add_argument("--category", required=True, help="id chủ đề chính của ngôn ngữ kia (kênh riêng)")
    ap.add_argument("--force", action="store_true", help="chuyển thể lại / cho phép video gốc chưa duyệt")
    ap.add_argument("--final", action="store_true", help="render bản cuối ngay (mặc định bản xem nhanh để duyệt)")
    a = ap.parse_args()
    print("Xong:", localize(a.slug, a.category, a.force, a.final))


if __name__ == "__main__":
    main()
