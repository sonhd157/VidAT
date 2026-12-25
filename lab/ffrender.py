"""Render nhanh cho video 3D cắt lớp: ghép các cảnh đã dựng bằng ffmpeg + NVENC, không cần HyperFrames/Docker.

Loại video này không in chữ trên hình: chỉ có clip từng cảnh (chồng mờ XFADE), logo, nhãn AI và âm thanh.
Logo và nhãn do Chrome vẽ một lần từ đúng CSS của project (ảnh PNG trong suốt), ffmpeg đè lên.
Tắt, dùng lại HyperFrames: VIDAT_FFMPEG_RENDER=0.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FPS = 30
XFADE = 0.45


def usable(proj: Path, n: int) -> bool:
    """Đủ clip cho mọi cảnh và có index.html (lấy kiểu dáng logo, nhãn AI)."""
    return (os.environ.get("VIDAT_FFMPEG_RENDER") != "0" and (proj / "index.html").exists()
            and all((proj / "assets" / "flow" / f"scene-{i + 1}.mp4").exists() for i in range(n)))


def overlay_png(proj: Path, w: int, h: int) -> Path:
    from playwright.sync_api import sync_playwright

    html = (proj / "index.html").read_text(encoding="utf-8")
    links = "".join(re.findall(r"<link [^>]*>", html))
    style = re.search(r"<style>.*?</style>", html, re.S).group(0)
    cls = re.search(r'id="root" class="([^"]*)"', html)
    parts = [m.group(0) for i in ("brand", "ailabel") if (m := re.search(rf'<div id="{i}"[^>]*>.*?</div>', html, re.S))]
    page_file, out = proj / "overlay.html", proj / "overlay.png"
    page_file.write_text(
        f'<!doctype html><html><head><meta charset="utf-8">{links}{style}<style>html,body,#root{{background:transparent!important}}</style>'
        f'</head><body><div id="root" class="{cls.group(1) if cls else ""}">{"".join(parts)}</div></body></html>', encoding="utf-8")
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome")
        except Exception:  # noqa: BLE001
            b = p.chromium.launch()
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.goto(page_file.resolve().as_uri())
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(out), omit_background=True)
        b.close()
    page_file.unlink(missing_ok=True)
    return out


def _encoder() -> list[str]:
    """NVENC nếu driver đủ mới, không thì x264 (mã hóa không phải chỗ chậm, x264 cho hình đẹp nhất)."""
    test = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=640x360:d=0.2", "-c:v", "h264_nvenc",
                           "-f", "null", "-"], capture_output=True)
    if test.returncode == 0:
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "22", "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", "faster", "-crf", "20"]


def render(job: Path, proj: Path, out: Path, log=print, progress=lambda f, d: None) -> Path:
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    timing = json.loads((job / "timing.json").read_text(encoding="utf-8"))
    w, h = (1920, 1080) if script.get("format") == "long" else (1080, 1920)
    total = timing["total"]
    starts = [round(t["start"] * FPS) for t in timing["scenes"]]
    starts[0] = 0
    ends = starts[1:] + [round(total * FPS)]
    n = len(starts)
    clips = [proj / "assets" / "flow" / f"scene-{i + 1}.mp4" for i in range(n)]
    png = overlay_png(proj, w, h)
    enc = _encoder()
    tmp = out.parent / "ffparts"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    fit = f"fps={FPS},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,tpad=stop_mode=clone:stop_duration=2"
    done = [0]

    def segment(i: int) -> Path:
        frames = ends[i] - starts[i]
        part = tmp / f"s{i:03d}.mp4"
        inputs = ["-i", str(clips[i]), "-i", str(png)]
        chain = f"[0:v]{fit},trim=end_frame={frames},setpts=PTS-STARTPTS[cur];"
        if i:  # cảnh trước còn hiện mờ dần trên đầu cảnh này
            off, k = starts[i] - starts[i - 1], min(frames, round(XFADE * FPS))
            inputs += ["-ss", f"{off / FPS:.4f}", "-i", str(clips[i - 1])]  # nhảy thẳng tới đoạn cần chồng
            chain += (f"[2:v]{fit},trim=end_frame={k},setpts=PTS-STARTPTS,format=yuva420p,"
                      f"fade=t=out:st=0:d={k / FPS:.4f}:alpha=1[prev];[cur][prev]overlay=eof_action=pass[mix];")
        else:
            chain += "[cur]null[mix];"
        chain += "[mix][1:v]overlay=format=auto,format=yuv420p[v]"
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", chain, "-map", "[v]",
                            "-frames:v", str(frames), "-r", str(FPS), *enc, "-g", str(FPS * 2), "-video_track_timescale", "15360",
                            str(part)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
        if r.returncode != 0:
            raise RuntimeError(f"ghép cảnh {i + 1} lỗi: {r.stderr[-300:]}")
        done[0] += 1
        progress(done[0] / n, f"ghép cảnh {done[0]}/{n}")
        return part

    log(f"  ghép {n} cảnh bằng ffmpeg ({enc[1]})")
    with ThreadPoolExecutor(max_workers=3) as ex:
        parts = list(ex.map(segment, range(n)))
    lst = tmp / "parts.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-i",
                        str(proj / "assets" / "narration.mp3"), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "192k", "-af", "apad", "-shortest", "-movflags", "+faststart", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
    if r.returncode != 0:
        raise RuntimeError(f"ghép video lỗi: {r.stderr[-300:]}")
    shutil.rmtree(tmp, ignore_errors=True)
    return out
