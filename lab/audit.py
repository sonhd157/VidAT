"""Kiểm tra kênh có bị "rập khuôn" không (tab Kiếm tiền), nên chạy trước khi xin bật kiếm tiền và mỗi tháng.

YouTube tắt kiếm tiền nội dung "inauthentic" (trước gọi là "repetitious"): sản xuất hàng loạt theo khuôn, khác nhau qua
loa giữa các video. Kênh làm bằng AI dễ rơi vào đây nhất. Tool so 10-20 video gần nhất của kênh:
- đo bằng máy: câu mở đầu / câu kết giống nhau, cụm từ lặp ở nhiều video, tiêu đề cùng khuôn, độ dài và số cảnh đều
  tăm tắp, thumbnail bố cục gần như nhau, tỉ lệ ảnh dùng lại từ thư viện, cùng phong cách phụ đề/chuyển cảnh;
- một lần gọi Claude đọc bản tóm tắt đó: mức rủi ro, khuôn nào đáng lo (kèm bằng chứng), cách đổi, điều nên giữ (dấu
  ấn kênh hợp lý), quy tắc tránh lặp cho các video tới (tự đưa vào lời nhắc viết kịch bản trong 60 ngày).
Kết quả: topics/<id>/audit.json. Không thay được việc YouTube xét duyệt thật; chỉ giúp thấy khuôn lặp sớm.

  python audit.py <id chủ đề> [--n 20]
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path

import topics as T

HOOK_SIM = 0.55     # câu mở đầu/kết giống nhau (Dice trigram ký tự; cùng đề tài khác lời ~0.4)
TITLE_SIM = 0.6
PHRASE_SHARE = 0.5  # cụm 5 từ xuất hiện ở >= 50% video
AVOID_DAYS = 60


def audit_file(tid: str) -> Path:
    return T.ASSETS / tid / "audit.json"


def load(tid: str) -> dict:
    f = audit_file(tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _j(f: Path) -> dict:
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _ahash(f: Path) -> int | None:
    try:
        from PIL import Image

        im = Image.open(f).convert("L").resize((16, 16))
        px = list(im.tobytes())
        avg = sum(px) / len(px)
        return sum(1 << i for i, p in enumerate(px) if p > avg)
    except Exception:  # noqa: BLE001
        return None


def collect(tid: str, n: int = 20) -> list[dict]:
    """Video gần nhất của kênh (ưu tiên đã duyệt/đã đăng), mỗi video một bản tóm tắt."""
    import review_desk as R

    jobs = R.jobs_of(tid)
    state = {d: (_j(d / "meta.json").get("approval") or {}).get("status") == "approved" or bool((_j(d / "meta.json").get("youtube") or {}).get("id"))
             for d in jobs}
    jobs = sorted(jobs, key=lambda d: (not state[d], -d.stat().st_mtime))[:n]
    out = []
    for d in jobs:
        s, m, jb = _j(d / "script.json"), _j(d / "meta.json"), _j(d / "job.json")
        sc = [x for x in s.get("scenes", []) if x.get("text")]
        if len(sc) < 2:
            continue
        media = sum(1 for x in sc if x.get("image_prompt") or x.get("flow_prompt"))
        thumb = d / (m.get("thumbnail") or "thumbnail.jpg")
        opts = jb.get("opts") or {}
        out.append({"slug": d.name, "title": m.get("title") or s.get("title", ""), "format": s.get("format", "short"),
                    "approved": state[d], "hook": " ".join(x["text"] for x in sc[:2])[:600], "end": sc[-1]["text"][:400],
                    "text": " ".join(x["text"] for x in sc), "scenes": len(sc),
                    "seconds": round((_j(d / "timing.json").get("total") or 0)),
                    "chapters": [x["chapter"] for x in sc if x.get("chapter")][:12],
                    "thumb_text": s.get("thumbnail_text", ""), "thumb_hash": _ahash(thumb) if thumb.exists() else None,
                    "reused": round(len(jb.get("library") or {}) / media, 2) if media else 0,
                    "look": f"{opts.get('style', '?')}/{opts.get('transition', '?')}/{opts.get('tts', '?')}"})
    return out


def measure(vs: list[dict]) -> dict:
    import dedupe

    def pairs(key: str, limit: float) -> list[tuple[str, str, float]]:
        return sorted(((a["slug"], b["slug"], round(dedupe.tri_sim(a[key], b[key]), 2)) for a, b in combinations(vs, 2)
                       if dedupe.tri_sim(a[key], b[key]) >= limit), key=lambda t: -t[2])

    cnt: Counter = Counter()
    for v in vs:  # cụm 5 từ giữ nguyên dấu để đọc được
        w = re.findall(r"\w+", v["text"].lower())
        cnt.update({" ".join(w[i:i + 5]) for i in range(len(w) - 4)})
    need = max(3, int(len(vs) * PHRASE_SHARE + 0.999))
    phrases = [(p, k) for p, k in cnt.most_common(200) if k >= need][:15]
    thumbs = [(a["slug"], b["slug"], bin(a["thumb_hash"] ^ b["thumb_hash"]).count("1")) for a, b in combinations(vs, 2)
              if a["thumb_hash"] is not None and b["thumb_hash"] is not None]
    near = sorted([t for t in thumbs if t[2] <= 40], key=lambda t: t[2])  # 256 bit, <= 40 khác: bố cục rất giống
    secs = [v["seconds"] for v in vs if v["seconds"]]
    spread = (max(secs) - min(secs)) / (sum(secs) / len(secs)) if len(secs) >= 3 else None
    looks = Counter(v["look"] for v in vs)
    return {"videos": len(vs), "hook_pairs": pairs("hook", HOOK_SIM)[:10], "end_pairs": pairs("end", HOOK_SIM)[:10],
            "title_pairs": pairs("title", TITLE_SIM)[:10], "phrases": phrases, "thumb_pairs": near[:10],
            "length_spread": round(spread, 2) if spread is not None else None,
            "same_look": looks.most_common(1)[0] if looks else None,
            "reused_avg": round(sum(v["reused"] for v in vs) / len(vs), 2) if vs else 0}


PROMPT = """Bạn là người kiểm tra kênh YouTube trước khi kênh xin tham gia chương trình đối tác (YPP).
Chính sách YouTube (tóm tắt): không cho kiếm tiền nội dung "inauthentic" (trước gọi là "repetitious"): sản xuất hàng loạt
theo khuôn, các video chỉ khác nhau qua loa, nội dung lặp lại gây nhàm; nội dung làm bằng AI vẫn được nếu mỗi video có
giá trị riêng và dấu ấn biên tập của người làm. Giữ một giọng đọc, logo, lời chào ngắn nhất quán là bình thường (dấu ấn
kênh), không phải rập khuôn. Rập khuôn là: cùng một khung lời, chỉ thay chủ đề; câu mở/kết gần như y hệt; tiêu đề cùng
một mẫu; hình ảnh, bố cục, nhịp dựng giống hệt; nội dung trùng ý giữa các video.

Kênh "{channel}" ({desc}). {n} video gần nhất (đã duyệt/đã đăng ưu tiên trước):
{videos}

SỐ ĐO BẰNG MÁY:
- Cặp video có 2 câu mở đầu giống nhau (>= {hs}): {hooks}
- Cặp video có câu kết giống nhau: {ends}
- Cặp tiêu đề giống nhau (>= {ts}): {titles}
- Cụm 5 từ lặp ở nhiều video (cụm: số video): {phrases}
- Cặp thumbnail bố cục gần như nhau: {thumbs}
- Độ chênh độ dài giữa các video (0 = đều tăm tắp): {spread}
- Phong cách phụ đề/chuyển cảnh/giọng phổ biến nhất: {look}
- Tỉ lệ cảnh dùng lại ảnh từ thư viện kênh trung bình: {reused}

Đánh giá trung thực: không thổi phồng, không trấn an quá. Viết tiếng Việt, cụ thể (dẫn tên video/câu chữ làm bằng chứng).
Chỉ trả JSON: {{"risk": "thấp|vừa|cao", "summary": "2-3 câu",
"patterns": [{{"pattern": "khuôn lặp", "evidence": "bằng chứng cụ thể", "why": "vì sao đáng lo", "fix": "cách đổi cụ thể"}}],
"keep": ["dấu ấn kênh nên giữ"], "next": ["việc nên làm ở 3-5 video tới để mỗi video có giá trị riêng"],
"avoid": ["quy tắc ngắn cho người viết kịch bản, vd 'không mở đầu bằng câu hỏi Thưa các cô chú...'"]}}"""


def run(tid: str, n: int = 20, log=print) -> dict:
    import analyzer

    cat = T.require(tid)
    vs = collect(tid, n)
    if len(vs) < 3:
        raise SystemExit(f"Kênh mới có {len(vs)} video có kịch bản; cần ít nhất 3 video để so.")
    log(f"So {len(vs)} video của kênh '{cat['name']}'...")
    mz = measure(vs)

    def fmt(ps):
        return "; ".join(f"{a} ~ {b} ({s})" for a, b, s in ps) or "không có"

    videos = "\n".join(f"- {v['slug']} [{v['format']}, {v['scenes']} cảnh, {v['seconds']} giây]: \"{v['title']}\"\n"
                       f"  mở đầu: \"{v['hook'][:260]}\"\n  kết: \"{v['end'][:200]}\""
                       + (f"\n  chương: {', '.join(v['chapters'][:8])}" if v["chapters"] else "")
                       + (f"\n  chữ thumbnail: {v['thumb_text']}" if v["thumb_text"] else "") for v in vs)
    log("  Claude đánh giá (1-2 phút)...")
    res = analyzer.ask_claude(PROMPT.format(
        channel=cat.get("channel") or cat["name"], desc=(cat.get("desc") or "")[:300], n=len(vs), videos=videos[:16000],
        hs=HOOK_SIM, ts=TITLE_SIM, hooks=fmt(mz["hook_pairs"]), ends=fmt(mz["end_pairs"]), titles=fmt(mz["title_pairs"]),
        phrases="; ".join(f"\"{p}\": {k}" for p, k in mz["phrases"]) or "không có",
        thumbs="; ".join(f"{a} ~ {b}" for a, b, _ in mz["thumb_pairs"]) or "không có (hoặc chưa đủ thumbnail)",
        spread=mz["length_spread"] if mz["length_spread"] is not None else "chưa đủ số liệu",
        look=f"{mz['same_look'][0]} ở {mz['same_look'][1]}/{len(vs)} video" if mz["same_look"] else "?",
        reused=f"{mz['reused_avg']:.0%}"), timeout=900)
    out = {"date": datetime.now().isoformat(timespec="seconds"), "videos": [v["slug"] for v in vs], "measure": mz,
           "risk": str(res.get("risk", "?")), "summary": str(res.get("summary", ""))[:800],
           "patterns": res.get("patterns", [])[:10], "keep": res.get("keep", [])[:8], "next": res.get("next", [])[:8],
           "avoid": [str(x)[:200] for x in res.get("avoid", [])][:10]}
    f = audit_file(tid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"  rủi ro rập khuôn: {out['risk']}, {len(out['patterns'])} khuôn lặp")
    return out


def avoid_block(tid: str | None) -> str:
    """Quy tắc tránh lặp từ lần kiểm tra gần nhất (trong 60 ngày) -> lời nhắc viết kịch bản."""
    a = load(tid) if tid else {}
    if not a.get("avoid") or datetime.now() - datetime.fromisoformat(a["date"]) > timedelta(days=AVOID_DAYS):
        return ""
    return ("\n\nTRÁNH LẶP KHUÔN CỦA KÊNH (từ lần kiểm tra rập khuôn " + a["date"][:10] + "):\n"
            + "\n".join(f"- {x}" for x in a["avoid"]))


def report_md(tid: str) -> str:
    a = load(tid)
    if not a:
        return ("Chưa kiểm tra. Bấm **Kiểm tra kênh** (cần ít nhất 3 video có kịch bản). Nên chạy trước khi xin bật kiếm "
                "tiền và mỗi tháng.")
    icon = {"thấp": "🟢", "vừa": "🟡", "cao": "🔴"}.get(a["risk"], "⚪")
    mz = a["measure"]
    lines = [f"### {icon} Rủi ro rập khuôn: **{a['risk']}** ({len(a['videos'])} video, kiểm tra {a['date'][:16].replace('T', ' ')})",
             a["summary"], ""]
    for p in a["patterns"]:
        lines.append(f"- **{p.get('pattern', '')}**: {p.get('evidence', '')}  \n  Vì sao: {p.get('why', '')}  \n"
                     f"  Cách đổi: {p.get('fix', '')}")
    if a["keep"]:
        lines += ["", "**Nên giữ (dấu ấn kênh):** " + "; ".join(a["keep"])]
    if a["next"]:
        lines += ["", "**3-5 video tới:**"] + [f"- {x}" for x in a["next"]]
    if a["avoid"]:
        lines += ["", f"**Quy tắc tránh lặp** (tự đưa vào lời nhắc viết kịch bản trong {AVOID_DAYS} ngày):"] + [f"- {x}" for x in a["avoid"]]
    lines += ["", "<details><summary>Số đo bằng máy</summary>\n",
              f"- Câu mở đầu giống nhau: {len(mz['hook_pairs'])} cặp; câu kết: {len(mz['end_pairs'])} cặp; tiêu đề: "
              f"{len(mz['title_pairs'])} cặp; thumbnail bố cục gần như nhau: {len(mz['thumb_pairs'])} cặp",
              "- Cụm từ lặp: " + ("; ".join(f"\"{p}\" ({k} video)" for p, k in mz["phrases"][:8]) or "không có"),
              f"- Độ chênh độ dài: {mz['length_spread']}; ảnh dùng lại từ thư viện: {mz['reused_avg']:.0%} số cảnh",
              "\n</details>"]
    return "\n".join(lines)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print(__doc__)
        return
    n = int(sys.argv[sys.argv.index("--n") + 1]) if "--n" in sys.argv else 20
    run(sys.argv[1], n)
    print(report_md(sys.argv[1]))


if __name__ == "__main__":
    main()
