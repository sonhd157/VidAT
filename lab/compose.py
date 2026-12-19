"""Dựng index.html HyperFrames cho video dọc 9:16: nền ảnh/clip toàn khung, phụ đề theo cụm từ ở vùng dưới,
tiêu đề cảnh ở trên, nhiều phong cách phụ đề, chuyển cảnh và chuyển động máy quay.

Tham khảo registry HyperFrames: caption-pill-karaoke, caption-highlight, caption-kinetic-slam,
organic-light-leak-overlay, transitions-push/scale/light (viết lại gọn trong một timeline GSAP).

Thời điểm từng từ: dò khoảng lặng của từng cảnh (ffmpeg silencedetect) rồi khớp các cụm câu (tách theo dấu
câu) vào các đoạn có tiếng; trong mỗi cụm chia theo độ dài từ. Không cần ASR.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

W, H = 1080, 1920
XFADE = 0.45  # giây chồng hình khi chuyển cảnh

# ---------------------------------------------------------------- phong cách
STYLES = {
    # name: (số từ tối đa mỗi cụm, mô tả)
    "karaoke": (4, "Chữ trắng viền đen, từ đang đọc đổi màu nhấn và nảy lên (kiểu CapCut)"),
    "pill": (5, "Hộp bo tròn nền tối, từ đang đọc có nền màu nhấn (kiểu TikTok highlight)"),
    "bold": (2, "1-2 từ cỡ lớn đập vào luân phiên trái/phải (kinetic slam)"),
    "minimal": (6, "Chữ thanh, hiện dần từng từ, gạch chân từ đang đọc (lower-third tinh gọn)"),
}
TRANSITIONS = ["fade", "push", "zoom", "flash", "leak", "slide"]
MOVES = ["zoom-in", "pan-left", "zoom-out", "pan-up", "pan-right", "zoom-in"]
PUNCT = re.compile(r"[,.;:!?…]+[\"')\]]*$")


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---------------------------------------------------------------- căn thời gian
def speech_segments(audio: Path, dur: float) -> list[tuple[float, float]]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(audio), "-af", "silencedetect=noise=-36dB:d=0.12",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    sil, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: ([\d.]+)", line)
        if m:
            start = float(m.group(1))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            sil.append((start, float(m.group(1))))
            start = None
    if start is not None:
        sil.append((start, dur))
    segs, t = [], 0.0
    for a, b in sil:
        if a - t > 0.05:
            segs.append((t, a))
        t = b
    if dur - t > 0.05:
        segs.append((t, dur))
    return segs or [(0.0, dur)]


def word_times(words: list[str], audio: Path, dur: float) -> list[tuple[float, float]]:
    """(start, end) từng từ, tính từ đầu cảnh."""
    segs = speech_segments(audio, dur)
    phrases, cur = [], []
    for k, w in enumerate(words):
        cur.append(k)
        if PUNCT.search(w):
            phrases.append(cur)
            cur = []
    if cur:
        phrases.append(cur)
    spans: list[tuple[float, float]]
    if 1 < len(phrases) <= len(segs):
        gaps = sorted(range(len(segs) - 1), key=lambda g: segs[g + 1][0] - segs[g][1], reverse=True)[:len(phrases) - 1]
        cuts = sorted(gaps)
        spans, first = [], 0
        for c in cuts + [len(segs) - 1]:
            spans.append((segs[first][0], segs[c][1]))
            first = c + 1
    else:
        spans = [(segs[0][0], segs[-1][1])]
        phrases = [list(range(len(words)))]
    out: list[tuple[float, float]] = [(0.0, 0.0)] * len(words)
    for idx, (a, b) in zip(phrases, spans):
        wts = [len(re.sub(r"\W", "", words[k])) + 1.5 for k in idx]
        tot, acc = sum(wts), 0.0
        for k, wt in zip(idx, wts):
            s = a + (b - a) * acc / tot
            acc += wt
            out[k] = (s, a + (b - a) * acc / tot)
    return out


def group_words(words: list[str], max_words: int, max_chars: int = 24) -> list[list[int]]:
    groups, cur, chars = [], [], 0
    for k, w in enumerate(words):
        if cur and (len(cur) >= max_words or chars + len(w) > max_chars):
            groups.append(cur)
            cur, chars = [], 0
        cur.append(k)
        chars += len(w) + 1
        if PUNCT.search(w) and (len(cur) >= 2 or max_words <= 2):
            groups.append(cur)
            cur, chars = [], 0
    if cur:
        if groups and len(cur) == 1 and len(groups[-1]) < max_words:
            groups[-1].extend(cur)  # tránh cụm 1 từ lẻ loi ở cuối câu
        else:
            groups.append(cur)
    return groups


def is_hl(word: str, highlight: list[str]) -> bool:
    w = re.sub(r"[^\w]", "", word.lower())
    return bool(w) and any(w in [re.sub(r"[^\w]", "", x) for x in h.lower().split()] for h in highlight)


# ---------------------------------------------------------------- dựng
def build(job: Path, proj: Path, script: dict, timing: dict, args, brand: dict, art_for, log) -> str:
    style = getattr(args, "style", None) or "karaoke"
    if style not in STYLES:
        style = "karaoke"
    max_words = STYLES[style][0]
    trans_mode = getattr(args, "transition", None) or "mix"
    scenes, tms = script["scenes"], timing["scenes"]
    n = len(scenes)
    total = timing["total"]
    html: list[str] = []
    js: list[str] = []

    uses_media = False
    for i, (sc, tm) in enumerate(zip(scenes, tms)):
        s = tm["start"]
        nxt = tms[i + 1]["start"] if i + 1 < n else total
        last = i == n - 1
        media_end = total if last else min(total, nxt + XFADE)
        md = round(media_end - s, 3)
        track = 2 if i % 2 == 0 else 8
        kind, src, inner = art_for(i, sc)
        z = 10 + i
        if kind in ("video", "img"):
            uses_media = True
            tag = (f'<video id="a{i}" class="bg clip" style="z-index:{z}" data-start="{s}" data-duration="{md}" '
                   f'data-track-index="{track}" src="{src}" muted playsinline></video>') if kind == "video" else \
                  (f'<img id="a{i}" class="bg clip" style="z-index:{z}" data-start="{s}" data-duration="{md}" '
                   f'data-track-index="{track}" src="{src}" alt="" />')
            html.append(tag)
            move = MOVES[i % len(MOVES)]
            frm, to = {
                "zoom-in": ("scale:1.0", "scale:1.12"), "zoom-out": ("scale:1.14", "scale:1.0"),
                "pan-left": ("scale:1.12, xPercent:3", "scale:1.12, xPercent:-3"),
                "pan-right": ("scale:1.12, xPercent:-3", "scale:1.12, xPercent:3"),
                "pan-up": ("scale:1.12, yPercent:2.5", "scale:1.12, yPercent:-2.5"),
            }[move]
            js.append(f"tl.fromTo('#a{i}', {{{frm}}}, {{{to}, duration:{md:.2f}, ease:'none'}}, {s});")
        else:
            html.append(f'<div id="a{i}" class="bgart clip" style="z-index:{z}" data-start="{s}" data-duration="{md}" '
                        f'data-track-index="{track}"><svg viewBox="0 0 640 360" xmlns="http://www.w3.org/2000/svg">'
                        f'{inner}</svg></div>')
            js.append(f"tl.fromTo('#a{i} svg', {{scale:0.9, rotation:-2}}, {{scale:1.04, rotation:2, duration:{md:.2f}, "
                      f"ease:'sine.inOut'}}, {s});")

        # chuyển cảnh vào cảnh i (từ cảnh i-1)
        if i > 0:
            t = TRANSITIONS[(i - 1) % len(TRANSITIONS)] if trans_mode == "mix" else trans_mode
            at = s - 0.05
            if t == "fade":
                js.append(f"tl.fromTo('#a{i}', {{opacity:0}}, {{opacity:1, duration:{XFADE}, ease:'sine.inOut'}}, {at});")
            elif t == "push":
                js.append(f"tl.fromTo('#a{i}', {{y:1920}}, {{y:0, duration:{XFADE}, ease:'power3.inOut'}}, {at});")
                js.append(f"tl.to('#a{i - 1}', {{y:-560, duration:{XFADE}, ease:'power3.inOut'}}, {at});")
            elif t == "slide":
                js.append(f"tl.fromTo('#a{i}', {{x:1080}}, {{x:0, duration:{XFADE}, ease:'power3.inOut'}}, {at});")
                js.append(f"tl.to('#a{i - 1}', {{x:-380, duration:{XFADE}, ease:'power3.inOut'}}, {at});")
            elif t == "zoom":
                js.append(f"tl.fromTo('#a{i}', {{opacity:0, filter:'blur(18px)'}}, {{opacity:1, filter:'blur(0px)', "
                          f"duration:{XFADE}, ease:'power2.out'}}, {at});")
                js.append(f"tl.to('#a{i - 1}', {{filter:'blur(14px)', duration:{XFADE}, ease:'power2.in'}}, {at});")
            elif t == "flash":
                js.append(f"tl.fromTo('#a{i}', {{opacity:0}}, {{opacity:1, duration:0.12}}, {s + 0.05});")
                js.append(f"tl.fromTo('#flash', {{opacity:0}}, {{opacity:0.9, duration:0.12, ease:'power2.in'}}, {s - 0.08});")
                js.append(f"tl.to('#flash', {{opacity:0, duration:0.35, ease:'power2.out'}}, {s + 0.06});")
            elif t == "leak":
                js.append(f"tl.fromTo('#a{i}', {{opacity:0}}, {{opacity:1, duration:{XFADE + 0.1}, ease:'sine.inOut'}}, {at});")
                js.append(f"tl.fromTo('#leak', {{opacity:0, xPercent:-15}}, {{opacity:0.85, xPercent:5, duration:0.45, "
                          f"ease:'sine.out'}}, {s - 0.3});")
                js.append(f"tl.to('#leak', {{opacity:0, xPercent:15, duration:0.6, ease:'sine.in'}}, {s + 0.15});")

        # tiêu đề cảnh (chữ lớn phía trên)
        big = (sc.get("big") or "").strip()
        if big:
            kd = round((nxt if not last else total) - s, 3)
            html.append(f'<div id="k{i}" class="kick clip" data-start="{s}" data-duration="{kd}" data-track-index="1">'
                        f'<span class="kt">{esc(big)}</span><span class="kbar"></span></div>')
            js.append(f"tl.fromTo('#k{i} .kt', {{yPercent:110, opacity:0}}, {{yPercent:0, opacity:1, duration:0.5, "
                      f"ease:'power3.out'}}, {s + 0.05});")
            js.append(f"tl.fromTo('#k{i} .kbar', {{scaleX:0}}, {{scaleX:1, duration:0.5, ease:'power2.out'}}, {s + 0.25});")
            if not last:
                js.append(f"tl.to('#k{i}', {{opacity:0, y:-20, duration:0.2}}, {nxt - 0.22:.3f});")

        # phụ đề theo cụm
        words = sc["text"].split()
        wt = word_times(words, job / "audio" / f"s{i}.mp3", tm["dur"])
        groups = group_words(words, max_words)
        hl = sc.get("highlight", [])
        for g, idx in enumerate(groups):
            g0 = s + wt[idx[0]][0] - 0.06
            g1 = s + (wt[groups[g + 1][0]][0] - 0.06 if g + 1 < len(groups) else min(tm["dur"] + 0.15, wt[idx[-1]][1] + 0.5))
            gid = f"c{i}g{g}"
            spans = []
            for k in idx:
                cls = "w hl" if is_hl(words[k], hl) else "w"
                spans.append(f'<span class="{cls}" id="{gid}w{k}">{esc(words[k])}</span>')
            gd = round(max(0.2, g1 - g0), 3)
            html.append(f'<div id="{gid}" class="cap clip" data-start="{g0:.3f}" data-duration="{gd}" data-track-index="3">'
                        f'<div class="capin">{" ".join(spans)}</div></div>')
            side = -1 if g % 2 == 0 else 1
            if style == "bold":
                js.append(f"tl.fromTo('#{gid} .capin', {{scale:1.6, opacity:0, xPercent:{side * 12}, rotation:{side * 4}}}, "
                          f"{{scale:1, opacity:1, xPercent:0, rotation:0, duration:0.22, ease:'back.out(2)'}}, {g0:.3f});")
            elif style == "minimal":
                js.append(f"tl.fromTo('#{gid} .capin', {{y:24, opacity:0}}, {{y:0, opacity:1, duration:0.25, "
                          f"ease:'power2.out'}}, {g0:.3f});")
            else:
                js.append(f"tl.fromTo('#{gid} .capin', {{scale:0.82, opacity:0, y:18}}, {{scale:1, opacity:1, y:0, "
                          f"duration:0.2, ease:'back.out(1.8)'}}, {g0:.3f});")
            for k in idx:
                ws = s + wt[k][0]
                sel = f"#{gid}w{k}"
                if style == "karaoke":
                    js.append(f"tl.fromTo('{sel}', {{color:'#ffffff', scale:1}}, {{color:'#ffb703', scale:1.08, "
                              f"duration:0.1, ease:'power2.out'}}, {ws:.3f});")
                    js.append(f"tl.to('{sel}', {{scale:1, color: '{'#ffb703' if is_hl(words[k], hl) else '#ffffff'}', "
                              f"duration:0.15}}, {s + wt[k][1]:.3f});")
                elif style == "pill":
                    js.append(f"tl.fromTo('{sel}', {{backgroundColor:'rgba(255,183,3,0)', color:'#ffffff'}}, "
                              f"{{backgroundColor:'rgba(255,183,3,1)', color:'#111111', duration:0.08}}, {ws:.3f});")
                    js.append(f"tl.to('{sel}', {{backgroundColor:'rgba(255,183,3,0)', color:'{'#ffb703' if is_hl(words[k], hl) else '#ffffff'}', duration:0.12}}, "
                              f"{s + wt[k][1]:.3f});")
                elif style == "minimal":
                    js.append(f"tl.fromTo('{sel}', {{opacity:0.62}}, {{opacity:1, duration:0.12}}, {ws:.3f});")
                    js.append(f"tl.fromTo('{sel}', {{'--u':0}}, {{'--u':1, duration:0.15}}, {ws:.3f});")
                    js.append(f"tl.to('{sel}', {{'--u':0, duration:0.15}}, {s + wt[k][1]:.3f});")
                # bold: cả cụm hiện cùng lúc, không cần tô từng từ

    # nền tĩnh dự phòng, lớp chuyển cảnh, thanh tiến độ, logo, nhãn AI
    body = [f'<div id="flash" class="clip" data-start="0" data-duration="{total}" data-track-index="9"></div>',
            f'<div id="leak" class="clip" data-start="0" data-duration="{total}" data-track-index="10"></div>',
            f'<div id="topshade" class="clip" data-start="0" data-duration="{total}" data-track-index="5"></div>',
            f'<div id="botshade" class="clip" data-start="0" data-duration="{total}" data-track-index="5"></div>',
            f'<div id="progress" class="clip" data-start="0" data-duration="{total}" data-track-index="11"></div>']
    js.append(f"tl.fromTo('#progress', {{scaleX:0}}, {{scaleX:1, duration:{total}, ease:'none'}}, 0);")
    if brand.get("html"):
        body.append(brand["html"].replace("__TOTAL__", f"{total}"))
    if uses_media:
        label = "Hình ảnh minh họa tạo bằng AI" if script.get("lang", getattr(args, "lang", "vi")) == "vi" else "AI-generated visuals"
        body.append(f'<div id="ailabel" class="clip" data-start="0" data-duration="{total}" data-track-index="7">{label}</div>')
    html = body + html

    return (TEMPLATE.replace("__TOTAL__", f"{total}").replace("__BODY__", "\n      ".join(html))
            .replace("__JS__", "\n      ".join(js)).replace("__STYLE__", style))


TEMPLATE = """<!doctype html>
<html lang="vi" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@500;700;800;900&display=swap" rel="stylesheet" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
      :root { --ground:#0b1020; --ink:#fff; --accent:#ffb703; --font:"Be Vietnam Pro", Arial, sans-serif; }
      * { margin:0; padding:0; box-sizing:border-box; }
      html, body { width:1080px; height:1920px; overflow:hidden; background:var(--ground); }
      #root { position:relative; width:100%; height:100%; font-family:var(--font); color:var(--ink); overflow:hidden;
              background: radial-gradient(120% 80% at 50% 20%, #1b2a5c 0%, #0b1020 70%); }
      .bg { position:absolute; left:0; top:0; width:1080px; height:1920px; object-fit:cover; transform-origin:50% 50%; }
      .bgart { position:absolute; left:0; top:0; width:1080px; height:1920px; display:flex; align-items:center;
               justify-content:center; background: radial-gradient(120% 80% at 50% 35%, #1b2a5c 0%, #0b1020 70%); }
      .bgart svg { width:900px; height:506px; margin-top:-120px; }
      /* chỉ tối ở mép trên/dưới: giữa khung để trống cho hình */
      #topshade { position:absolute; left:0; top:0; width:1080px; height:720px; z-index:40; pointer-events:none;
                  background:linear-gradient(to bottom, rgba(5,8,20,.72) 0%, rgba(5,8,20,.45) 45%, rgba(5,8,20,0) 100%); }
      #botshade { position:absolute; left:0; bottom:0; width:1080px; height:860px; z-index:40; pointer-events:none;
                  background:linear-gradient(to top, rgba(5,8,20,.55) 0%, rgba(5,8,20,.5) 40%, rgba(5,8,20,0) 100%); }
      #flash { position:absolute; inset:0; background:#fff; opacity:0; z-index:60; }
      #leak { position:absolute; inset:-15%; opacity:0; z-index:61; mix-blend-mode:screen; filter:blur(30px);
              background: radial-gradient(ellipse 45% 70% at 15% 55%, rgba(255,214,150,.95), transparent 60%),
                          radial-gradient(ellipse 50% 60% at 80% 35%, rgba(255,90,60,.7), transparent 70%); }
      #progress { position:absolute; left:0; top:0; width:1080px; height:10px; background:var(--accent); z-index:70;
                  transform-origin:0 50%; }
      .kick { position:absolute; top:372px; left:120px; right:200px; z-index:50; overflow:hidden; padding-bottom:22px; }
      .kick .kt { display:block; font-size:80px; font-weight:900; line-height:1.08; letter-spacing:-0.01em;
                  color:#fff; text-shadow:0 6px 30px rgba(0,0,0,.6); }
      .kick .kbar { position:absolute; left:0; bottom:0; width:150px; height:12px; border-radius:6px;
                    background:var(--accent); transform-origin:0 50%; }
      /* phụ đề: đáy vùng an toàn chung TikTok/Reels/Shorts (y <= 1248, x 120-780 vì cột nút bên phải) */
      .cap { position:absolute; left:130px; width:630px; top:1018px; height:222px; z-index:50; overflow:visible;
             display:flex; align-items:flex-end; justify-content:center; text-align:center; }
      .capin { display:inline-block; line-height:1.18; }
      .w { display:inline-block; margin:0 0.07em; }
      .style-karaoke .capin { font-size:68px; font-weight:900; color:#fff;
             -webkit-text-stroke:3px #000; paint-order:stroke fill; text-shadow:0 6px 0 rgba(0,0,0,.55); }
      .style-karaoke .w.hl { color:var(--accent); }
      .style-pill .capin { font-size:54px; font-weight:800; color:#fff; background:rgba(10,12,24,.82);
             padding:14px 22px; border-radius:26px; box-shadow:0 10px 40px rgba(0,0,0,.45); }
      .style-pill .w { padding:2px 10px; border-radius:12px; }
      .style-pill .w.hl { color:var(--accent); }
      .style-bold .capin { font-size:96px; font-weight:900; text-transform:uppercase; color:#fff; line-height:1.02;
             -webkit-text-stroke:4px #000; paint-order:stroke fill; text-shadow:0 10px 0 rgba(0,0,0,.5); }
      .style-bold .w.hl { color:var(--accent); }
      .style-minimal .capin { font-size:58px; font-weight:800; color:#fff; padding:10px 18px; border-radius:18px;
             background:rgba(5,8,20,.38); text-shadow:0 2px 3px rgba(0,0,0,.9), 0 4px 24px rgba(0,0,0,.85); }
      .style-minimal .w { --u:0; background:linear-gradient(var(--accent),var(--accent)) no-repeat 0 100% /
             calc(var(--u) * 100%) 6px; padding-bottom:6px; }
      .style-minimal .w.hl { color:var(--accent); }
      /* logo kênh: tâm (910,1762), đường kính 150px: phủ vùng dấu ✦ của Flow */
      #brand { position:absolute; left:835px; top:1687px; width:150px; height:150px; border-radius:50%; overflow:hidden;
               z-index:80; background:#0b1020; box-shadow:0 6px 22px rgba(0,0,0,.55); border:4px solid rgba(255,255,255,.85); }
      #brand img { width:100%; height:100%; object-fit:cover; display:block; }
      #brand.mono { background:var(--accent); color:#0b1020; font-size:76px; font-weight:800;
                    display:flex; align-items:center; justify-content:center; }
      #ailabel { position:absolute; left:120px; top:294px; z-index:80; padding:5px 16px; border-radius:999px;
                 font-size:28px; font-weight:600; color:#fff; background:rgba(0,0,0,.45); border:1px solid rgba(255,255,255,.35); }
    </style>
  </head>
  <body>
    <div id="root" class="style-__STYLE__" data-composition-id="main" data-start="0" data-duration="__TOTAL__" data-width="1080" data-height="1920">
      __BODY__
      <audio id="voice" src="assets/narration.mp3" data-start="0" data-duration="__TOTAL__" data-track-index="4"></audio>
    </div>
    <script>
      window.__timelines = window.__timelines || {};
      const tl = gsap.timeline({ paused: true });
      __JS__
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""
