"""Cảnh dựng bằng code cho VidAT: Claude viết phần vẽ (Canvas 2D), bộ dựng trong vendor/explainer-video xuất MP4.

Dùng cho cảnh chưa có ảnh/clip (Flow hết lượt, --no-flow...) mà một hình động có số liệu/sơ đồ sẽ rõ hơn thẻ chữ.
Chạy bằng Node + Chrome + ffmpeg có sẵn trên máy (không cài thêm, không Docker); chỉ cần `playwright-core` trong
vendor/explainer-video/node_modules (~14 MB, `npm install` một lần). Mã Claude viết được lọc trước khi chạy và
trình duyệt bị chặn mọi yêu cầu ra ngoài localhost. Lỗi ở bất kỳ bước nào -> bỏ cảnh đó, pipeline dùng đồ họa (motion.py).

Bật/tắt: công tắc "Cảnh code" của kênh (topics.json `code3d`, mặc định tắt) hoặc từng video (--code3d / --no-code3d);
biến môi trường VIDAT_CODE3D=0 tắt cứng. Tối đa VIDAT_CODE3D_MAX cảnh mỗi video (mặc định 3).
Thử: `venv\\Scripts\\python.exe explainer.py --selftest` (không gọi Claude) | `--demo "lời đọc có số liệu"` (có gọi Claude).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / "vendor" / "explainer-video"
FPS = 30
MAX_SCENES = int(os.environ.get("VIDAT_CODE3D_MAX", "3"))  # số cảnh code tối đa mỗi video (dựng bằng CPU, chậm)
MIN_SEC, MAX_SEC = 2.0, 25.0
BG = "#0B0F17"

# ------------------------------------------------------------------ môi trường


def _chrome() -> str | None:
    env = os.environ.get("CHROME_PATH")
    if env and Path(env).exists():
        return env
    roots = [os.environ.get(k, "") for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    rels = ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")
    for r in roots:
        for rel in rels:
            if r and (Path(r) / rel).exists():
                return str(Path(r) / rel)
    return shutil.which("google-chrome") or shutil.which("chromium")


def status() -> str | None:
    """None nếu dùng được, ngược lại là lý do (tiếng Việt)."""
    if os.environ.get("VIDAT_CODE3D") == "0":
        return "đã tắt (VIDAT_CODE3D=0)"
    if not shutil.which("node"):
        return "thiếu node"
    if not shutil.which("ffmpeg"):
        return "thiếu ffmpeg"
    if not (ENGINE / "node_modules" / "playwright-core").exists():
        return "chưa có playwright-core (chạy `npm install` trong lab/vendor/explainer-video)"
    if not _chrome():
        return "không thấy Chrome/Edge"
    return None


def _node(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    env = dict(os.environ, EXPLAINER_PYTHON=sys.executable, DO_NOT_TRACK="1")
    if c := _chrome():
        env["CHROME_PATH"] = c
    return subprocess.run([shutil.which("node"), *args], cwd=ENGINE, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


# ------------------------------------------------------------------ khung HTML do VidAT kiểm soát

TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8"><title>cảnh</title></head><body>
<script type="module">
import * as M from "/core/runtime/motion.js";
import * as P from "/core/runtime/primitives.js";
import { ExplainerStage } from "/core/runtime/stage.js";
const DUR = __DUR__;
const stage = new ExplainerStage({ id: "scene", title: "scene", duration: DUR, fps: __FPS__, bg: "__BG__" });
const { clamp, lerp, invLerp, remap, smoothstep, Easing, sceneWindow, stagger, springStagger, createRng, noise2D,
  withAlpha, lerpColor, formatNumber, formatCompact, TAU } = M;
function draw(t, st) {
  const { ctx, W, H, safe, isPortrait } = st;
  ctx.fillStyle = "__BG__"; ctx.fillRect(0, 0, W, H);
__BODY__
}
stage.start(draw);
</script></body></html>
"""

# Mã Claude viết bị lọc trước khi chạy. Lớp phòng thủ chính vẫn là trình duyệt bị chặn mạng + máy chủ chỉ phục vụ
# thư mục vendor và job/code3d; bộ lọc này chặn lỗi hiển nhiên và các lối thoát hộp cát quen thuộc.
# 1) Cấm ở mọi vị trí (kể cả sau dấu chấm: `(()=>{}).constructor("return window")()` là lối thoát kinh điển).
# (`top`, `self`, `parent`, `frames` không cấm: `safe.top` rất thường gặp, và `window`/`document` đã bị cấm nên chúng vô hại.)
FORBIDDEN_ANYWHERE = re.compile(
    r"\b(import|export|eval|Function|constructor|prototype|__proto__|Reflect|Proxy|WebAssembly|require|fetch|"
    r"XMLHttpRequest|WebSocket|EventSource|document|window|globalThis|localStorage|sessionStorage|indexedDB|navigator|"
    r"location|Worker|SharedWorker|postMessage|setTimeout|setInterval|requestAnimationFrame|Date|performance|Image|Audio|"
    r"Video|OffscreenCanvas|createElement|innerHTML|outerHTML|atob|btoa)\b"
    r"|Math\s*\.\s*random|https?:|<\s*/?\s*script|\bon[a-z]+\s*=|\[\s*[\"'`]")


def _shown_text(s: str) -> str:
    """Phần chữ có thể hiện trên hình của một chuỗi trong mã: bỏ ${...}, màu (#hex, rgba(...), hsl(...)) và cỡ chữ CSS."""
    s = re.sub(r"\$\{[^}]*\}", " ", s)
    s = re.sub(r"#[0-9a-fA-F]{3,8}\b", " ", s)
    s = re.sub(r"(?:rgba?|hsla?)\([^)]*\)?", " ", s)
    if re.search(r"\d\s*px\b|sans-serif|monospace", s):  # chuỗi ctx.font, không phải chữ hiển thị
        return ""
    if re.fullmatch(r"\s*(?:bold\s+|italic\s+)*[1-9]00\s*", s):  # độ đậm chữ ("700", "bold 800"), không phải số liệu
        return ""
    return s


def check_code(body: str, spoken: str) -> str | None:
    """None nếu mã hợp lệ; ngược lại là lý do để báo Claude sửa."""
    if not body.strip() or len(body) > 14000:
        return "mã rỗng hoặc quá dài (tối đa ~14000 ký tự)"
    if m := FORBIDDEN_ANYWHERE.search(body):
        return f"có thành phần bị cấm: `{m.group(0).strip()}` (và không dùng ngoặc vuông + chuỗi để truy cập thuộc tính)"
    if body.count("{") != body.count("}") or body.count("(") != body.count(")"):
        return "ngoặc không cân"
    lits = re.findall(r"""(["'`])((?:\\.|(?!\1).)*)\1""", body)  # chuỗi chữ hiển thị trên hình
    strs = [s for _, s in lits if re.search(r"\d", _shown_text(s))]
    if strs:
        import motion
        # 0-3 được phép (số thứ tự/mốc đầu); chỉ báo đúng chuỗi vi phạm để Claude sửa trúng chỗ
        bad = [s for s in dict.fromkeys(strs) if not motion._digits_ok({"s": [_shown_text(s)]}, spoken + " 0 1 2 3")]
        if bad:
            return ("có con số trên hình KHÔNG có trong lời đọc (cấm bịa số, kể cả vạch chia trục và giá trị tự tính): "
                    + " | ".join(bad)[:200] + f". Số được phép: {allowed_numbers(spoken)}")
    return None


def allowed_numbers(spoken: str) -> str:
    import motion
    have = set(re.findall(r"\d+(?:[.,]\d+)?", spoken)) | {str(v) for v in motion.spoken_numbers(spoken)}
    return ", ".join(sorted(have, key=lambda x: (len(x), x))) or "(không có số nào: đừng viết con số)"


def render_html(body: str, dur: float) -> str:
    return (TEMPLATE.replace("__DUR__", f"{dur:.3f}").replace("__FPS__", str(FPS)).replace("__BG__", BG)
            .replace("__BODY__", body))


def _api_doc() -> str:
    """Chữ ký các hàm vẽ có sẵn, lấy từ chính vendor để luôn khớp phiên bản."""
    out = []
    try:
        src = (ENGINE / "core/runtime/primitives.js").read_text(encoding="utf-8")
        for m in re.finditer(r"export function (draw\w+)\(([^)]*)\)", src, re.S):
            out.append(f"P.{m.group(1)}({re.sub(r'\s+', ' ', m.group(2)).strip()[:150]})")
        mot = (ENGINE / "core/runtime/motion.js").read_text(encoding="utf-8")
        e = re.search(r"export const Easing = \{(.*?)\n\};", mot, re.S)
        if e:
            out.append("Easing: " + ", ".join(sorted(set(re.findall(r"^\s{2}(\w+)\s*[:(]", e.group(1), re.M)))))
    except OSError:
        pass
    return "\n".join(out)


# ------------------------------------------------------------------ lời nhắc

CHOOSE = """Bạn là đạo diễn hình cho video {fmt}, ngôn ngữ "{lang}". Dưới đây là các cảnh CHƯA có ảnh/clip.
Chọn TỐI ĐA {n} cảnh mà một hình hoạt họa vẽ bằng code (sơ đồ, biểu đồ cột/đường/tròn với số liệu CÓ TRONG lời đọc, đường
thời gian, cơ chế/quy trình, so sánh trực quan) giúp người xem hiểu nhanh hơn một thẻ chữ. Bỏ qua cảnh chỉ là câu hỏi,
cảm thán, mở bài hay kêu gọi. Không cảnh nào hợp thì trả danh sách rỗng.
Chỉ trả về MỘT đối tượng JSON, không giải thích: {{"scenes":[{{"i":số cảnh,"idea":"1-2 câu mô tả hình cần vẽ; chỉ dùng số liệu có trong lời đọc"}}]}}

Tiêu đề video: {title}
Các cảnh:
{scenes}
"""

CODE = """Bạn viết phần VẼ cho một cảnh video {fmt} ({w}x{h}), ngôn ngữ "{lang}", dài {dur:.1f} giây, bằng Canvas 2D.
Lời đọc của cảnh: "{text}"
Ý hình cần vẽ: {idea}

Trả về DUY NHẤT một khối ```js chứa THÂN hàm `draw(t, st)` (không viết khai báo hàm, không import, không giải thích).
Biến có sẵn: t (giây, 0..{dur:.1f}), DUR, st, ctx, W, H, safe {{x,y,w,h,left,right,top,bottom}}, isPortrait,
M helpers: clamp lerp invLerp remap smoothstep Easing sceneWindow stagger springStagger createRng noise2D withAlpha lerpColor formatNumber formatCompact TAU,
P.* hàm vẽ. Nền {bg} đã được tô sẵn.
Chữ: `st.drawText(text, x, y, {{size, weight, color, align, baseline, alpha, maxWidth}})`, `st.drawParagraph(text, x, y, maxWidth, lineHeight, opts)`, `st.drawChip(label, x, y, opts)`.
Hàm vẽ có sẵn:
{api}

QUY TẮC BẮT BUỘC:
- Hình là hàm THUẦN của t: cấm Math.random, Date, setTimeout, requestAnimationFrame, document, window, fetch, import. Cần ngẫu nhiên thì `createRng(seed)`.
- Hoạt họa vào/ra theo t (Easing, sceneWindow), giữ khung hình luôn có chuyển động nhẹ; cảnh kết thúc ở trạng thái đọc được.
- Mọi chữ nằm trong `safe`; cỡ chữ >= {minsize}px; chữ ngắn, không chồng nhau. KHÔNG vẽ phụ đề (VidAT tự thêm ở dưới khung).
- VÙNG CẤM (VidAT phủ lên sau): đặt MỌI chữ và hình quan trọng trong khung chữ nhật x từ 5% đến 95% bề rộng, y từ {ytop}% đến {ybot}% bề cao.
  22% dưới cùng dành cho phụ đề, góc trên-phải (khoảng 22% rộng x 12% cao) dành cho nhãn "AI-generated", góc dưới-phải cho logo kênh.
  Nên tính một biến `area = {{x: W*0.05, y: H*{ytop_f}, w: W*0.9, h: H*{h_f}}}` và bố cục mọi thứ bên trong `area`, KHÔNG dùng `safe` để bố cục.
{top_note}
- Số được phép viết trên hình (và chỉ những số này, ngoài 0, 1, 2, 3): {allowed}. KHÔNG tự tính thêm giá trị (kết quả lãi, tổng, phần trăm
  mới), KHÔNG vẽ trục có vạch chia ghi số; muốn thể hiện lượng thì dùng độ cao/độ dài của hình và chỉ ghi các số được phép.
  Không bịa số liệu, tên, mốc thời gian. Giá trị biểu đồ chỉ lấy từ lời đọc.
- KHÔNG vẽ logo, tên thương hiệu, tên kênh hay watermark; không bắt chước tên hay dấu hiệu nhận diện của kênh/nhà sản xuất nào.
- Chữ viết đúng ngôn ngữ "{lang}", có dấu đầy đủ.
{feedback}"""


def _top_note(big: str, chapter: str) -> str:
    shown = [f'tiêu đề lớn "{big}" (góc trên-trái, có gạch chân)' if big else "",
             f'nhãn chương "{chapter}" (giữa phía trên)' if chapter else ""]
    shown = ", ".join(x for x in shown if x)
    return (f"- VidAT đã tự hiện ở phần trên khung: {shown}. KHÔNG vẽ thêm tiêu đề, nhãn đầu trang hay câu lặp ý đó; "
            "chỉ vẽ nội dung (biểu đồ, sơ đồ, nhãn dữ liệu) bên dưới." if shown else
            "- KHÔNG vẽ tiêu đề lớn ở đầu khung; chỉ vẽ nội dung (biểu đồ, sơ đồ, nhãn dữ liệu).")


# ------------------------------------------------------------------ dựng một cảnh


def _extract(txt: str) -> str:
    m = re.search(r"```(?:js|javascript)?\s*\n(.*?)```", txt, re.S)
    body = (m.group(1) if m else txt).strip()
    # Claude đôi khi vẫn viết cả khai báo hàm: bóc phần thân
    m2 = re.fullmatch(r"(?:export\s+)?function\s+draw\s*\([^)]*\)\s*\{(.*)\}\s*;?", body, re.S)
    return m2.group(1).strip() if m2 else body


def _issues(stdout: str) -> str:
    try:
        rep = json.loads(stdout)
    except json.JSONDecodeError:
        return stdout[-500:]
    found: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "issues" and isinstance(v, list):
                    found.extend(str(i) for i in v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(rep)
    return "; ".join(found)[:600] or "không rõ"


def build_scene(out: Path, n: int, text: str, idea: str, dur: float, aspect: str, lang: str, ask_text, log=print,
                big: str = "", chapter: str = "") -> bool:
    """Viết mã -> lọc -> readcheck -> render ra out/scene-n.mp4. Thử tối đa 2 lần. True nếu có file."""
    out.mkdir(parents=True, exist_ok=True)
    html_f, mp4_f = out / f"scene-{n}.html", out / f"scene-{n}.mp4"
    w, h = (1920, 1080) if aspect == "16:9" else (1080, 1920)
    dur = round(dur * FPS) / FPS
    feedback = ""
    for attempt in (1, 2, 3):  # lần 3 dành cho lúc Claude trả rỗng/quá giờ hoặc mã bị từ chối hai lần liền
        prompt = CODE.format(fmt="ngang 16:9" if aspect == "16:9" else "dọc 9:16", w=w, h=h, lang=lang, dur=dur, text=text,
                             idea=idea, bg=BG, api=_api_doc(), allowed=allowed_numbers(text), ytop=20, ybot=76, ytop_f=0.20, h_f=0.56, top_note=_top_note(big, chapter), minsize=36 if aspect == "16:9" else 44, feedback=feedback)
        try:
            body = _extract(ask_text(prompt))
        except Exception as e:  # noqa: BLE001
            log(f"  cảnh {n} lần {attempt}: Claude lỗi ({str(e)[:120]})")
            continue
        if err := check_code(body, text):
            log(f"  cảnh {n} lần {attempt}: mã không đạt ({err[:160]})")
            feedback = f"\nLẦN TRƯỚC BỊ TỪ CHỐI: {err}. Viết lại, sửa đúng lỗi này.\n"
            continue
        html_f.write_text(render_html(body, dur), encoding="utf-8")
        pr = _node(["core/render/probe.mjs", str(html_f), str(dur)], 120)  # lỗi chạy thật của mã (hàm không có, sai kiểu...)
        try:
            probe = json.loads(pr.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            probe = {"ready": False, "errors": [(pr.stderr or pr.stdout or "probe không chạy")[-300:]]}
        if not probe.get("ready") or probe.get("errors"):
            why = "; ".join(probe.get("errors") or ["trang không sẵn sàng (có thể lỗi cú pháp)"])[:400]
            log(f"  cảnh {n} lần {attempt}: mã lỗi khi chạy ({why[:200]})")
            feedback = f"\nLẦN TRƯỚC mã LỖI KHI CHẠY: {why}. Chỉ dùng đúng các hàm/biến đã liệt kê ở trên; sửa lỗi này.\n"
            continue
        r = _node(["core/render/readcheck.mjs", str(html_f), "--aspect", aspect], 240)
        if r.returncode != 0:
            why = _issues(r.stdout) if r.stdout.strip().startswith("{") else (r.stderr or r.stdout)[-400:]
            log(f"  cảnh {n} lần {attempt}: readcheck không đạt ({why[:200]})")
            feedback = f"\nLẦN TRƯỚC readcheck BÁO LỖI: {why}. Sửa (chữ tràn/chồng nhau/khung quá tối hoặc đứng yên).\n"
            continue
        mp4_f.unlink(missing_ok=True)
        r = _node(["core/render/render-video.mjs", str(html_f), "--aspect", aspect, "--fps", str(FPS),
                   "--duration", f"{dur:.3f}", "--out", str(mp4_f)], 1500)
        if r.returncode == 0 and mp4_f.exists() and mp4_f.stat().st_size > 10_000:
            return True
        log(f"  cảnh {n}: render lỗi ({(r.stderr or r.stdout)[-300:]})")
        return False
    return False


# ------------------------------------------------------------------ gọi từ pipeline.stage_compose


def make_scenes(job: Path, proj: Path, script: dict, timing: dict, has_media, xfade: float, log=print,
                ask=None, ask_text=None) -> int:
    """Dựng cảnh code cho cảnh thiếu ảnh/clip; chép vào proj/assets/flow/scene-N.mp4 (chỗ pipeline đã dùng cho clip).
    Trả số cảnh có. Cache trong job/code3d (cùng thời lượng thì không dựng lại)."""
    if why := status():
        log(f"Cảnh code: bỏ qua ({why})")
        return 0
    if ask is None or ask_text is None:
        import analyzer
        ask = ask or analyzer.ask_claude
        ask_text = ask_text or analyzer.ask_claude_text
    scenes, tms = script.get("scenes", []), timing["scenes"]
    long = script.get("format") == "long"
    aspect, lang = ("16:9" if long else "9:16"), script.get("lang", "vi")
    cand: dict[int, float] = {}
    for i, sc in enumerate(scenes):
        if sc.get("card") or has_media(i) or i >= len(tms):
            continue
        end = timing["total"] if i == len(tms) - 1 else min(timing["total"], tms[i + 1]["start"] + xfade)
        need = end - tms[i]["start"] + 0.1
        if MIN_SEC <= need <= MAX_SEC:
            cand[i] = need
    if not cand:
        return 0
    out = job / "code3d"
    out.mkdir(parents=True, exist_ok=True)
    plan_f = out / "plan.json"
    plan = json.loads(plan_f.read_text(encoding="utf-8")) if plan_f.exists() else None
    if plan is None:  # Claude chọn cảnh nào đáng vẽ
        lines = "\n".join(f"{i + 1}. ({cand[i]:.0f}s) {str(scenes[i].get('text', ''))[:400]}" for i in cand)
        picks = {}
        try:
            res = ask(CHOOSE.format(fmt="dài 16:9" if long else "ngắn dọc 9:16", lang=lang, n=MAX_SCENES,
                                    title=str(script.get("title", ""))[:120], scenes=lines))
            for m in res.get("scenes", []) if isinstance(res, dict) else []:
                try:
                    i = int(m.get("i")) - 1
                except (TypeError, ValueError):
                    continue
                if i in cand and str(m.get("idea", "")).strip() and len(picks) < MAX_SCENES:
                    picks[str(i)] = str(m["idea"]).strip()[:400]
        except Exception as e:  # noqa: BLE001
            log(f"Cảnh code: Claude chọn cảnh lỗi ({str(e)[:120]}), bỏ qua")
            return 0
        plan = {"picks": picks}
        plan_f.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    n_ok = 0
    (proj / "assets" / "flow").mkdir(parents=True, exist_ok=True)
    for k, idea in plan.get("picks", {}).items():
        i = int(k)
        if i not in cand:
            continue
        mp4, meta = out / f"scene-{i + 1}.mp4", out / f"scene-{i + 1}.json"
        cached = meta.exists() and mp4.exists() and abs(json.loads(meta.read_text("utf-8")).get("need", 0) - cand[i]) < 0.05
        if not cached:
            log(f"Cảnh code {i + 1}: {idea[:90]}")
            if not build_scene(out, i + 1, str(scenes[i].get("text", "")), idea, cand[i], aspect, lang, ask_text, log,
                               big=str(scenes[i].get("big") or ""), chapter=str(scenes[i].get("chapter") or "")):
                log(f"  cảnh {i + 1}: không dựng được, dùng đồ họa chuyển động")
                continue
            meta.write_text(json.dumps({"need": cand[i], "idea": idea}, ensure_ascii=False), encoding="utf-8")
        shutil.copy(mp4, proj / "assets" / "flow" / f"scene-{i + 1}.mp4")
        n_ok += 1
    log(f"Cảnh code: {n_ok} cảnh")
    return n_ok


def clear(job: Path) -> int:
    d = job / "code3d"
    n = len(list(d.glob("scene-*.mp4"))) if d.exists() else 0
    shutil.rmtree(d, ignore_errors=True)
    return n


# ------------------------------------------------------------------ tự thử

CANNED = """
  const p = Easing.easeOutCubic(clamp(t / 1.2));
  const cx = W / 2;
  st.drawText("Lãi kép", cx, safe.top + 120, { size: isPortrait ? 84 : 72, weight: 800, color: "#FFFFFF", align: "center", alpha: p });
  const bars = [{ label: "Năm 1", value: 100 }, { label: "Năm 5", value: 150 }, { label: "Năm 10", value: 260 }];
  P.drawBarChart(ctx, st, { x: safe.x, y: safe.top + 220, w: safe.w, h: safe.h - 300 }, bars, clamp((t - 0.6) / 2.2));
  P.drawVignette(ctx, W, H, 0.35);
"""


def _selftest() -> int:
    if why := status():
        print("KHÔNG CHẠY ĐƯỢC:", why)
        return 1
    tmp = Path(tempfile.mkdtemp(prefix="vidat-code3d-"))
    try:
        print("1) bộ lọc mã:")
        for bad in ("fetch('http://x')", "const a = Math.random();", "document.body", "import('x')", "ctx.fillText('99%', 0, 0)"):
            print("   ", repr(bad)[:40].ljust(42), "->", check_code(bad, "lãi kép 100 150 260") or "cho qua")
        print("   canned ->", check_code(CANNED, "Lãi kép năm 1 100 năm 5 150 năm 10 260") or "cho qua")
        print("2) dựng cảnh mẫu (không gọi Claude):")
        ok = build_scene(tmp, 1, "Lãi kép năm 1 100 năm 5 150 năm 10 260", "biểu đồ cột", 4.0, "9:16", "vi",
                         lambda _p: "```js\n" + CANNED + "\n```", print)
        mp4 = tmp / "scene-1.mp4"
        print("   kết quả:", "OK" if ok else "LỖI", f"{mp4.stat().st_size // 1024} KB" if mp4.exists() else "")
        if ok:
            keep = ROOT / ".render-stage"
            keep.mkdir(exist_ok=True)
            shutil.copy(mp4, keep / "code3d-selftest.mp4")
            print("   giữ bản thử:", keep / "code3d-selftest.mp4")
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _demo(text: str) -> int:
    """Cả luồng thật (có gọi Claude) trên một job giả một cảnh."""
    if why := status():
        print("KHÔNG CHẠY ĐƯỢC:", why)
        return 1
    tmp = Path(tempfile.mkdtemp(prefix="vidat-code3d-demo-"))
    job, proj = tmp / "job", tmp / "proj"
    job.mkdir()
    proj.mkdir()
    script = {"format": "short", "lang": "vi", "title": "Thử", "scenes": [{"text": text}]}
    timing = {"total": 8.0, "scenes": [{"start": 0.0, "dur": 8.0}]}
    n = make_scenes(job, proj, script, timing, lambda i: False, 0.45, log=print)
    f = proj / "assets" / "flow" / "scene-1.mp4"
    if n and f.exists():
        keep = ROOT / ".render-stage"
        keep.mkdir(exist_ok=True)
        shutil.copy(f, keep / "code3d-demo.mp4")
        for h in (job / "code3d").glob("scene-1.html"):
            shutil.copy(h, keep / "code3d-demo.html")
        print("Đã xong:", keep / "code3d-demo.mp4")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if n else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    if "--demo" in sys.argv:
        sys.exit(_demo(sys.argv[sys.argv.index("--demo") + 1]))
    print(__doc__)
    print("Trạng thái:", status() or "sẵn sàng")
