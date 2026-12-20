"""Sản phẩm phụ từ video ĐÃ DUYỆT (0 credit Flow, thêm 1 lần gọi Claude cho mỗi video), theo hồ sơ kênh:

1. Bài viết website: site/article.json (+ article.html/.md/post.json qua website.export) -> website.publish đăng nháp.
2. Carousel Facebook/Instagram: site/carousel/01..08.jpg 1080x1080 (ảnh cảnh + chữ + logo), đăng nháp lên Page khi bấm.
3. Podcast (video dài): site/podcast.mp3 -16 LUFS, có chương (ID3), bìa vuông 3000x3000 site/podcast-cover.jpg.
4. Gói đăng tay TikTok/Reels/Zalo: social/*.txt (chú thích, hashtag, ghi chú khai báo AI).

Thư mục site/ và social/ không bao giờ bị dọn tự động.

  python byproducts.py <slug> [--only article|carousel|podcast|social] [--fb-draft]
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from pathlib import Path

import topics as T
from storage import JOBS

ROOT = Path(__file__).resolve().parent

PROMPT = """Bạn biên tập nội dung đa kênh cho "{channel}". Từ kịch bản video ĐÃ DUYỆT dưới đây, viết bằng {lang_name}
(chỉ dùng thông tin có trong kịch bản, không thêm khẳng định mới, đúng giọng điệu kênh):{rules}

Tiêu đề video: {title}
Kịch bản (số cảnh: lời đọc):
{body}

Trả về MỘT đối tượng JSON:
{{"article": {{"title": "tiêu đề bài viết web (<= 70 ký tự, có từ khóa '{kw}' nếu tự nhiên)",
   "excerpt": "1-2 câu tóm tắt", "seo_title": "<= 60 ký tự", "seo_description": "<= 155 ký tự",
   "tags": ["3-8 thẻ"],
   "html": "bài viết 600-1200 từ dạng HTML đơn giản (chỉ <h2>, <p>, <ul>, <li>, <strong>): mở bài nêu vấn đề, các phần có
            tiêu đề <h2>, ý thực hành được, kết bài; KHÔNG chèn ảnh, link, tiêu đề <h1> hay câu nhắc AI (tool tự thêm)"}},
 "carousel": [{{"title": "<= 7 từ", "text": "<= 22 từ"}}],
 "social": {{"tiktok": "chú thích TikTok <= 150 ký tự", "reels": "chú thích Reels/Facebook 1-3 câu",
            "zalo": "bài Zalo/Facebook cá nhân 2-4 câu, thân thiện", "hashtags": ["3-6 hashtag"]}}}}
Carousel 5-8 trang: trang 1 là câu móc gây tò mò, các trang giữa mỗi trang một ý, trang cuối mời xem video đầy đủ."""


def _j(f: Path) -> dict:
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def auto_enabled(tid: str | None) -> bool:
    return bool((T.get(tid) or {}).get("byproducts_auto"))


def _run(cmd: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


# ---------------------------------------------------------------- 1 lần gọi Claude
def write_text(job: Path, cat: dict | None, log=print, force: bool = False) -> dict:
    out = job / "site" / "content.json"
    if out.exists() and not force:
        return _j(out)
    import analyzer
    import groups as G
    from i18n import LANG_NAME

    s, seo = _j(job / "script.json"), _j(job / "seo.json")
    lg = s.get("lang", "vi")
    body = "\n".join(f"{k}. {sc['text']}" for k, sc in enumerate(s["scenes"], 1))[:16000]
    prompt = PROMPT.format(channel=(cat or {}).get("channel") or (cat or {}).get("name") or "kênh", title=s.get("title", ""),
                           lang_name=LANG_NAME.get(lg, "tiếng Việt"), body=body, kw=seo.get("primary_keyword") or "",
                           rules=G.block(cat, "repurpose", lg))
    prompt += __import__("i18n").viewer_note(lg)
    log("Sản phẩm phụ: Claude soạn bài viết, carousel, chú thích mạng xã hội (1 lần gọi)...")
    res = analyzer.ask_claude(prompt, timeout=900)
    art = res.get("article") or {}
    art["html"] = re.sub(r"<(?!/?(h2|p|ul|ol|li|strong|em)\b)[^>]*>", "", art.get("html", ""))  # chỉ giữ thẻ an toàn
    res["article"] = art
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    (job / "site" / "article.json").write_text(json.dumps(art, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


# ---------------------------------------------------------------- carousel
CAROUSEL_HTML = """<!doctype html><html><meta charset="utf-8"><style>
html,body{margin:0;width:1080px;height:1080px;overflow:hidden;font-family:'Segoe UI',Arial,sans-serif}
.bg{position:absolute;inset:0;background:#1d2433 center/cover no-repeat;__BG__}
.shade{position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.15) 0%,rgba(0,0,0,.35) 40%,rgba(0,0,0,.82) 100%)}
.box{position:absolute;left:80px;right:200px;bottom:170px;color:#fff}
h1{font-size:__H__px;line-height:1.12;margin:0 0 22px;text-shadow:0 3px 12px rgba(0,0,0,.6)}
p{font-size:44px;line-height:1.3;margin:0;text-shadow:0 2px 10px rgba(0,0,0,.6)}
.n{position:absolute;top:56px;left:80px;color:#fff;font-size:30px;background:rgba(0,0,0,.45);padding:8px 18px;border-radius:30px}
.ai{position:absolute;bottom:60px;left:80px;color:rgba(255,255,255,.8);font-size:24px}
.lg{position:absolute;right:60px;bottom:50px;width:110px;height:110px;border-radius:50%;overflow:hidden;border:4px solid #fff;
    background:#e8a33d;color:#fff;font:700 54px 'Segoe UI';display:flex;align-items:center;justify-content:center}
.lg img{width:100%;height:100%;object-fit:cover}
</style><body><div class="bg"></div><div class="shade"></div><div class="n">__N__</div>
<div class="box"><h1>__T__</h1><p>__P__</p></div><div class="ai">__AI__</div><div class="lg">__LOGO__</div></body></html>"""


def _scene_images(job: Path) -> list[Path]:
    d = job / "img"
    imgs = sorted(d.glob("scene-*.jpg"), key=lambda p: int(re.search(r"\d+", p.stem).group())) if d.exists() else []
    return imgs or ([job / "thumbnail.jpg"] if (job / "thumbnail.jpg").exists() else [])


def make_carousel(job: Path, cat: dict | None, pages: list[dict], log=print) -> list[Path]:
    from playwright.sync_api import sync_playwright

    from i18n import t as tr

    out = job / "site" / "carousel"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*.jpg"):
        f.unlink()
    imgs = _scene_images(job)
    lg = _j(job / "script.json").get("lang", "vi")
    logo = (cat or {}).get("logo")
    mark = (f'<img src="{Path(logo).resolve().as_uri()}">' if logo and Path(logo).exists()
            else html.escape(((cat or {}).get("channel") or (cat or {}).get("name") or "?")[:1].upper()))
    pages = pages[:8]
    files = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1080})
        for k, p in enumerate(pages, 1):
            bg = imgs[round((k - 1) * (len(imgs) - 1) / max(1, len(pages) - 1))] if imgs else None
            t = html.escape(p.get("title", ""))
            page = (CAROUSEL_HTML.replace("__BG__", f"background-image:url('{bg.resolve().as_uri()}')" if bg else "")
                    .replace("__H__", "78" if len(t) <= 28 else "64").replace("__T__", t)
                    .replace("__P__", html.escape(p.get("text", ""))).replace("__N__", f"{k}/{len(pages)}")
                    .replace("__AI__", html.escape(tr(lg, "ai_label")) if imgs else "").replace("__LOGO__", mark))
            src = out / f"{k:02d}.html"
            src.write_text(page, encoding="utf-8")
            pg.goto(src.resolve().as_uri())
            pg.wait_for_timeout(400)
            f = out / f"{k:02d}.jpg"
            pg.screenshot(path=str(f), type="jpeg", quality=90)
            src.unlink()
            files.append(f)
        b.close()
    log(f"  carousel: {len(files)} ảnh 1080x1080 -> {out}")
    return files


def fb_carousel(slug: str, dry_run: bool = False, log=print) -> dict:
    """Đăng carousel lên Page dạng bài CHƯA XUẤT BẢN (nháp), chỉ khi bạn bấm."""
    import requests

    import facebook_upload as FB

    job = JOBS / slug
    tid = T.job_category(job)
    files = sorted((job / "site" / "carousel").glob("*.jpg"))
    if not files:
        raise RuntimeError("Chưa có carousel (bấm Làm sản phẩm phụ trước).")
    cap = (_j(job / "site" / "content.json").get("social") or {}).get("reels") or _j(job / "meta.json").get("title", "")
    if dry_run:
        log(json.dumps({"page": FB.load_cfg(tid).get("page_id") if tid else None, "images": [f.name for f in files],
                        "message": cap, "published": False}, ensure_ascii=False, indent=1))
        return {}
    name = FB.check(tid)
    c = FB.load_cfg(tid)
    pid, tok = c["page_id"], c["token"]
    ids = []
    for f in files:
        with open(f, "rb") as fh:
            r = requests.post(f"{FB.GRAPH}/{pid}/photos", timeout=300, files={"source": (f.name, fh, "image/jpeg")},
                              data={"published": "false", "access_token": tok})
        if r.status_code != 200:
            raise RuntimeError("Tải ảnh carousel lỗi: " + FB._err(r))
        ids.append(r.json()["id"])
    data = {"message": cap, "published": "false", "access_token": tok}
    for i, mid in enumerate(ids):
        data[f"attached_media[{i}]"] = json.dumps({"media_fbid": mid})
    r = requests.post(f"{FB.GRAPH}/{pid}/feed", data=data, timeout=120)
    if r.status_code != 200:
        raise RuntimeError("Tạo bài carousel lỗi: " + FB._err(r))
    info = {"id": r.json().get("id"), "page": name, "state": "unpublished", "images": len(ids)}
    meta = _j(job / "meta.json")
    meta["facebook_carousel"] = info
    (job / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"✅ Carousel {len(ids)} ảnh đã lên Page '{name}' dạng chưa xuất bản")
    return info


# ---------------------------------------------------------------- podcast
def _square_cover(job: Path, cat: dict | None, out: Path) -> None:
    from playwright.sync_api import sync_playwright

    bg = (_scene_images(job) or [None])[0]
    s = _j(job / "script.json")
    page = (CAROUSEL_HTML.replace("1080px", "3000px")
            .replace("__BG__", f"background-image:url('{bg.resolve().as_uri()}')" if bg else "")
            .replace("__H__", "210").replace("__T__", html.escape(s.get("title", "")))
            .replace("__P__", html.escape((cat or {}).get("channel") or (cat or {}).get("name") or ""))
            .replace("__N__", "Podcast").replace("__AI__", "").replace('<div class="lg">__LOGO__</div>', "")
            .replace("bottom:170px", "bottom:300px").replace("right:200px", "right:200px").replace("font-size:44px", "font-size:110px")
            .replace("font-size:30px", "font-size:80px"))
    src = out.with_suffix(".html")
    src.write_text(page, encoding="utf-8")
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page(viewport={"width": 3000, "height": 3000})
        pg.goto(src.resolve().as_uri())
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out), type="jpeg", quality=88)
        b.close()
    src.unlink()


def make_podcast(job: Path, cat: dict | None, log=print) -> Path | None:
    s, m = _j(job / "script.json"), _j(job / "meta.json")
    if s.get("format") != "long":
        log("  podcast: chỉ làm cho video dài")
        return None
    src = job / "soundtrack.mp3" if (job / "soundtrack.mp3").exists() else job / "narration.mp3"
    if not src.exists():
        raise RuntimeError("Không thấy âm thanh của video (soundtrack.mp3)")
    d = job / "site"
    d.mkdir(exist_ok=True)
    cover = d / "podcast-cover.jpg"
    _square_cover(job, cat, cover)
    meta_txt = [";FFMETADATA1", f"title={s.get('title', '')}", f"artist={(cat or {}).get('channel') or ''}",
                f"album={(cat or {}).get('channel') or ''} Podcast", "genre=Podcast",
                "comment=" + __import__("i18n").t(s.get("lang", "vi"), "ai_note", parts=__import__("i18n").t(s.get("lang", "vi"), "parts"))]
    tm = _j(job / "timing.json")
    import pipeline as P

    ch = P.chapters(s, tm) if tm else []
    starts = []
    for line in ch:
        mm = re.match(r"(?:(\d+):)?(\d+):(\d+)\s+(.*)", line)
        if mm:
            h, mi, se, name = mm.groups()
            starts.append(((int(h or 0) * 3600 + int(mi) * 60 + int(se)) * 1000, name))
    dur = float(_run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)]).stdout or 0)
    for k, (st, name) in enumerate(starts):
        en = starts[k + 1][0] if k + 1 < len(starts) else int(dur * 1000)
        meta_txt += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={st}", f"END={en}", f"title={name}"]
    mf = d / "podcast.ffmeta"
    mf.write_text("\n".join(meta_txt) + "\n", encoding="utf-8")
    out = d / "podcast.mp3"
    r = _run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-i", str(mf), "-i", str(cover),
              "-map", "0:a", "-map", "2:v", "-map_metadata", "1", "-map_chapters", "1",
              "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100",
              "-c:v", "mjpeg", "-disposition:v", "attached_pic", "-id3v2_version", "3", str(out)], timeout=1800)
    mf.unlink(missing_ok=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("ffmpeg lỗi khi làm podcast: " + r.stderr[-300:])
    log(f"  podcast: {out.name} ({out.stat().st_size // 1024} KB, {len(starts)} chương, -16 LUFS)")
    return out


# ---------------------------------------------------------------- gói đăng tay
def make_social(job: Path, cat: dict | None, soc: dict, log=print) -> Path:
    m = _j(job / "meta.json")
    d = job / "social"
    d.mkdir(exist_ok=True)
    tags = " ".join("#" + re.sub(r"[#\s]+", "", h) for h in soc.get("hashtags", []) if h.strip("# "))
    video = job / m.get("video", f"{job.name}.mp4")
    yt = (m.get("youtube") or {}).get("url")
    fmt = "dọc 9:16 (đăng thẳng)" if m.get("format", "short") != "long" else \
        "ngang 16:9: TikTok/Reels nên dùng Shorts cắt từ video này"
    note = ("KHAI BÁO AI khi đăng: TikTok bật 'AI-generated content'; Facebook/Instagram bật nhãn 'Made with AI' "
            "nếu hình trông như thật. Gắn sản phẩm thì bật công cụ khai báo nội dung thương mại.")
    files = {"tiktok.txt": f"{soc.get('tiktok', '')}\n\n{tags}", "reels.txt": f"{soc.get('reels', '')}\n\n{tags}",
             "zalo.txt": soc.get("zalo", "") + (f"\n\nXem video: {yt}" if yt else "")}
    for name, txt in files.items():
        (d / name).write_text(txt.strip() + "\n", encoding="utf-8")
    (d / "README.txt").write_text(f"Video: {video}\nĐịnh dạng: {fmt}\n\n{note}\n", encoding="utf-8")
    log(f"  gói đăng tay TikTok/Reels/Zalo -> {d}")
    return d


# ---------------------------------------------------------------- tất cả
def make_all(slug: str, only: str | None = None, log=print, force: bool = False) -> dict:
    job = JOBS / slug
    meta = _j(job / "meta.json")
    if (meta.get("approval") or {}).get("status") != "approved":
        raise RuntimeError("Chỉ làm sản phẩm phụ cho video đã duyệt (tab Duyệt).")
    cat = T.get(T.job_category(job))
    res = write_text(job, cat, log, force=force)
    done = {}
    if only in (None, "article"):
        import website as W

        done["article"] = str(W.export(slug, log))
    if only in (None, "carousel"):
        done["carousel"] = len(make_carousel(job, cat, res.get("carousel") or [], log))
    if only in (None, "podcast"):
        try:
            p = make_podcast(job, cat, log)
            done["podcast"] = p.name if p else None
        except Exception as e:  # noqa: BLE001
            log(f"  podcast lỗi: {e}")
    if only in (None, "social"):
        done["social"] = str(make_social(job, cat, res.get("social") or {}, log))
    return done


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    if "--fb-draft" in sys.argv:
        fb_carousel(args[0], dry_run="--dry-run" in sys.argv)
        return
    print(make_all(args[0], [o for o in (only,) if o and o in ("article", "carousel", "podcast", "social")][0] if only else None,
                   force="--force" in sys.argv))


if __name__ == "__main__":
    main()
