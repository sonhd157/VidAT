"""Giao diện cho pipeline video: chạy trên máy, mở http://127.0.0.1:7860.

Chạy: venv\\Scripts\\python.exe app.py   (hoặc bấm đúp VidAT.bat)
Chỉ nghe ở 127.0.0.1 (không mở ra mạng). Mỗi lúc chạy một việc.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import storage  # noqa: E402  (đặt thư mục tạm của Gradio vào thư mục dữ liệu trước khi import gradio)
import gradio as gr  # noqa: E402

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402
import review_desk as R  # noqa: E402
import ops  # noqa: E402
import progress  # noqa: E402
import llm  # noqa: E402
from storage import JOBS, LIBRARY  # noqa: E402
PY = ROOT / "venv" / "Scripts" / "python.exe"
BRAND_FILE = ROOT / "brand.json"
BRAND_DIR = ROOT / "brand"
VOICES_DIR = ROOT / "voices"
TTS_CHOICES = {"VieNeu (offline, ổn định)": "vieneu", "Tự động: Edge, lỗi thì VieNeu": "auto",
               "Edge (online)": "edge", "Piper (offline, chất lượng thấp)": "piper"}
STYLE_CHOICES = {"Karaoke: chữ viền, từ đang đọc đổi màu": "karaoke", "Hộp nền tối, tô nền từ đang đọc": "pill",
                 "Chữ lớn 1-2 từ đập vào (năng động)": "bold", "Tối giản, gạch chân từ đang đọc": "minimal"}
TRANS_CHOICES = {"Luân phiên nhiều kiểu": "mix", "Mờ dần": "fade", "Đẩy lên": "push", "Trượt ngang": "slide",
                 "Phóng mờ": "zoom", "Chớp sáng": "flash", "Vệt sáng (light leak)": "leak"}
import styles as ST  # noqa: E402
from storage import ANALYSIS  # noqa: E402

ST_GALLERY = Path(__file__).resolve().parent / "docs" / "code-styles.jpg"


def vieneu_voices() -> list[tuple[str, str]]:
    f = VOICES_DIR / "vieneu-voices.json"
    if not f.exists():
        return [("Thiện Minh", "Thiện Minh")]
    return [(v["label"], v["name"]) for v in json.loads(f.read_text(encoding="utf-8"))]
STAGES = ["script", "tts", "media", "compose", "check", "render", "meta"]
FMT_CHOICES = {"Shorts 9:16 (~30-45 giây)": "short", "Video dài 16:9 (có chương, thumbnail)": "long"}
VISUAL_CHOICES = {"Ảnh Flow + hiệu ứng (0 credit)": "image", "Chủ yếu clip Flow (tốn credit)": "video"}
STAGE_VI = {"script": "Kịch bản", "review": "Biên tập/kiểm chứng", "tts": "Giọng đọc", "media": "Ảnh/clip Flow", "qa": "Kiểm tra hình AI",
            "compose": "Dựng", "check": "Kiểm tra", "render": "Render", "frames": "Soát khung hình", "thumb": "Thumbnail", "kit": "Bộ kiếm tiền", "seo": "SEO", "sources": "Kiểm chứng nguồn",
            "meta": "Metadata",
            "publish": "Đăng"}
PRIVACY_CHOICES = {"Riêng tư (để tự duyệt)": "private", "Không công khai (ai có link mới xem)": "unlisted",
                   "Công khai": "public"}
CLIENT_SECRET = ROOT / "client_secret.json"
NEW_TOPIC = "__new__"
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


# ---------------------------------------------------------------- helpers
def slugify(text: str) -> str:
    t = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return "-".join(t.split("-")[:6]) or "video"


def unique_slug(topic: str) -> str:
    base = slugify(topic)
    slug, n = base, 2
    while (JOBS / slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def topic_choices() -> list[tuple[str, str]]:
    return [(T.label(t), t["id"]) for t in T.load()]


def job_title(d: Path) -> str:
    """Tên có dấu để hiện trong danh sách: tiêu đề đăng, không có thì tên trong kịch bản, cuối cùng là tên thư mục."""
    for name in ("meta.json", "script.json"):
        try:
            t = str(json.loads((d / name).read_text(encoding="utf-8")).get("title") or "").strip()
        except (OSError, ValueError, AttributeError):
            continue
        if t:
            return t[:100]
    return d.name


def list_jobs(cat: str | None = None, only_cat: bool = True) -> list[tuple[str, str]]:
    if not JOBS.exists():
        return []
    jobs = [d for d in JOBS.iterdir() if d.is_dir() and (d / "script.json").exists()]
    out = []
    titles = {d: job_title(d) for d in jobs}
    seen = list(titles.values())
    for d in sorted(jobs, key=lambda d: d.stat().st_mtime, reverse=True):
        c = T.job_category(d)
        if only_cat and c != cat:
            continue
        t = T.get(c)
        wait = "  ⏸ chờ hình" if R.state(d) == "chờ hình" else ""
        name = titles[d] + (f"  ({d.name})" if seen.count(titles[d]) > 1 else "")  # bản chép trùng tên: kèm thư mục
        out.append((name + (f"   [{t['name']}]" if t else "   [chưa gắn chủ đề]") + wait, d.name))
    return out


def jobs_update(cat, only_cat):
    return gr.update(choices=list_jobs(cat, only_cat), value=None)


def job_state_of(job: Path) -> dict:
    try:
        return json.loads((job / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


STAGE_ICON = {"done": "✅", "error": "❌", "wait": "⏸", "run": "🎬", "todo": "⬜"}


def stage_choices(slug: str | None):
    """Ô 'Chạy lại từ bước': mỗi bước có ký hiệu phiên trước đã làm tới đâu; chọn sẵn bước nên tiếp tục."""
    if not slug:
        return gr.update(choices=list(STAGE_VI.values()), value="Dựng"), ""
    info = progress.stage_states(slug)
    sts, resume = info["states"], info["resume"]
    ch = []
    for k, vi in STAGE_VI.items():
        mark = "▶" if k == resume and sts[k] == "todo" else STAGE_ICON[sts[k]]
        extra = "  ← tiếp tục từ đây" if k == resume else ""
        ch.append((f"{mark} {vi}{extra}", vi))
    done = [STAGE_VI[k] for k in STAGE_VI if sts[k] == "done"]
    hint = ("**Phiên trước:** " + (f"đã xong {', '.join(done)}. " if done else "chưa xong bước nào. ")
            + (f"Cần tiếp tục từ **{STAGE_VI[resume]}** ({info['why']})." if resume else f"{info['why'].capitalize()}.")
            + "  \n<sub>✅ xong · ❌ lỗi/bị ngắt · ⏸ chờ (hình Flow hoặc lượt Claude) · 🎬 đang chạy · ▶ bước nên chạy tiếp · ⬜ chưa chạy</sub>")
    return gr.update(choices=ch, value=STAGE_VI[resume] if resume else "Dựng"), hint


def job_view(slug: str | None):
    """(video, tiêu đề, mô tả, hashtag, ghi chú) của một job."""
    if not slug:
        return None, "", "", "", ""
    job = JOBS / slug
    video = job / f"{slug}.mp4"
    meta = {}
    if (job / "meta.json").exists():
        meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    note = meta.get("ai_disclosure", "")
    cat = T.get(T.job_category(job))
    note = (f"**Chủ đề chính:** {cat['name']} · kênh đăng: "
            f"{cat.get('youtube', {}).get('channel_title') or '(chưa kết nối)'}\n\n" if cat
            else "**Chưa gắn chủ đề chính** (không đăng được). Chọn chủ đề ở trên rồi bấm *Gắn vào chủ đề đang chọn*.\n\n") + note
    yt = meta.get("youtube")
    if yt:
        note = (f"**YouTube:** [{yt['url']}]({yt['url']}) · chế độ **{yt.get('privacy')}**"
                + (f" · hẹn giờ {yt['publish_at']}" if yt.get("publish_at") else "")
                + f" · [mở YouTube Studio]({yt['studio']})\n\n" + note)
    rv = meta.get("review")
    if rv:
        note += (f"\n\n**Biên tập/kiểm chứng:** {rv.get('verdict')} ({rv.get('score')}/10). "
                 f"Danh sách PHẢI tự kiểm trước khi đăng: `{job / 'review.md'}`")
    if meta.get("thumbnail"):
        note += f"\n\n**Thumbnail:** `{job / meta['thumbnail']}`"
    if meta.get("subtitles"):
        note += f" · **Phụ đề:** `{job / meta['subtitles']}`"
    if meta.get("affiliate_ideas"):
        note += "\n\n**Gợi ý gắn affiliate (tự chọn sản phẩm, công khai link):** " + "; ".join(meta["affiliate_ideas"])
    ps = progress.status_line(slug)
    if ps:
        note = f"**{ps}**\n\n" + note
    wc = (job_state_of(job) or {}).get("waiting_claude")
    if wc:
        note = (f"**⏸ Hết lượt Claude, chờ** từ {wc.get('since', '')[:16].replace('T', ' ')}: video dừng ở bước **{STAGE_VI.get(wc.get('stage'), wc.get('stage'))}**"
                + (f", dự kiến có lại khoảng {wc['reset_at']}" if wc.get("reset_at") else "")
                + ". Mọi kết quả đã làm được giữ nguyên (kể cả khi tắt máy). Khi có lượt: **Chạy lại** từ bước đó (đã chọn sẵn ở ô bên dưới), "
                  "hoặc để hàng đợi lần sau tự làm tiếp.\n\n" + note)
    if not video.exists():
        w = json.loads((job / "job.json").read_text(encoding="utf-8")).get("waiting_media") if (job / "job.json").exists() else None
        if w:
            note = (f"**⏸ Chờ hình Flow** từ {w.get('since', '')[:16].replace('T', ' ')} ({w.get('msg', '')[:140]}). "
                    "Đã làm phần chỉ cần Claude; hàng đợi lần sau làm tiếp khi Flow dùng được. Không muốn chờ: bấm "
                    "**Làm ngay bằng đồ họa**.\n\n" + note)
        else:
            note = "Chưa có video (job chưa chạy xong). " + note
    return (str(video) if video.exists() else None, meta.get("title", ""), meta.get("description", ""),
            " ".join(meta.get("hashtags", [])), note)


def docker_ok() -> bool:
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True,
                           timeout=20, creationflags=NOWIN)
        return r.returncode == 0 and r.stdout.strip() != ""
    except Exception:  # noqa: BLE001
        return False


def stream(cmd: list[str]):
    """Chạy lệnh, trả từng dòng log (generator)."""
    p = subprocess.Popen(cmd, cwd=ROOT, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", creationflags=NOWIN)
    for line in p.stdout:
        yield line.rstrip("\n")
    p.wait()
    yield f"__EXIT__{p.returncode}"


def piper_voices() -> list[str]:
    return sorted(f.stem for f in VOICES_DIR.glob("*.onnx")) if VOICES_DIR.exists() else []


def build_args(lang, scenes, flow_video, images, max_credits, tts, piper_voice, vieneu_voice, style, transition, yt_auto, yt_privacy, yt_when, fmt, minutes, visual, budget, review_on, preview_on=False, flow_on=True, code_on=False, code_style="auto", code_style2="none", hybrid=False) -> list[str]:
    a = ["--lang", lang, "--scenes", str(int(scenes)), "--max-credits", str(int(max_credits)),
         "--tts", TTS_CHOICES.get(tts, "auto")]
    a += ["--style", STYLE_CHOICES.get(style, "karaoke"), "--transition", TRANS_CHOICES.get(transition, "mix")]
    if yt_auto:
        a += ["--upload", "youtube", *yt_args(yt_privacy, yt_when)]
    if piper_voice:
        a += ["--piper-voice", piper_voice]
    if vieneu_voice:
        a += ["--vieneu-voice", vieneu_voice]
    # công tắc nguồn hình (mặc định lấy từ kênh, xem topics.media_switches): luôn truyền rõ để chạy lại không lệch
    no_flow = (not flow_on) or (not images and not flow_video and VISUAL_CHOICES.get(visual) != "video")
    a.append("--no-flow" if no_flow else "--use-flow")
    a.append("--code3d" if code_on else "--no-code3d")
    a += ["--code-style", code_style or "auto", "--code-style2", code_style2 or "none", "--hybrid" if hybrid else "--no-hybrid"]
    if flow_video and not no_flow:
        a.append("--flow")
    if not images:
        a.append("--no-images")
    if FMT_CHOICES.get(fmt) == "long":
        a += ["--format", "long", "--minutes", str(float(minutes)), "--visual", VISUAL_CHOICES.get(visual, "image"),
              "--flow-budget", str(int(budget or 0))]
    if not review_on:
        a += ["--no-review", "--no-qa"]
    if preview_on:
        a.append("--preview")
    return a


def yt_args(privacy, when) -> list[str]:
    a = ["--privacy", PRIVACY_CHOICES.get(privacy, "private")]
    when = (when or "").strip()
    if when:
        a += ["--publish-at", when]
    return a


def yt_publish(slug, privacy, when, auto=True):
    if not slug:
        yield "Chọn một video trong danh sách.", "", *job_view(None)
        return
    out = []
    args = yt_args(privacy, when)
    if auto and "--publish-at" not in args and args[1] == "private":  # để trống giờ: tự hẹn theo lịch của kênh
        import review_desk as R

        slot = R.auto_slot(slug)
        if slot:
            args += ["--publish-at", slot]
            out.append(f"Hẹn giờ công khai theo lịch kênh: {R.slot_label(slot)}")
        else:
            out.append("Không tìm được khung giờ trống: video sẽ để riêng tư, không hẹn giờ.")
    for line in stream([str(PY), "-u", "youtube_upload.py", "upload", slug, *args]):
        if line.startswith("__EXIT__"):
            ok = line == "__EXIT__0" and "Đã tải lên" in "\n".join(out)
            st = "✅ Đã đăng lên YouTube" if ok else ("⚠ " + next((l.split("CẦN THIẾT LẬP:")[1] for l in out if "CẦN THIẾT LẬP:" in l), "") if "CẦN THIẾT LẬP" in "\n".join(out)
                                                    else "❌ Chưa đăng được, xem log")
            yield "\n".join(out), st, *job_view(slug)
            return
        out.append(line)
        yield "\n".join(out), "⏳ Đang đăng YouTube…", gr.update(), gr.update(), gr.update(), gr.update(), gr.update()


def yt_save_secret(path):
    if not path:
        return yt_state()
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return "⛔ File không phải JSON hợp lệ."
    if "installed" not in d:
        return "⛔ Cần OAuth client loại **Desktop app** (file JSON có khóa \"installed\")."
    shutil.copy(path, CLIENT_SECRET)
    return "✅ Đã lưu client_secret.json. Chọn chủ đề rồi bấm **Kết nối kênh YouTube**."


def yt_connect(tid):
    if not CLIENT_SECRET.exists():
        yield "⛔ Chưa có client_secret.json (xem hướng dẫn ở trên)."
        return
    if not T.get(tid):
        yield "⛔ Lưu chủ đề trước rồi mới kết nối kênh."
        return
    out = []
    yield "⏳ Đang chuẩn bị đường dẫn cấp quyền Google…"
    # --no-browser: tool chỉ in link, giao diện hiện link bấm được -> mở ngay trong trình duyệt/hồ sơ bạn đang dùng tool
    # (đúng Chrome đang đăng nhập kênh YouTube, không bật trình duyệt mặc định của Windows)
    for line in stream([str(PY), "-u", "youtube_upload.py", "auth", tid, "--no-browser"]):
        if line.startswith("__EXIT__"):
            text = "\n".join(out)
            yield ("✅ " if "Đã kết nối kênh" in text else "⛔ ") + text[-1500:]
            return
        out.append(line)
        m = re.search(r"https://accounts\.google\.com/\S+", line)
        if m:
            yield ("⏳ **[👉 Bấm vào đây để cấp quyền YouTube](" + m.group(0) + ")** (mở tab mới ngay trong trình duyệt này). "
                   "Chọn **đúng tài khoản/kênh** cho chủ đề này, bấm Cho phép; trang sẽ báo \"Đã kết nối YouTube\". Chờ tối đa 5 phút…")


def yt_state(tid):
    if not CLIENT_SECRET.exists():
        return "⚠ Chưa có client_secret.json."
    t = T.get(tid)
    if not t:
        return "Chọn một chủ đề."
    if not t.get("youtube"):
        return f"⚠ Chủ đề '{t['name']}' chưa kết nối kênh YouTube."
    r = subprocess.run([str(PY), "youtube_upload.py", "status", tid], cwd=ROOT, env=ENV, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=NOWIN, timeout=60)
    return ("✅ " if r.returncode == 0 else "⚠ ") + (r.stdout.strip().splitlines() or ["?"])[-1]


# ---------------------------------------------------------------- chủ đề chính
LANG_CHOICES = [("Tiếng Việt", "vi"), ("Tiếng Anh (kênh quốc tế)", "en")]


def topic_form(tid):
    t = T.get(tid)
    if not t:
        return "", "", "", None, "Nhập thông tin chủ đề mới rồi bấm **Lưu chủ đề**.", "vi"
    logo = t.get("logo") if t.get("logo") and Path(t["logo"]).exists() else None
    yt = t.get("youtube")
    st = f"Kênh YouTube: **{yt['channel_title']}**" if yt else "Chưa kết nối kênh YouTube."
    n = len(list_jobs(tid))
    return t["name"], t.get("desc", ""), t.get("channel", ""), logo, f"{st} · {n} video", t.get("lang", "vi")


def topic_save(tid, name, desc, channel, logo, lang_code="vi"):
    try:
        t = T.upsert(name, desc, channel, logo, None if tid in (None, NEW_TOPIC) else tid)
        t = T.update_fields(t["id"], lang=None if (lang_code or "vi") == "vi" else lang_code)
    except ValueError as e:
        return gr.update(), gr.update(), f"⛔ {e}"
    ch = [("➕ Thêm chủ đề mới", NEW_TOPIC), *topic_choices()]
    return (gr.update(choices=ch, value=t["id"]), gr.update(choices=topic_choices(), value=t["id"]),
            f"✅ Đã lưu chủ đề **{t['name']}** (id `{t['id']}`).")


GROUP_NONE = "(không có)"


def group_info(gid, gid2, senior):
    import groups as G

    cat = {"group": gid, "group2": None if gid2 in (None, "", GROUP_NONE) else gid2, "senior": bool(senior)}
    gs = G.groups_of(cat)
    yt = {"1": "Phim & hoạt hình", "15": "Thú cưng & động vật", "17": "Thể thao", "19": "Du lịch & sự kiện",
          "20": "Trò chơi", "22": "Mọi người & blog", "24": "Giải trí", "25": "Tin tức & chính trị",
          "26": "Hướng dẫn & phong cách", "27": "Giáo dục", "28": "Khoa học & công nghệ"}
    cid = G.yt_category(cat)
    ok, note = G.affiliate(cat)
    lines = [f"**Áp dụng cho kênh:** danh mục YouTube *{yt.get(cid, cid)}* · kiểm chứng *{ {'strict': 'chặt', 'basic': 'cơ bản', 'none': 'không cần'}[G.verify(cat)] }*"
             + (" · **⚠ DÀNH CHO TRẺ EM** (YouTube tắt bình luận, quảng cáo không cá nhân hóa)" if G.made_for_kids(cat) else ""),
             f"- Câu nhắc bắt buộc trong mô tả: {G.disclaimer(cat) or '(không có)'}",
             f"- Affiliate: {'được gắn' if ok else 'KHÔNG gắn bán hàng'}" + (f" ({note})" if note else "")]
    for g in gs:
        if g.get("forbidden"):
            lines.append(f"- Tránh ({g['name']}): " + "; ".join(g["forbidden"]))
    lines.append(f"\n*Tóm tắt chính sách YouTube/TikTok/Facebook kiểm tra ngày {G.catalog()['checked']}; sửa/thêm nhóm trong "
                 "`content_groups.json`. Chính sách nền tảng có thể đổi: thỉnh thoảng tự đọc lại link gốc trong file.*")
    return "\n".join(lines)


def group_form(tid):
    t = T.get(tid) or {}
    gid = t.get("group") or "chung"
    g2 = t.get("group2") or GROUP_NONE
    return (gid, g2, t.get("audience", ""), bool(t.get("senior")), t.get("tone", ""), t.get("profile", ""),
            group_info(gid, g2, t.get("senior")))


def group_save(tid, gid, gid2, audience, senior, tone, profile):
    if not T.get(tid):
        return "Lưu chủ đề trước, rồi khai báo nhóm nội dung."
    T.update_fields(tid, group=gid or "chung", group2=None if gid2 in (None, "", GROUP_NONE) else gid2,
                    audience=(audience or "").strip() or None, senior=True if senior else None,
                    tone=(tone or "").strip() or None, profile=(profile or "").strip() or None)
    return "✅ Đã lưu nhóm nội dung và hồ sơ kênh. Video làm từ giờ sẽ theo quy tắc này."


def group_profile(tid, gid, gid2, audience, senior, tone):
    t = T.get(tid)
    if not t:
        return gr.update(), "Lưu chủ đề trước."
    import groups as G

    cat = dict(t, group=gid, group2=None if gid2 in (None, "", GROUP_NONE) else gid2, audience=audience, senior=senior, tone=tone)
    try:
        txt = G.make_profile(cat)
    except Exception as e:  # noqa: BLE001
        return gr.update(), f"⛔ {e}"
    return txt, "Claude đã soạn hồ sơ: đọc, sửa nếu cần rồi bấm **Lưu nhóm và hồ sơ kênh**."


def topic_delete(tid, sure):
    t = T.get(tid)
    if not t:
        return gr.update(), gr.update(), "Chọn chủ đề cần xóa."
    if not sure:
        return gr.update(), gr.update(), "⚠ Tích *Tôi chắc chắn muốn xóa* trước. Video đã làm vẫn giữ nguyên."
    T.remove(tid)
    ch = [("➕ Thêm chủ đề mới", NEW_TOPIC), *topic_choices()]
    first = topic_choices()[0][1] if topic_choices() else None
    return (gr.update(choices=ch, value=NEW_TOPIC), gr.update(choices=topic_choices(), value=first),
            f"Đã xóa chủ đề **{t['name']}** và kết nối YouTube của nó. Video thuộc chủ đề này sẽ không đăng được "
            "cho tới khi gắn chủ đề khác.")


def assign_job(slug, cat, only_cat):
    if not slug or not T.get(cat):
        return "Chọn video và chủ đề chính.", gr.update(), *job_view(slug)
    try:
        T.set_job_category(JOBS / slug, cat)
    except ValueError as e:
        return f"⛔ {e}", gr.update(), *job_view(slug)
    return (f"✅ Đã gắn vào chủ đề **{T.get(cat)['name']}**.", gr.update(choices=list_jobs(cat, only_cat), value=slug),
            *job_view(slug))


def run_pipeline(cmd: list[str], slug: str):
    log: list[str] = []
    stage = ""
    if not docker_ok():
        yield ("Docker Desktop chưa chạy. Mở Docker Desktop, đợi nó sẵn sàng rồi bấm lại.",
               "⛔ Cần Docker", *job_view(None))
        return
    for line in stream(cmd):
        if line.startswith("__EXIT__"):
            code = int(line[8:])
            status = ("✅ Xong" if code == 0 else
                      "⏸ Hết lượt Claude, chờ: video dừng đúng bước đang làm, không mất gì. Khi có lượt bấm Chạy lại (tab Thư viện)"
                      if code == llm.EXIT_LIMIT else f"❌ Lỗi (mã {code}), xem log")
            if code == 0 and "[flow]" in "\n".join(log) and "Chưa có profile" in "\n".join(log):
                status = "⚠ Cần đăng nhập Flow (tab Cài đặt)"
            yield ("\n".join(log), status, *job_view(slug))
            return
        log.append(line)
        m = re.search(r"== (\w+)$", line)
        if m and m.group(1) in STAGE_VI:
            stage = STAGE_VI[m.group(1)]
        if "FlowNeedsUser" in line or "Chưa có profile Flow" in line or "CAPTCHA" in line:
            stage = "⚠ Flow cần bạn xử lý (tab Cài đặt)"
        yield ("\n".join(log[-400:]), f"⏳ {stage}…" if stage else "⏳ Đang chạy…", None, "", "", "", "")


# ---------------------------------------------------------------- quảng cáo, tối ưu sau đăng, dọn dự án, nhân vật
def ads_view(slug):
    if not slug:
        return ""
    f = JOBS / slug / "ads.md"
    if not f.exists():
        return "_Chưa kiểm tra độ thân thiện quảng cáo (video làm trước khi có tính năng này). Bấm nút bên dưới._"
    return f.read_text(encoding="utf-8")


def ads_recheck(slug):
    if not slug:
        yield "", "Chọn một video."
        return
    log = []
    for line in stream([str(PY), "-u", "pipeline.py", "--slug", slug, "--only-stage", "ads"]):
        if line.startswith("__EXIT__"):
            a = json.loads((JOBS / slug / "job.json").read_text(encoding="utf-8")).get("ads", {}) \
                if (JOBS / slug / "job.json").exists() else {}
            ok = line == "__EXIT__0"
            yield "\n".join(log), (f"✅ Kiểm tra quảng cáo xong: rủi ro còn lại **{a.get('level', '?')}**" if ok
                                   else "❌ Kiểm tra quảng cáo lỗi, xem tiến trình")
            return
        log.append(line)
        yield "\n".join(log[-200:]), "⏳ Đang kiểm tra quảng cáo (lời đọc phải sửa thì tự đọc lại và dựng lại)…"


def opt_view(cat):
    import optimize

    rows = optimize.pending(cat)
    h48 = [r for r in rows if r["kind"] == "h48"]
    d7 = [r for r in rows if r["kind"] == "d7"]
    md, gal, ch48, chd7 = [], [], [], []
    for r in h48:
        md.append(f"\n**{r['title']}**: CTR {r['ctr']:.1f}% < mức thường {r['base']:.1f}% ({r['base_src']}), "
                  f"{r.get('impressions', 0):.0f} lượt hiển thị.")
        for k, o in enumerate(r.get("options", []), 1):
            md.append(f"  - Đề xuất {k}: **{o['title']}** · chữ thumbnail \"{o['thumb_text']}\" · _{o.get('why', '').strip()}_")
            ch48.append((f"{r['title'][:40]} → {k}. {o['title'][:70]}", f"{r['slug']}|{k}"))
            if o.get("thumb") and (JOBS / r["slug"] / o["thumb"]).exists():
                gal.append((str(JOBS / r["slug"] / o["thumb"]), f"Đề xuất {k}: {o['thumb_text']}"))
    for r in d7:
        md.append(f"\n**{r['title']}**: giữ chân tốt, xem trung bình {r['avp']:.0f}% (mức thường {r['base']:.0f}%, "
                  f"{r['base_src']}).")
        for k, p in enumerate(r.get("part2", []), 1):
            done = f" (đã thêm vào lịch: {p['planned']})" if p.get("planned") else ""
            md.append(f"  - Phần 2 ý {k}: **{p['topic']}**{done} · _{p.get('why', '')[:200].strip()}_")
            if not p.get("planned"):
                chd7.append((f"Thêm vào lịch: {p['topic'][:80]}", f"{r['slug']}|p{k}"))
        if r.get("shorts"):
            chd7.append((f"Cắt 3 Shorts từ: {r['title'][:60]}", f"{r['slug']}|shorts"))
        chd7.append((f"Xong, không làm thêm: {r['title'][:60]}", f"{r['slug']}|done"))
    if not rows:
        md = ["_Chưa có đề xuất nào. Tool tự kiểm tra video đã đăng ở mốc 48 giờ (CTR thumbnail, video dài) và 7 ngày "
              "(giữ chân người xem) mỗi lần hàng đợi theo lịch chạy, hoặc bấm Kiểm tra ngay._"]
    return ("\n".join(md), gr.update(choices=ch48, value=None), gal, gr.update(choices=chd7, value=None))


def opt_run(cat):
    import optimize

    out = []
    try:
        optimize.run(cat or None, log=out.append)
    except Exception as e:  # noqa: BLE001
        out.append(f"⛔ {e}")
    return "\n".join(out) or "Không có video nào đến mốc 48 giờ / 7 ngày cần kiểm tra."


def opt_apply(pick):
    import optimize

    if not pick:
        return "Chọn một đề xuất tiêu đề/thumbnail."
    slug, k = pick.split("|")
    try:
        return "✅ " + optimize.apply_48h(slug, int(k))
    except Exception as e:  # noqa: BLE001
        return f"⛔ {e}"


def opt_skip(pick):
    import optimize

    if not pick:
        return "Chọn một đề xuất."
    optimize.skip(pick.split("|")[0], "h48")
    return "Đã bỏ qua, giữ tiêu đề/thumbnail cũ."


def opt_d7(pick):
    import optimize

    if not pick:
        return "Chọn một việc."
    slug, what = pick.split("|")
    try:
        if what == "shorts":
            f = optimize.d7_shorts(slug)
            return f"✅ Đang cắt Shorts ở nền (nhật ký: `{f}`); Shorts sẽ vào tab Duyệt."
        if what == "done":
            optimize.skip(slug, "d7")
            return "Đã đánh dấu xong."
        item = optimize.d7_part2(slug, int(what[1:]))
        return f"✅ Đã thêm vào lịch nội dung: {item['topic']} (đăng {item['publish'][:16].replace('T', ' ')})"
    except Exception as e:  # noqa: BLE001
        return f"⛔ {e}"


def drives_info() -> str:
    import string

    rows = []
    for L in string.ascii_uppercase:
        d = Path(f"{L}:\\")
        try:
            if d.exists():
                u = shutil.disk_usage(d)
                rows.append(f"`{L}:` còn trống {u.free / 1e9:.0f} / {u.total / 1e9:.0f} GB")
        except OSError:
            continue
    return "Các ổ đang thấy: " + " · ".join(rows)


def storage_view():
    ok, why = storage.status()
    cur = storage.configured()
    head = ("✅ " if ok else "⛔ ") + "Đang lưu dữ liệu ở: " + why
    return head + "\n\n" + drives_info(), str(cur or "")


def storage_save(path, move):
    path = (path or "").strip().strip('"')
    log: list[str] = []
    yield "⏳ Đang xử lý…"
    try:
        storage.set_dir(path or None, move=bool(move), log=log.append)
    except Exception as e:  # noqa: BLE001
        yield "\n".join(f"- {x}" for x in log) + f"\n\n⛔ {e}"
        return
    import threading

    threading.Timer(2.0, lambda: os._exit(75)).start()  # launcher khởi động lại app với thư mục mới
    yield ("\n".join(f"- {x}" for x in log) + "\n\n✅ Xong. App tự khởi động lại trong vài giây: đợi khoảng 30 giây rồi "
           "**tải lại trang** (F5). Nếu mở app bằng lệnh thay vì lối tắt VidAT thì tự chạy lại app.")


def clean_preview():
    import cleanup

    out = []
    cleanup.run(apply=False, log=out.append)
    return "\n".join(f"- {x}" for x in out)


def clean_now(sure):
    import cleanup

    if not sure:
        return "⛔ Tích ô xác nhận trước (xóa hẳn, không khôi phục được)."
    out = []
    cleanup.run(apply=True, log=out.append)
    return "\n".join(f"- {x}" for x in out)


def render_cfg_load():
    return int(ops.load_cfg().get("render_workers", 4))


def render_cfg_save(n):
    c = ops.load_cfg()
    c["render_workers"] = int(n)
    ops.save_cfg(c)
    return f"✅ Render dùng {int(n)} luồng (video dài render từng đoạn 2,5 phút)."


def cast_view(tid):
    import cast as C

    if not tid or tid == NEW_TOPIC:
        return [], "", gr.update(choices=[])
    d = C.load(tid)
    if not d.get("characters"):
        return [], ("_Chưa có ảnh chuẩn nhân vật. Viết dàn nhân vật ở ô trên, Lưu bản sắc kênh, rồi bấm **Tạo ảnh "
                    "nhân vật**._"), gr.update(choices=[])
    gal = [(str(C.cast_dir(tid) / c["file"]), c["name"]) for c in d["characters"]
           if c.get("file") and (C.cast_dir(tid) / c["file"]).exists()]
    if not gal:
        names = ", ".join(c["name"] for c in d["characters"])
        return [], (f"Đã tách dàn nhân vật ({names}) nhưng **chưa có ảnh**: bấm **Tạo ảnh nhân vật** (Flow hết lượt tạo thì "
                    "thử lại sau)."), gr.update(choices=[(c["name"], c["key"]) for c in d["characters"]], value=[])
    st = (f"✅ Đã duyệt {d['approved'][:16].replace('T', ' ')}: ảnh cảnh mới của kênh này gắn ảnh chuẩn làm tham chiếu."
          if d.get("approved") else "⚠ **Chưa duyệt**: xem ảnh, tạo lại nhân vật chưa ưng, rồi bấm Duyệt bộ nhân vật.")
    st += f"\n\nDự án Flow riêng của kênh: `{d.get('project_name')}`."
    return gal, st, gr.update(choices=[(c["name"], c["key"]) for c in d["characters"]], value=[])


def cast_make(tid, only):
    import cast as C

    if not tid or tid == NEW_TOPIC:
        yield [], "Chọn chủ đề.", gr.update()
        return
    yield [], "⏳ Đang tạo ảnh nhân vật trên Flow (mỗi ảnh khoảng 30 giây)…", gr.update()
    try:
        C.make(tid, list(only or []) or None)
    except BaseException as e:  # noqa: BLE001
        g, s2, c = cast_view(tid)
        yield g, f"⛔ {e}\n\n{s2}", c
        return
    yield cast_view(tid)


def cast_approve(tid):
    import cast as C

    try:
        C.approve(tid)
    except BaseException as e:  # noqa: BLE001
        g, s2, c = cast_view(tid)
        return g, f"⛔ {e}\n\n{s2}", c
    return cast_view(tid)


LOC_NAME = {"vi": "tiếng Việt", "en": "tiếng Anh"}


def _src_lang(slug, cat=None) -> str:
    """Ngôn ngữ của video đang chọn; chưa chọn video thì theo kênh."""
    if slug and (JOBS / slug / "script.json").exists():
        import i18n

        return i18n.job_lang(JOBS / slug)
    return (T.get(cat) or {}).get("lang") or "vi"


def loc_ui(slug, cat):
    """Khung ngôn ngữ ở Thư viện đổi theo video/kênh: Việt -> bản Anh, Anh -> bản Việt; phụ đề bỏ ngôn ngữ gốc."""
    import subs

    src = _src_lang(slug, cat)
    dst = "vi" if src == "en" else "en"
    ch = [(t["name"], t["id"]) for t in T.load() if (t.get("lang") or "vi") == dst]
    langs = [(v[1].capitalize(), k) for k, v in subs.LANGS.items() if k != src]
    return (gr.update(choices=ch, value=None, label=f"Kênh {LOC_NAME[dst]}"),
            gr.update(value=f"Tạo bản {LOC_NAME[dst]}"), gr.update(choices=langs, value=[dst]), subs_note(slug))


def subs_note(slug) -> str:
    import subs

    if not slug:
        return ""
    st, ok = subs._state(JOBS / slug), {lg for lg, _ in subs.ready(JOBS / slug)}
    rows = []
    for lg, v in st.items():
        if lg in subs.LANGS:
            where = ("cũ, video đã dựng lại: bấm Tạo phụ đề để dịch lại" if lg not in ok
                     else "đã có trên YouTube" if v.get("up") else "đã lưu trên máy, chưa tải lên")
            rows.append(f"{subs.LANGS[lg][1]} ({where}): `{JOBS / slug / v['file']}`")
    return "**Phụ đề dịch:** " + " · ".join(rows) if rows else ""


def make_subs(slug, langs, push):
    if not slug or not langs:
        yield "", "Chọn video và ít nhất một ngôn ngữ phụ đề.", subs_note(slug)
        return
    log = []
    for line in stream([str(PY), "-u", "subs.py", slug, "--langs", ",".join(langs)] + (["--upload"] if push else [])):
        if line.startswith("__EXIT__"):
            code = int(line[8:])
            msg = ("✅ Xong phụ đề" if code == 0 else "⏸ Hết lượt Claude, thử lại khi có lượt" if code == llm.EXIT_LIMIT
                   else "⛔ " + (log[-1] if log else "Lỗi khi tạo phụ đề"))
            yield "\n".join(log), msg, subs_note(slug)
            return
        log.append(line)
        yield "\n".join(log[-200:]), "⏳ Đang làm phụ đề…", gr.update()


def localize_video(slug, target):
    if not slug:
        yield ("Chọn một video trong danh sách.", "", *job_view(None))
        return
    dst = "vi" if _src_lang(slug) == "en" else "en"
    if not target or not T.get(target):
        yield ("", f"⛔ Chọn kênh {LOC_NAME[dst]} (tạo một chủ đề chính, đặt Ngôn ngữ của kênh ở tab Chủ đề chính). Chỉ cần phụ đề thì dùng "
                   "**Tạo phụ đề** ngay bên dưới, không cần kênh mới.", *job_view(slug))
        return
    if R.state(R.JOBS / slug) not in ("đã duyệt", "đã đăng"):
        yield ("", "⛔ Chỉ chuyển thể video ĐÃ DUYỆT (tab Duyệt).", *job_view(slug))
        return
    yield from run_pipeline([str(PY), "-u", "localize.py", slug, "--category", target], f"{slug}-{dst}")


# ---------------------------------------------------------------- actions
def create_video(cat, topic, lang, scenes, flow_video, images, max_credits, tts, piper_voice, vieneu_voice, style, transition, yt_auto, yt_privacy, yt_when, fmt, minutes, visual, budget, review_on, preview_on=False, flow_on=True, code_on=False, code_style="auto", code_style2="none", hybrid=False):
    topic = (topic or "").strip()
    if not T.get(cat):
        yield ("Chọn chủ đề chính trước (tạo ở tab Chủ đề chính).", "⛔ Chưa chọn chủ đề chính", *job_view(None))
        return
    if len(topic) < 4:
        yield ("Nhập chủ đề video trước.", "", *job_view(None))
        return
    slug = unique_slug(topic)
    cmd = [str(PY), "-u", "pipeline.py", topic, "--slug", slug, "--category", cat, *build_args(lang, scenes, flow_video, images, max_credits, tts, piper_voice, vieneu_voice, style, transition, yt_auto, yt_privacy, yt_when, fmt, minutes, visual, budget, review_on, preview_on, flow_on, code_on, code_style, code_style2, hybrid)]
    yield from run_pipeline(cmd, slug)


def rerun(slug, from_stage_vi, lang, scenes, flow_video, images, max_credits, tts, piper_voice, vieneu_voice, style, transition, yt_auto, yt_privacy, yt_when, fmt, minutes, visual, budget, review_on, preview_on=False, flow_on=True, code_on=False, code_style="auto", code_style2="none", hybrid=False):
    if not slug:
        yield ("Chọn một video trong danh sách.", "", *job_view(None))
        return
    stage = next(k for k, v in STAGE_VI.items() if v == from_stage_vi)
    cmd = [str(PY), "-u", "pipeline.py", "--slug", slug, "--from-stage", stage,
           *build_args(lang, scenes, flow_video, images, max_credits, tts, piper_voice, vieneu_voice, style, transition, yt_auto, yt_privacy, yt_when, fmt, minutes, visual, budget, review_on, preview_on, flow_on, code_on, code_style, code_style2, hybrid)]
    yield from run_pipeline(cmd, slug)


def make_now_motion(slug):
    """Video chờ hình: dựng ngay, cảnh thiếu ảnh/clip dùng đồ họa chuyển động (không gọi Flow lần này)."""
    if not slug:
        yield ("Chọn một video trong danh sách.", "", *job_view(None))
        return
    cmd = [str(PY), "-u", "pipeline.py", "--slug", slug, "--from-stage", "media", "--defer-media", "--flow-limit", "motion"]
    yield from run_pipeline(cmd, slug)


def load_brand_ui():
    b = json.loads(BRAND_FILE.read_text(encoding="utf-8")) if BRAND_FILE.exists() else {}
    logo = b.get("logo") or None
    return b.get("channel", ""), (logo if logo and Path(logo).exists() else None)


def save_brand(channel, logo_path):
    data = {"channel": (channel or "").strip(), "logo": ""}
    if logo_path:
        BRAND_DIR.mkdir(exist_ok=True)
        src = Path(logo_path)
        dest = BRAND_DIR / f"logo{src.suffix.lower()}"
        if src.resolve() != dest.resolve():
            for old in BRAND_DIR.glob("logo.*"):
                old.unlink()
            shutil.copy(src, dest)
        data["logo"] = str(dest)
    BRAND_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    msg = "Đã lưu. Video mới sẽ có logo." if (data["channel"] or data["logo"]) else "Đã lưu: không dùng logo."
    return msg + " Video cũ: chọn trong Thư viện, chạy lại từ bước 'Dựng'."


def flow_login():
    subprocess.Popen([str(PY), "flow_client.py", "login"], cwd=ROOT, env=ENV, creationflags=NOWIN)
    return ("Đã mở Chrome riêng ở trang Flow. Đăng nhập Google, vào được Flow thì ĐÓNG cửa sổ Chrome, "
            "rồi bấm 'Kiểm tra Flow'.")


def flow_check():
    out = []
    for line in stream([str(PY), "-u", "flow_client.py", "check"]):
        if not line.startswith("__EXIT__"):
            out.append(line)
    text = "\n".join(out[-6:])
    if "đã đăng nhập: True" in text:
        return "✅ Flow đã đăng nhập, sẵn sàng.\n" + text
    if "already in use" in text or "existing browser session" in text:
        return "⚠ Cửa sổ Chrome của Flow vẫn đang mở. Đóng nó rồi kiểm tra lại."
    return "⚠ Chưa dùng được Flow. Bấm 'Đăng nhập Flow'.\n" + text[-600:]


def shutdown_app():
    """Tắt hẳn app (launcher thấy mã 0 thì không khởi động lại). Việc đang chạy dở trong hàng đợi sẽ dừng theo."""
    import threading

    threading.Timer(1.5, lambda: os._exit(0)).start()
    return "Đã tắt VidAT. Mở lại bằng lối tắt **VidAT** trên Desktop."


def env_status():
    return ops.health_md(ops.health())


def ops_health(cat, check_flow, fix):
    yield "⏳ Đang kiểm tra" + (" (mở Flow kiểm tra đăng nhập, khoảng 30 giây)…" if check_flow else "…")
    items = ops.health(cat if T.get(cat) else None, flow=bool(check_flow), fix=bool(fix), log=lambda m: None)
    bad = ops.blocking(items)
    head = "⛔ **Hàng đợi sẽ không chạy** khi còn mục ⛔ bên dưới." if bad else "✅ **Sẵn sàng chạy hàng đợi.**"
    yield head + "\n\n" + ops.health_md(items)


def ops_cfg_load():
    c = ops.load_cfg()
    n, t = c.get("ntfy") or {}, c.get("telegram") or {}
    return n.get("server") or "https://ntfy.sh", n.get("topic", ""), t.get("token", ""), str(t.get("chat_id", ""))


def ops_cfg_save(server, topic, tg_token, tg_chat):
    c = ops.load_cfg()
    topic, tg_token, tg_chat = (topic or "").strip(), (tg_token or "").strip(), (tg_chat or "").strip()
    if topic and not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", topic):
        return "⛔ Tên kênh ntfy chỉ gồm chữ, số, - và _, dài 6-64 ký tự."
    if topic:
        c["ntfy"] = {"server": (server or "https://ntfy.sh").strip().rstrip("/"), "topic": topic}
    else:
        c.pop("ntfy", None)
    if tg_token and tg_chat:
        c["telegram"] = {"token": tg_token, "chat_id": tg_chat}
    else:
        c.pop("telegram", None)
    ops.save_cfg(c)
    on = [k for k in ("ntfy", "telegram") if k in c]
    return "✅ Đã lưu (`lab\\ops.json`, không đưa lên git). Đang bật: " + (", ".join(on) if on else "không kênh nào")


def ops_test_notify(server, topic, tg_token, tg_chat):
    msg = ops_cfg_save(server, topic, tg_token, tg_chat)
    if msg.startswith("⛔"):
        return msg
    sent = ops.notify("Thử thông báo", "Nếu bạn đọc được dòng này trên điện thoại thì thông báo đã hoạt động.", "ok")
    return ("✅ Đã gửi qua: " + ", ".join(sent)) if sent else \
        "⚠ Chưa gửi được qua kênh nào (chưa cấu hình, hoặc lỗi mạng: xem Sự kiện gần đây)."


def ops_events():
    rows = ops.recent_events(25)
    if not rows:
        return "Chưa có sự kiện nào."
    ic = {"error": "⛔", "warn": "⚠", "ok": "✅", "info": "ℹ"}
    out = []
    for r in reversed(rows):
        p = r.split("\t")
        if len(p) >= 3:
            out.append(f"- `{p[0][5:16]}` {ic.get(p[1], '')} **{p[2]}** {p[3] if len(p) > 3 else ''}")
    return "\n".join(out)


def ops_backup():
    try:
        f = ops.backup()
    except Exception as e:  # noqa: BLE001
        return f"⛔ Sao lưu lỗi: {e}"
    return (f"✅ Đã sao lưu `{f.relative_to(ROOT)}` (cấu hình chủ đề, lịch, bài học, trạng thái duyệt/đăng; không gồm "
            f"token đăng nhập và video). Giữ 10 bản gần nhất.\n\nCác bản: " + ", ".join(ops.list_backups()[:5]))


# ---------------------------------------------------------------- phân tích
def list_analyses(cat: str | None = None) -> list[str]:
    if not ANALYSIS.exists():
        return []
    out = []
    for d in ANALYSIS.iterdir():
        if not (d / "report.md").exists():
            continue
        c = None
        if (d / "data.json").exists():
            dj = json.loads((d / "data.json").read_text(encoding="utf-8"))
            c = (dj.get("category") or {}).get("id") if isinstance(dj.get("category"), dict) \
                else (dj.get("meta") or {}).get("category")
        if c in (cat, None):  # của chủ đề đang chọn, hoặc báo cáo cũ chưa gắn chủ đề
            out.append(d.name)
    return sorted(out, reverse=True)


def open_analysis(name):
    if not name or not (ANALYSIS / name / "report.md").exists():
        return "Chọn một báo cáo.", "", gr.update(choices=[], value=None)
    d = ANALYSIS / name
    ideas = json.loads((d / "analysis.json").read_text(encoding="utf-8")).get("ideas", [])
    topics = [i.get("topic") or i.get("title") for i in ideas if i.get("topic") or i.get("title")]
    return (f"📄 `{d / 'report.md'}`", (d / "report.md").read_text(encoding="utf-8"),
            gr.update(choices=topics, value=topics[0] if topics else None))


def run_analysis(cat, url, n_ideas, lang):
    url = (url or "").strip()
    if not T.get(cat):
        yield "⛔ Chọn chủ đề chính trước (ý tưởng sẽ bám theo chủ đề đó).", "", gr.update(), gr.update()
        return
    if not re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}", url, re.I):
        yield "Dán link kênh YouTube/TikTok hoặc website.", "", gr.update(), gr.update()
        return
    out = []
    for line in stream([str(PY), "-u", "analyzer.py", url, "--ideas", str(int(n_ideas)), "--lang", lang, "--category", cat]):
        if line.startswith("__EXIT__"):
            m = re.search(r"Báo cáo: (.+?report\.md)", "\n".join(out))
            if line != "__EXIT__0" or not m:
                yield "❌ " + "\n".join(out[-4:]), "", gr.update(), gr.update(choices=list_analyses(cat))
                return
            name = Path(m.group(1)).parent.name
            st, rep_md, ideas = open_analysis(name)
            yield "✅ Xong. " + st, rep_md, ideas, gr.update(choices=list_analyses(cat), value=name)
            return
        out.append(line)
        yield "⏳ " + line, "", gr.update(), gr.update()


# ---------------------------------------------------------------- hộp duyệt
def inbox_update(cat):
    items = R.inbox(cat)
    return gr.update(choices=items, value=items[0][1] if items else None), \
        (f"**{len(items)} video** đang chờ bạn." if items else "Không có video nào chờ duyệt.")


def review_open(slug, cat):
    """video, thumbnail, tiêu đề, mô tả, hashtag, checklist, khung giờ, ghi chú."""
    if not slug:
        return None, None, "", "", "", gr.update(choices=[], value=[]), gr.update(choices=[], value=None), ""
    job = R.JOBS / slug
    meta = R.meta_of(job)
    v = job / f"{slug}.mp4"
    th = job / meta["thumbnail"] if meta.get("thumbnail") else None
    items = R.checklist(job)
    done = [x for x in meta.get("approval", {}).get("checked", []) if x in items]
    slots = R.slots_for(job, cat) if cat else []
    cur = meta.get("approval", {}).get("slot") or (R.planned_slot(job, cat) if cat else None)
    if cur and cur not in slots:
        slots = [cur] + slots
    rv = meta.get("review", {})
    qa = meta.get("qa", {})
    info = [f"**Trạng thái:** {R.state(job)}"]
    if rv:
        info.append(f"**Biên tập/kiểm chứng:** {rv.get('verdict')} ({rv.get('score')}/10)")
    if qa:
        info.append(f"**Kiểm tra hình AI:** {qa.get('summary', '')}")
    hist = meta.get("approval", {}).get("history", [])
    if hist:
        info.append("**Lần sửa trước:** " + " | ".join(h["note"][:80] for h in hist[-3:]))
    if meta.get("pinned_comment"):
        info.append(f"**Bình luận ghim (dán sau khi đăng):** {meta['pinned_comment']}")
    if meta.get("community_post"):
        poll = " / ".join(meta.get("poll") or [])
        info.append(f"**Bài đăng cộng đồng:** {meta['community_post']}" + (f" *(bình chọn: {poll})*" if poll else ""))
    if meta.get("handout_pdf"):
        info.append(f"**Quà tặng PDF:** `{job / meta['handout_pdf']}` (tải lên Drive/bài cộng đồng, dán link vào mô tả)")
    if meta.get("affiliate_links"):
        info.append("**Link affiliate đã chèn:** " + ", ".join(a["name"] for a in meta["affiliate_links"]))
    elif meta.get("affiliate_ideas"):
        info.append("**Gợi ý sản phẩm (chưa có link của bạn):** " + "; ".join(meta["affiliate_ideas"][:4]))
    return (str(v) if v.exists() else None, str(th) if th and th.exists() else None, meta.get("title", ""),
            meta.get("description", ""), " ".join(meta.get("hashtags", [])),
            gr.update(choices=items, value=done), gr.update(choices=[(R.slot_label(x), x) for x in slots],
                                                            value=cur or (slots[0] if slots else None)),
            "\n\n".join(info))


def thumb_choices(slug):
    if not slug:
        return gr.update(choices=[], value=None)
    job = R.JOBS / slug
    lst = R.meta_of(job).get("thumbnails") or []
    opts = [(f"Kiểu {k + 1}: {t['text']}", t["file"]) for k, t in enumerate(lst)]
    cur = next((t["file"] for t in lst if (job / t["file"]).exists() and (job / "thumbnail.jpg").exists()
                and (job / t["file"]).read_bytes() == (job / "thumbnail.jpg").read_bytes()), None)
    return gr.update(choices=opts, value=cur, visible=bool(opts))


def thumb_pick(slug, f):
    """Đặt kiểu đã chọn làm thumbnail chính (tải lên kèm video); 2 kiểu còn lại thử bằng Test & Compare trong Studio."""
    if not slug or not f:
        return gr.update()
    job = R.JOBS / slug
    shutil.copy(job / f, job / "thumbnail.jpg")
    return str(job / "thumbnail.jpg")


def seo_view(slug):
    """Điểm SEO + các tiêu đề gợi ý + tags YouTube của video."""
    if not slug:
        return "", gr.update(choices=[], value=None), ""
    import seo

    job = R.JOBS / slug
    meta = R.meta_of(job)
    sj = json.loads((job / "seo.json").read_text(encoding="utf-8")) if (job / "seo.json").exists() else {}
    md = seo.audit_md(meta, job)
    if sj:
        md = (f"**Từ khóa chính:** {sj.get('primary_keyword')} · phụ: {', '.join(sj.get('secondary_keywords', [])[:4])}"
              + (f"\n\n*{sj['why']}*" if sj.get("why") else "") + "\n\n" + md)
    else:
        md = "*Video này chưa chạy bước SEO: Thư viện → Chạy lại từ bước SEO (không tốn credit).* \n\n" + md
    opts = sj.get("titles") or []
    cur = meta.get("title")
    return md, gr.update(choices=opts, value=cur if cur in opts else None), ", ".join(meta.get("tags", []))


def review_save_text(slug, title, desc, tags, ytags=None):
    if not slug:
        return "Chọn video trước."
    job = R.JOBS / slug
    meta = R.meta_of(job)
    if (title or "").strip() and title.strip() != meta.get("title"):
        meta["seo_title_choice"] = title.strip()[:100]  # dựng lại metadata vẫn giữ tiêu đề bạn chọn
    if ytags is not None:
        meta["tags"] = [t.strip() for t in re.split(r"[,\n]", ytags or "") if t.strip()]
    meta["title"], meta["description"] = (title or "").strip()[:100], (desc or "").strip()
    meta["hashtags"] = [t if t.startswith("#") else f"#{t}" for t in (tags or "").split() if t.strip("#")]
    R.save_meta(job, meta)
    return "✅ Đã lưu tiêu đề/mô tả/hashtag."


def review_approve(slug, cat, checked, slot, title, desc, tags, ytags=None):
    if not slug:
        return "Chọn video trước.", gr.update(), ""
    review_save_text(slug, title, desc, tags, ytags)
    msg = R.approve(slug, checked or [], slot)
    upd, count = inbox_update(cat)
    return msg, upd, count


def thumb_make(slug, use_flow, note):
    """Tùy chọn "Tạo thumbnail riêng": Claude nghĩ 3 ý tưởng, Flow (nếu tích) hoặc đồ họa code vẽ nền; kiểu 1 thành thumbnail chính."""
    if not slug:
        yield "", "Chọn video ở trên trước.", gr.update(), gr.update()
        return
    job = R.JOBS / slug
    if R.meta_of(job).get("youtube", {}).get("id"):
        yield "", ("Video này đã đăng: thumbnail mới chỉ lưu trên máy. Muốn đổi trên YouTube, dùng mục đổi tiêu đề/thumbnail "
                   "ở tab Theo dõi."), gr.update(), gr.update()
    cmd = [str(PY), "-u", "thumbmaker.py", slug] + (["--flow"] if use_flow else []) + (["--note", note.strip()] if (note or "").strip() else [])
    log = []
    for line in stream(cmd):
        if line.startswith("__EXIT__"):
            ok = line == "__EXIT__0"
            th = job / "thumbnail.jpg"
            yield "\n".join(log[-60:]), ("✅ Đã tạo 3 thumbnail riêng; kiểu 1 là thumbnail chính (đổi ở ô \"Thumbnail chính\")."
                                         if ok else "❌ Tạo thumbnail lỗi, xem log."), \
                (str(th) if ok and th.exists() else gr.update()), thumb_choices(slug)
            return
        log.append(line)
        yield "\n".join(log[-60:]), "⏳ Đang tạo thumbnail…", gr.update(), gr.update()


def review_fix(slug, note, cat):
    note = (note or "").strip()
    if not slug or len(note) < 5:
        yield "", "Chọn video và ghi rõ cần sửa gì (ít nhất vài chữ).", gr.update(), ""
        return
    if not docker_ok():
        yield "", "⛔ Docker Desktop chưa chạy.", gr.update(), ""
        return
    log = []
    for line in stream([str(PY), "-u", "revise.py", slug, note]):
        if line.startswith("__EXIT__"):
            ok = line == "__EXIT__0"
            upd, count = inbox_update(cat)
            yield "\n".join(log[-300:]), ("✅ Đã sửa và dựng lại; video quay về hàng chờ duyệt." if ok
                                          else "❌ Sửa lỗi, xem log."), upd, count
            return
        log.append(line)
        yield "\n".join(log[-300:]), "⏳ Đang sửa theo ghi chú…", gr.update(), ""


# ---------------------------------------------------------------- hàng đợi qua đêm
BATCH_LOCK = JOBS / ".batch.json"


def batch_running() -> dict | None:
    if not BATCH_LOCK.exists():
        return None
    d = json.loads(BATCH_LOCK.read_text(encoding="utf-8"))
    if progress.alive(int(d.get("pid") or 0)):
        return d
    BATCH_LOCK.unlink(missing_ok=True)  # khóa còn sót của hàng đợi đã bị ngắt (tắt máy, đóng tiến trình)
    return None


def queue_ideas(report):
    f = ANALYSIS / (report or "") / "analysis.json"
    if not report or not f.exists():
        return gr.update(choices=[], value=[])
    ideas = json.loads(f.read_text(encoding="utf-8")).get("ideas", [])
    ch = []
    for i in ideas:
        name = i.get("topic") or i.get("title")
        if name:
            tag = f" ({i['format']}{', ' + str(i['minutes']) + ' phút' if i.get('minutes') and str(i.get('format','')).startswith('long') else ''})" \
                if i.get("format") else ""
            ch.append((name + tag, name))
    return gr.update(choices=ch, value=[])


def queue_start(cat, report, picked, start_at, shorts_too, lang, tts, vieneu_voice, style, transition, review_on):
    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước."
    if not picked:
        return "Chọn ít nhất một ý tưởng."
    if batch_running():
        return "⛔ Đang có một hàng đợi chạy. Đợi nó xong (xem trạng thái bên dưới)."
    ideas = {}
    f = ANALYSIS / (report or "") / "analysis.json"
    if f.exists():
        ideas = {(i.get("topic") or i.get("title")): i for i in json.loads(f.read_text(encoding="utf-8")).get("ideas", [])}
    import batch as B

    items = [{"topic": p, "args": B.idea_args(ideas.get(p, {}))} for p in picked]
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    qf = JOBS / f"batch-{stamp}.queue.json"
    qf.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    extra = ["--lang", lang, "--tts", TTS_CHOICES.get(tts, "vieneu"), "--style", STYLE_CHOICES.get(style, "karaoke"),
             "--transition", TRANS_CHOICES.get(transition, "mix")]
    if vieneu_voice:
        extra += ["--vieneu-voice", vieneu_voice]
    if not review_on:
        extra += ["--no-review", "--no-qa"]
    if shorts_too:
        extra.append("--shorts-after")
    cmd = [str(PY), "-u", "batch.py", "--topics-json", str(qf), "--category", cat]
    if (start_at or "").strip():
        if not re.fullmatch(r"\d{1,2}:\d{2}", start_at.strip()):
            return "Giờ bắt đầu dạng HH:MM, ví dụ 23:00."
        cmd += ["--start-at", start_at.strip()]
    cmd += ["--", *extra]
    logf = JOBS / f"batch-{stamp}.log"
    flags = NOWIN | getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with logf.open("w", encoding="utf-8") as out:
        p = subprocess.Popen(cmd, cwd=ROOT, env=ENV, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             creationflags=flags)
    BATCH_LOCK.write_text(json.dumps({"pid": p.pid, "log": logf.name, "count": len(items), "category": cat,
                                      "started": stamp}), encoding="utf-8")
    when = f"lúc {start_at.strip()}" if (start_at or "").strip() else "ngay"
    return (f"✅ Đã xếp {len(items)} video vào hàng đợi, bắt đầu {when}. Hàng đợi chạy ngầm, tắt giao diện cũng không sao "
            f"(nhưng đừng tắt máy). Nhật ký: `{logf}`")


def queue_status():
    d = batch_running()
    logs = sorted(JOBS.glob("batch-*.log"), key=lambda f: f.stat().st_mtime) if JOBS.exists() else []
    if not logs:
        return "Chưa có hàng đợi nào."
    tail = logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()
    keep = [l for l in tail if re.search(r"\] (===|XONG|LỖI|Hàng đợi|Hết hàng|Hẹn|Việc của bạn)", l)][-12:]
    head = f"**Đang chạy** (pid {d['pid']}, {d['count']} video)" if d else "**Không có hàng đợi đang chạy.** Lần gần nhất:"
    return head + "\n```\n" + "\n".join(keep or tail[-8:]) + "\n```"


def queue_stop():
    d = batch_running()
    if not d:
        return "Không có hàng đợi đang chạy."
    subprocess.run(["taskkill", "/PID", str(d["pid"]), "/T", "/F"], capture_output=True, creationflags=NOWIN)
    BATCH_LOCK.unlink(missing_ok=True)
    for lk in JOBS.glob(".lock-*"):
        lk.unlink(missing_ok=True)
    return "Đã dừng hàng đợi (video đang làm dở có thể chạy lại từ Thư viện)."


# ---------------------------------------------------------------- lịch nội dung
def task_name(cat: str) -> str:
    return f"VidAT-lich-{cat}"


def plan_view(cat):
    import planner

    if not T.get(cat):
        return "Chọn chủ đề chính.", gr.update(choices=[], value=[])
    plan = planner.load(cat)
    if not plan:
        return "Chưa có kế hoạch. Bấm **Lập kế hoạch**.", gr.update(choices=[], value=[])
    ch = [(f"{R.slot_label(i['publish'])}: {i['topic'][:90]}", i["id"]) for i in plan["items"] if i["status"] == "planned"]
    skipped = [i["id"] for i in plan["items"] if i["status"] == "skipped"]
    return planner.to_md(plan), gr.update(choices=ch, value=[x for x in skipped if x in {c[1] for c in ch}])


PREFER_CHOICES = [("Ưu tiên video dài (Shorts cắt từ video dài)", "long"), ("Ưu tiên Shorts", "short"),
                  ("Cân bằng", "mix")]


def plan_make(cat, weeks, launch=False, prefer="long"):
    import planner

    if not T.get(cat):
        yield "⛔ Chọn chủ đề chính trước.", gr.update()
        return
    yield ("⏳ Lấy từ khóa người xem đang tìm, rồi Claude lập kế hoạch (2-4 phút)…" if launch
           else "⏳ Claude đang lập kế hoạch (1-3 phút)…"), gr.update()
    try:
        planner.make(cat, int(weeks), log=lambda m: None, launch=bool(launch), prefer=prefer or "long")
    except BaseException as e:  # noqa: BLE001
        yield f"⛔ Lập kế hoạch lỗi: {e}", gr.update()
        return
    yield plan_view(cat)


def plan_approve(cat, drop):
    import planner

    if not planner.load(cat):
        return "⛔ Chưa có kế hoạch.", gr.update()
    planner.approve(cat, drop or [])
    md, upd = plan_view(cat)
    return "✅ **Đã duyệt kế hoạch.** Hàng đợi chỉ làm các mục chưa bỏ, trước ngày đăng 2-4 ngày.\n\n" + md, upd


def plan_run_now(cat):
    import planner

    if not planner.load(cat).get("approved"):
        return "⛔ Duyệt kế hoạch trước."
    if batch_running():
        return "⛔ Đang có một hàng đợi chạy."
    due = planner.due(cat)
    n = ops.night_max(cat)
    if not due:
        return "Không có video nào đến hạn sản xuất (các mục đăng trong khoảng 6 ngày tới)."
    flags = NOWIN | getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(PY), "-u", "batch.py", "--from-plan", "--category", cat, "--log-auto"], cwd=ROOT,
                     env=ENV, creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    return (f"✅ Bắt đầu sản xuất {min(n, len(due))} video đến hạn: " + "; ".join(i["topic"][:50] for i in due[:n])
            + ". Xem tiến độ ở tab Phân tích, mục Hàng đợi.")


def plan_pick(cat):
    """Danh sách cho ô "Làm ngay" và ô bật lại mục đã bỏ (chỉ hiện khi có mục bỏ)."""
    import planner

    plan = planner.load(cat) if T.get(cat) else {}
    ch = [(f"{R.slot_label(i['publish'])}: {i['topic'][:80]} ({'Short' if i['format'] == 'short' else 'dài'}"
           + (", lỗi lần trước" if i["status"] == "failed" else "") + ")", i["id"])
          for i in plan.get("items", []) if i["status"] in ("planned", "failed")]
    off = [(f"{R.slot_label(i['publish'])}: {i['topic'][:90]}", i["id"])
           for i in plan.get("items", []) if i["status"] == "skipped"]
    return (gr.update(choices=ch, value=None), gr.update(choices=off, value=[c[1] for c in off]),
            gr.update(visible=bool(off)))


def plan_tidy(cat, apply=False):
    """Xem trước / thực hiện dọn lịch -> (thông báo, hiện nút xác nhận)."""
    import planner

    hide = gr.update(visible=False)
    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước.", hide
    if apply and batch_running():
        return "⛔ Đang có một hàng đợi chạy. Đợi nó xong rồi dọn.", hide
    n_off, moved = planner.tidy(cat, apply=apply)
    if not n_off and not moved:
        return "Lịch đã gọn: không có mục bỏ và không mục nào cần dời.", hide
    rows = "".join(f"\n| {R.slot_label(old)} | **{R.slot_label(i['publish'])}** | {i['topic'][:90].replace('|', '/')} |"
                   for i, old in moved)
    table = ("\n\n| Ngày cũ | Ngày mới | Video |\n|---|---|---|" + rows) if moved else ""
    if apply:
        return (f"✅ Đã xóa {n_off} mục bỏ, dời {len(moved)} video. Bản lịch trước khi dọn lưu ở "
                f"`lab/topics/{cat}/plan.truoc-don.json`." + table), hide
    return (f"**Xem trước:** sẽ xóa {n_off} mục bỏ (không bật lại được) và dời {len(moved)} video. Xem kỹ các video gắn với "
            "ngày cụ thể (lễ, \"ngày này năm xưa\")." + table), gr.update(visible=True)


def plan_restore(cat, ids):
    import planner

    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước."
    if not ids:
        return "Tích ít nhất một mục cần bật lại."
    done, moved = planner.restore(cat, ids)
    if not done:
        return "⛔ Chưa bật lại được mục nào (hết khung giờ trống, hoặc bấm Tải lại rồi thử lại)."
    return f"✅ Đã bật lại {done} mục" + (f" ({moved} mục chuyển sang ngày khác vì khung cũ đã qua hoặc đã có video)" if moved else "") + "."


def plan_now(cat, item_id, new_topic, fmt_label, minutes):
    import dedupe
    import planner

    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước.", gr.update()
    if batch_running():
        return "⛔ Đang có một hàng đợi chạy. Đợi nó xong rồi bấm lại.", gr.update()
    new_topic = (new_topic or "").strip()
    try:
        item, moved = planner.insert_now(cat, None if new_topic else item_id, new_topic,
                                         FMT_CHOICES.get(fmt_label, "short"), minutes)
    except ValueError as e:
        return f"⛔ {e}", gr.update()
    near = dedupe.similar_titles(item["topic"], cat)
    flags = NOWIN | getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(PY), "-u", "batch.py", "--item", item["id"], "--category", cat, "--log-auto"], cwd=ROOT,
                     env=ENV, creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    return (f"✅ Đang làm ngay: **{item['topic']}**, xếp vào khung đăng {R.slot_label(item['publish'])}"
            + (f"; đẩy lùi {moved} mục khác" if moved else "")
            + ". Xong thì video nằm ở tab **Duyệt**; tiến độ ở thanh trên cùng."
            + (f"\n\n⚠ Gần giống video đã có '{near[0][1][:60]}' ({near[0][2]:.0%})." if near else "")), ""


def plan_task_status(cat):
    if not T.get(cat):
        return ""
    r = subprocess.run(["schtasks", "/Query", "/TN", task_name(cat), "/FO", "LIST"], capture_output=True, text=True,
                       creationflags=NOWIN, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return "Chạy tự động mỗi đêm: **đang tắt**."
    nxt = re.search(r"Next Run Time:\s*(.+)", r.stdout)
    return "Chạy tự động mỗi đêm: **đang bật**" + (f" (lần tới: {nxt.group(1).strip()})" if nxt else "") + "."


def plan_task_on(cat, at):
    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước."
    at = (at or "").strip()
    if not re.fullmatch(r"\d{2}:\d{2}", at):
        return "⛔ Giờ dạng HH:MM, ví dụ 23:00."
    pyw = ROOT / "venv" / "Scripts" / "pythonw.exe"
    q = (lambda x: f'"{x}"' if " " in str(x) else str(x))  # đường dẫn không có dấu cách thì khỏi ngoặc kép
    tr = f'{q(pyw)} {q(ROOT / "batch.py")} --from-plan --category {cat} --log-auto'
    r = subprocess.run(["schtasks", "/Create", "/TN", task_name(cat), "/TR", tr, "/SC", "DAILY", "/ST", at, "/F"],
                       capture_output=True, text=True, creationflags=NOWIN, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return f"⛔ Không tạo được lịch Windows: {(r.stderr or r.stdout).strip()[:200]}"
    return (f"✅ Đã bật: mỗi ngày {at} Windows Task Scheduler chạy hàng đợi từ lịch nội dung (tối đa {ops.night_max(cat)} video/đêm, chỉ khi bạn "
            "đang đăng nhập Windows và máy không tắt). " + plan_task_status(cat))


def plan_max_load(cat):
    return gr.update(value=ops.night_max(cat)), ""


def plan_max_save(cat, n):
    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước."
    ops.set_night_max(cat, n)
    return f"✅ Đã lưu: tối đa {int(n)} video mỗi lần chạy cho kênh này. Hàng đợi đang chạy không đổi."


def plan_task_off(cat):
    r = subprocess.run(["schtasks", "/Delete", "/TN", task_name(cat), "/F"], capture_output=True, text=True,
                       creationflags=NOWIN, encoding="utf-8", errors="replace")
    return "✅ Đã tắt chạy tự động." if r.returncode == 0 else "Chạy tự động vốn đang tắt."


# ---------------------------------------------------------------- số liệu kênh -> bài học
def insights_view(tid):
    f = T.ASSETS / (tid or "") / "insights.md"
    return f.read_text(encoding="utf-8") if tid and f.exists() else \
        "*Chưa có bài học. Cần kênh đã kết nối và ít nhất 3 video đã đăng qua tool.*"


def insights_learn(tid):
    if not T.get(tid):
        yield "Chọn chủ đề trước."
        return
    log = []
    for line in stream([str(PY), "-u", "analytics.py", "learn", tid]):
        if line.startswith("__EXIT__"):
            yield "\n".join(log[-6:]) + "\n\n" + insights_view(tid)
            return
        log.append(line)
        yield "⏳ " + line


# ---------------------------------------------------------------- bản sắc kênh: nhân vật cố định + giọng riêng
def affiliate_view(tid):
    rows = [[a.get("name", ""), a.get("url", ""), a.get("keywords", "")] for a in (T.get(tid) or {}).get("affiliate_links", [])]
    return rows or [["", "", ""]]


def affiliate_save(tid, rows):
    if not T.get(tid):
        return "Chọn hoặc lưu chủ đề trước."
    vals = rows.values.tolist() if hasattr(rows, "values") else (rows or [])
    links = []
    for r in vals:
        name, url, kw = (str(x or "").strip() for x in (list(r) + ["", "", ""])[:3])
        if name and url:
            if not re.match(r"https?://", url):
                return f"⛔ Link của '{name}' phải bắt đầu bằng http:// hoặc https://"
            links.append({"name": name, "url": url, "keywords": kw or name})
    T.update_fields(tid, affiliate_links=links or None)
    return f"✅ Đã lưu {len(links)} link. Video mới tự chèn link có từ khóa khớp lời đọc (kèm câu công khai affiliate)."


def identity_view(tid):
    t = T.get(tid) or {}
    v = t.get("voice_ref")
    return t.get("cast", ""), (v if v and Path(v).exists() else None), bool(v)


def identity_from_latest(tid):
    """Lấy phong cách + nhân vật từ video gần nhất của chủ đề làm bản sắc cố định."""
    jobs = sorted((d for d in JOBS.iterdir() if (d / "script.json").exists() and T.job_category(d) == tid),
                  key=lambda d: d.stat().st_mtime, reverse=True) if JOBS.exists() else []
    for d in jobs:
        st = json.loads((d / "script.json").read_text(encoding="utf-8")).get("style", "")
        if len(st) > 40:
            return st
    return gr.update()


def identity_save(tid, cast, voice, consent):
    if not T.get(tid):
        return "Chọn hoặc lưu chủ đề trước."
    fields = {"cast": (cast or "").strip() or None}
    msg = ["✅ Đã lưu phong cách/nhân vật cố định." if fields["cast"] else "Đã bỏ phong cách cố định."]
    if voice and voice != (T.get(tid) or {}).get("voice_ref"):
        if not consent:
            return "⛔ Tích ô xác nhận đây là giọng của bạn (hoặc đã có sự đồng ý của chủ giọng) trước khi lưu giọng."
        dest = T.ASSETS / tid / "voice.wav"
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", voice, "-t", "12", "-ac", "1", "-ar", "24000", str(dest)],
                           capture_output=True, text=True, creationflags=NOWIN)
        if r.returncode:
            return f"⛔ Không đọc được file giọng: {r.stderr[:200]}"
        fields["voice_ref"] = str(dest)
        msg.append("✅ Đã lưu giọng mẫu (tối đa 12 giây đầu). Video mới của kênh dùng giọng này khi chọn VieNeu, giọng Thiện Minh.")
    elif not voice and (T.get(tid) or {}).get("voice_ref"):
        fields["voice_ref"] = None
        msg.append("Đã bỏ giọng riêng, quay về giọng VieNeu có sẵn.")
    T.update_fields(tid, **fields)
    return " ".join(msg)


# ---------------------------------------------------------------- lịch đăng của kênh
DAY_CHOICES = [(R.DAYS_VI[i], i) for i in range(7)]


def schedule_view(tid):
    t = T.get(tid)
    sch = T.schedule(t or {})
    sh = sch.get("shorts") or {}
    return gr.update(value=sch["days"]), sch["time"], gr.update(value=sh.get("days", [])), sh.get("time", "12:00")


def schedule_save(tid, days, hhmm, sdays=None, shhmm=""):
    if not T.get(tid):
        return "Chọn hoặc lưu chủ đề trước."
    if not re.fullmatch(r"\d{1,2}:\d{2}", (hhmm or "").strip()) or not days:
        return "Chọn ít nhất một ngày và giờ dạng HH:MM."
    sch = {"days": sorted(int(d) for d in days), "time": hhmm.strip(), "tz": "+07:00"}
    if sdays:
        if not re.fullmatch(r"\d{1,2}:\d{2}", (shhmm or "").strip()):
            return "Giờ đăng Shorts phải dạng HH:MM."
        if shhmm.strip() == sch["time"] and set(int(d) for d in sdays) & set(sch["days"]):
            return "Giờ Shorts trùng giờ video dài trong cùng ngày: chọn giờ khác."
        sch["shorts"] = {"days": sorted(int(d) for d in sdays), "time": shhmm.strip()}
    T.update_fields(tid, schedule=sch)
    nxt = R.free_slots(tid, 3)
    msg = "✅ Đã lưu lịch đăng. Video dài sắp tới: " + ", ".join(R.slot_label(x) for x in nxt)
    if sdays:
        msg += ". Shorts sắp tới: " + ", ".join(R.slot_label(x) for x in R.free_slots(tid, 3, kind="short"))
    return msg


def use_idea(idea, report):
    """Điền ý tưởng sang tab Tạo video; ý tưởng từ báo cáo ngách có sẵn định dạng/độ dài thì chọn luôn."""
    fmt_u, min_u = gr.update(), gr.update()
    f = ANALYSIS / (report or "") / "analysis.json"
    if idea and report and f.exists():
        for i in json.loads(f.read_text(encoding="utf-8")).get("ideas", []):
            if (i.get("topic") or i.get("title")) == idea:
                if str(i.get("format", "")).lower().startswith("long"):
                    fmt_u = gr.update(value=[k for k, v in FMT_CHOICES.items() if v == "long"][0])
                    try:
                        min_u = gr.update(value=max(1.0, min(12.0, float(i.get("minutes") or 8))))
                    except (TypeError, ValueError):
                        pass
                elif str(i.get("format", "")).lower().startswith("short"):
                    fmt_u = gr.update(value=[k for k, v in FMT_CHOICES.items() if v == "short"][0])
                break
    return idea, gr.Tabs(selected="create"), fmt_u, min_u


# ---------------------------------------------------------------- bình luận
CMT_COLS = ["Gửi", "Video", "Người viết", "Bình luận", "Đề xuất", "Trả lời (sửa được)", "id"]
ACTION_VI = {"reply": "trả lời", "skip": "bỏ qua", "flag": "⚠ bạn tự xem", None: "chưa soạn"}


def cmt_table(cat):
    import comments as CM

    if not T.get(cat):
        return gr.update(value=[]), "⛔ Chọn chủ đề chính trước."
    rows = CM.pending(cat)
    data = [[r.get("action") == "reply", r["slug"], r.get("author", ""), r.get("text", "")[:400],
             ACTION_VI.get(r.get("action"), r.get("action")) + (f" ({r['reason']})" if r.get("reason") else ""),
             r.get("draft", ""), f"{r['slug']}|{r['id']}"] for r in rows]
    n_flag = sum(1 for r in rows if r.get("action") == "flag")
    msg = f"{len(rows)} bình luận chưa trả lời" + (f", **{n_flag} cần bạn tự xem**" if n_flag else "") + \
          ". Tích cột Gửi cho trả lời muốn đăng (có thể sửa chữ trước), rồi bấm Gửi."
    return gr.update(value=data), msg


def cmt_fetch(cat):
    if not T.get(cat):
        yield "⛔ Chọn chủ đề chính trước.", gr.update()
        return
    out = []
    for step in ("fetch", "draft"):
        for line in stream([str(PY), "-u", "comments.py", step, cat]):
            if line.startswith("__EXIT__"):
                if line != "__EXIT__0":
                    yield "\n".join(out[-8:]) + "\n❌ Lỗi (kênh đã kết nối chưa? Kết nối lại để cấp quyền mới).", gr.update()
                    return
                break
            out.append(line)
            yield "\n".join(out[-8:]), gr.update()
    tbl, msg = cmt_table(cat)
    yield "\n".join(out[-6:]) + "\n\n" + msg, tbl


def cmt_send(cat, table):
    import comments as CM

    rows = table.values.tolist() if hasattr(table, "values") else (table or [])
    sent, errs = 0, []
    for r in rows:
        if not r or not r[0] or not str(r[5]).strip():
            continue
        slug, tid_ = str(r[6]).split("|", 1)
        try:
            CM.send(cat, slug, tid_, str(r[5]))
            sent += 1
        except Exception as e:  # noqa: BLE001
            errs.append(str(e)[:120])
    tbl, msg = cmt_table(cat)
    return (f"✅ Đã gửi {sent} trả lời." + (f" Lỗi: {'; '.join(errs[:3])}" if errs else "") + "\n\n" + msg), tbl


def cmt_ideas(cat):
    import comments as CM

    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước.", gr.update(choices=[])
    p = CM.ideas(cat)
    if not p:
        return "Chưa đủ câu hỏi từ bình luận (cần ít nhất 3). Tải bình luận trước.", gr.update(choices=[])
    ideas = json.loads(p.with_suffix(".json").read_text(encoding="utf-8"))
    return p.read_text(encoding="utf-8"), gr.update(choices=[i["title"] for i in ideas], value=None)


def use_cmt_idea(cat, title):
    fmt_u, min_u = gr.update(), gr.update()
    f = ROOT / "topics" / (cat or "") / "comment-ideas.json"
    if title and f.exists():
        for i in json.loads(f.read_text(encoding="utf-8")):
            if i.get("title") == title:
                if i.get("format") == "short":
                    fmt_u = gr.update(value=[k for k, v in FMT_CHOICES.items() if v == "short"][0])
                else:
                    fmt_u = gr.update(value=[k for k, v in FMT_CHOICES.items() if v == "long"][0])
                    min_u = gr.update(value=max(1.0, min(12.0, float(i.get("minutes") or 6))))
    return title, gr.Tabs(selected="create"), fmt_u, min_u


def dash_view(cat):
    import dashboard as D

    return gr.update(value=D.table(cat or None)), D.summary(cat or None)


def dash_fetch(cat):
    if not T.get(cat):
        yield "⛔ Chọn chủ đề chính trước.", gr.update(), gr.update()
        return
    out = []
    for line in stream([str(PY), "-u", "analytics.py", "fetch", cat]):
        if line.startswith("__EXIT__"):
            break
        out.append(line)
        yield "\n".join(out[-6:]), gr.update(), gr.update()
    tbl, summ = dash_view(cat)
    yield "\n".join(out[-6:]), tbl, summ


def weekly_view():
    import weekly

    return weekly.last()


def weekly_run():
    import weekly

    yield "⏳ Đang lấy số liệu các kênh (vài phút)..."
    try:
        yield weekly.build(log=lambda *_: None)
    except BaseException as e:  # noqa: BLE001
        yield f"⛔ Làm báo cáo lỗi: {e}\n\n" + weekly.last()


def affiliate_preview(cat):
    import affiliate

    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước."
    try:
        return affiliate.preview_md(cat)
    except BaseException as e:  # noqa: BLE001
        return f"⛔ {e}"


def affiliate_apply(cat):
    import affiliate

    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước."
    out = []
    try:
        n = affiliate.apply(cat, log=out.append)
    except BaseException as e:  # noqa: BLE001
        return f"⛔ {e}\n\n" + "\n".join(out)
    return f"✅ Đã chèn link vào {n} video.\n\n" + "\n".join(f"- {x.strip()}" for x in out)


def money_view(cat):
    import growth

    if not T.get(cat):
        return "Chọn chủ đề chính."
    return growth.report_md(cat)


def money_update(cat):
    import growth
    import youtube_upload as Y

    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước."
    try:
        growth.fetch(cat, log=lambda m: None)
    except Y.NeedSetup as e:
        return f"⚠ {e}\n\n" + growth.report_md(cat)
    except BaseException as e:  # noqa: BLE001
        return f"⛔ Lấy số liệu lỗi: {e}\n\n" + growth.report_md(cat)
    return growth.report_md(cat)


def audit_view(cat):
    import audit

    return audit.report_md(cat) if T.get(cat) else "Chọn chủ đề chính."


def audit_run(cat):
    import audit

    if not T.get(cat):
        yield "⛔ Chọn chủ đề chính trước."
        return
    yield "⏳ So các video gần nhất của kênh, Claude đánh giá (1-2 phút)…"
    try:
        audit.run(cat, log=lambda m: None)
    except BaseException as e:  # noqa: BLE001
        yield f"⛔ {e}"
        return
    yield audit.report_md(cat)


def lib_view(tid):
    import library

    if not tid or tid == NEW_TOPIC or not T.get(tid):
        return "Chọn chủ đề.", [], True
    return library.report_md(tid), library.gallery(tid), (T.get(tid) or {}).get("library") is not False


def lib_toggle(tid, on):
    if not T.get(tid):
        return "Chọn chủ đề trước."
    T.update_fields(tid, library=bool(on))
    return "✅ Bật dùng lại ảnh/clip từ thư viện kênh." if on else "Đã tắt: mọi cảnh sẽ tạo mới bằng Flow."


def media_sw(tid):
    """Công tắc nguồn hình của kênh -> (Flow, Cảnh code, phong cách, phong cách phụ); chưa chọn kênh thì giá trị mặc định."""
    sw = T.media_switches(T.get(tid))
    return sw["flow"], sw["code3d"], sw["code_style"], sw["code_style2"], sw["hybrid"]


def media_sw_save(tid, flow_on, code_on, code_style="auto", code_style2="none", hybrid=False):
    if not T.get(tid):
        return "Chọn chủ đề trước."
    T.update_fields(tid, flow=bool(flow_on), code3d=bool(code_on), code_style=code_style or "auto",
                    code_style2=code_style2 or "none", hybrid=bool(hybrid))
    if code_style == "cutaway3d":
        if not code_on:
            return "⚠ Đã lưu, nhưng phong cách **3D công trình cắt lớp** chỉ chạy khi bật ô **Cảnh code**."
        return ("✅ Đã lưu cho kênh này. Video **tạo mới**: Claude tìm bản đo vẽ của công trình, dựng một mô hình 3D dùng cho cả video rồi cắt lớp. "
                "Phong cách này không dùng Flow, phong cách phụ hay chế độ ghép, và không in phụ đề vào hình. Video đã có giữ nguyên.")
    return ("✅ Đã lưu cho kênh này. Video **tạo mới** sẽ kế thừa: "
            + ("dùng Flow" if flow_on else "không gọi Flow") + ", "
            + (f"có cảnh code (Claude vẽ), phong cách: {(ST.get(code_style) or {}).get('name', 'tự chọn')}"
               + (f", cảnh số liệu: {ST.STYLES[code_style2]['name']}" if code_style2 in ST.STYLES else "") if code_on
               else "không có cảnh code") + (". Ghép Flow + code: Flow cho cảnh đầu và cuối" if hybrid else "") + ". Video đã có giữ nguyên.")


def lib_backfill(tid):
    import library

    if not T.get(tid):
        return "Chọn chủ đề trước.", []
    n = library.backfill(tid, log=lambda m: None)
    return f"Nạp thêm {n} ảnh/clip.\n\n" + library.report_md(tid), library.gallery(tid)


def links_view(cat):
    import links

    return links.report_md(cat) if T.get(cat) else "Chọn chủ đề chính."


def links_update(cat):
    import links

    if not T.get(cat):
        return "⛔ Chọn chủ đề chính trước."
    try:
        n = links.refresh(cat, log=lambda m: None)
    except BaseException as e:  # noqa: BLE001
        return f"⚠ Chưa lấy được lượt bấm: {e}\n\n" + links.report_md(cat)
    return (f"✅ Đã cập nhật {n} link.\n\n" if n else "") + links.report_md(cat)


# ---------------------------------------------------------------- cụm bài SEO cho website
def site_list(cat, pick=None):
    import seo_site

    cs = seo_site.clusters(cat) if T.get(cat) else []
    ch = [(f"{c['name']} ({1 + len(c['articles'])} bài)", c["id"]) for c in cs]
    val = pick if pick in {c[1] for c in ch} else (ch[0][1] if ch else None)
    return gr.update(choices=ch, value=val)


def site_view(cat, cid):
    import seo_site

    if not T.get(cat):
        return "Chọn chủ đề chính."
    if not cid:
        return "Chưa có cụm bài. Nhập chủ đề rồi bấm **Lập cụm bài**."
    try:
        return seo_site.to_md(seo_site.load(cat, cid))
    except SystemExit as e:
        return str(e)


def _site_run(args: list[str]):
    out = []
    for line in stream([str(PY), "-u", "seo_site.py", *args]):
        if line.startswith("__EXIT__"):
            if line != "__EXIT__0":
                out.append("⛔ Lỗi, xem dòng cuối ở trên.")
            break
        if not line.startswith(("|", "###", "Chủ đề:", ">")):  # bảng cuối: hiện ở khung riêng
            out.append(line)
        yield "\n".join(out[-12:])


def site_plan(cat, topic, n):
    if not T.get(cat) or not (topic or "").strip():
        yield "⛔ Chọn chủ đề chính và nhập chủ đề cụm bài.", gr.update(), gr.update()
        return
    for msg in _site_run(["plan", cat, topic.strip(), "--n", str(int(n))]):
        yield msg, gr.update(), gr.update()
    import seo_site

    cs = seo_site.clusters(cat)
    cid = cs[0]["id"] if cs else None
    yield msg, site_list(cat, cid), site_view(cat, cid)


def site_write(cat, cid):
    if not cid:
        yield "⛔ Chọn cụm bài.", gr.update()
        return
    for msg in _site_run(["write", cat, cid]):
        yield msg, gr.update()
    yield msg, site_view(cat, cid)


def site_send(cat, cid, dry):
    if not cid:
        yield "⛔ Chọn cụm bài.", gr.update()
        return
    for msg in _site_run(["publish", cat, cid] + (["--dry-run"] if dry else [])):
        yield msg, gr.update()
    yield msg, site_view(cat, cid)


def fb_state(tid):
    import facebook_upload as FB

    if not tid or tid == NEW_TOPIC:
        return "Chọn chủ đề."
    try:
        return f"✅ Facebook Page: **{FB.check(tid)}**"
    except BaseException as e:  # noqa: BLE001
        return f"⚪ {e}"


def fb_save(tid, page_id, token):
    import facebook_upload as FB

    if not tid or tid == NEW_TOPIC:
        return "Chọn chủ đề trước.", gr.update()
    try:
        name = FB.save_cfg(tid, page_id, token)
        return f"✅ Đã gắn Page **{name}** cho chủ đề này (token lưu cục bộ, không lên git).", gr.update(value="")
    except BaseException as e:  # noqa: BLE001
        return f"❌ {e}", gr.update()


def fb_auto_get(tid):
    import facebook_upload as FB

    return bool(FB.load_cfg(tid).get("auto")) if tid and tid != NEW_TOPIC else False


def fb_auto_set(tid, on):
    import facebook_upload as FB

    try:
        FB.set_auto(tid, on)
    except BaseException as e:  # noqa: BLE001
        return f"❌ {e}"
    return ("✅ Shorts đã duyệt sẽ tự lên Page thành **Reels nháp** (có nhãn AI) sau khi render bản cuối." if on
            else "Đã tắt tự đăng Reels.")


def fb_post(slug):
    import facebook_upload as FB

    if not slug:
        return "Chọn video."
    try:
        i = FB.upload(slug, publish=False)
        return f"✅ Đã đăng {i.get('kind')} lên Page '{i.get('page')}' dạng **{i.get('state')}**. Vào Meta Business Suite xem lại rồi đăng/hẹn giờ."
    except BaseException as e:  # noqa: BLE001
        return f"❌ {e}"


def web_form(tid):
    import website as W

    c = W.load_cfg(tid) if T.get(tid) else {}
    return (c.get("url", ""), "", c.get("category", ""), json.dumps(c.get("tools") or {}, ensure_ascii=False) if c.get("tools") else "",
            bool(c.get("auto")), ("Đã khai báo website, token đã lưu." if c.get("token") else "Chưa khai báo website."))


def web_save(tid, url, token, category, tools, auto):
    import website as W

    if not T.get(tid):
        return "Chọn chủ đề trước.", gr.update()
    try:
        W.save_cfg(tid, url, token, category, tools, auto)
        return f"✅ Đã lưu. Kiểm tra: {W.check(tid)}", gr.update(value="")
    except BaseException as e:  # noqa: BLE001
        return f"⚠ Đã lưu cấu hình nhưng chưa kết nối được: {e}", gr.update(value="")


def web_check(tid):
    import website as W

    try:
        return "✅ " + W.check(tid)
    except BaseException as e:  # noqa: BLE001
        return f"⚪ {e}"


def web_post(slug):
    import website as W

    if not slug:
        return "Chọn video."
    out = []
    try:
        i = W.publish(slug, log=out.append)
        return f"✅ Đã gửi bài **nháp** lên website: {i.get('url')}. Vào trang quản trị website để duyệt và xuất bản."
    except W.NeedSetup as e:
        return f"⚪ {e} Bài đã xuất ra thư mục `site/` của video để đăng tay."
    except BaseException as e:  # noqa: BLE001
        return f"❌ {e}"


def bp_view(slug):
    if not slug:
        return [], "Chọn video."
    job = JOBS / slug
    car = sorted(str(f) for f in (job / "site" / "carousel").glob("*.jpg"))
    lines = []
    for f, name in (("site/article.html", "Bài viết web"), ("site/podcast.mp3", "Podcast MP3"),
                    ("site/podcast-cover.jpg", "Bìa podcast 3000x3000"), ("social/tiktok.txt", "Chú thích TikTok"),
                    ("social/reels.txt", "Chú thích Reels/Facebook"), ("social/zalo.txt", "Bài Zalo")):
        if (job / f).exists():
            lines.append(f"- {name}: `{job / f}`")
    m = json.loads((job / "meta.json").read_text(encoding="utf-8")) if (job / "meta.json").exists() else {}
    if (m.get("website") or {}).get("url"):
        lines.append(f"- Website ({m['website'].get('status')}): {m['website']['url']}")
    if m.get("facebook_carousel"):
        lines.append(f"- Carousel Facebook: {m['facebook_carousel'].get('state')}")
    return car, ("\n".join(lines) if lines else "Chưa có sản phẩm phụ. Video phải được duyệt trước.")


def bp_make(slug):
    import byproducts as B

    if not slug:
        return [], "Chọn video."
    out = []
    try:
        B.make_all(slug, log=out.append, force=True)
    except BaseException as e:  # noqa: BLE001
        return bp_view(slug)[0], f"❌ {e}"
    car, md = bp_view(slug)
    return car, "✅ " + " · ".join(x.strip() for x in out[1:]) + "\n\n" + md


def bp_fb(slug):
    import byproducts as B

    try:
        i = B.fb_carousel(slug, log=lambda *_: None)
        return f"✅ Carousel {i.get('images')} ảnh đã lên Page **{i.get('page')}** dạng chưa xuất bản. Xem trong Meta Business Suite."
    except BaseException as e:  # noqa: BLE001
        return f"❌ {e}"


def bp_auto_get(tid):
    return bool((T.get(tid) or {}).get("byproducts_auto"))


def bp_auto_set(tid, on):
    if not T.get(tid):
        return "Chọn chủ đề trước."
    T.update_fields(tid, byproducts_auto=True if on else None)
    return "✅ Đã lưu." + (" Video được duyệt sẽ tự có bài viết, carousel, podcast, gói đăng tay." if on else "")


def run_niche(cat, seeds, n_ideas, lang):
    if not T.get(cat):
        yield "⛔ Chọn chủ đề chính trước.", "", gr.update(), gr.update()
        return
    cmd = [str(PY), "-u", "niche.py"] + ([seeds.strip()] if (seeds or "").strip() else []) + [
        "--category", cat, "--ideas", str(int(n_ideas) * 2), "--lang", lang]
    out = []
    for line in stream(cmd):
        if line.startswith("__EXIT__"):
            m = re.search(r"Báo cáo: (.+?report\.md)", "\n".join(out))
            if line != "__EXIT__0" or not m:
                yield "❌ " + "\n".join(out[-4:]), "", gr.update(), gr.update(choices=list_analyses(cat))
                return
            name = Path(m.group(1)).parent.name
            st, rep_md, ideas = open_analysis(name)
            yield "✅ Xong. " + st, rep_md, ideas, gr.update(choices=list_analyses(cat), value=name)
            return
        out.append(line)
        yield "⏳ " + line, "", gr.update(), gr.update()


YT_HELP = """### Kênh YouTube của chủ đề
Mỗi chủ đề nối với **một kênh YouTube riêng**; video chỉ được đăng lên kênh của đúng chủ đề nó thuộc về (tool kiểm tra ID
kênh trước khi đăng). Đăng qua **YouTube Data API chính thức** (miễn phí). Thiết lập một lần cho cả app:
1. Vào [Google Cloud Console](https://console.cloud.google.com/), tạo dự án, bật **YouTube Data API v3**.
2. **Google Auth Platform**: tạo màn hình đồng ý (External), thêm Gmail của bạn vào **Test users**.
3. **Clients → Create client → Desktop app**, tải file JSON về rồi kéo vào ô bên dưới.
4. Chọn chủ đề, bấm **Kết nối kênh YouTube**, chọn đúng tài khoản/kênh (kênh thương hiệu cũng được), cho phép.

Dự án chưa qua kiểm duyệt của Google thì video đăng qua API **bị giữ ở chế độ riêng tư**: vào YouTube Studio để công
khai. Ứng dụng ở trạng thái *Testing* thì phải kết nối lại sau 7 ngày. Mỗi video được khai báo nội dung AI tự động."""


# ---------------------------------------------------------------- UI
CSS = """
#log textarea { font-family: Consolas, monospace; font-size: 12px; }
/* thanh tab chính (Tạo video / Duyệt / ...) dính ở đầu trang khi cuộn */
.gradio-container { overflow: clip !important; }  /* overflow hidden của Gradio làm sticky không chạy */
main > .column > .tabs > .tab-wrapper { position: sticky; top: 0; z-index: 100; background: var(--background-fill-primary); }
"""

with gr.Blocks(title="VidAT - Tạo video ngắn") as demo:
    gr.Markdown("## VidAT: tạo video ngắn tự động\nChủ đề → kịch bản (Claude) → giọng đọc → ảnh/clip Google Flow → MP4 (Shorts 9:16 hoặc video dài 16:9). "
                "Chỉ đăng YouTube khi bạn bật (mặc định **riêng tư** để duyệt); TikTok đăng tay.")
    st_banner = gr.Markdown()
    demo.load(lambda: "" if storage.status()[0] else ("### ⛔ Không thấy thư mục lưu dữ liệu\n" + storage.status()[1]
              + "\n\nCắm ổ ngoài rồi tải lại trang (F5), hoặc đặt lại thư mục ở **Cài đặt → Thư mục lưu dữ liệu**. "
              "Trong lúc này không tạo/duyệt/đăng video được."), None, st_banner)
    _tc = topic_choices()
    cat_sel = gr.Dropdown(_tc, value=_tc[0][1] if _tc else None, label="Chủ đề chính (phân tích, tạo video, đăng đều theo chủ đề này)",
                          info="Quản lý ở tab Chủ đề chính")
    with gr.Accordion("Tùy chọn", open=False):
        with gr.Row():
            lang = gr.Radio(["vi", "en"], value="vi", label="Ngôn ngữ")
            scenes = gr.Slider(3, 8, value=5, step=1, label="Số cảnh")
            max_credits = gr.Number(value=30, label="Tối đa credit Flow mỗi ảnh/clip", precision=0)
        _sw0 = media_sw(_tc[0][1] if _tc else None)
        with gr.Row():
            flow_on = gr.Checkbox(value=_sw0[0], label="Dùng Google Flow (hình AI)",
                                  info="Mặc định theo kênh. Tắt: không gọi Flow, cảnh thiếu hình dùng đồ họa/cảnh code")
            code_on = gr.Checkbox(value=_sw0[1], label="Cảnh code (Claude vẽ hình hoạt họa)",
                                  info="Mặc định theo kênh. Bật: thêm khoảng 4-10 lượt Claude và 1-2 phút dựng mỗi cảnh")
        code_style = gr.Dropdown(ST.choices(), value=_sw0[2], label="Phong cách hình (ảnh Flow, đồ họa, cảnh code)",
                                 info="Mặc định theo kênh. Chỉ tác dụng khi bật Cảnh code; kiểu 3D dựng chậm hơn")
        code_style2 = gr.Dropdown(ST.choices2(), value=_sw0[3], label="Phong cách phụ (cho cảnh số liệu)",
                                  info="Chỉ cảnh mà trọng tâm là số liệu/phép tính dùng kiểu này, tối đa nửa video")
        hybrid_on = gr.Checkbox(value=_sw0[4], label="Ghép Flow + code: ảnh Flow cho cảnh đầu và cuối, code vẽ các cảnh giữa (tự bật cảnh code)")
        with gr.Accordion("Xem mẫu các phong cách", open=False):
            gr.Image(str(ST_GALLERY) if ST_GALLERY.exists() else None, show_label=False, interactive=False)
        with gr.Row():
            images = gr.Checkbox(value=True, label="Ảnh minh họa bằng Flow (0 credit)")
            flow_video = gr.Checkbox(value=False, label="Clip video Flow cho cảnh mở đầu (~24 credit)")
        with gr.Row():
            tts = gr.Radio(list(TTS_CHOICES), value="VieNeu (offline, ổn định)", label="Giọng đọc")
            vieneu_voice = gr.Dropdown(vieneu_voices(), value="Thiện Minh", label="Giọng VieNeu")
            pv = piper_voices()
            piper_voice = gr.Dropdown(pv, value=("vi_VN-vais1000-medium" if "vi_VN-vais1000-medium" in pv else
                                                 (pv[0] if pv else None)), label="Giọng Piper (tiếng Việt)", visible=False)
            tts.change(lambda c: gr.update(visible=TTS_CHOICES.get(c) == "piper"), tts, piper_voice)
        with gr.Row():
            yt_auto = gr.Checkbox(value=False, label="Tự đăng YouTube khi xong")
            yt_privacy = gr.Dropdown(list(PRIVACY_CHOICES), value=list(PRIVACY_CHOICES)[0], label="Chế độ YouTube")
            yt_when = gr.Textbox(label="Hẹn giờ công khai (tùy chọn)", placeholder="2026-12-25T19:00:00+07:00")
        with gr.Row():
            visual = gr.Radio(list(VISUAL_CHOICES), value=list(VISUAL_CHOICES)[0], label="Hình ảnh (video dài)")
            budget = gr.Number(value=300, label="Ngân sách credit Flow cả video", precision=0)
            review_on = gr.Checkbox(value=True, label="Biên tập, kiểm chứng và kiểm tra hình bằng Claude")
            preview_on = gr.Checkbox(value=True, label="Render bản xem nhanh để duyệt (nhanh ~2 lần; bản 1080p render khi bấm Duyệt)")
        with gr.Row():
            style = gr.Dropdown(list(STYLE_CHOICES), value=list(STYLE_CHOICES)[0], label="Phong cách phụ đề")
            transition = gr.Dropdown(list(TRANS_CHOICES), value=list(TRANS_CHOICES)[0], label="Chuyển cảnh")

    prog_box = gr.HTML()  # video nào đang dựng, bao nhiêu % (progress.py), tự làm mới mỗi 3 giây
    prog_timer = gr.Timer(3)
    prog_timer.tick(progress.banner, None, prog_box, show_progress="hidden")
    demo.load(progress.banner, None, prog_box)

    with gr.Tabs() as tabs:
        with gr.Tab("Tạo video", id="create"):
            with gr.Row():
                topic = gr.Textbox(label="Chủ đề video", placeholder="Ví dụ: Vì sao nên uống đủ nước mỗi ngày",
                                   scale=4)
                go = gr.Button("Tạo video", variant="primary", scale=1)
            with gr.Row():
                fmt = gr.Radio(list(FMT_CHOICES), value=list(FMT_CHOICES)[0], label="Định dạng", scale=3)
                minutes = gr.Slider(1, 12, value=8, step=0.5, label="Độ dài video dài (phút)", visible=False, scale=2)
            fmt.change(lambda f: gr.update(visible=FMT_CHOICES.get(f) == "long"), fmt, minutes)
            status = gr.Markdown()
            with gr.Row():
                with gr.Column(scale=3):
                    log = gr.Textbox(label="Tiến trình", lines=22, max_lines=22, autoscroll=True, elem_id="log")
                with gr.Column(scale=2):
                    video = gr.Video(label="Video", height=560)
            title = gr.Textbox(label="Tiêu đề", buttons=["copy"])
            desc = gr.Textbox(label="Mô tả", lines=4, buttons=["copy"])
            tags = gr.Textbox(label="Hashtag", buttons=["copy"])
            note = gr.Markdown()
            go.click(create_video, [cat_sel, topic, lang, scenes, flow_video, images, max_credits, tts, piper_voice, vieneu_voice, style, transition, yt_auto, yt_privacy, yt_when, fmt, minutes, visual, budget, review_on, preview_on, flow_on, code_on, code_style, code_style2, hybrid_on],
                     [log, status, video, title, desc, tags, note], concurrency_id="pipeline")

        with gr.Tab("Duyệt", id="review"):
            gr.Markdown("Video làm xong (kể cả từ hàng đợi qua đêm) nằm ở đây. Xem video, **tích từng mục kiểm tra**, chỉnh tiêu "
                        "đề nếu cần rồi bấm **Duyệt**: video được tải lên kênh của chủ đề ở chế độ riêng tư và tự công khai đúng "
                        "khung giờ đã chọn. Chưa ưng thì ghi chú và bấm **Yêu cầu sửa**: tool tự sửa, dựng lại và đưa về đây.")
            with gr.Row():
                r_sel = gr.Dropdown(choices=R.inbox(_tc[0][1] if _tc else None), label="Video chờ duyệt", scale=4)
                r_open = gr.Button("Mở", variant="primary", scale=1)
                r_refresh = gr.Button("Làm mới", scale=1)
            r_count = gr.Markdown()
            with gr.Row():
                with gr.Column(scale=3):
                    r_video = gr.Video(label="Video", height=430)
                    r_thumb = gr.Image(label="Thumbnail", height=200, interactive=False)
                with gr.Column(scale=2):
                    r_info = gr.Markdown()
                    r_title = gr.Textbox(label="Tiêu đề", buttons=["copy"])
                    r_desc = gr.Textbox(label="Mô tả", lines=6, buttons=["copy"])
                    r_topts = gr.Radio(choices=[], label="Tiêu đề gợi ý theo SEO (bấm để dùng)")
                    r_tpick = gr.Radio(choices=[], label="Thumbnail chính (2 kiểu còn lại: thử bằng Test & Compare trong YouTube Studio, file ở thư mục thumbs/)",
                                       visible=False)
                    r_tags = gr.Textbox(label="Hashtag", buttons=["copy"])
                    r_ytags = gr.Textbox(label="Tags YouTube (cách nhau dấu phẩy, tổng <= 500 ký tự)", lines=2)
                    r_savet = gr.Button("Lưu tiêu đề/mô tả/tags", size="sm")
                    with gr.Accordion("SEO", open=True):
                        r_seo = gr.Markdown()
                    with gr.Accordion("Độ thân thiện quảng cáo", open=True):
                        r_ads = gr.Markdown()
                        r_adsgo = gr.Button("Kiểm tra quảng cáo (tự sửa)", size="sm")
                    with gr.Accordion("Tạo thumbnail riêng", open=False):
                        gr.Markdown("Claude nghĩ 3 ý tưởng (chữ ngắn, con số lớn có trong video, hình nền). Không tích Flow: tool tự "
                                    "vẽ nền bằng đồ họa theo màu kênh (nhanh, không tốn lượt). Tích Flow: 2 ý đầu có ảnh nền do Flow "
                                    "vẽ (cần Chrome Flow đã đăng nhập, ảnh có hạn mức ngày), ý thứ 3 vẫn là đồ họa. Kiểu 1 thành "
                                    "thumbnail chính và được tải lên cùng video khi duyệt; có thể đổi ở ô \"Thumbnail chính\".")
                        r_tflow = gr.Checkbox(label="Dùng Flow vẽ ảnh nền", value=False)
                        r_tnote = gr.Textbox(label="Ý muốn thêm (tùy chọn, vd: nhấn vào con số 25 năm, tông đỏ)")
                        r_tmake = gr.Button("Tạo thumbnail riêng", size="sm", variant="secondary")
            r_check = gr.CheckboxGroup(choices=[], label="Checklist bắt buộc (biên tập + kiểm tra hình): tích khi đã tự kiểm")
            with gr.Row():
                r_slot = gr.Dropdown(choices=[], label="Khung giờ công khai (theo lịch của kênh)", scale=2)
                r_ok = gr.Button("Duyệt & xếp lịch đăng", variant="primary", scale=1)
                r_fb = gr.Button("Đăng Facebook (nháp)", scale=1)
                r_web = gr.Button("Gửi bài lên website (nháp)", scale=1)
            with gr.Row():
                r_note = gr.Textbox(label="Cần sửa gì? (vd: cảnh 12 bỏ chữ 'rẻ tiền'; ảnh cảnh 5 thêm tay vịn)", scale=4)
                r_fix = gr.Button("Yêu cầu sửa", variant="secondary", scale=1)
            r_msg = gr.Markdown()
            r_log = gr.Textbox(label="Tiến trình sửa", lines=8, max_lines=8, autoscroll=True)
            r_outs = [r_video, r_thumb, r_title, r_desc, r_tags, r_check, r_slot, r_info]
            r_refresh.click(inbox_update, cat_sel, [r_sel, r_count])
            cat_sel.change(inbox_update, cat_sel, [r_sel, r_count])
            r_open.click(review_open, [r_sel, cat_sel], r_outs).then(seo_view, r_sel, [r_seo, r_topts, r_ytags]).then(
                ads_view, r_sel, r_ads)
            r_adsgo.click(ads_recheck, r_sel, [r_log, r_msg], concurrency_id="pipeline").then(
                review_open, [r_sel, cat_sel], r_outs).then(seo_view, r_sel, [r_seo, r_topts, r_ytags]).then(
                ads_view, r_sel, r_ads)
            r_sel.input(review_open, [r_sel, cat_sel], r_outs).then(seo_view, r_sel, [r_seo, r_topts, r_ytags]).then(
                ads_view, r_sel, r_ads)
            r_savet.click(review_save_text, [r_sel, r_title, r_desc, r_tags, r_ytags], r_msg).then(
                seo_view, r_sel, [r_seo, r_topts, r_ytags])
            r_topts.input(lambda t: t, r_topts, r_title)
            r_tpick.input(thumb_pick, [r_sel, r_tpick], r_thumb)
            r_tmake.click(thumb_make, [r_sel, r_tflow, r_tnote], [r_log, r_msg, r_thumb, r_tpick], concurrency_id="pipeline")
            r_sel.change(thumb_choices, r_sel, r_tpick)
            r_fb.click(fb_post, r_sel, r_msg, concurrency_id="youtube")
            r_web.click(web_post, r_sel, r_msg, concurrency_id="youtube")
            r_ok.click(review_approve, [r_sel, cat_sel, r_check, r_slot, r_title, r_desc, r_tags, r_ytags], [r_msg, r_sel, r_count],
                       concurrency_id="youtube")
            r_fix.click(review_fix, [r_sel, r_note, cat_sel], [r_log, r_msg, r_sel, r_count], concurrency_id="pipeline")

        with gr.Tab("Thư viện"):
            with gr.Row():
                jobs = gr.Dropdown(choices=list_jobs(_tc[0][1] if _tc else None), label="Video đã làm", scale=4)
                open_btn = gr.Button("Mở", variant="primary", scale=1)
                refresh = gr.Button("Làm mới", scale=1)
            with gr.Row():
                only_cat = gr.Checkbox(value=True, label="Chỉ video của chủ đề đang chọn (bỏ tích để thấy cả video chưa gắn chủ đề)")
                assign_btn = gr.Button("Gắn video này vào chủ đề đang chọn", scale=1)
            with gr.Row():
                with gr.Column(scale=2):
                    l_video = gr.Video(label="Video", height=560)
                with gr.Column(scale=3):
                    l_title = gr.Textbox(label="Tiêu đề", buttons=["copy"])
                    l_desc = gr.Textbox(label="Mô tả", lines=5, buttons=["copy"])
                    l_tags = gr.Textbox(label="Hashtag", buttons=["copy"])
                    l_note = gr.Markdown()
                    with gr.Row():
                        yt_btn = gr.Button("Đăng lên kênh YouTube của chủ đề", variant="primary")
                        yt_auto_slot = gr.Checkbox(value=True, label="Tự hẹn giờ công khai theo lịch kênh (khi ô hẹn giờ để trống)")
                    with gr.Row():
                        sub_langs = gr.Dropdown(choices=[], multiselect=True, label="Thêm phụ đề (không tạo video mới)", scale=2)
                        with gr.Column(scale=1, min_width=160):
                            sub_up = gr.Checkbox(value=True, label="Tải lên YouTube nếu video đã đăng")
                            sub_btn = gr.Button("Tạo phụ đề")
                    sub_md = gr.Markdown()
                    with gr.Row():
                        en_cat = gr.Dropdown(choices=[], label="Kênh ngôn ngữ khác", scale=2)
                        en_btn = gr.Button("Tạo bản ngôn ngữ khác", scale=1)
                    with gr.Row():
                        from_stage = gr.Dropdown(list(STAGE_VI.values()), value="Dựng", label="Chạy lại từ bước")
                        redo = gr.Button("Chạy lại", variant="secondary")
                        now_mg = gr.Button("Làm ngay bằng đồ họa", variant="secondary")
                    stage_hint = gr.Markdown()
                    gr.Markdown("*Đổi giọng → chạy lại từ **Giọng đọc**. Đổi logo → chạy lại từ **Dựng** (không tốn credit). Muốn tạo lại ảnh một cảnh: xóa "
                                "`jobs/<tên>/img/scene-N.jpg` rồi chạy lại từ **Ảnh/clip Flow**.*")
            with gr.Accordion("Sản phẩm phụ (video đã duyệt): bài viết web, carousel, podcast, gói đăng TikTok/Reels/Zalo", open=False):
                gr.Markdown("Không tốn credit Flow, thêm 1 lần gọi Claude. Theo hồ sơ kênh. Lưu ở thư mục `site/` và `social/` của "
                            "video, không bị dọn tự động.")
                with gr.Row():
                    bp_go = gr.Button("Làm sản phẩm phụ", variant="primary")
                    bp_web = gr.Button("Gửi bài lên website (nháp)")
                    bp_fbb = gr.Button("Đăng carousel lên Facebook (nháp)")
                bp_gal = gr.Gallery(label="Carousel 1080x1080", columns=4, height=300)
                bp_md = gr.Markdown()
            l_status = gr.Markdown()
            l_log = gr.Textbox(label="Tiến trình", lines=12, max_lines=12, autoscroll=True, elem_id="log")
            refresh.click(jobs_update, [cat_sel, only_cat], jobs)
            only_cat.change(jobs_update, [cat_sel, only_cat], jobs)
            assign_btn.click(assign_job, [jobs, cat_sel, only_cat], [l_status, jobs, l_video, l_title, l_desc, l_tags, l_note])
            yt_btn.click(yt_publish, [jobs, yt_privacy, yt_when, yt_auto_slot], [l_log, l_status, l_video, l_title, l_desc, l_tags, l_note],
                         concurrency_id="youtube")
            jobs.input(job_view, jobs, [l_video, l_title, l_desc, l_tags, l_note]).then(stage_choices, jobs, [from_stage, stage_hint])
            en_btn.click(localize_video, [jobs, en_cat], [l_log, l_status, l_video, l_title, l_desc, l_tags, l_note],
                         concurrency_id="pipeline")
            sub_btn.click(make_subs, [jobs, sub_langs, sub_up], [l_log, l_status, sub_md], concurrency_id="youtube")
            jobs.change(loc_ui, [jobs, cat_sel], [en_cat, en_btn, sub_langs, sub_md])
            open_btn.click(job_view, jobs, [l_video, l_title, l_desc, l_tags, l_note]).then(bp_view, jobs, [bp_gal, bp_md]).then(
                stage_choices, jobs, [from_stage, stage_hint])
            bp_go.click(bp_make, jobs, [bp_gal, bp_md], concurrency_id="pipeline")
            bp_web.click(web_post, jobs, bp_md, concurrency_id="youtube")
            bp_fbb.click(bp_fb, jobs, bp_md, concurrency_id="youtube")
            now_mg.click(make_now_motion, jobs, [l_log, l_status, l_video, l_title, l_desc, l_tags, l_note],
                         concurrency_id="pipeline")
            redo.click(rerun, [jobs, from_stage, lang, scenes, flow_video, images, max_credits, tts, piper_voice, vieneu_voice, style, transition, yt_auto, yt_privacy, yt_when, fmt, minutes, visual, budget, review_on, preview_on, flow_on, code_on, code_style, code_style2, hybrid_on],
                       [l_log, l_status, l_video, l_title, l_desc, l_tags, l_note], concurrency_id="pipeline").then(
                stage_choices, jobs, [from_stage, stage_hint])

        with gr.Tab("Phân tích", id="analyze"):
            gr.Markdown("Dán link **kênh YouTube** (vd `https://www.youtube.com/@tenkenh`), **kênh TikTok** "
                        "(`https://www.tiktok.com/@tenkenh`) hoặc **website**. Tool đọc dữ liệu công khai (tiêu đề, lượt xem), "
                        "Claude phân tích và gợi ý chủ đề cho kênh của bạn. Chỉ lấy cảm hứng, không sao chép.")
            with gr.Row():
                a_url = gr.Textbox(label="Link kênh hoặc website", scale=4)
                a_n = gr.Slider(5, 20, value=10, step=1, label="Số ý tưởng", scale=1)
                a_go = gr.Button("Phân tích", variant="primary", scale=1)
            with gr.Row():
                a_old = gr.Dropdown(choices=list_analyses(_tc[0][1] if _tc else None), label="Báo cáo đã có", scale=4)
                a_open = gr.Button("Mở", scale=1)
            a_status = gr.Markdown()
            with gr.Row():
                a_idea = gr.Dropdown(choices=[], label="Ý tưởng", scale=4)
                a_use = gr.Button("Dùng làm chủ đề video", variant="primary", scale=1)
            with gr.Row():
                n_seeds = gr.Textbox(label="Tìm ngách tiềm năng: chủ đề hạt giống (cách nhau dấu phẩy; để trống = theo chủ đề chính)",
                                     scale=4)
                n_go = gr.Button("Tìm ngách", variant="primary", scale=1)
            with gr.Accordion("Hàng đợi qua đêm: sản xuất nhiều video từ báo cáo này", open=False):
                gr.Markdown("Chọn các ý tưởng trong báo cáo đang mở, đặt giờ bắt đầu (để trống = chạy ngay). Mỗi video theo đúng "
                            "định dạng/độ dài của ý tưởng; tùy chọn giọng, phụ đề lấy từ phần **Tùy chọn** ở trên. Sáng ra mở "
                            "tab **Duyệt**.")
                q_pick = gr.CheckboxGroup(choices=[], label="Ý tưởng đưa vào hàng đợi")
                with gr.Row():
                    q_at = gr.Textbox(label="Bắt đầu lúc (HH:MM)", value="23:00", scale=1)
                    q_shorts = gr.Checkbox(value=True, label="Video dài: tự cắt thêm 3 Shorts dẫn về video gốc", scale=2)
                    q_go = gr.Button("Đưa vào hàng đợi", variant="primary", scale=1)
                    q_stop = gr.Button("Dừng hàng đợi", variant="stop", scale=1)
                q_msg = gr.Markdown()
                q_state = gr.Markdown()
                q_ref = gr.Button("Xem trạng thái hàng đợi", size="sm")
            a_report = gr.Markdown()
            n_go.click(run_niche, [cat_sel, n_seeds, a_n, lang], [a_status, a_report, a_idea, a_old], concurrency_id="analyze")
            a_go.click(run_analysis, [cat_sel, a_url, a_n, lang], [a_status, a_report, a_idea, a_old], concurrency_id="analyze")
            a_open.click(open_analysis, a_old, [a_status, a_report, a_idea]).then(queue_ideas, a_old, q_pick)
            a_old.change(queue_ideas, a_old, q_pick)
            q_go.click(queue_start, [cat_sel, a_old, q_pick, q_at, q_shorts, lang, tts, vieneu_voice, style, transition, review_on],
                       q_msg).then(queue_status, None, q_state)
            q_stop.click(queue_stop, None, q_msg).then(queue_status, None, q_state)
            q_ref.click(queue_status, None, q_state)
            a_use.click(use_idea, [a_idea, a_old], [topic, tabs, fmt, minutes])

        with gr.Tab("Lịch nội dung", id="plan"):
            gr.Markdown("Claude lập **kế hoạch vài tuần** cho kênh đang chọn: series nhiều tập, video theo mùa/sự kiện, làm tiếp video "
                        "thắng (khi có số liệu), câu hỏi người xem, ý tưởng ngách; mỗi khung giờ đăng một video. Bạn bỏ các mục "
                        "không muốn rồi **Duyệt** một lần; hàng đợi tự sản xuất trước ngày đăng 2-4 ngày, sáng ra bạn duyệt video "
                        "ở tab **Duyệt** (khung giờ đăng lấy theo kế hoạch).")
            with gr.Row():
                p_weeks = gr.Slider(2, 8, value=4, step=1, label="Số tuần", scale=2)
                p_launch = gr.Checkbox(label="Chế độ ra mắt kênh mới", scale=1,
                                       info="chủ đề theo từ khóa người xem đang tìm, mỗi video dài tự cắt 3 Shorts")
                p_prefer = gr.Dropdown(PREFER_CHOICES, value="long", label="Định dạng", scale=2)
                p_make = gr.Button("Lập kế hoạch", variant="primary", scale=1)
                p_ref = gr.Button("Tải lại", scale=1)
            p_drop = gr.CheckboxGroup(choices=[], label="Bỏ các mục này khi duyệt (chưa làm)")
            with gr.Row():
                p_ok = gr.Button("Duyệt kế hoạch", variant="primary")
                p_now = gr.Button("Sản xuất ngay các video đến hạn")
            p_msg = gr.Markdown()
            with gr.Column(visible=False) as p_back_box:
                p_back = gr.CheckboxGroup(choices=[], label="Mục đã bỏ (đang tích sẵn tất cả)")
                p_back_go = gr.Button("Bật lại các mục đã tích")
            with gr.Accordion("Dọn lịch: xóa mục đã bỏ, dồn video lên khung trống", open=False):
                gr.Markdown("Xóa hẳn các mục **bỏ** và dời video chưa làm lên khung đăng sớm nhất còn trống, giữ nguyên thứ tự. "
                            "Video đang làm, đã làm hoặc đã tải lên giữ nguyên ngày. Khung mới cách hôm nay ít nhất 2 ngày để "
                            "còn kịp sản xuất.")
                p_tidy = gr.Button("Xem trước")
                p_tidy_msg = gr.Markdown()
                p_tidy_ok = gr.Button("Dọn lịch theo bảng trên", variant="stop", visible=False)
            with gr.Accordion("Làm ngay (ưu tiên chèn lịch)", open=True):
                gr.Markdown("Chọn một mục trong kế hoạch **hoặc** gõ chủ đề mới rồi bấm **Làm ngay**: video được đưa lên khung "
                            "đăng trống gần nhất (mục chưa làm đang giữ khung đó bị đẩy lùi) và sản xuất luôn, không cần duyệt cả "
                            "kế hoạch. Gõ chủ đề mới thì ô chọn mục được bỏ qua.")
                p_item = gr.Dropdown(choices=[], value=None, label="Mục trong kế hoạch")
                with gr.Row():
                    p_topic = gr.Textbox(label="Hoặc chủ đề mới", scale=3)
                    p_fmt = gr.Radio(list(FMT_CHOICES), value=list(FMT_CHOICES)[0], label="Định dạng (chủ đề mới)", scale=2)
                    p_min = gr.Slider(1, 12, value=8, step=0.5, label="Độ dài video dài (phút)", visible=False, scale=1)
                p_go = gr.Button("Làm ngay", variant="primary")
                p_go_msg = gr.Markdown()
                p_fmt.change(lambda f: gr.update(visible=FMT_CHOICES.get(f) == "long"), p_fmt, p_min)
            p_max = gr.Slider(1, 10, value=2, step=1, label="Số video tối đa mỗi lần chạy hàng đợi (riêng từng kênh)",
                              info="Áp dụng cho nút Sản xuất ngay và chạy mỗi đêm. Ước tính: Short ~10 phút, video dài ~1 giờ. "
                                   "Chỉ lấy video đăng trong 6 ngày tới; video đang chờ hình cũng tính vào số này.")
            p_max_msg = gr.Markdown()
            with gr.Accordion("Chạy tự động mỗi đêm (Windows Task Scheduler)", open=False):
                gr.Markdown("Mỗi đêm Windows tự chạy hàng đợi: lấy các video đến hạn trong kế hoạch đã duyệt (số tối đa đặt ở trên). Trước khi chạy "
                            "tool tự kiểm tra Docker/Claude/ổ trống/Flow; lỗi thì báo về điện thoại (tab Cài đặt). Cần máy bật và "
                            "bạn đang đăng nhập Windows.")
                with gr.Row():
                    p_at = gr.Textbox(label="Giờ chạy (HH:MM)", value="23:00", scale=1)
                    p_on = gr.Button("Bật", variant="primary", scale=1)
                    p_off = gr.Button("Tắt", variant="stop", scale=1)
                p_task = gr.Markdown()
            p_view = gr.Markdown()
            p_make.click(plan_make, [cat_sel, p_weeks, p_launch, p_prefer], [p_view, p_drop], concurrency_id="analyze").then(
                plan_pick, cat_sel, [p_item, p_back, p_back_box])
            p_ref.click(plan_view, cat_sel, [p_view, p_drop]).then(plan_task_status, cat_sel, p_task).then(
                plan_pick, cat_sel, [p_item, p_back, p_back_box])
            p_ok.click(plan_approve, [cat_sel, p_drop], [p_view, p_drop]).then(plan_pick, cat_sel, [p_item, p_back, p_back_box])
            p_back_go.click(plan_restore, [cat_sel, p_back], p_msg).then(plan_view, cat_sel, [p_view, p_drop]).then(
                plan_pick, cat_sel, [p_item, p_back, p_back_box])
            p_go.click(plan_now, [cat_sel, p_item, p_topic, p_fmt, p_min], [p_go_msg, p_topic]).then(
                plan_view, cat_sel, [p_view, p_drop]).then(plan_pick, cat_sel, [p_item, p_back, p_back_box])
            p_tidy.click(plan_tidy, cat_sel, [p_tidy_msg, p_tidy_ok])
            p_tidy_ok.click(lambda c: plan_tidy(c, True), cat_sel, [p_tidy_msg, p_tidy_ok]).then(
                plan_view, cat_sel, [p_view, p_drop]).then(plan_pick, cat_sel, [p_item, p_back, p_back_box])
            cat_sel.change(lambda: ("", gr.update(visible=False)), None, [p_tidy_msg, p_tidy_ok])  # đổi kênh: bỏ bản xem trước
            p_max.release(plan_max_save, [cat_sel, p_max], p_max_msg)
            cat_sel.change(plan_max_load, cat_sel, [p_max, p_max_msg])
            demo.load(plan_max_load, cat_sel, [p_max, p_max_msg])
            cat_sel.change(plan_pick, cat_sel, [p_item, p_back, p_back_box])
            demo.load(plan_pick, cat_sel, [p_item, p_back, p_back_box])
            p_now.click(plan_run_now, cat_sel, p_msg)
            p_on.click(plan_task_on, [cat_sel, p_at], p_task)
            p_off.click(plan_task_off, cat_sel, p_task)

        with gr.Tab("Bình luận", id="comments"):
            gr.Markdown("Đọc bình luận mới trên kênh của chủ đề chính đang chọn, Claude soạn sẵn trả lời. **Không gửi gì tự động**: "
                        "chỉ trả lời được tích ở cột Gửi mới được đăng khi bạn bấm Gửi. Bình luận khẩn cấp/khiếu nại được "
                        "đánh dấu để bạn tự xử lý. Cần kết nối lại kênh một lần để cấp quyền bình luận.")
            with gr.Row():
                c_fetch = gr.Button("Tải bình luận mới & soạn trả lời", variant="primary")
                c_ref = gr.Button("Làm mới bảng")
            c_msg = gr.Markdown()
            c_tab = gr.Dataframe(headers=CMT_COLS, datatype=["bool", "str", "str", "str", "str", "str", "str"],
                                 interactive=True, wrap=True, column_count=(7, "fixed"))
            c_send = gr.Button("Gửi các trả lời đã tích", variant="stop")
            with gr.Accordion("Ý tưởng video từ câu hỏi của người xem", open=False):
                c_ideas_btn = gr.Button("Gom ý tưởng từ bình luận")
                c_ideas = gr.Markdown()
                with gr.Row():
                    c_pick = gr.Radio(choices=[], label="Chọn ý tưởng", scale=4)
                    c_use = gr.Button("Dùng làm chủ đề video", variant="primary", scale=1)
            c_fetch.click(cmt_fetch, cat_sel, [c_msg, c_tab], concurrency_id="youtube")
            c_ref.click(cmt_table, cat_sel, [c_tab, c_msg])
            c_send.click(cmt_send, [cat_sel, c_tab], [c_msg, c_tab], concurrency_id="youtube")
            c_ideas_btn.click(cmt_ideas, cat_sel, [c_ideas, c_pick])
            c_use.click(use_cmt_idea, [cat_sel, c_pick], [topic, tabs, fmt, minutes])

        with gr.Tab("Thống kê", id="stats"):
            gr.Markdown("Chi phí từng video (credit Flow, lượt gọi Claude, thời gian làm) đặt cạnh số liệu YouTube, để biết "
                        "kiểu video nào đáng làm. Dấu ~ là credit ước tính (video làm trước khi có bảng này).")
            with gr.Row():
                d_ref = gr.Button("Làm mới")
                d_fetch = gr.Button("Tải số liệu YouTube (chủ đề đang chọn)")
            d_msg = gr.Markdown()
            d_sum = gr.Markdown()
            import dashboard as _D
            d_tab = gr.Dataframe(headers=_D.COLS, interactive=False, wrap=True)
            d_ref.click(dash_view, cat_sel, [d_tab, d_sum])
            with gr.Accordion("Báo cáo tuần (mọi kênh): số liệu và việc cần bạn bấm", open=True):
                gr.Markdown("Hàng đợi qua đêm tự làm mỗi 7 ngày. Báo cáo không tự đổi gì trên YouTube.")
                w_go = gr.Button("Làm báo cáo tuần", variant="primary")
                w_md = gr.Markdown(weekly_view())
                w_go.click(weekly_run, None, w_md, concurrency_id="youtube")
            d_fetch.click(dash_fetch, cat_sel, [d_msg, d_tab, d_sum], concurrency_id="youtube")
            cat_sel.change(dash_view, cat_sel, [d_tab, d_sum])

        with gr.Tab("Kiếm tiền", id="money"):
            gr.Markdown("Kênh đang chọn còn cách **điều kiện bật kiếm tiền YouTube** bao xa: người đăng ký, giờ xem video dài "
                        "(365 ngày), lượt xem Shorts (90 ngày), ngày dự kiến đạt theo tốc độ 28 ngày qua và nên làm gì tiếp. "
                        "Ngưỡng lấy từ trang chính thức (ypp_rules.json, có ngày kiểm tra). Số liệu là ước tính từ YouTube "
                        "Analytics; con số chính xác xem trong YouTube Studio, mục Kiếm tiền. Hàng đợi qua đêm tự cập nhật "
                        "mỗi tuần.")
            m_up = gr.Button("Cập nhật số liệu từ YouTube", variant="primary")
            m_md = gr.Markdown()
            m_up.click(money_update, cat_sel, m_md, concurrency_id="youtube")
            with gr.Accordion("Affiliate: chèn link của bạn vào video dài đã đăng", open=False):
                gr.Markdown("Khớp từ khóa với lời đọc, thêm link và câu công khai vào cuối mô tả. Chỉ video dài (link trong "
                            "mô tả Shorts không bấm được). Link có `{video}` (vd `?sub_id={video}`) sẽ nhận mã riêng từng "
                            "video để đối chiếu hoa hồng.")
                with gr.Row():
                    af_see = gr.Button("Xem trước")
                    af_do = gr.Button("Chèn vào video đã đăng", variant="primary")
                af_pre = gr.Markdown()
                af_see.click(affiliate_preview, cat_sel, af_pre, concurrency_id="youtube")
                af_do.click(affiliate_apply, cat_sel, af_pre, concurrency_id="youtube")
                cat_sel.change(lambda _: "", cat_sel, af_pre)
            cat_sel.change(money_view, cat_sel, m_md)
            with gr.Accordion("Kiểm tra rập khuôn (nên chạy trước khi xin bật kiếm tiền, và mỗi tháng)", open=False):
                gr.Markdown("YouTube không cho kiếm tiền kênh có video **cùng một khuôn**, chỉ khác nhau qua loa (chính sách "
                            "inauthentic content). Tool so các video gần nhất: câu mở/kết, cụm từ lặp, tiêu đề, thumbnail, độ dài, "
                            "ảnh dùng lại; Claude chỉ ra khuôn đáng lo và cách đổi. Quy tắc tránh lặp tự đưa vào bước viết kịch "
                            "bản trong 60 ngày. Không thay được việc YouTube xét duyệt thật.")
                a_go = gr.Button("Kiểm tra kênh")
                a_md = gr.Markdown()
                a_go.click(audit_run, cat_sel, a_md, concurrency_id="analyze")
                cat_sel.change(audit_view, cat_sel, a_md)
            with gr.Accordion("Link tiếp thị liên kết: lượt bấm theo video, sản phẩm, vị trí", open=False):
                gr.Markdown("Khi website của kênh có công cụ link rút gọn (docs/website-mcp.md), mỗi video tự có link riêng cho "
                            "mô tả, bình luận ghim và bài viết, nên biết vị trí và sản phẩm nào được bấm. Chỉ dùng link của bạn, "
                            "luôn kèm câu công khai.")
                l_up = gr.Button("Cập nhật lượt bấm")
                l_md = gr.Markdown()
                l_up.click(links_update, cat_sel, l_md)
                cat_sel.change(links_view, cat_sel, l_md)

        with gr.Tab("Website", id="site"):
            gr.Markdown("**Cụm bài SEO** kéo người đọc từ Google về website và video của kênh: 1 bài trụ cột + vài bài vệ tinh, "
                        "mỗi bài một từ khóa người ta đang tìm (gợi ý tìm kiếm Google + YouTube), liên kết nội bộ qua lại, nhúng "
                        "video đã đăng, dữ liệu có cấu trúc (Article, VideoObject, FAQ). Nhóm nội dung cần kiểm chứng chặt: "
                        "Claude mở trang chính thức, tool kiểm lại từng link. Bài gửi lên website dạng **nháp**; bạn duyệt và "
                        "xuất bản trên website. Khai báo website ở tab Chủ đề chính.")
            with gr.Row():
                s_topic = gr.Textbox(label="Chủ đề cụm bài", placeholder="vd: dinh dưỡng cho người cao tuổi", scale=3)
                s_n = gr.Slider(4, 10, value=6, step=1, label="Số bài vệ tinh", scale=2)
                s_plan = gr.Button("Lập cụm bài", variant="primary", scale=1)
            with gr.Row():
                s_pick = gr.Dropdown(choices=[], label="Cụm bài", scale=3)
                s_write = gr.Button("Viết các bài chưa viết", scale=1)
                s_dry = gr.Checkbox(label="Thử khô (không gửi)", value=False, scale=1)
                s_send = gr.Button("Gửi nháp lên website", scale=1)
            s_log = gr.Markdown()
            s_md = gr.Markdown()
            s_plan.click(site_plan, [cat_sel, s_topic, s_n], [s_log, s_pick, s_md], concurrency_id="analyze")
            s_pick.change(site_view, [cat_sel, s_pick], s_md)
            s_write.click(site_write, [cat_sel, s_pick], [s_log, s_md], concurrency_id="analyze")
            s_send.click(site_send, [cat_sel, s_pick, s_dry], [s_log, s_md])
            cat_sel.change(site_list, cat_sel, s_pick)

        with gr.Tab("Tối ưu", id="optimize"):
            gr.Markdown("Video đã đăng được kiểm tra ở **mốc 48 giờ** (video dài: CTR thumbnail thấp hơn mức thường của kênh "
                        "-> 3 cặp tiêu đề + thumbnail mới) và **mốc 7 ngày** (giữ chân tốt -> phần 2 vào lịch, cắt Shorts). "
                        "Tool không tự đổi gì trên YouTube: bạn chọn rồi bấm. Video đã đăng từ 8 ngày được dọn khỏi máy "
                        "(chỉ giữ hồ sơ chữ).")
            with gr.Row():
                o_run = gr.Button("Kiểm tra ngay", variant="primary")
                o_reload = gr.Button("Tải lại")
            o_md = gr.Markdown()
            o_gal = gr.Gallery(label="Thumbnail đề xuất", columns=3, height=260)
            with gr.Row():
                o_h48 = gr.Radio(choices=[], label="Đổi tiêu đề + thumbnail (mốc 48 giờ)", scale=4)
                with gr.Column(scale=1):
                    o_apply = gr.Button("Đổi trên YouTube", variant="primary")
                    o_skip = gr.Button("Bỏ qua, giữ như cũ")
            with gr.Row():
                o_d7 = gr.Radio(choices=[], label="Làm tiếp video thắng (mốc 7 ngày)", scale=4)
                o_d7go = gr.Button("Làm việc đã chọn", scale=1)
            o_msg = gr.Markdown()
            o_log = gr.Textbox(label="Nhật ký kiểm tra", lines=6, max_lines=10)
            o_outs = [o_md, o_h48, o_gal, o_d7]
            o_reload.click(opt_view, cat_sel, o_outs)
            cat_sel.change(opt_view, cat_sel, o_outs)
            o_run.click(opt_run, cat_sel, o_log, concurrency_id="youtube").then(opt_view, cat_sel, o_outs)
            o_apply.click(opt_apply, o_h48, o_msg, concurrency_id="youtube").then(opt_view, cat_sel, o_outs)
            o_skip.click(opt_skip, o_h48, o_msg).then(opt_view, cat_sel, o_outs)
            o_d7go.click(opt_d7, o_d7, o_msg).then(opt_view, cat_sel, o_outs)

        with gr.Tab("Chủ đề chính", id="topics"):
            gr.Markdown("Mỗi **chủ đề chính** là một kênh: mô tả định hướng (Claude bám theo khi viết kịch bản và gợi ý ý "
                        "tưởng), tên kênh + logo hiện trong video, và một **kênh YouTube riêng** để đăng.")
            with gr.Row():
                t_sel = gr.Dropdown([("➕ Thêm chủ đề mới", NEW_TOPIC), *_tc], value=NEW_TOPIC, label="Chủ đề", scale=3)
            with gr.Row():
                with gr.Column(scale=3):
                    t_name = gr.Textbox(label="Tên chủ đề", placeholder="Ví dụ: Sức khỏe mỗi ngày")
                    t_desc = gr.Textbox(label="Định hướng kênh (ngách, khán giả, giọng điệu)", lines=3,
                                        placeholder="Ngách, khán giả, giọng điệu. Vd: mẹo tiết kiệm cho sinh viên; review game indie; công thức nấu ăn nhanh cho dân văn phòng...")
                    t_channel = gr.Textbox(label="Tên kênh hiển thị trong video (logo chữ nếu không có ảnh)")
                    t_lang = gr.Dropdown(LANG_CHOICES, value="vi", label="Ngôn ngữ của kênh (video, tiêu đề, mô tả)")
                with gr.Column(scale=2):
                    t_logo = gr.Image(label="Logo của chủ đề (vuông)", type="filepath", height=200)
            with gr.Row():
                t_save = gr.Button("Lưu chủ đề", variant="primary")
                t_sure = gr.Checkbox(value=False, label="Tôi chắc chắn muốn xóa")
                t_del = gr.Button("Xóa chủ đề", variant="stop")
            t_msg = gr.Markdown()
            with gr.Accordion("Nhóm nội dung và hồ sơ kênh (quy tắc theo chính sách YouTube/TikTok/Facebook)", open=True):
                import groups as _G

                with gr.Row():
                    g_main = gr.Dropdown(_G.choices(), value="chung", label="Nhóm nội dung chính", scale=2)
                    g_sub = gr.Dropdown([(GROUP_NONE, GROUP_NONE), *_G.choices()], value=GROUP_NONE, label="Nhóm phụ (tùy chọn)", scale=2)
                    g_senior = gr.Checkbox(False, label="Khán giả lớn tuổi (đọc chậm hơn, chữ to hơn)", scale=1)
                with gr.Row():
                    g_aud = gr.Textbox(label="Khán giả", placeholder="Vd: sinh viên 18-24 ở thành phố; game thủ PC; mẹ bỉm sữa...", scale=2)
                    g_tone = gr.Textbox(label="Giọng điệu", placeholder="Vd: hài hước, nhanh; điềm tĩnh, chuyên môn; ấm áp...", scale=2)
                g_profile = gr.Textbox(label="Quy tắc riêng của kênh (mỗi dòng một quy tắc, mọi bước tạo nội dung đều theo)", lines=6)
                with gr.Row():
                    g_make = gr.Button("Claude soạn hồ sơ kênh")
                    g_save = gr.Button("Lưu nhóm và hồ sơ kênh", variant="primary")
                g_msg = gr.Markdown()
                g_info = gr.Markdown()
            with gr.Row():
                s_days = gr.CheckboxGroup(DAY_CHOICES, value=T.DEFAULT_SCHEDULE["days"], label="Lịch đăng: ngày trong tuần", scale=3)
                s_time = gr.Textbox(value=T.DEFAULT_SCHEDULE["time"], label="Giờ đăng (giờ VN)", scale=1)
                s_save = gr.Button("Lưu lịch đăng", scale=1)
            with gr.Row():
                s_sdays = gr.CheckboxGroup(DAY_CHOICES, value=[], scale=3,
                                           label="Lịch Shorts riêng (bỏ trống: Shorts dùng chung lịch trên)")
                s_stime = gr.Textbox(value="12:00", label="Giờ đăng Shorts", scale=1)
            with gr.Accordion("Bản sắc kênh: dàn nhân vật cố định và giọng riêng", open=False):
                gr.Markdown("**Nhân vật cố định:** mọi video của kênh dùng đúng phong cách hình và các nhân vật hư cấu này (tiếng "
                            "Anh, gọi nhân vật bằng tên), người xem dễ nhận ra kênh. **Giọng riêng:** ghi âm 6-12 giây giọng của "
                            "bạn đọc tự nhiên, VieNeu nhân bản để đọc video (chỉ dùng giọng của bạn hoặc người đã đồng ý).")
                id_cast = gr.Textbox(label="Phong cách hình + dàn nhân vật (tiếng Anh)", lines=5,
                                     placeholder="Warm watercolor storybook style... Recurring fictional characters: Grandma Lan "
                                                 "(70, silver bun, brown cardigan), Grandpa Hung (72, glasses, grey vest)...")
                id_latest = gr.Button("Lấy từ video gần nhất của chủ đề", size="sm")
                with gr.Row():
                    id_voice = gr.Audio(label="Giọng mẫu (ghi âm hoặc tải file)", type="filepath",
                                        sources=["microphone", "upload"])
                    id_consent = gr.Checkbox(label="Tôi xác nhận đây là giọng của tôi hoặc đã có sự đồng ý của chủ giọng")
                id_save = gr.Button("Lưu bản sắc kênh", variant="primary")
                id_msg = gr.Markdown()
                gr.Markdown("**Ảnh chuẩn nhân vật (riêng kênh này):** Flow vẽ mỗi nhân vật một ảnh chuẩn trong dự án Flow riêng "
                            "của kênh. Sau khi bạn duyệt, mỗi ảnh cảnh có nhắc tên nhân vật sẽ gắn ảnh chuẩn làm tham chiếu để "
                            "giữ đúng gương mặt, và bước kiểm tra hình so ảnh cảnh với ảnh chuẩn. Kênh khác không dùng được.")
                c_gal = gr.Gallery(label="Ảnh chuẩn nhân vật", columns=4, height=300)
                c_st = gr.Markdown()
                c_only = gr.CheckboxGroup(choices=[], label="Chỉ tạo lại các nhân vật này (để trống = tạo cả bộ)")
                with gr.Row():
                    c_make = gr.Button("Tạo ảnh nhân vật")
                    c_ok = gr.Button("Duyệt bộ nhân vật", variant="primary")
            with gr.Accordion("Kiếm tiền: link tiếp thị liên kết của kênh", open=False):
                gr.Markdown("Dán link affiliate **của chính bạn** (Shopee Affiliate, YouTube Shopping...) và từ khóa. Video nào có "
                            "lời đọc nhắc đến từ khóa thì mô tả tự có link + câu công khai. Tool không tự tìm hay bịa sản phẩm. "
                            "Mỗi video còn có sẵn bình luận ghim, bài đăng cộng đồng và (video dài) PDF quà tặng.")
                af_tab = gr.Dataframe(headers=["Tên sản phẩm", "Link affiliate", "Từ khóa (cách nhau dấu phẩy)"],
                                      datatype=["str", "str", "str"], value=[["", "", ""]], interactive=True,
                                      column_count=(3, "fixed"), row_count=(1, "dynamic"))
                gr.Markdown("Muốn biết video nào ra đơn: thêm `{video}` vào tham số theo dõi của link, vd `?sub_id={video}`.")
                af_save = gr.Button("Lưu link")
                af_msg = gr.Markdown()
            with gr.Accordion("Bài học từ số liệu kênh (YouTube Analytics)", open=False):
                gr.Markdown("Đọc số liệu các video đã đăng (lượt xem, % xem, CTR thumbnail, điểm người xem bỏ đi), Claude rút "
                            "bài học; bước viết kịch bản và tìm ngách tự áp dụng. Hàng đợi qua đêm tự cập nhật mỗi tuần.")
                i_go = gr.Button("Cập nhật bài học ngay")
                i_md = gr.Markdown()
            gr.Markdown(YT_HELP)
            yt_secret = gr.File(label="client_secret.json (OAuth client loại Desktop app, dùng chung mọi kênh)",
                                file_types=[".json"], type="filepath", height=90)
            with gr.Row():
                yt_conn = gr.Button("Kết nối kênh YouTube cho chủ đề này")
                yt_chk = gr.Button("Kiểm tra kênh")
            yt_msg = gr.Markdown()
            t_sel.change(topic_form, t_sel, [t_name, t_desc, t_channel, t_logo, t_msg, t_lang])
            _g_outs = [g_main, g_sub, g_aud, g_senior, g_tone, g_profile, g_info]
            t_sel.change(group_form, t_sel, _g_outs)
            for _c in (g_main, g_sub, g_senior):
                _c.change(group_info, [g_main, g_sub, g_senior], g_info)
            g_save.click(group_save, [t_sel, g_main, g_sub, g_aud, g_senior, g_tone, g_profile], g_msg)
            g_make.click(group_profile, [t_sel, g_main, g_sub, g_aud, g_senior, g_tone], [g_profile, g_msg])
            t_sel.change(schedule_view, t_sel, [s_days, s_time, s_sdays, s_stime])
            s_save.click(schedule_save, [t_sel, s_days, s_time, s_sdays, s_stime], t_msg)
            t_sel.change(insights_view, t_sel, i_md)
            t_sel.change(identity_view, t_sel, [id_cast, id_voice, id_consent])
            t_sel.change(cast_view, t_sel, [c_gal, c_st, c_only])
            c_make.click(cast_make, [t_sel, c_only], [c_gal, c_st, c_only], concurrency_id="flow")
            c_ok.click(cast_approve, t_sel, [c_gal, c_st, c_only])
            t_sel.change(affiliate_view, t_sel, af_tab)
            af_save.click(affiliate_save, [t_sel, af_tab], af_msg)
            id_latest.click(identity_from_latest, t_sel, id_cast)
            id_save.click(identity_save, [t_sel, id_cast, id_voice, id_consent], id_msg)
            i_go.click(insights_learn, t_sel, i_md, concurrency_id="youtube")
            t_save.click(topic_save, [t_sel, t_name, t_desc, t_channel, t_logo, t_lang], [t_sel, cat_sel, t_msg])
            t_del.click(topic_delete, [t_sel, t_sure], [t_sel, cat_sel, t_msg])
            yt_secret.upload(yt_save_secret, yt_secret, yt_msg)
            yt_conn.click(yt_connect, t_sel, yt_msg, concurrency_id="youtube").then(
                lambda v: (gr.update(choices=[("➕ Thêm chủ đề mới", NEW_TOPIC), *topic_choices()], value=v),
                           gr.update(choices=topic_choices())), t_sel, [t_sel, cat_sel])
            yt_chk.click(yt_state, t_sel, yt_msg)
            with gr.Accordion("Facebook Page (tùy chọn): đăng Reels / video dạng nháp", open=False):
                gr.Markdown("Tự thiết lập một lần: tạo app ở developers.facebook.com, dùng Graph API Explorer lấy **Page access "
                            "token dài hạn** với quyền pages_show_list, pages_read_engagement, pages_manage_posts, publish_video. "
                            "Dán Page ID + token dưới đây (lưu ở topics/<id>/facebook.json, không đưa lên git).")
                with gr.Row():
                    fb_pid = gr.Textbox(label="Page ID")
                    fb_tok = gr.Textbox(label="Page access token", type="password")
                with gr.Row():
                    fb_sv = gr.Button("Lưu & kiểm tra")
                    fb_ck = gr.Button("Kiểm tra Page")
                fb_auto = gr.Checkbox(label="Tự đăng Shorts lên Page thành Reels NHÁP sau khi duyệt",
                                      info="có nhãn AI (is_ai_generated); Reels 3-90 giây; Meta giới hạn 30 Reels/24 giờ/Page")
                fb_msg = gr.Markdown()
            with gr.Accordion("Nguồn hình của kênh: Flow và cảnh code", open=False):
                gr.Markdown("Hai công tắc này là **mặc định của kênh**: video tạo mới kế thừa, và ở ô Tùy chọn khi tạo video vẫn đổi "
                            "riêng được cho từng video. **Flow** là ảnh/clip Google Flow (tắt thì không gọi Flow). **Cảnh code** là cảnh "
                            "thiếu hình do Claude viết mã vẽ hình hoạt họa (explainer.py): đẹp hơn thẻ chữ ở cảnh số liệu nhưng tốn thêm "
                            "lượt Claude và thời gian dựng, nên mặc định tắt. Video đã làm không bị đổi.")
                with gr.Row():
                    ch_flow = gr.Checkbox(label="Dùng Google Flow", value=True)
                    ch_code = gr.Checkbox(label="Cảnh code (Claude vẽ)", value=False)
                ch_style = gr.Dropdown(ST.choices(), value="auto", label="Phong cách hình của kênh (ảnh Flow, đồ họa, cảnh code)")
                ch_style2 = gr.Dropdown(ST.choices2(), value="none", label="Phong cách phụ của kênh (cho cảnh số liệu)")
                ch_hybrid = gr.Checkbox(value=False, label="Ghép Flow + code: ảnh Flow cho cảnh đầu và cuối, code vẽ các cảnh giữa (tự bật cảnh code)")
                ch_sw_msg = gr.Markdown()
            with gr.Accordion("Thư viện ảnh/clip của kênh: dùng lại thay vì tạo mới bằng Flow", open=False):
                gr.Markdown("Khi bạn **duyệt** video, ảnh/clip Flow của các cảnh đạt QA được lưu vào thư viện riêng của kênh (thư "
                            "mục dữ liệu `library/`, không bị dọn). Video sau, trước khi gọi Flow, Claude chọn ảnh có sẵn **thật sự "
                            "khớp** cảnh (người, bối cảnh, hành động); ảnh dùng lại được cắt khung khác đi và vẫn qua QA. Giới hạn: "
                            "mỗi mục tối đa 3 video, nghỉ 14 ngày giữa hai lần, tối đa 35% số cảnh mỗi video. Ảnh Flow không tốn "
                            "credit nhưng có giới hạn lượt/ngày; clip dùng lại thì tiết kiệm credit.")
                with gr.Row():
                    lib_on = gr.Checkbox(label="Dùng lại ảnh/clip từ thư viện", value=True)
                    lib_fill = gr.Button("Nạp từ video đã duyệt")
                lib_md = gr.Markdown()
                lib_gal = gr.Gallery(label="Ảnh trong thư viện (dùng nhiều nhất trước)", columns=6, height=260)
            with gr.Accordion("Website riêng (MCP): gửi bài viết dạng nháp", open=False):
                gr.Markdown("Website của bạn cung cấp MCP server theo đặc tả `docs/website-mcp.md`. Kênh này chỉ đăng vào đúng "
                            "website và chuyên mục khai báo ở đây; bài luôn là **nháp**. Token lưu ở topics/<id>/website.json, "
                            "không lên git. Chưa có website: bài vẫn được xuất ra thư mục `site/` của video.")
                with gr.Row():
                    w_url = gr.Textbox(label="Địa chỉ MCP (https://.../mcp)", scale=3)
                    w_tok = gr.Textbox(label="Token (để trống = giữ token cũ)", type="password", scale=2)
                    w_cat = gr.Textbox(label="Chuyên mục trên website (id)", scale=1)
                with gr.Row():
                    w_tools = gr.Textbox(label="Ánh xạ tên công cụ (JSON, tùy chọn)", placeholder='{"create_post": "posts_create"}', scale=3)
                    w_auto = gr.Checkbox(False, label="Tự gửi bài nháp sau khi duyệt video", scale=1)
                    bp_auto = gr.Checkbox(False, label="Tự làm sản phẩm phụ sau khi duyệt video", scale=1)
                with gr.Row():
                    w_save = gr.Button("Lưu & kiểm tra")
                    w_chk = gr.Button("Kiểm tra kết nối")
                w_msg = gr.Markdown()
            t_sel.change(web_form, t_sel, [w_url, w_tok, w_cat, w_tools, w_auto, w_msg])
            w_save.click(web_save, [t_sel, w_url, w_tok, w_cat, w_tools, w_auto], [w_msg, w_tok])
            w_chk.click(web_check, t_sel, w_msg)
            t_sel.change(bp_auto_get, t_sel, bp_auto)
            bp_auto.input(bp_auto_set, [t_sel, bp_auto], w_msg)
            fb_sv.click(fb_save, [t_sel, fb_pid, fb_tok], [fb_msg, fb_tok])
            fb_ck.click(fb_state, t_sel, fb_msg)
            t_sel.change(fb_auto_get, t_sel, fb_auto)
            t_sel.change(media_sw, t_sel, [ch_flow, ch_code, ch_style, ch_style2, ch_hybrid])
            ch_flow.input(media_sw_save, [t_sel, ch_flow, ch_code, ch_style, ch_style2, ch_hybrid], ch_sw_msg).then(media_sw, cat_sel, [flow_on, code_on, code_style, code_style2, hybrid_on])
            ch_style2.input(media_sw_save, [t_sel, ch_flow, ch_code, ch_style, ch_style2, ch_hybrid], ch_sw_msg).then(media_sw, cat_sel, [flow_on, code_on, code_style, code_style2, hybrid_on])
            ch_style.input(media_sw_save, [t_sel, ch_flow, ch_code, ch_style, ch_style2, ch_hybrid], ch_sw_msg).then(media_sw, cat_sel, [flow_on, code_on, code_style, code_style2, hybrid_on])
            ch_code.input(media_sw_save, [t_sel, ch_flow, ch_code, ch_style, ch_style2, ch_hybrid], ch_sw_msg).then(media_sw, cat_sel, [flow_on, code_on, code_style, code_style2, hybrid_on])
            ch_hybrid.input(media_sw_save, [t_sel, ch_flow, ch_code, ch_style, ch_style2, ch_hybrid], ch_sw_msg).then(media_sw, cat_sel, [flow_on, code_on, code_style, code_style2, hybrid_on])
            t_sel.change(lib_view, t_sel, [lib_md, lib_gal, lib_on])
            lib_on.input(lib_toggle, [t_sel, lib_on], lib_md)
            lib_fill.click(lib_backfill, t_sel, [lib_md, lib_gal])
            fb_auto.input(fb_auto_set, [t_sel, fb_auto], fb_msg)

        with gr.Tab("Cài đặt"):
            gr.Markdown("### Logo mặc định\nDùng khi chủ đề chính chưa có tên kênh/logo riêng. Logo nằm góc dưới-phải "
                        "(cắt tròn, nên dùng ảnh vuông). Video có ảnh AI sẽ tự có nhãn \"Hình ảnh minh họa tạo bằng AI\".")
            with gr.Row():
                channel = gr.Textbox(label="Tên kênh")
                logo = gr.Image(label="Logo (PNG/JPG vuông)", type="filepath", height=200)
            save = gr.Button("Lưu logo")
            brand_msg = gr.Markdown()
            save.click(save_brand, [channel, logo], brand_msg)

            gr.Markdown("### Google Flow\nĐăng nhập một lần trong Chrome riêng của tool (không đụng Chrome của bạn).")
            with gr.Row():
                login_btn = gr.Button("Đăng nhập Flow")
                check_btn = gr.Button("Kiểm tra Flow")
            flow_msg = gr.Markdown()
            login_btn.click(flow_login, None, flow_msg)
            check_btn.click(flow_check, None, flow_msg, concurrency_id="pipeline")

            gr.Markdown("### Vận hành\nHàng đợi tự kiểm tra những mục này trước khi chạy (tự mở Docker Desktop nếu chưa chạy; "
                        "Flow chưa đăng nhập thì video làm trước phần kịch bản rồi chờ hình, sát giờ đăng thì dựng bằng đồ họa).")
            with gr.Row():
                env_flow = gr.Checkbox(value=False, label="Kiểm tra cả đăng nhập Flow (mở Chrome ẩn, ~30 giây)")
                env_fix = gr.Checkbox(value=True, label="Tự mở Docker Desktop nếu chưa chạy")
                env_btn = gr.Button("Kiểm tra sức khỏe", variant="primary")
            env_msg = gr.Markdown()
            env_btn.click(ops_health, [cat_sel, env_flow, env_fix], env_msg)
            with gr.Accordion("Model Claude cho từng tác vụ (model + effort)", open=False):
                gr.Markdown("Mỗi lần tool gọi Claude Code (`claude -p`) dùng model và effort ở bảng này. Sửa cột **Model** "
                            "(`opus`, `sonnet`, `haiku`, `fable`, để trống = mặc định của Claude Code) và **Effort** (`low`, "
                            "`medium`, `high`, `xhigh`, `max`, để trống = mặc định của model) rồi bấm **Lưu**. Opus và effort "
                            "cao viết tốt hơn nhưng chậm hơn và dùng hết lượt của gói nhanh hơn; chọn `opus`/`fable` thì khi "
                            "hết lượt Claude Code tự chuyển sang `sonnet`. Áp dụng cho lần gọi tiếp theo, không cần khởi động lại.")
                m_lean = gr.Checkbox(value=llm.lean_on(), label="Chế độ gọn: không nạp MCP, skill và lời nhắc hệ thống dài của Claude Code "
                                     "cho các lệnh của tool (giảm ~85.000 → ~1.000-4.000 token nền mỗi lần gọi; nên bật)")
                m_lean.change(lambda v: llm.save(llm.load(), bool(v)), m_lean, None)
                m_tab = gr.Dataframe(value=llm.table(), headers=["Tác vụ", "Model", "Effort", "Đề xuất", "Lý do"],
                                     datatype=["str"] * 5, interactive=True, static_columns=[0, 3, 4], wrap=True)
                with gr.Row():
                    m_save = gr.Button("Lưu", variant="primary")
                    m_reset = gr.Button("Dùng lại giá trị đề xuất")
                m_msg = gr.Markdown()
                m_save.click(llm.save_table, m_tab, m_msg).then(llm.table, None, m_tab)
                m_reset.click(lambda: (llm.reset(), "✅ Đã về giá trị đề xuất.")[1], None, m_msg).then(llm.table, None, m_tab)
            with gr.Accordion("Báo về điện thoại (tùy chọn)", open=False):
                gr.Markdown("Gửi **trạng thái ngắn** khi hàng đợi bắt đầu/xong/lỗi, Flow cần đăng nhập, ổ đầy. Không gửi nội dung "
                            "video hay thông tin đăng nhập. Chọn một trong hai (hoặc cả hai):\n"
                            "- **ntfy** (miễn phí, không cần tài khoản): cài app *ntfy* trên điện thoại, *Subscribe* đúng tên kênh "
                            "bên dưới. Ai biết tên kênh đều đọc được tin, nên dùng tên khó đoán (nút *Tạo tên ngẫu nhiên*).\n"
                            "- **Telegram**: tạo bot với @BotFather lấy token, nhắn cho bot một tin rồi lấy *chat id* của bạn.")
                with gr.Row():
                    o_server = gr.Textbox(label="Máy chủ ntfy", value="https://ntfy.sh", scale=2)
                    o_topic = gr.Textbox(label="Tên kênh ntfy", scale=2)
                    o_rand = gr.Button("Tạo tên ngẫu nhiên", scale=1)
                with gr.Row():
                    o_tg_token = gr.Textbox(label="Telegram bot token", type="password", scale=2)
                    o_tg_chat = gr.Textbox(label="Telegram chat id", scale=1)
                with gr.Row():
                    o_save = gr.Button("Lưu")
                    o_test = gr.Button("Gửi thử", variant="primary")
                o_msg = gr.Markdown()
                o_rand.click(lambda: ops.suggest_topic(), None, o_topic)
                o_save.click(ops_cfg_save, [o_server, o_topic, o_tg_token, o_tg_chat], o_msg)
                o_test.click(ops_test_notify, [o_server, o_topic, o_tg_token, o_tg_chat], o_msg)
            with gr.Accordion("Sao lưu và sự kiện gần đây", open=False):
                with gr.Row():
                    o_backup = gr.Button("Sao lưu cấu hình ngay")
                    o_ev = gr.Button("Xem sự kiện gần đây")
                o_bmsg = gr.Markdown()
                o_events = gr.Markdown()
                o_backup.click(ops_backup, None, o_bmsg)
                o_ev.click(ops_events, None, o_events)

            with gr.Accordion("Thư mục lưu dữ liệu (video, ảnh, file tạm)", open=False):
                gr.Markdown("Video, ảnh/clip Flow, âm thanh, báo cáo phân tích và file tạm (ffmpeg, render, bộ nhớ đệm giao "
                            "diện) nằm ở thư mục này; đặt sang ổ cứng gắn ngoài để đỡ chật ổ dự án. Cấu hình chủ đề, đăng nhập, "
                            "token, lịch vẫn ở trong `lab\\`. Ổ ngoài chưa cắm thì tool **dừng và báo**, không ghi sang chỗ "
                            "khác. Nên dùng ổ định dạng NTFS hoặc exFAT, giữ cố định ký tự ổ (Disk Management → Change Drive "
                            "Letter). Ổ ngoài chậm (HDD qua USB) làm render chậm hơn một chút.")
                st_info = gr.Markdown()
                st_path = gr.Textbox(label="Thư mục (đường dẫn đầy đủ, vd F:\\VidAT-data; để trống = về mặc định trong lab)")
                st_move = gr.Checkbox(value=True, label="Chuyển dữ liệu hiện có sang (chép xong, kiểm tra đủ rồi mới xóa bản cũ)")
                st_go = gr.Button("Lưu và khởi động lại app", variant="primary")
                st_msg = gr.Markdown()
                st_go.click(storage_save, [st_path, st_move], st_msg, concurrency_id="pipeline")
                demo.load(storage_view, None, [st_info, st_path])

            with gr.Accordion("Dọn dự án và tốc độ render", open=False):
                gr.Markdown("Chỉ dọn trong thư mục dự án `lab\\` và thư mục lưu dữ liệu ở trên: video **đã đăng từ 8 ngày** bị xóa hẳn (MP4, ảnh, clip, âm "
                            "thanh), chỉ giữ hồ sơ chữ vài KB để chống trùng, học từ số liệu, trả lời bình luận; video đã đăng "
                            "xóa file dựng trung gian; video làm dở 8 ngày không đụng tới bị xóa; video chờ duyệt không bao "
                            "giờ bị xóa; file tạm cũ hơn 1 ngày bị xóa. Hàng đợi theo lịch tự dọn mỗi lần chạy.")
                with gr.Row():
                    cl_prev = gr.Button("Xem trước")
                    cl_sure = gr.Checkbox(label="Tôi hiểu: xóa hẳn, không khôi phục được")
                    cl_go = gr.Button("Dọn ngay", variant="stop")
                cl_msg = gr.Markdown()
                with gr.Row():
                    rw_n = gr.Slider(1, 8, value=4, step=1, label="Số luồng render (đo trên máy này: 4 luồng nhanh ~1,6 lần)")
                    rw_save = gr.Button("Lưu")
                rw_msg = gr.Markdown()
                cl_prev.click(clean_preview, None, cl_msg)
                cl_go.click(clean_now, cl_sure, cl_msg)
                rw_save.click(render_cfg_save, rw_n, rw_msg)
                demo.load(render_cfg_load, None, rw_n)

            gr.Markdown("### Tắt app\nApp chạy ngầm (không có cửa sổ đen); nhật ký ở `lab\\app.log`. "
                        "Đang tạo video thì đợi xong rồi hãy tắt.")
            stop_btn = gr.Button("Tắt VidAT", variant="stop")
            stop_msg = gr.Markdown()
            stop_btn.click(shutdown_app, None, stop_msg)

    cat_sel.change(media_sw, cat_sel, [flow_on, code_on, code_style, code_style2, hybrid_on])  # kế thừa công tắc từ kênh
    demo.load(media_sw, cat_sel, [flow_on, code_on, code_style, code_style2, hybrid_on])  # tải lại trang: lấy công tắc đang lưu
    cat_sel.change(jobs_update, [cat_sel, only_cat], jobs)
    cat_sel.change(lambda c: gr.update(choices=list_analyses(c), value=None), cat_sel, a_old)
    demo.load(lambda: gr.update(choices=topic_choices()), None, cat_sel)
    demo.load(load_brand_ui, None, [channel, logo])
    demo.load(env_status, None, env_msg)
    demo.load(plan_view, cat_sel, [p_view, p_drop])
    demo.load(loc_ui, [jobs, cat_sel], [en_cat, en_btn, sub_langs, sub_md])
    cat_sel.change(lambda c: loc_ui(None, c), cat_sel, [en_cat, en_btn, sub_langs, sub_md])
    demo.load(plan_task_status, cat_sel, p_task)
    cat_sel.change(plan_view, cat_sel, [p_view, p_drop])
    cat_sel.change(plan_task_status, cat_sel, p_task)
    demo.load(ops_cfg_load, None, [o_server, o_topic, o_tg_token, o_tg_chat])
    demo.load(inbox_update, cat_sel, [r_sel, r_count])


if __name__ == "__main__":
    JOBS.mkdir(exist_ok=True)
    demo.queue(default_concurrency_limit=1).launch(
        server_name="127.0.0.1", server_port=int(os.environ.get("VIDAT_PORT", "7860")),
        inbrowser="--no-browser" not in sys.argv, allowed_paths=[str(JOBS), str(BRAND_DIR), str(ANALYSIS), str(T.ASSETS),
                                                              str(LIBRARY)], css=CSS,
        show_error=True)
