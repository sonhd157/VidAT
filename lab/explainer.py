"""Cảnh dựng bằng code cho VidAT: Claude viết phần vẽ (Canvas 2D), bộ dựng trong vendor/explainer-video xuất MP4.

Dùng cho cảnh chưa có ảnh/clip (Flow hết lượt, --no-flow...) mà một hình động có số liệu/sơ đồ sẽ rõ hơn thẻ chữ.
Chạy bằng Node + Chrome + ffmpeg có sẵn trên máy (không cài thêm, không Docker); chỉ cần `playwright-core` trong
vendor/explainer-video/node_modules (~14 MB, `npm install` một lần). Mã Claude viết được lọc trước khi chạy và
trình duyệt bị chặn mọi yêu cầu ra ngoài localhost. Lỗi ở bất kỳ bước nào -> bỏ cảnh đó, pipeline dùng đồ họa (motion.py).

Bật/tắt: công tắc "Cảnh code" của kênh (topics.json `code3d`, mặc định tắt) hoặc từng video (--code3d / --no-code3d);
biến môi trường VIDAT_CODE3D=0 tắt cứng. Mặc định mọi cảnh thiếu hình đều dựng bằng code (dựng song song VIDAT_CODE3D_WORKERS
cảnh, mặc định 3); VIDAT_CODE3D_MAX giới hạn số cảnh mỗi video (0 = không giới hạn).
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
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import styles as ST

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / "vendor" / "explainer-video"
FPS = 30
MAX_SCENES = int(os.environ.get("VIDAT_CODE3D_MAX", "0")) or 10_000  # số cảnh code tối đa mỗi video (0 = mọi cảnh thiếu hình)
WORKERS = max(1, int(os.environ.get("VIDAT_CODE3D_WORKERS", "3")))  # số cảnh dựng cùng lúc (CPU)
KINDS = ("diagram", "chart", "timeline", "draw", "3d")
MAX_3D_RATIO = 0.15  # cảnh 3D chậm và dễ lỗi: tối đa ~15% số cảnh
MIN_SEC, MAX_SEC = 2.0, 45.0  # video dài có cảnh đến gần 40 giây
BG = "#0B0F17"
LAYOUT = 2  # đổi bố cục thì tăng: cảnh đã dựng kiểu cũ trong job/code3d được dựng lại
# cảnh code chỉ vẽ một dải giữa khung video (tiêu đề ở trên, phụ đề ở dưới): (rộng, cao dải, cao video, mép trên dải).
# Khớp với compose.py (.kick.incode, .cap.incode) và khung "band-*" trong vendor/explainer-video/core/runtime/stage.js
BANDS = {"9:16": (1080, 740, 1920, 440), "16:9": (1920, 600, 1080, 240)}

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
import * as SK from "/core/runtime/sketch-fx.js";
import * as FX from "/core/runtime/cinema-fx.js";
import { ExplainerStage } from "/core/runtime/stage.js";
__THREE__
const DUR = __DUR__;
const stage = new ExplainerStage({ id: "scene", title: "scene", duration: DUR, fps: __FPS__, bg: "__BG__" });
const { clamp, lerp, invLerp, remap, smoothstep, Easing, sceneWindow, stagger, springStagger, createRng, noise2D,
  withAlpha, lerpColor, formatNumber, formatCompact, TAU } = M;
function draw(t, st) {
  const { ctx, W, H, safe, isPortrait } = st;
  __BGFILL__
__BODY__
}
stage.start(draw);
</script></body></html>
"""

# Mã Claude viết bị lọc trước khi chạy. Lớp phòng thủ chính vẫn là trình duyệt bị chặn mạng + máy chủ chỉ phục vụ
# thư mục vendor và job/code3d; bộ lọc này chặn lỗi hiển nhiên và các lối thoát hộp cát quen thuộc.
# 1) Cấm ở mọi vị trí (kể cả sau dấu chấm: `(()=>{}).constructor("return window")()` là lối thoát kinh điển).
# (`top`, `self`, `parent`, `frames` không cấm: `safe.top` rất thường gặp, và `window`/`document` đã bị cấm nên chúng vô hại.)
# truy cập thuộc tính bằng chuỗi (obj["x"], f()["x"], a?.["x"]): lối thoát hộp cát. Mảng chữ như ["a", "b"] hoặc return ["a"] thì được.
PROP_STR = (r"(?<![\w$])(?!(?:return|in|of|case|typeof|yield|else|do|void|new|delete|throw|await)\b)[A-Za-z_$][\w$]*\s*\[\s*[\"'`]"
            r"|[)\]]\s*\[\s*[\"'`]|\?\.\s*\[\s*[\"'`]")
FORBIDDEN_ANYWHERE = re.compile(
    r"\b(import|export|eval|Function|constructor|prototype|__proto__|Reflect|Proxy|WebAssembly|require|fetch|"
    r"XMLHttpRequest|WebSocket|EventSource|document|window|globalThis|localStorage|sessionStorage|indexedDB|navigator|"
    r"location|Worker|SharedWorker|postMessage|setTimeout|setInterval|requestAnimationFrame|Date|performance|Image|Audio|"
    r"Video|OffscreenCanvas|createElement|innerHTML|outerHTML|atob|btoa)\b"
    r"|Math\s*\.\s*random|https?:|<\s*/?\s*script|\bon[a-z]+\s*=|" + PROP_STR)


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
    if not body.strip() or len(body) > 26000:
        return "mã rỗng hoặc quá dài (tối đa ~26000 ký tự)"
    if m := FORBIDDEN_ANYWHERE.search(body):
        return f"có thành phần bị cấm: `{m.group(0).strip()}` (không dùng obj['tên'] để truy cập thuộc tính bằng chuỗi; mảng chữ như ['a','b'] thì được)"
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


THREE_BLOCK = """const TH = await import("/core/runtime/three-helpers.js");
const THREE = TH.THREE;
let _g = null;
// một sân khấu 3D dùng chung cả cảnh (tạo ở lần gọi đầu); nền 3D nằm dưới lớp vẽ 2D trong suốt
function three(opts = {}) { return _g || (_g = TH.createThreeStage(stage, Object.assign({ background: "__BG__", alpha: false }, opts))); }"""


# tấm nền bo góc cho phong cách nền sáng/màu: viền ngoài vẫn là nền tối để tiêu đề, phụ đề chữ trắng đọc được
CARD_FILL = ('ctx.fillStyle = "__BG__"; ctx.fillRect(0, 0, W, H); ctx.fillStyle = "__CARD__"; ctx.beginPath(); '
             'ctx.roundRect(12, 6, W - 24, H - 12, 36); ctx.fill();')


def render_html(body: str, dur: float, three: bool = False, card: str | None = None) -> str:
    """three=True: cảnh 3D (nạp three.js, không tô nền 2D vì nền do khung 3D vẽ bên dưới)."""
    return (TEMPLATE.replace("__THREE__", THREE_BLOCK if three else "")
            .replace("__BGFILL__", "" if three else CARD_FILL.replace("__CARD__", card) if card
                     else 'ctx.fillStyle = "__BG__"; ctx.fillRect(0, 0, W, H);')
            .replace("__DUR__", f"{dur:.3f}").replace("__FPS__", str(FPS)).replace("__BG__", BG)
            .replace("__BODY__", body))


def _api_doc() -> str:
    """Chữ ký các hàm vẽ có sẵn, lấy từ chính vendor để luôn khớp phiên bản."""
    out = []
    try:
        src = (ENGINE / "core/runtime/primitives.js").read_text(encoding="utf-8")
        for m in re.finditer(r"export function (draw\w+)\(([^)]*)\)", src, re.S):
            out.append(f"P.{m.group(1)}({re.sub(r'\s+', ' ', m.group(2)).strip()[:150]})")
        for mod, pre in (("sketch-fx", "SK"), ("cinema-fx", "FX")):
            src2 = (ENGINE / f"core/runtime/{mod}.js").read_text(encoding="utf-8")
            for m in re.finditer(r"export function ((?:draw|compute)\w+)\(([^)]*)\)", src2, re.S):
                if m.group(1) in ("drawImpactFlash", "drawPolaroidCard", "drawPaperCutout"):  # cần stage/hàm con: dễ dùng sai
                    continue
                out.append(f"{pre}.{m.group(1)}({re.sub(r'\s+', ' ', m.group(2)).strip()[:150]})")
        mot = (ENGINE / "core/runtime/motion.js").read_text(encoding="utf-8")
        e = re.search(r"export const Easing = \{(.*?)\n\};", mot, re.S)
        if e:
            out.append("Easing: " + ", ".join(sorted(set(re.findall(r"^\s{2}(\w+)\s*[:(]", e.group(1), re.M)))))
    except OSError:
        pass
    return "\n".join(out)


# ------------------------------------------------------------------ lời nhắc

def style_block(style: str, kind: str, accent: str) -> str:
    """Chỉ dẫn phong cách nối vào lời nhắc viết mã; "" khi tự chọn."""
    s = ST.get(style)
    if not s:
        return ""
    text = s["fallback"] if s["dim"] == "3D" and kind != "3d" else s["prompt"]
    ground = (f"Nền khung là tấm màu {s['card']} đã tô sẵn (đừng tô lại): chọn màu chữ và nét tương phản rõ với nền này."
              if s["card"] and kind != "3d" else "Giữ nền tối sẵn có, không tô nền kín khung.")
    return (f"\nPHONG CÁCH BẮT BUỘC của cả video (ưu tiên hơn gợi ý của kiểu cảnh): {s['name']}. {text} {ground}"
            + (f" Màu nhấn của kênh: {accent}." if accent else ""))


CHOOSE = """Bạn là đạo diễn hình cho video {fmt}, ngôn ngữ "{lang}". Dưới đây là các cảnh CHƯA có ảnh/clip: VidAT sẽ dựng MỌI cảnh bằng
hình hoạt họa vẽ bằng code. Với MỖI cảnh dưới đây, nghĩ một hình cụ thể giúp người xem hiểu và nhớ ý của lời đọc.
Với mỗi cảnh trả "kind" là một trong:
- "diagram": sơ đồ, so sánh hai bên, vòng quan hệ, cơ chế/quy trình, danh sách có biểu tượng vẽ.
- "chart": biểu đồ cột/đường/tròn, CHỈ khi lời đọc có số liệu.
- "timeline": đường thời gian, các bước theo thứ tự, một ngày/tuần.
- "draw": minh họa vẽ tay bằng nét bút/phấn/màu nước: nhân vật (người cao tuổi, người thân...) làm việc cụ thể, đồ vật quen thuộc
  (ly nước, đôi giày, ngôi nhà, quả tim, điện thoại), biểu tượng cảm xúc; hợp cho cảnh kể chuyện, ví dụ đời thường, lời khuyên.
- "3d": vật thể/không gian 3D xoay nhẹ (khối nhà, cầu thang, viên thuốc, trái đất...); chỉ khi vật thể thật sự là chủ đề của cảnh,
  TỐI ĐA {n3d} cảnh 3D.{style_note}
Yêu cầu: các cảnh liền nhau KHÔNG được cùng một kiểu bố cục (xen kẽ kind và cách trình bày); không hai cảnh nào giống hệt ý;
cảnh chỉ là câu hỏi/cảm thán thì vẽ một biểu tượng/nhân vật có cảm xúc ("draw") chứ không bỏ trống. Chỉ dùng số liệu có trong lời đọc.
Chỉ trả về MỘT đối tượng JSON, không giải thích:
{{"scenes":[{{"i":số cảnh,"kind":"diagram|chart|timeline|draw|3d","idea":"1-2 câu mô tả hình cần vẽ"}}]}}

Tiêu đề video: {title}
Các cảnh:
{scenes}
"""

CODE = """Bạn viết phần VẼ cho một cảnh video {fmt} (khung vẽ {w}x{h}), ngôn ngữ "{lang}", dài {dur:.1f} giây, bằng Canvas 2D.
Lời đọc của cảnh: "{text}"
Ý hình cần vẽ: {idea}

Trả về DUY NHẤT một khối ```js chứa THÂN hàm `draw(t, st)` (không viết khai báo hàm, không import, không giải thích).
Biến có sẵn: t (giây, 0..{dur:.1f}), DUR, st, ctx, W, H, safe {{x,y,w,h,left,right,top,bottom}}, isPortrait,
M helpers: clamp lerp invLerp remap smoothstep Easing sceneWindow stagger springStagger createRng noise2D withAlpha lerpColor formatNumber formatCompact TAU,
P.* hàm vẽ. Nền {bg} đã được tô sẵn.
Chữ: `st.drawText(text, x, y, {{size, weight, color, align, baseline, alpha, maxWidth}})`, `st.drawParagraph(text, x, y, maxWidth, lineHeight, opts)`, `st.drawChip(label, x, y, opts)`.
Hàm vẽ có sẵn (P.* hạ tầng/biểu đồ, SK.* nét vẽ tay, FX.* nền/hiệu ứng điện ảnh):
{api}
Biến thêm: SK, FX (như P). Ghi chú: SK.drawSketchCharacter(ctx, x, y, scale, pose, t, opts) vẽ người que, pose "idea"|"point"|"confused"|"celebrate" (chỉ
là một lựa chọn; có thể tự vẽ người/đồ vật bằng ctx.beginPath/arc/bezierCurveTo/roundRect với nét dày bo tròn lineCap="round").
Điểm vẽ (points) của SK.drawMarkerStroke/drawChalkStroke là mảng các cặp [x, y] hoặc {{x, y}}; progress 0..1 là phần nét đã vẽ ra.
KIỂU CẢNH: {kind_note}

QUY TẮC BẮT BUỘC:
- Hình là hàm THUẦN của t: cấm Math.random, Date, setTimeout, requestAnimationFrame, document, window, fetch, import. Cần ngẫu nhiên thì `createRng(seed)`.
- Hoạt họa vào/ra theo t (Easing, sceneWindow), giữ khung hình luôn có chuyển động nhẹ; cảnh kết thúc ở trạng thái đọc được.
- Mọi chữ nằm trong `safe`; cỡ chữ >= {minsize}px; chữ ngắn, không chồng nhau. KHÔNG vẽ phụ đề (VidAT tự thêm ở dưới khung).
- Khung {w}x{h} này là TOÀN BỘ vùng của bạn, nằm ở giữa video: tiêu đề, phụ đề, nhãn AI và logo do VidAT đặt NGOÀI khung.
  Bố cục dùng hết khung (ngang, thấp), tính theo `safe`/W/H, mọi chữ và hình quan trọng nằm trong `safe`.
{top_note}
- Số được phép viết trên hình (và chỉ những số này, ngoài 0, 1, 2, 3): {allowed}. KHÔNG tự tính thêm giá trị (kết quả lãi, tổng, phần trăm
  mới), KHÔNG vẽ trục có vạch chia ghi số; muốn thể hiện lượng thì dùng độ cao/độ dài của hình và chỉ ghi các số được phép.
  Không bịa số liệu, tên, mốc thời gian. Giá trị biểu đồ chỉ lấy từ lời đọc.
- KHÔNG vẽ logo, tên thương hiệu, tên kênh hay watermark; không bắt chước tên hay dấu hiệu nhận diện của kênh/nhà sản xuất nào.
- Chữ viết đúng ngôn ngữ "{lang}", có dấu đầy đủ.
{feedback}"""


KIND_NOTES = {
    "diagram": "sơ đồ/so sánh/vòng quan hệ: hình khối bo góc (P.drawCard) nối bằng P.drawFlowEdge, mỗi phần tử hiện lần lượt (stagger), nhãn ngắn.",
    "chart": "biểu đồ hoạt họa (P.drawBarChart/drawLineChart/drawDonutChart), giá trị CHỈ lấy từ lời đọc, mọc dần theo t.",
    "timeline": "đường thời gian/các bước: một trục, mốc hiện lần lượt, mốc quan trọng sáng lên; nhãn ngắn.",
    "draw": ("minh họa vẽ tay: nét dày bo tròn kiểu bút lông/phấn (SK.drawMarkerStroke/drawChalkStroke/drawSketchCircle với progress theo t để nét 'được vẽ ra'), "
             "tô màu nước SK.drawWatercolorWash sau lưng đồ vật, SK.drawRedYarn/drawHalftoneDots làm điểm nhấn. Dựng một CẢNH có nhân vật hoặc "
             "đồ vật quen thuộc đang làm việc cụ thể (không chỉ là một người que đứng yên): thêm chuyển động nhẹ, vài chữ nhãn. "
             "Giữ nền tối sẵn có (nét và màu vẽ phải sáng, rõ trên nền tối); KHÔNG tô nền sáng hay nền kín khung vì mép khung sẽ lộ thành hộp giữa video; có thể thêm FX.drawBokehDust nhẹ."),
    "3d": ("cảnh 3D bằng three.js (đã nạp sẵn: THREE, three(opts) trả {scene, camera, renderer, render(), lights}). KHÔNG tô nền 2D. "
           "Mỗi lần gọi draw: `const g = three({cameraPos:[0,2.5,8], lookAt:[0,0.5,0]});` rồi nếu chưa dựng (`if (!g.built) { g.built = true; ... }`) "
           "thì tạo mesh bằng THREE.BoxGeometry/CylinderGeometry/SphereGeometry/TorusGeometry + THREE.MeshStandardMaterial({color, roughness, metalness}) "
           "và g.scene.add; sau đó đặt vị trí/xoay/tỉ lệ mesh theo t TUYỆT ĐỐI (vd mesh.rotation.y = t*0.6), không cộng dồn; cuối cùng `g.render();`. "
           "Sau g.render() mới vẽ chữ nhãn 2D bằng st.drawText (lớp 2D trong suốt nằm trên). Vật thể đơn giản, đậm màu, đặt giữa vùng cho phép; "
           "cấm tải ảnh/mô hình ngoài. Chữ 2D vẫn theo luật số liệu và vùng cấm. Khung vẽ thấp và ngang: đặt camera z khoảng 9-12 (fov mặc định), vật thể cao không quá ~4 đơn vị để KHÔNG bị cắt mép."),
}


def _top_note(big: str, chapter: str) -> str:
    shown = [f'tiêu đề lớn "{big}" (góc trên-trái, có gạch chân)' if big else "",
             f'nhãn chương "{chapter}" (giữa phía trên)' if chapter else ""]
    shown = ", ".join(x for x in shown if x)
    return (f"- VidAT đã tự hiện phía trên khung vẽ: {shown}. KHÔNG vẽ thêm tiêu đề, nhãn đầu trang hay câu lặp ý đó; "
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
                big: str = "", chapter: str = "", kind: str = "diagram", style: str = "auto", accent: str = "", paper: str = "") -> bool:
    """Viết mã -> lọc -> readcheck -> render ra out/scene-n.mp4. Thử tối đa 2 lần. True nếu có file."""
    out.mkdir(parents=True, exist_ok=True)
    html_f, mp4_f = out / f"scene-{n}.html", out / f"scene-{n}.mp4"
    w, h, full_h, top = BANDS[aspect]
    band = "band-" + aspect
    raw_f = out / f"scene-{n}.band.mp4"
    dur = round(dur * FPS) / FPS
    feedback = ""
    kind = kind if kind in KINDS else "diagram"
    card = (ST.get(style) or {}).get("card")
    for attempt in (1, 2, 3):  # lần 3 dành cho lúc Claude trả rỗng/quá giờ hoặc mã bị từ chối hai lần liền
        if kind == "3d" and attempt == 3:
            log(f"  cảnh {n}: 3D không đạt, chuyển sang minh họa vẽ tay")
            kind, feedback = "draw", ""
        prompt = CODE.format(kind_note=KIND_NOTES[kind] + style_block(style, kind, accent), fmt="ngang 16:9" if aspect == "16:9" else "dọc 9:16", w=w, h=h, lang=lang, dur=dur, text=text,
                             idea=idea, bg=BG, api=_api_doc(), allowed=allowed_numbers(text), top_note=_top_note(big, chapter), minsize=36 if aspect == "16:9" else 44, feedback=feedback)
        try:
            body = _extract(ask_text(prompt))
        except Exception as e:  # noqa: BLE001
            log(f"  cảnh {n} lần {attempt}: Claude lỗi ({str(e)[:120]})")
            continue
        if err := check_code(body, text):
            log(f"  cảnh {n} lần {attempt}: mã không đạt ({err[:160]})")
            feedback = f"\nLẦN TRƯỚC BỊ TỪ CHỐI: {err}. Viết lại, sửa đúng lỗi này.\n"
            continue
        html_f.write_text(render_html(body, dur, three=(kind == "3d"), card=card), encoding="utf-8")
        pr = _node(["core/render/probe.mjs", str(html_f), str(dur), band], 120)  # lỗi chạy thật của mã (hàm không có, sai kiểu...)
        try:
            probe = json.loads(pr.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            probe = {"ready": False, "errors": [(pr.stderr or pr.stdout or "probe không chạy")[-300:]]}
        if not probe.get("ready") or probe.get("errors"):
            why = "; ".join(probe.get("errors") or ["trang không sẵn sàng (có thể lỗi cú pháp)"])[:400]
            log(f"  cảnh {n} lần {attempt}: mã lỗi khi chạy ({why[:200]})")
            feedback = f"\nLẦN TRƯỚC mã LỖI KHI CHẠY: {why}. Chỉ dùng đúng các hàm/biến đã liệt kê ở trên; sửa lỗi này.\n"
            continue
        r = _node(["core/render/readcheck.mjs", str(html_f), "--aspect", band], 240)
        if r.returncode != 0:
            why = _issues(r.stdout) if r.stdout.strip().startswith("{") else (r.stderr or r.stdout)[-400:]
            log(f"  cảnh {n} lần {attempt}: readcheck không đạt ({why[:200]})")
            feedback = f"\nLẦN TRƯỚC readcheck BÁO LỖI: {why}. Sửa (chữ tràn/chồng nhau/khung quá tối hoặc đứng yên).\n"
            continue
        mp4_f.unlink(missing_ok=True)
        r = _node(["core/render/render-video.mjs", str(html_f), "--aspect", band, "--fps", str(FPS),
                   "--duration", f"{dur:.3f}", "--out", str(raw_f)], 1500)
        if r.returncode == 0 and raw_f.exists() and raw_f.stat().st_size > 10_000:  # đặt dải vào khung video đầy đủ
            if paper:  # chế độ ghép: hai dải trống là nền giấy tối (chữ trắng đọc được), khung vẽ bo góc nằm trên
                mask = out / "card-mask.png"
                if not mask.exists():
                    _card_mask(mask, w, h)
                inp = ["-f", "lavfi", "-i", f"color=c=0x{paper[1:]}:s={w}x{full_h}:r={FPS}", "-i", str(raw_f),
                       "-loop", "1", "-framerate", str(FPS), "-i", str(mask)]
                vf = ["-filter_complex",
                      f"[0:v]noise=alls=9:allf=u,vignette=PI/5[bg];[1:v]format=rgba[c];[2:v]format=gray[m];"
                      f"[c][m]alphamerge=shortest=1[fg];[bg][fg]overlay=0:{top}:shortest=1", "-t", f"{dur:.3f}"]
            else:
                inp, vf = ["-i", str(raw_f)], ["-vf", f"pad={w}:{full_h}:0:{top}:color=0x{BG[1:]}"]
            r = subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", *inp, *vf, "-c:v", "libx264", "-crf", "18",
                                "-pix_fmt", "yuv420p", str(mp4_f)], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=600)
            raw_f.unlink(missing_ok=True)
            if r.returncode == 0 and mp4_f.exists():
                return True
        log(f"  cảnh {n}: render lỗi ({(r.stderr or r.stdout)[-300:]})")
        return False
    return False


def _card_mask(path: Path, w: int, h: int) -> None:
    """Mặt nạ bo góc (trùng tấm nền CARD_FILL) để cắt khung vẽ khi đặt lên nền giấy."""
    from PIL import Image, ImageDraw

    im = Image.new("L", (w, h), 0)
    ImageDraw.Draw(im).rounded_rectangle((12, 6, w - 12, h - 6), 36, fill=255)
    im.save(path)


def paper_color(style: str) -> str:
    """Màu nền giấy của chế độ ghép: màu tấm nền của phong cách, làm tối."""
    card = (ST.get(style) or {}).get("card") or "#3A4466"
    return "#" + "".join(f"{round(int(card[i:i + 2], 16) * 0.36):02X}" for i in (1, 3, 5))


# ------------------------------------------------------------------ gọi từ pipeline.stage_compose


def _call(fn, prompt: str, task: str, **kw):
    """Gọi hàm hỏi Claude kèm tên tác vụ (llm.py: model + effort); hàm tự truyền vào không nhận task= thì gọi như cũ."""
    try:
        return fn(prompt, task=task, **kw)
    except TypeError:
        return fn(prompt, **kw)


def make_scenes(job: Path, proj: Path, script: dict, timing: dict, has_media, xfade: float, log=print,
                ask=None, ask_text=None, progress=None, style: str = "auto", accent: str = "",
                style2: str = "none", force=(), paper: bool = False) -> int:
    """Dựng cảnh code cho cảnh thiếu ảnh/clip; chép vào proj/assets/flow/scene-N.mp4 (chỗ pipeline đã dùng cho clip).
    Trả số cảnh có. Cache trong job/code3d (cùng thời lượng thì không dựng lại)."""
    if why := status():
        log(f"Cảnh code: bỏ qua ({why})")
        return 0
    if ask is None or ask_text is None:
        import analyzer
        ask = ask or analyzer.ask_claude
        ask_text = ask_text or analyzer.ask_claude_text
    _ask_text = ask_text

    def ask_text(prompt, _f=_ask_text):  # noqa: F811  (mỗi cảnh viết mã dùng tác vụ "code3d")
        return _call(_f, prompt, "code3d", timeout=900)
    scenes, tms = script.get("scenes", []), timing["scenes"]
    long = script.get("format") == "long"
    aspect, lang = ("16:9" if long else "9:16"), script.get("lang", "vi")
    cand: dict[int, float] = {}
    for i, sc in enumerate(scenes):
        if (sc.get("card") and i not in force) or has_media(i) or i >= len(tms):  # force: chế độ ghép, code vẽ cả cảnh thẻ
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
    st = ST.get(style)
    style = style if st else ST.AUTO
    is3d = bool(st) and st["dim"] == "3D"
    st2 = ST.get(style2) if style2 != style else None  # phong cách phụ cho cảnh số liệu
    style2 = style2 if st2 else ST.NONE
    if plan is not None and (plan.get("v") != 2 or plan.get("style", ST.AUTO) != style
                             or plan.get("style2", ST.NONE) != style2):  # đổi phong cách: lập lại ý hình
        plan = None  # kế hoạch cũ (chỉ vài cảnh, chưa có kiểu): lập lại; cảnh đã dựng cùng thời lượng vẫn dùng lại từ cache
    if plan is None:  # Claude nghĩ hình cho TỪNG cảnh thiếu hình
        picks = {}
        order = list(cand)[:MAX_SCENES]
        max3d = len(order) if is3d else 0 if st else max(1, int(len(order) * MAX_3D_RATIO))
        style_note = "" if not st else (
            f"\nPHONG CÁCH của cả video: {st['name']} ({st['prompt']}). Ý hình phải hợp phong cách này. "
            + ('Mọi cảnh chọn "kind": "3d".' if is3d else 'KHÔNG chọn "3d".'))
        if st2:
            style_note += (f"\nPHONG CÁCH PHỤ: {st2['name']} ({st2['prompt']}), CHỈ cho cảnh mà trọng tâm là số liệu hoặc phép "
                           'tính (thường không quá một phần ba số cảnh). Thêm trường "data": true cho đúng các cảnh đó, cảnh '
                           'khác "data": false.')
        for lo in range(0, len(order), 40):  # lời nhắc không quá dài: 40 cảnh một lượt
            chunk = order[lo:lo + 40]
            lines = "\n".join(f"{i + 1}. ({cand[i]:.0f}s) {str(scenes[i].get('text', ''))[:400]}" for i in chunk)
            try:
                res = _call(ask, CHOOSE.format(fmt="dài 16:9" if long else "ngắn dọc 9:16", lang=lang,
                                               n3d=max3d, style_note=style_note,
                                               title=str(script.get("title", ""))[:120], scenes=lines), "code3d_plan", timeout=900)
                for m in res.get("scenes", []) if isinstance(res, dict) else []:
                    try:
                        i = int(m.get("i")) - 1
                    except (TypeError, ValueError):
                        continue
                    if i in chunk and str(m.get("idea", "")).strip():
                        kind = str(m.get("kind", "diagram")).strip().lower()
                        picks[str(i)] = {"idea": str(m["idea"]).strip()[:400], "kind": kind if kind in KINDS else "diagram",
                                         "data": bool(st2) and m.get("data") is True}
            except Exception as e:  # noqa: BLE001
                log(f"Cảnh code: Claude lên ý hình lỗi ({str(e)[:120]}) ở nhóm cảnh {chunk[0] + 1}-{chunk[-1] + 1}")
        second = [v for v in picks.values() if v.pop("data", False)][:int(len(picks) * ST.MAX_SECOND_RATIO)]
        for v in second:
            v["style"] = style2
        main = [v for v in picks.values() if "style" not in v]
        for v in [v for v in main if v["kind"] == "3d"][max3d:]:  # quá nhiều cảnh 3D (hoặc phong cách 2D): đổi sang vẽ tay
            v["kind"] = "draw"
        if is3d:
            for v in main:
                v["kind"] = "3d"
        for v in second:  # cảnh phụ theo đúng kiểu 2D/3D của phong cách phụ
            v["kind"] = "3d" if st2["dim"] == "3D" else "chart" if v["kind"] == "3d" else v["kind"]
        if not picks:
            log("Cảnh code: Claude không đưa ra ý hình nào, bỏ qua")
            return 0
        plan = {"v": 2, "style": style, "style2": style2, "picks": picks}
        plan_f.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    (proj / "assets" / "flow").mkdir(parents=True, exist_ok=True)
    todo = [(int(k), v) for k, v in plan.get("picks", {}).items() if int(k) in cand]
    kinds = {}
    for _, v in todo:
        kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
    log(f"Cảnh code: {len(todo)} cảnh ({', '.join(f'{k} {n}' for k, n in kinds.items())}), dựng {WORKERS} cảnh cùng lúc")
    done = [0]
    lock = threading.Lock()
    backing = paper_color(style) if paper else ""

    def one(item) -> bool:
        i, v = item
        idea, kind, sid = v["idea"], v["kind"], v.get("style", style)
        mp4, meta = out / f"scene-{i + 1}.mp4", out / f"scene-{i + 1}.json"
        old = json.loads(meta.read_text("utf-8")) if meta.exists() else {}
        cached = mp4.exists() and old.get("layout") == LAYOUT and old.get("style", ST.AUTO) == sid and old.get("paper", "") == backing and abs(old.get("need", 0) - cand[i]) < 0.05
        ok = cached
        if not cached:
            log(f"Cảnh code {i + 1} [{kind}" + (f", {ST.STYLES[sid]['name']}" if sid in ST.STYLES else "") + f"]: {idea[:90]}")
            ok = build_scene(out, i + 1, str(scenes[i].get("text", "")), idea, cand[i], aspect, lang, ask_text, log,
                             big=str(scenes[i].get("big") or ""), chapter=str(scenes[i].get("chapter") or ""), kind=kind,
                             style=sid, accent=accent, paper=backing)
            if ok:
                meta.write_text(json.dumps({"need": cand[i], "idea": idea, "kind": kind, "layout": LAYOUT, "style": sid, "paper": backing}, ensure_ascii=False), encoding="utf-8")
            else:
                log(f"  cảnh {i + 1}: không dựng được, dùng đồ họa chuyển động")
        if ok:
            shutil.copy(mp4, proj / "assets" / "flow" / f"scene-{i + 1}.mp4")
        with lock:
            done[0] += 1
            if progress:
                progress(done[0] / max(1, len(todo)), f"cảnh code {done[0]}/{len(todo)}")
        return ok

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        n_ok = sum(1 for r in ex.map(one, todo) if r)
    log(f"Cảnh code: {n_ok}/{len(todo)} cảnh")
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


GALLERY = ROOT / "docs" / "code-styles.jpg"
SAMPLE = "Để dành 100 nghìn mỗi ngày, sau 10 năm bạn có 365 triệu đồng."


def _gallery(only: list[str]) -> int:
    """Dựng mỗi phong cách một cảnh mẫu (có gọi Claude) rồi ghép thành tấm docs/code-styles.jpg. Ảnh từng kiểu giữ ở
    .render-stage/styles nên chạy lại chỉ dựng kiểu còn thiếu hoặc kiểu được nêu tên."""
    import analyzer
    from PIL import Image, ImageDraw, ImageFont

    if why := status():
        print("KHÔNG CHẠY ĐƯỢC:", why)
        return 1
    keep = ROOT / ".render-stage" / "styles"
    keep.mkdir(parents=True, exist_ok=True)
    w, h, _, top = BANDS["9:16"]

    def one(sid: str) -> None:
        png = keep / f"{sid}.png"
        if png.exists() and sid not in only:
            return
        s = ST.STYLES[sid]
        tmp = Path(tempfile.mkdtemp(prefix="vidat-style-"))
        try:
            ok = build_scene(tmp, 1, SAMPLE, "heo đất nhận đồng tiền mỗi ngày, chồng tiền lớn dần qua 10 năm, đích là 365 triệu",
                             4.0, "9:16", "vi", lambda p: _call(analyzer.ask_claude_text, p, "code3d", timeout=900),
                             lambda m: print(f"[{sid}] {m}"), kind="3d" if s["dim"] == "3D" else "diagram", style=sid,
                             accent="#F2B33D")
            if ok:
                subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-ss", "3.6", "-i", str(tmp / "scene-1.mp4"),
                                "-frames:v", "1", "-vf", f"crop={w}:{h}:0:{top}", str(png)], timeout=120)
            print(f"[{sid}]", "OK" if png.exists() else "LỖI")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        list(ex.map(one, ST.STYLES))
    cols, tw, th, lab = 3, 540, 370, 44
    rows = -(-len(ST.STYLES) // cols)
    sheet = Image.new("RGB", (cols * tw, rows * (th + lab)), "#1B2030")
    d = ImageDraw.Draw(sheet)
    font = ImageFont.truetype("arialbd.ttf", 26)
    for k, (sid, s) in enumerate(ST.STYLES.items()):
        x, y = (k % cols) * tw, (k // cols) * (th + lab)
        d.text((x + 12, y + 8), f"{k + 1}. {s['dim']} · {s['name']}", fill="#FFFFFF", font=font)
        png = keep / f"{sid}.png"
        if png.exists():
            sheet.paste(Image.open(png).convert("RGB").resize((tw, th)), (x, y + lab))
    GALLERY.parent.mkdir(exist_ok=True)
    sheet.save(GALLERY, quality=85)
    print("Đã ghép:", GALLERY)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--gallery" in sys.argv:
        sys.exit(_gallery(sys.argv[sys.argv.index("--gallery") + 1:]))
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    if "--demo" in sys.argv:
        sys.exit(_demo(sys.argv[sys.argv.index("--demo") + 1]))
    print(__doc__)
    print("Trạng thái:", status() or "sẵn sàng")
