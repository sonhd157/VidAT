"""Phụ đề ngôn ngữ khác cho video đã làm: dịch subtitles.srt, giữ nguyên mốc giờ, KHÔNG tạo video hay kênh mới.

  python subs.py <slug> --langs vi,es [--upload] [--force]

Kết quả: jobs/<slug>/subtitles.<mã>.srt + subs.json (theo dõi bản đã dịch, đã tải lên). --upload thêm phụ đề vào video đã
đăng trên đúng kênh của chủ đề. Video chưa đăng: youtube_upload.upload tự tải kèm các phụ đề này.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from storage import JOBS  # noqa: E402

# mã YouTube: (tên hiện trên YouTube, tên tiếng Việt, số ký tự tối đa mỗi giây để đọc kịp)
LANGS = {"vi": ("Tiếng Việt", "tiếng Việt", 20), "en": ("English", "tiếng Anh", 20), "es": ("Español", "tiếng Tây Ban Nha", 20),
         "pt": ("Português", "tiếng Bồ Đào Nha", 20), "fr": ("Français", "tiếng Pháp", 20), "de": ("Deutsch", "tiếng Đức", 20),
         "it": ("Italiano", "tiếng Ý", 20), "id": ("Bahasa Indonesia", "tiếng Indonesia", 20), "hi": ("हिन्दी", "tiếng Hindi", 20),
         "ja": ("日本語", "tiếng Nhật", 9), "ko": ("한국어", "tiếng Hàn", 12), "zh-Hans": ("中文（简体）", "tiếng Trung giản thể", 9)}
BATCH = 90
END = re.compile(r"[.!?…。！？][\"'”’)]*$")

PROMPT = """Bạn là người dịch phụ đề chuyên nghiệp. Dịch phụ đề video YouTube từ {src} sang {dst}.
Video: "{title}". {about}
QUY TẮC:
- Mỗi dòng có số thứ tự "n", trả ĐÚNG các số đó, mỗi số một bản dịch, không gộp, không tách, không bỏ dòng. Dòng hiện cùng lúc với lời đọc nên
  nội dung dòng nào dịch ở dòng đó; các dòng nối tiếp trong một câu phải ghép lại thành câu tự nhiên trong {dst}.
- Dịch ý, câu gọn như người bản xứ nói; mỗi dòng không quá "max" ký tự nếu có thể (người xem phải đọc kịp).
- Giữ đúng mọi con số, đơn vị, tên riêng, mức độ chắc chắn ("có thể", "khoảng"). Viết số theo cách quen của {dst}. Không thêm, không bớt khẳng định.
- Thuật ngữ và cách xưng hô thống nhất trong cả video.
{prev}
Các dòng (JSON): {rows}

Chỉ trả JSON: {{"lines": [{{"n": 1, "t": "..."}}]}}"""


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def _sec(t: str) -> float:
    h, m, s = t.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse(text: str) -> list[tuple[str, str, str]]:
    """[(bắt đầu, kết thúc, chữ)] từ nội dung .srt."""
    out = []
    for b in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        m = re.search(r"(\d+:\d\d:\d\d[,.]\d+)\s*-->\s*(\d+:\d\d:\d\d[,.]\d+)[^\n]*\n(.+)", b, re.S)
        if m:
            out.append((m[1], m[2], re.sub(r"\s+", " ", m[3]).strip()))
    return out


def merge(cues: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """Phụ đề in trong video ngắt 2-5 từ mỗi cụm; gộp thành dòng đủ ý để dịch được và đọc kịp."""
    out: list[tuple[str, str, str]] = []
    for a, b, t in cues:
        if out:
            pa, pb, pt = out[-1]
            if (not END.search(pt) and len(pt) < 60 and len(pt) + len(t) < 90 and _sec(b) - _sec(pa) <= 7 and _sec(a) - _sec(pb) < 0.8):
                out[-1] = (pa, b, f"{pt} {t}")
                continue
        out.append((a, b, t))
    return out


def wrap(t: str, n: int = 42) -> str:
    """Tối đa hai dòng, ngắt gần giữa ở khoảng trắng."""
    t = re.sub(r"\s+", " ", t).strip()
    gaps = [m.start() for m in re.finditer(" ", t)]
    if len(t) <= n or not gaps:
        return t
    k = min(gaps, key=lambda g: abs(g - len(t) / 2))
    return t[:k] + "\n" + t[k + 1:]


def _state(job: Path) -> dict:
    try:
        return json.loads((job / "subs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(job: Path, d: dict) -> None:
    (job / "subs.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _hash(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()[:16]


def ready(job: Path) -> list[tuple[str, Path]]:
    """Phụ đề dịch còn khớp với phụ đề gốc hiện tại (dựng lại video thì mốc giờ đổi, bản dịch cũ không dùng nữa)."""
    base = job / "subtitles.srt"
    if not base.exists():
        return []
    h = _hash(base)
    return [(lg, job / v["file"]) for lg, v in _state(job).items() if lg in LANGS and v.get("src") == h and (job / v["file"]).exists()]


def translate(slug: str, lang: str, force: bool = False, log=log) -> Path:
    import analyzer
    import i18n

    job = JOBS / slug
    base = job / "subtitles.srt"
    if lang not in LANGS:
        raise SystemExit(f"Chưa hỗ trợ ngôn ngữ '{lang}'. Có: {', '.join(LANGS)}")
    if not base.exists():
        raise SystemExit("Video chưa có phụ đề gốc (subtitles.srt): chạy lại từ bước Dựng trước.")
    src = i18n.job_lang(job)
    if src == lang:
        raise SystemExit(f"Video đã là {LANGS[lang][1]}, phụ đề {LANGS[lang][1]} có sẵn.")
    out = job / f"subtitles.{lang}.srt"
    if not force and any(lg == lang for lg, _ in ready(job)):
        log(f"Phụ đề {LANGS[lang][1]} đã có: {out}")
        return out
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    cues = merge(parse(base.read_text(encoding="utf-8-sig")))
    if not cues:
        raise SystemExit("Không đọc được subtitles.srt")
    log(f"Dịch phụ đề {LANGS[src][1]} -> {LANGS[lang][1]}: {len(cues)} dòng (Claude)...")
    done: dict[int, str] = {}
    for lo in range(0, len(cues), BATCH):
        want = list(range(lo, min(len(cues), lo + BATCH)))
        for attempt in (1, 2, 3):
            todo = [k for k in want if k not in done]
            if not todo:
                break
            rows = [{"n": k + 1, "max": max(16, round((_sec(cues[k][1]) - _sec(cues[k][0])) * LANGS[lang][2])), "t": cues[k][2]} for k in todo]
            prev = "\n".join(f"{cues[k][2]} => {done[k]}" for k in range(max(0, todo[0] - 4), todo[0]) if k in done)
            try:
                res = analyzer.ask_claude(PROMPT.format(src=LANGS[src][1], dst=LANGS[lang][1], title=script.get("title", ""),
                                                        about=(script.get("description") or "")[:300],
                                                        prev=f"Mấy dòng ngay trước (đã dịch):\n{prev}\n" if prev else "",
                                                        rows=json.dumps(rows, ensure_ascii=False)), timeout=900, task="localize")
            except RuntimeError as e:
                log(f"  lần {attempt}: {str(e)[:140]}")
                continue
            for r in res.get("lines") or []:
                if isinstance(r, dict) and str(r.get("n", "")).isdigit() and int(r["n"]) - 1 in todo and str(r.get("t") or "").strip():
                    done[int(r["n"]) - 1] = str(r["t"]).strip()
        log(f"  {len(done)}/{len(cues)} dòng")
        if any(k not in done for k in want):
            raise SystemExit("Claude dịch thiếu dòng sau 3 lần thử. Bấm lại để dịch lại; phụ đề cũ (nếu có) không đổi.")
    out.write_text("\n".join(f"{k + 1}\n{a} --> {b}\n{wrap(done[k])}\n" for k, (a, b, _) in enumerate(cues)), encoding="utf-8")
    st = _state(job)
    st[lang] = {"file": out.name, "src": _hash(base), "made": datetime.now().isoformat(timespec="seconds")}
    _save(job, st)
    log(f"Phụ đề {LANGS[lang][1]} -> {out}")
    return out


def push(yt, job: Path, vid: str, log=log) -> int:
    """Tải các phụ đề dịch lên video `vid`: chưa có thì thêm, có rồi (do tool tải) thì thay. Trả số phụ đề đã tải."""
    from googleapiclient.http import MediaFileUpload

    st, n = _state(job), 0
    for lang, f in ready(job):
        h, up = _hash(f), st[lang].get("up") or {}
        if up.get("video") == vid and up.get("hash") == h:
            log(f"Phụ đề {LANGS[lang][1]}: đã có trên YouTube")
            continue
        media = MediaFileUpload(str(f), mimetype="application/octet-stream")
        cid = up.get("id") if up.get("video") == vid else None
        if not cid:  # tránh trùng tên khi lần trước tải được mà chưa kịp ghi sổ
            have = yt.captions().list(part="snippet", videoId=vid).execute().get("items", [])
            cid = next((c["id"] for c in have if c["snippet"].get("language") == lang and c["snippet"].get("name", "") == LANGS[lang][0]
                        and c["snippet"].get("trackKind") != "asr"), None)
        if cid:
            yt.captions().update(part="snippet", body={"id": cid, "snippet": {"isDraft": False}}, media_body=media).execute()
        else:
            cid = yt.captions().insert(part="snippet", body={"snippet": {"videoId": vid, "language": lang, "name": LANGS[lang][0], "isDraft": False}},
                                       media_body=media).execute()["id"]
        st[lang]["up"] = {"video": vid, "id": cid, "hash": h, "at": datetime.now().isoformat(timespec="seconds")}
        _save(job, st)
        n += 1
        log(f"Đã tải phụ đề {LANGS[lang][1]} lên YouTube")
    return n


def upload(slug: str, log=log) -> int:
    import topics as T
    import youtube_upload as Y
    from googleapiclient.errors import HttpError

    job = JOBS / slug
    mf = job / "meta.json"
    vid = (json.loads(mf.read_text(encoding="utf-8")).get("youtube") or {}).get("id") if mf.exists() else None
    if not vid:
        log("Video chưa đăng lên YouTube: phụ đề được giữ lại và tự tải kèm khi đăng.")
        return 0
    yt, _, title = Y.bound_service(T.job_category(job))
    log(f"Kênh: {title}")
    try:
        return push(yt, job, vid, log)
    except HttpError as e:
        msg = str(e)
        if "quota" in msg.lower():
            raise SystemExit("YouTube báo hết hạn mức API hôm nay. Phụ đề đã lưu trên máy, mai bấm lại để tải lên.")
        raise SystemExit(f"YouTube từ chối phụ đề (video đã xóa, hoặc cần kết nối lại kênh để cấp quyền phụ đề): {msg[:200]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Phụ đề ngôn ngữ khác cho video đã làm")
    ap.add_argument("slug")
    ap.add_argument("--langs", required=True, help="mã ngôn ngữ, cách nhau dấu phẩy: " + ", ".join(LANGS))
    ap.add_argument("--upload", action="store_true", help="tải lên video đã đăng của kênh")
    ap.add_argument("--force", action="store_true", help="dịch lại dù đã có")
    a = ap.parse_args()
    for lg in [x.strip() for x in a.langs.split(",") if x.strip()]:
        translate(a.slug, lg, a.force)
    if a.upload:
        import youtube_upload as Y

        try:
            upload(a.slug)
        except Y.NeedSetup as e:
            raise SystemExit(f"Phụ đề đã lưu trên máy nhưng chưa tải lên được: {e}")


if __name__ == "__main__":
    main()
