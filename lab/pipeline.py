#!/usr/bin/env python
"""Pipeline tự động: chủ đề -> script (Claude Code) -> giọng đọc (Edge TTS/Kokoro) -> HyperFrames -> MP4.

Không dùng API key. Bước script gọi `claude -p` bằng subscription của bạn.
Mỗi bước có checkpoint trong jobs/<slug>/, chạy lại bằng `--from-stage`.
Không tự đăng video: chỉ tạo MP4 + metadata để bạn duyệt.

Dùng:
  venv\\Scripts\\python.exe pipeline.py "Vì sao cầu thép chừa khe hở" --lang vi --scenes 5
  venv\\Scripts\\python.exe pipeline.py --script my_script.json --slug demo   # bỏ qua bước LLM
  venv\\Scripts\\python.exe pipeline.py --slug demo --from-stage compose      # làm lại từ bước dựng
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
JOBS = ROOT / "jobs"
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402
SKELETON = ROOT / "skeleton"
HF_VERSION = "0.10.50"
STAGES = ["script", "tts", "media", "compose", "check", "render", "meta", "publish"]
GAP = 0.25  # giây nghỉ giữa các cảnh
VOICES = {"vi": "vi-VN-HoaiMyNeural", "en": "en-US-AriaNeural"}
KOKORO_VOICE = "af_heart"  # chỉ tiếng Anh, chạy offline (dự phòng khi Edge TTS lỗi)

ENV = dict(os.environ, DO_NOT_TRACK="1", HYPERFRAMES_NO_TELEMETRY="1")
ENV["HYPERFRAMES_PYTHON"] = sys.executable


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return (s[:40] or "video") + "-" + time.strftime("%m%d")


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 900) -> subprocess.CompletedProcess:
    exe = shutil.which(cmd[0])
    if exe:
        cmd = [exe] + cmd[1:]
    return subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


def ffprobe_duration(path: Path) -> float:
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
    return float(r.stdout.strip())


# ---------------------------------------------------------------- stage 1: script
PROMPT = """Bạn là biên kịch video ngắn dọc (YouTube Shorts/TikTok) {lang_name}. Chủ đề: "{topic}".
Viết kịch bản {n} cảnh, tổng khoảng 30-45 giây đọc. Chỉ trả về MỘT đối tượng JSON, không giải thích, không markdown.

Quy tắc:
- Cảnh 1 là câu móc (hook) gây tò mò. Cảnh cuối chốt ý, không kêu gọi like/follow kiểu sáo rỗng.
- Mỗi cảnh "text" 1-2 câu, tối đa 20 từ, ngôn ngữ tự nhiên khi đọc to.
- Chỉ nêu sự thật bạn chắc chắn. Không bịa số liệu, tên, trích dẫn. Không biết thì nói chung hơn.
- "big": chữ lớn hiển thị trên hình, tối đa 4 từ.
- "highlight": các từ/cụm làm nổi bật, PHẢI xuất hiện nguyên văn trong "text".
- "svg": (tùy chọn) NỘI DUNG bên trong thẻ <svg viewBox="0 0 640 360"> minh họa ý của cảnh bằng hình học
  đơn giản (rect, circle, path, line, g). Chỉ dùng màu #ffb703, #8ea2d9, #ffffff, #5b6fb5. KHÔNG dùng <text>,
  <script>, <image>, font, filter. Không có thì bỏ trường này.
- "flow_prompt": (tùy chọn, tối đa 1 cảnh) mô tả clip cần dựng bằng Google Flow, CHỈ khi cảnh đó thật sự cần
  hình ảnh thật mà đồ họa không làm được. Mặc định bỏ.
{flow_rule}
- Nội dung phải cân bằng, nhân văn, không bêu xấu hay khuôn mẫu hóa bất kỳ nhóm người nào.

Định dạng:
{{"title": "...", "description": "...", "hashtags": ["#..."],
  "scenes": [{{"text": "...", "big": "...", "highlight": ["..."], "svg": "...", "flow_prompt": "..."}}]}}"""


IMAGE_RULE = """- BẮT BUỘC: thêm trường "style" ở cấp ngoài (tiếng Anh): phong cách hình minh họa thống nhất + mô tả NGẮN các nhân vật
  hư cấu lặp lại (tuổi, tóc, trang phục) để ảnh các cảnh nhất quán. Mỗi cảnh (trừ cảnh có flow_prompt) có
  "image_prompt" (tiếng Anh, 9:16): bối cảnh + hành động của nhân vật, KHÔNG chữ trong hình, không người thật,
  không mô tả khuôn mặt giống ai. Ảnh phải thể hiện đúng ý của cảnh."""

FLOW_RULE = """- BẮT BUỘC: cảnh 1 (hook) có "flow_prompt" bằng TIẾNG ANH để dựng clip 8 giây dọc 9:16 trong Google Flow:
  một cảnh điện ảnh mô tả bối cảnh, ánh sáng, chuyển động camera. KHÔNG có chữ/phụ đề trong hình, KHÔNG có người
  thật hay nhân vật có thật, chỉ người hư cấu chung chung (nhìn từ phía sau hoặc xa), không có lời thoại."""


def extract_json(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Không thấy JSON trong phản hồi")
    return json.loads(text[start : end + 1])


def validate_script(d: dict) -> dict:
    scenes = d.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("script thiếu 'scenes'")
    for i, s in enumerate(scenes):
        if not str(s.get("text", "")).strip():
            raise ValueError(f"cảnh {i + 1} thiếu text")
        s["text"] = str(s["text"]).strip()
        s["big"] = str(s.get("big") or "").strip()
        s["highlight"] = [h for h in s.get("highlight", []) if h and h in s["text"]]
    d.setdefault("title", "Video")
    d.setdefault("description", "")
    d.setdefault("hashtags", [])
    return d


def stage_script(job: Path, args) -> None:
    out = job / "script.json"
    if args.script:
        data = json.loads(Path(args.script).read_text(encoding="utf-8"))
    else:
        lang_name = {"vi": "tiếng Việt", "en": "tiếng Anh"}[args.lang]
        flow_rule = (FLOW_RULE if args.flow else "") + ("\n" + IMAGE_RULE if args.images else "")
        prompt = PROMPT.format(lang_name=lang_name, topic=args.topic, n=args.scenes, flow_rule=flow_rule)
        cat = T.get(args.category)
        if cat:
            prompt += (f"\n\nVideo thuộc kênh chủ đề \"{cat['name']}\"."
                       + (f" Định hướng kênh: {cat['desc']}" if cat.get("desc") else "")
                       + " Giữ đúng ngách, khán giả và giọng điệu của kênh.")
        log("Gọi Claude Code (subscription) viết kịch bản...")
        last = ""
        for attempt in range(1, 3):
            r = run(["claude", "-p", prompt, "--no-session-persistence", "--max-turns", "1"], cwd=job, timeout=300)
            last = r.stdout
            try:
                data = extract_json(r.stdout)
                break
            except Exception as e:  # noqa: BLE001
                log(f"  lần {attempt}: không đọc được JSON ({e}); stderr={r.stderr[:200]!r}")
        else:
            (job / "script.raw.txt").write_text(last, encoding="utf-8")
            raise SystemExit("Claude không trả JSON hợp lệ (xem script.raw.txt). Có thể dùng --script tự viết.")
    data = validate_script(data)
    data["lang"] = args.lang
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Script: {len(data['scenes'])} cảnh -> {out.name}")


# ---------------------------------------------------------------- stage 2: tts
async def _edge_save(text: str, voice: str, path: Path, rate: str) -> None:
    import edge_tts

    await edge_tts.Communicate(text, voice, rate=rate).save(str(path))


VOICES_DIR = Path(__file__).resolve().parent / "voices"
PIPER_DEFAULT = "vi_VN-vais1000-medium"
PIPER_PACE = 1.45  # Piper mặc định đọc nhanh hơn Edge ~27%: kéo dài để phụ đề kịp đọc


class EdgeFailed(RuntimeError):
    pass


def edge_scene(text: str, voice: str, rate: str, path: Path, attempts: int) -> None:
    """Edge TTS có thử lại, chờ tăng dần. Hết lượt -> EdgeFailed."""
    err = None
    for attempt in range(1, attempts + 1):
        try:
            if path.exists():
                path.unlink()
            asyncio.run(_edge_save(text, voice, path, rate))
            if path.exists() and path.stat().st_size > 1000:
                return
        except Exception as e:  # noqa: BLE001
            err = e
        log(f"  Edge TTS lần {attempt} lỗi: {str(err)[:80]}")
        if attempt < attempts:
            time.sleep(min(5 * attempt, 30))
    raise EdgeFailed(str(err))


def rate_to_length_scale(rate: str) -> float:
    """'+10%' (Edge) -> length_scale của Piper (nhỏ hơn = nhanh hơn)."""
    m = re.match(r"([+-]?\d+)%", rate or "+0%")
    pct = int(m.group(1)) if m else 0
    return round(PIPER_PACE / (1 + pct / 100), 3)


_PIPER = {}


def piper_scene(text: str, voice_name: str, rate: str, path: Path) -> None:
    """Giọng Piper offline (voices/<tên>.onnx) -> mp3."""
    import wave
    from piper_tts import PiperVoice, SynthesisConfig

    model = VOICES_DIR / f"{voice_name}.onnx"
    if not model.exists():
        raise SystemExit(f"Thiếu giọng Piper {model}. Xem README (mục Giọng đọc).")
    if voice_name not in _PIPER:
        _PIPER[voice_name] = PiperVoice.load(str(model))
    wav = path.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        _PIPER[voice_name].synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=rate_to_length_scale(rate)))
    r = run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-ar", "24000", "-b:a", "64k", str(path)])
    wav.unlink(missing_ok=True)
    if r.returncode or not path.exists():
        raise SystemExit(f"ffmpeg đổi wav->mp3 lỗi: {r.stderr[:200]}")


def kokoro_scene(text: str, path: Path) -> None:
    wav = path.with_suffix(".wav")
    r = run(["npx", "--yes", f"hyperframes@{HF_VERSION}", "tts", text, "--voice", KOKORO_VOICE,
             "--output", str(wav), "--json"], timeout=300)
    if not wav.exists():
        raise SystemExit(f"Kokoro lỗi: {r.stdout[:150]}")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), str(path)])
    wav.unlink(missing_ok=True)


VIENEU_DEFAULT = "Thiện Minh"
VIENEU_PY = Path(__file__).resolve().parent / "venv-vieneu" / "Scripts" / "python.exe"


def atempo_from_rate(rate: str) -> float:
    m = re.match(r"([+-]?\d+)%", rate or "+0%")
    return round(1 + (int(m.group(1)) if m else 0) / 100, 3)


def vieneu_all(texts: list[str], voice: str, rate: str, audio: Path) -> None:
    """Đọc mọi cảnh bằng VieNeu-TTS (venv-vieneu, nạp mô hình 1 lần) -> sN.mp3."""
    if not VIENEU_PY.exists():
        raise SystemExit(f"Chưa cài VieNeu ({VIENEU_PY}). Xem README (mục Giọng đọc).")
    batch = {"voice": voice, "items": [{"text": t, "out": str(audio / f"s{i}.wav")} for i, t in enumerate(texts)]}
    bf = audio / "vieneu-batch.json"
    bf.write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([str(VIENEU_PY), "-I", "-X", "utf8", str(Path(__file__).resolve().parent / "vieneu_tts.py"), str(bf)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                       env={**os.environ, "HF_HUB_DISABLE_TELEMETRY": "1"})
    bf.unlink(missing_ok=True)
    if r.returncode:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-4:])
        raise SystemExit(f"VieNeu lỗi:\n{tail}")
    tempo = atempo_from_rate(rate)
    for i in range(len(texts)):
        wav, mp3 = audio / f"s{i}.wav", audio / f"s{i}.mp3"
        af = ["-af", f"atempo={tempo}"] if tempo != 1 else []
        rr = run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), *af, "-ar", "24000", "-b:a", "96k", str(mp3)])
        wav.unlink(missing_ok=True)
        if rr.returncode or not mp3.exists():
            raise SystemExit(f"ffmpeg đổi wav->mp3 lỗi: {rr.stderr[:200]}")
        log(f"  cảnh {i + 1}: vieneu ({voice})")


def stage_tts(job: Path, args) -> None:
    """Cả video dùng MỘT giọng.
    --tts vieneu (mặc định, tiếng Việt): VieNeu offline, ổn định.  --tts edge: chỉ Edge (cần mạng).
    --tts auto: Edge trước, Edge hỏng thì đọc lại TOÀN BỘ bằng giọng offline (VieNeu / Kokoro cho tiếng Anh).
    --tts piper: Piper offline (chất lượng thấp, chỉ để dự phòng cuối)."""
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    lang = script.get("lang", args.lang)
    audio = job / "audio"
    audio.mkdir(exist_ok=True)
    texts = [sc["text"] for sc in script["scenes"]]
    eng_file = audio / "engine.txt"
    prev = eng_file.read_text(encoding="utf-8").strip() if eng_file.exists() else ""

    edge_id = f"edge:{args.voice or VOICES[lang]}"
    offline_id = f"vieneu:{args.vieneu_voice}" if lang == "vi" else "kokoro"
    mode = args.tts
    if lang != "vi" and mode in ("vieneu", "piper"):
        mode = "auto" if mode == "vieneu" else mode
    if mode == "piper":
        targets = [f"piper:{args.piper_voice}" if lang == "vi" else "kokoro"]
    elif mode == "vieneu":
        targets = [offline_id]
    elif mode == "edge":
        targets = [edge_id]
    else:  # auto
        targets = [edge_id, offline_id]

    def missing(i):
        p = audio / f"s{i}.mp3"
        return not p.exists() or p.stat().st_size < 1000

    if prev not in targets:  # đổi giọng/engine: đọc lại hết
        for f in audio.glob("s*.mp3"):
            f.unlink()
        prev = ""
    if prev and not any(missing(i) for i in range(len(texts))):
        engine = prev
        log(f"  dùng lại giọng đã có ({engine})")
    else:
        engine = ""
        for tid in ([prev] if prev else []) + [t for t in targets if t != prev]:
            kind = tid.split(":", 1)[0]
            try:
                if kind == "edge":
                    for i, t in enumerate(texts):
                        if missing(i):
                            edge_scene(t, tid.split(":", 1)[1], args.rate, audio / f"s{i}.mp3",
                                       attempts=8 if mode == "edge" else 4)
                            log(f"  cảnh {i + 1}: edge")
                elif kind == "vieneu":
                    vieneu_all(texts, tid.split(":", 1)[1], args.rate, audio)
                elif kind == "piper":
                    for i, t in enumerate(texts):
                        piper_scene(t, tid.split(":", 1)[1], args.rate, audio / f"s{i}.mp3")
                        log(f"  cảnh {i + 1}: piper")
                else:
                    for i, t in enumerate(texts):
                        kokoro_scene(t, audio / f"s{i}.mp3")
                        log(f"  cảnh {i + 1}: kokoro")
                engine = tid
                break
            except EdgeFailed:
                if tid == targets[-1]:
                    raise SystemExit("Edge TTS không phản hồi. Thử lại sau, hoặc chọn giọng VieNeu (--tts vieneu).")
                log(f"  Edge TTS không ổn định -> đọc lại cả video bằng {targets[-1]}")
                for f in audio.glob("s*.mp3"):
                    f.unlink()
    eng_file.write_text(engine, encoding="utf-8")

    timings, t = [], 0.0
    for i in range(len(texts)):
        d = ffprobe_duration(audio / f"s{i}.mp3")
        timings.append({"start": round(t, 3), "dur": round(d, 3)})
        t += d + GAP
    total = round(t - GAP + 0.4, 3)
    # ghép toàn bộ audio với độ trễ đúng nhịp từng cảnh
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for i in range(len(timings)):
        cmd += ["-i", str(audio / f"s{i}.mp3")]
    delays = ";".join(f"[{i}]adelay={int(tm['start'] * 1000)}|{int(tm['start'] * 1000)}[a{i}]"
                      for i, tm in enumerate(timings))
    mix = "".join(f"[a{i}]" for i in range(len(timings)))
    cmd += ["-filter_complex", f"{delays};{mix}amix=inputs={len(timings)}:normalize=0[o]", "-map", "[o]",
            str(job / "narration.mp3")]
    r = run(cmd)
    if r.returncode:
        raise SystemExit(f"ffmpeg ghép audio lỗi: {r.stderr[:300]}")
    (job / "timing.json").write_text(json.dumps({"scenes": timings, "total": total, "voice": engine}, indent=2),
                                     encoding="utf-8")
    log(f"TTS xong ({engine}): tổng {total:.1f}s")


# ---------------------------------------------------------------- stage 2b: media (Google Flow)
def stage_media(job: Path, args) -> None:
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    style = script.get("style", "")
    todo = []
    for i, sc in enumerate(script["scenes"], 1):
        vid = job / "flow" / f"scene-{i}.mp4"
        has_img = any((job / "img" / f"scene-{i}{e}").exists() for e in (".jpg", ".png", ".webp"))
        if args.flow and sc.get("flow_prompt") and not vid.exists():
            todo.append(("video", i, sc["flow_prompt"], vid))
        elif sc.get("image_prompt") and not has_img and not vid.exists():
            todo.append(("image", i, f"{style} {sc['image_prompt']}".strip(), job / "img" / f"scene-{i}.jpg"))
    if not todo:
        log("Không có ảnh/video nào cần tạo")
        return
    if args.no_flow:
        log(f"--no-flow: bỏ qua {len(todo)} mục Flow, cảnh đó dùng hình vẽ")
        return
    from flow_client import FlowSession, FlowError, FlowNeedsUser, FlowBudgetError

    failed = []
    with FlowSession(headless=args.headless, max_credits_per_item=args.max_credits) as fs:
        fs.new_project()
        for kind, i, prompt, out in todo:
            try:
                (fs.make_video if kind == "video" else fs.make_image)(prompt, out)
            except FlowNeedsUser:
                raise
            except (FlowError, FlowBudgetError, Exception) as e:  # noqa: BLE001
                log(f"  cảnh {i} ({kind}) lỗi: {str(e).splitlines()[0]}")
                failed.append(i)
                try:
                    fs.back_to_project()  # để cảnh sau không hỏng theo
                except Exception as e2:  # noqa: BLE001
                    log(f"  không quay lại được dự án: {str(e2).splitlines()[0]}")
        log(f"Flow: dùng khoảng {fs.spent} credit")
    if failed:
        log(f"Các cảnh {failed} không có media Flow, sẽ dùng hình vẽ thay thế")


# ---------------------------------------------------------------- stage 3: compose
def sanitize_svg(inner: str) -> str:
    inner = re.sub(r"<\s*(script|foreignObject|image|style|text|filter)\b.*?(</\s*\1\s*>|/>)", "", inner,
                   flags=re.I | re.S)
    inner = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*')", "", inner, flags=re.I)
    inner = re.sub(r"(href|xlink:href)\s*=\s*(\"[^\"]*\"|'[^']*')", "", inner, flags=re.I)
    return inner[:6000]


def default_art(i: int) -> str:
    return (f'<circle cx="320" cy="180" r="130" fill="none" stroke="#8ea2d9" stroke-width="10" opacity=".5"/>'
            f'<circle cx="320" cy="180" r="84" fill="none" stroke="#ffb703" stroke-width="14"/>'
            f'<circle cx="320" cy="180" r="30" fill="#ffb703"/>')


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_caption(text: str, highlight: list[str], cid: str) -> tuple[str, list[str]]:
    marked = []
    for m in re.finditer(r"\S+", text):
        w = m.group(0)
        hl = any(w.strip(".,!?;:\"'()").lower() in h.lower().split() or w.lower() in h.lower() for h in highlight)
        marked.append((w, hl))
    spans = [f'<span class="w{" hl" if hl else ""}" id="{cid}w{k}">{esc(w)}</span>' for k, (w, hl) in enumerate(marked)]
    return " ".join(spans), [w for w, _ in marked]


BRAND_FILE = Path(__file__).resolve().parent / "brand.json"


def load_brand(args) -> dict:
    """brand.json: {"channel": "Tên kênh", "logo": "đường/dẫn/logo.png"}; --channel/--logo ghi đè."""
    b = {"channel": "", "logo": ""}
    if BRAND_FILE.exists():
        b.update(json.loads(BRAND_FILE.read_text(encoding="utf-8")))
    cat = T.get(getattr(args, "category", None))
    if cat:  # chủ đề chính có tên kênh/logo riêng thì dùng của chủ đề
        if cat.get("channel"):
            b["channel"] = cat["channel"]
        if cat.get("logo"):
            b["logo"] = cat["logo"]
    if getattr(args, "channel", None):
        b["channel"] = args.channel
    if getattr(args, "logo", None):
        b["logo"] = args.logo
    if b["logo"] and not Path(b["logo"]).exists():
        log(f"Không thấy logo {b['logo']}, dùng chữ cái đầu tên kênh")
        b["logo"] = ""
    return b


def stage_compose(job: Path, args) -> None:
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    timing = json.loads((job / "timing.json").read_text(encoding="utf-8"))
    proj = job / "project"
    if proj.exists():  # Windows/Docker đôi khi giữ thư mục gốc: xóa nội dung, bỏ qua lỗi
        shutil.rmtree(proj, ignore_errors=True)
    shutil.copytree(SKELETON, proj, dirs_exist_ok=True)
    (proj / "assets" / "flow").mkdir(parents=True, exist_ok=True)
    shutil.copy(job / "narration.mp3", proj / "assets" / "narration.mp3")
    for f in (job / "flow").glob("*.mp4") if (job / "flow").exists() else []:
        shutil.copy(f, proj / "assets" / "flow" / f.name)
    (proj / "assets" / "img").mkdir(parents=True, exist_ok=True)
    for f in (job / "img").glob("scene-*.*") if (job / "img").exists() else []:
        shutil.copy(f, proj / "assets" / "img" / f.name)

    import compose as C

    flow_list = []
    brand = load_brand(args)
    if brand["channel"] or brand["logo"]:
        # Logo kênh ở góc dưới-phải (đúng chỗ dấu ✦ của Flow). Nền tròn đặc để logo PNG trong suốt vẫn rõ.
        if brand["logo"]:
            src = Path(brand["logo"])
            (proj / "assets" / "brand").mkdir(parents=True, exist_ok=True)
            shutil.copy(src, proj / "assets" / "brand" / f"logo{src.suffix.lower()}")
            inner = f'<img src="assets/brand/logo{src.suffix.lower()}" alt="" />'
        else:
            inner = esc(brand["channel"].strip()[0].upper())
        brand["html"] = (f'<div id="brand" class="clip{"" if brand["logo"] else " mono"}" data-start="0" '
                         f'data-duration="__TOTAL__" data-track-index="6" data-layout-allow-safe-zone="true">{inner}</div>')

    def art_for(i, sc):
        tm = timing["scenes"][i]
        flow_file = proj / "assets" / "flow" / f"scene-{i + 1}.mp4"
        img_file = next((q for e in (".png", ".jpg", ".jpeg", ".webp")
                         if (q := proj / "assets" / "img" / f"scene-{i + 1}{e}").exists()), None)
        if sc.get("image_prompt") and not img_file and not flow_file.exists():
            flow_list.append(f"- Cảnh {i + 1} -> ảnh `img/scene-{i + 1}.png` (9:16): {script.get('style', '')} {sc['image_prompt']}".strip())
        if sc.get("flow_prompt") and not flow_file.exists():
            flow_list.append(f"- Cảnh {i + 1} -> lưu thành `scene-{i + 1}.mp4` (9:16, ~{tm['dur']:.0f}s): {sc['flow_prompt']}")
        if flow_file.exists():
            return "video", f"assets/flow/scene-{i + 1}.mp4", ""
        if img_file:
            return "img", f"assets/img/{img_file.name}", ""
        return "svg", "", sanitize_svg(sc["svg"]) if sc.get("svg") else default_art(i)

    index = C.build(job, proj, script, timing, args, brand, art_for, log)
    (proj / "index.html").write_text(index, encoding="utf-8")
    if flow_list:
        (job / "flow-prompts.md").write_text(
            "# Clip cần dựng bằng Google Flow (tùy chọn, tốn credit)\n"
            "Tạo clip trong Flow, tải về, đặt vào `flow/` của job rồi chạy lại `--from-stage compose`.\n\n"
            + "\n".join(flow_list) + "\n", encoding="utf-8")
        log(f"Có {len(flow_list)} cảnh gợi ý dùng Flow -> flow-prompts.md (không bắt buộc)")
    log("Đã dựng project HyperFrames")


# ---------------------------------------------------------------- stage 4/5: check + render
def hf(args_list: list[str], cwd: Path, timeout: int = 900) -> subprocess.CompletedProcess:
    return run(["npx", "--yes", f"hyperframes@{HF_VERSION}"] + args_list, cwd=cwd, timeout=timeout)


def stage_check(job: Path, args) -> None:
    r = hf(["check"], job / "project", timeout=300)
    out = r.stdout + r.stderr
    (job / "check.log").write_text(out, encoding="utf-8")
    if "Check passed" not in out:
        errs = [l for l in out.splitlines() if "✗" in l]
        log("check CHƯA đạt:\n  " + "\n  ".join(errs[:6]) + "\n  (chi tiết: check.log)")
        if args.strict:
            raise SystemExit(1)
    else:
        warns = len([l for l in out.splitlines() if "⚠" in l and "timeline_track_too_dense" not in l])
        log(f"check đạt ({warns} cảnh báo)")


def stage_render(job: Path, args) -> None:
    proj = job / "project"
    (proj / "out").mkdir(exist_ok=True)
    mode = [] if args.no_docker else ["--docker"]
    log("Render" + (" bằng Docker..." if mode else " local..."))
    r = hf(["render"] + mode + ["--output", "out/final.mp4"], proj, timeout=1500)
    final = proj / "out" / "final.mp4"
    if not final.exists():
        (job / "render.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        raise SystemExit("Render lỗi, xem render.log")
    dest = job / f"{job.name}.mp4"
    shutil.copy(final, dest)
    log(f"MP4: {dest} ({dest.stat().st_size / 1024:.0f} KB, {ffprobe_duration(dest):.1f}s)")


def stage_meta(job: Path, args) -> None:
    s = json.loads((job / "script.json").read_text(encoding="utf-8"))
    used_flow = any((job / d).exists() and any((job / d).iterdir()) for d in ("img", "flow"))
    parts = "kịch bản, giọng đọc tổng hợp" + (", hình ảnh/video tạo bằng Google Flow" if used_flow else "")
    meta = {
        "title": s["title"],
        "description": s["description"] + f"\n\nNội dung có sử dụng AI hỗ trợ ({parts}).",
        "ai_disclosure": ("Khi đăng: YouTube bật 'Altered or synthetic content'; TikTok bật nhãn 'AI-generated content'."
                          if used_flow else ""),
        "hashtags": s["hashtags"],
        "status": "CHỜ DUYỆT - chưa đăng",
        "video": f"{job.name}.mp4",
    }
    old = json.loads((job / "meta.json").read_text(encoding="utf-8")) if (job / "meta.json").exists() else {}
    if old.get("youtube"):  # đã đăng: không làm mất link/trạng thái
        meta["youtube"], meta["status"] = old["youtube"], old.get("status", meta["status"])
    cat = T.get(T.job_category(job))
    if cat:
        meta["category"] = {"id": cat["id"], "name": cat["name"]}
    (job / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log("Metadata -> meta.json (chưa đăng; hãy xem video và duyệt thủ công)")


def stage_publish(job: Path, args) -> None:
    """Tùy chọn: đăng YouTube (API chính thức). Mặc định riêng tư; lỗi đăng không làm hỏng video đã dựng."""
    if not args.upload:
        log("Không đăng (bật bằng --upload youtube)")
        return
    if "youtube" in args.upload:
        chk = job / "check.log"
        if chk.exists() and "✗" in chk.read_text(encoding="utf-8", errors="replace"):
            log("BỎ QUA ĐĂNG YOUTUBE: bước kiểm tra còn lỗi (xem check.log). Sửa rồi đăng lại từ Thư viện.")
            return
        import youtube_upload as Y

        try:
            Y.upload(job.name, args.privacy, args.publish_at, args.yt_category)
        except Y.NeedSetup as e:
            log(f"CHƯA ĐĂNG YOUTUBE: {e}")
        except SystemExit as e:
            log(f"ĐĂNG YOUTUBE LỖI: {e}")


FUNCS = {"script": stage_script, "tts": stage_tts, "media": stage_media, "compose": stage_compose, "check": stage_check,
         "render": stage_render, "meta": stage_meta, "publish": stage_publish}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("topic", nargs="?", help="chủ đề video")
    ap.add_argument("--slug")
    ap.add_argument("--lang", choices=["vi", "en"], default="vi")
    ap.add_argument("--voice", help="giọng Edge TTS")
    ap.add_argument("--tts", choices=["vieneu", "auto", "edge", "piper"], default="vieneu",
                    help="vieneu: offline, ổn định (mặc định, tiếng Anh tự dùng auto); edge: chỉ Edge; "
                         "auto: Edge, lỗi thì cả video dùng giọng offline; piper: Piper offline")
    ap.add_argument("--vieneu-voice", default=VIENEU_DEFAULT, help="giọng VieNeu, ví dụ \"Thiện Minh\", \"Trúc Ly\"")
    ap.add_argument("--piper-voice", default=PIPER_DEFAULT, help="tên file giọng trong voices/ (không có .onnx)")
    ap.add_argument("--rate", default="+0%", help='tốc độ đọc Edge TTS, ví dụ "+10%%"')
    ap.add_argument("--scenes", type=int, default=5)
    ap.add_argument("--no-images", dest="images", action="store_false", help="không tạo ảnh nhân vật bằng Flow")
    ap.add_argument("--no-flow", action="store_true", help="bỏ qua hẳn bước Flow (chỉ đồ họa code)")
    ap.add_argument("--max-credits", type=int, default=30, help="tối đa credit Flow cho MỖI ảnh/video (mặc định 30)")
    ap.add_argument("--headless", action="store_true", help="chạy Chrome của Flow ẩn")
    ap.add_argument("--flow", action="store_true", help="thêm 1 clip video Flow cho cảnh hook (tốn credit)")
    ap.add_argument("--script", help="file script.json tự viết (bỏ qua bước Claude)")
    ap.add_argument("--from-stage", choices=STAGES, default="script")
    ap.add_argument("--only-stage", choices=STAGES)
    ap.add_argument("--no-docker", action="store_true")
    ap.add_argument("--strict", action="store_true", help="dừng nếu check không đạt")
    ap.add_argument("--style", choices=["karaoke", "pill", "bold", "minimal"], default="karaoke",
                    help="phong cách phụ đề")
    ap.add_argument("--transition", choices=["mix", "fade", "push", "zoom", "flash", "leak", "slide"], default="mix",
                    help="chuyển cảnh (mix: luân phiên)")
    ap.add_argument("--category", help="id chủ đề chính (topics.py list); video chỉ đăng lên kênh của chủ đề này")
    ap.add_argument("--upload", choices=["youtube"], action="append",
                    help="tự đăng sau khi xong (YouTube, API chính thức; cần youtube_upload.py auth một lần)")
    ap.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private",
                    help="chế độ khi đăng YouTube (mặc định riêng tư để duyệt)")
    ap.add_argument("--publish-at", help="hẹn giờ công khai YouTube, vd 2026-12-25T19:00:00+07:00")
    ap.add_argument("--yt-category", default="education", help="danh mục YouTube")
    ap.add_argument("--channel", help="tên kênh (logo chữ cái góc dưới-phải; mặc định đọc brand.json)")
    ap.add_argument("--logo", help="file logo kênh (png/jpg/webp, nên vuông)")
    args = ap.parse_args()

    if not args.slug:
        if not args.topic:
            ap.error("cần chủ đề hoặc --slug")
        args.slug = slugify(args.topic)
    job = JOBS / args.slug
    job.mkdir(parents=True, exist_ok=True)
    if args.from_stage != "script" and not (job / "script.json").exists() and not args.script:
        raise SystemExit(f"Chưa có {job / 'script.json'}")
    if args.from_stage == "script" and not (args.topic or args.script) and (job / "script.json").exists():
        args.from_stage = "tts"  # chạy lại job có sẵn script

    stages = [args.only_stage] if args.only_stage else STAGES[STAGES.index(args.from_stage):]
    if args.script and "script" not in stages:
        stages = ["script"] + stages
    if args.category:
        T.require(args.category)
        cur = T.job_category(job)
        if cur and cur != args.category:
            raise SystemExit(f"Video này thuộc chủ đề '{cur}', không chạy với chủ đề '{args.category}'")
        T.set_job_category(job, args.category)
    else:
        args.category = T.job_category(job)
    cat = T.get(args.category)
    log(f"Job: {job}" + (f"  |  chủ đề chính: {cat['name']}" if cat else "  |  chưa gắn chủ đề chính"))
    for st in stages:
        log(f"== {st}")
        FUNCS[st](job, args)
    log("XONG")


if __name__ == "__main__":
    main()
