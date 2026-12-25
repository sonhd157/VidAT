"""Chọn model + effort của Claude Code (`claude -p`) cho từng tác vụ.

Mặc định là bảng DEFAULTS bên dưới (đề xuất; theo thế hệ 5.6: effort medium ≈ high của 5.5, mức cao nhất chỉ là opus/medium); người dùng sửa ở tab Cài đặt, lưu vào lab/llm.json (không commit).
Model để trống = mặc định của Claude Code trên máy; effort để trống = mặc định của model.
Mọi chỗ gọi `claude -p` lấy cờ qua `flags(task)` hoặc `cmd(task, ...)`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

CFG = Path(__file__).resolve().parent / "llm.json"
MODELS = ["", "opus", "sonnet", "haiku", "fable"]
EFFORTS = ["", "low", "medium", "high", "xhigh", "max"]
# Chế độ gọn ("lean"): mỗi lệnh `claude -p` mặc định nạp ~85.000 token nền (mọi MCP, skill, lời nhắc hệ thống của Claude Code) dù việc
# chỉ là viết một đoạn JSON. Gọn = không MCP, không skill, lời nhắc hệ thống ngắn: còn ~1.000-4.000 token nền (đo ngày 22/12/2026).
# Công cụ Read/WebSearch/WebFetch của qa.py và sources.py vẫn chạy. Tắt: tab Cài đặt hoặc llm.json {"lean": false}.
LEAN_PROMPT = ("Bạn là trợ lý viết nội dung cho công cụ làm video VidAT. Làm đúng yêu cầu trong lời nhắc, viết tiếng Việt đầy đủ dấu "
               "khi lời nhắc yêu cầu. Khi lời nhắc đòi JSON thì chỉ trả về JSON hợp lệ, không giải thích thêm.")
LEAN_FLAGS = ["--strict-mcp-config", "--disable-slash-commands"]
FALLBACK = "sonnet"  # model chính bận/hết lượt thì Claude Code tự chuyển sang model này (chỉ khi chọn opus/fable)

# tác vụ: (tên hiển thị, model, effort, lý do)
DEFAULTS: dict[str, tuple[str, str, str, str]] = {
    "script": ("Viết kịch bản", "opus", "medium", "lõi chất lượng video: giọng văn, mạch, chống rập khuôn"),
    "review": ("Biên tập + kiểm chứng kịch bản", "opus", "medium", "bắt lỗi sai sự thật, rủi ro chính sách"),
    "hook": ("Thử câu mở đầu", "sonnet", "low", "viết vài phương án ngắn rồi chấm"),
    "qa": ("Kiểm tra ảnh/clip AI", "sonnet", "medium", "xem ảnh, nhiều lượt đọc file"),
    "sources": ("Tìm nguồn chính thức", "sonnet", "medium", "tìm web nhiều lượt, cần đọc kỹ nguồn"),
    "code3d_plan": ("Cảnh code: lên ý hình cho mọi cảnh", "opus", "medium", "một lượt cho cả video: đa dạng, không lặp"),
    "code3d": ("Cảnh code: viết mã vẽ từng cảnh", "sonnet", "medium", "làm ~50 cảnh mỗi video nên dùng Sonnet; chưa vừa ý thì nâng lên opus/medium"),
    "dossier": ("Cắt lớp: tìm bản đo vẽ công trình", "opus", "medium", "chọn đúng công trình, đọc nhiều nguồn; sai số liệu là sai cả video"),
    "cut_model": ("Cắt lớp: dựng mô hình 3D", "opus", "medium", "một lượt cho cả video, quyết định chất lượng hình"),
    "cut_check": ("Cắt lớp: xem ảnh và sửa", "opus", "medium", "xem ảnh chụp thử để bắt lỗi mô hình, góc máy"),
    "cut_shots": ("Cắt lớp: lên cú máy mọi cảnh", "opus", "medium", "một lượt cho khoảng 24 cảnh"),
    "motion": ("Đồ họa chuyển động", "sonnet", "low", "chọn mẫu + điền chữ"),
    "thumb": ("Thumbnail", "sonnet", "low", "chữ ngắn, chọn ảnh"),
    "kit": ("Bộ kiếm tiền (bình luận ghim, PDF)", "sonnet", "low", "viết ngắn theo mẫu"),
    "seo": ("SEO video (từ khóa, tiêu đề, tags)", "sonnet", "low", "theo mẫu, có dữ liệu gợi ý"),
    "frames": ("Soát khung hình trước khi đăng", "sonnet", "medium", "đọc ảnh; chỉ báo lỗi người xem nhận ra"),
    "ads": ("Kiểm tra thân thiện quảng cáo", "sonnet", "medium", "đọc kỹ chính sách; sai thì mất tiền quảng cáo"),
    "revise": ("Sửa theo ghi chú người duyệt", "sonnet", "medium", "sửa đúng chỗ, giữ phần còn lại"),
    "shorts": ("Cắt Shorts từ video dài", "sonnet", "low", "chọn đoạn hay"),
    "localize": ("Dịch/chuyển ngữ video", "sonnet", "medium", "dịch tự nhiên, giữ nghĩa"),
    "byproducts": ("Bài viết, carousel, podcast", "sonnet", "low", "viết lại từ kịch bản đã có"),
    "seo_site": ("Cụm bài SEO website", "sonnet", "medium", "bài dài, cần cấu trúc tốt"),
    "niche": ("Tìm ngách", "opus", "medium", "quyết định chiến lược, làm ít lần"),
    "analyze": ("Phân tích kênh đối thủ", "opus", "low", "đọc nhiều số liệu, rút ý"),
    "plan": ("Lịch nội dung", "opus", "medium", "lên series, góc nhìn cho cả tháng"),
    "learn": ("Học từ số liệu kênh", "opus", "low", "rút bài học từ số liệu thật"),
    "optimize": ("Tối ưu video đã đăng", "sonnet", "low", "đề xuất tiêu đề/thumbnail mới"),
    "audit": ("Kiểm tra rập khuôn", "sonnet", "medium", "so các kịch bản với nhau"),
    "profile": ("Hồ sơ kênh", "sonnet", "low", "làm một lần cho mỗi kênh"),
    "comments": ("Bình luận (nháp trả lời, ý tưởng)", "haiku", "low", "câu ngắn, nhiều; người dùng tự gửi"),
    "cast": ("Đọc mô tả nhân vật", "haiku", "low", "tách thông tin đơn giản"),
    "other": ("Việc khác", "sonnet", "low", "chỗ gọi chưa gắn tác vụ"),
}

# module gọi analyzer.ask_claude -> tác vụ (khi chỗ gọi không ghi rõ task)
MODULE_TASK = {"gate": "frames", "adsafe": "ads", "analytics": "learn", "analyzer": "analyze", "audit": "audit", "byproducts": "byproducts",
               "cast": "cast", "comments": "comments", "groups": "profile", "localize": "localize", "monetize": "kit",
               "niche": "niche", "optimize": "optimize", "planner": "plan", "revise": "revise", "seo": "seo",
               "seo_site": "seo_site", "shorts_from_long": "shorts", "thumbmaker": "thumb", "motion": "motion",
               "explainer": "code3d", "qa": "qa", "sources": "sources"}


def load() -> dict[str, dict[str, str]]:
    """{task: {"model": ..., "effort": ...}}: đề xuất, ghi đè bằng llm.json."""
    out = {k: {"model": v[1], "effort": v[2]} for k, v in DEFAULTS.items()}
    try:
        user = json.loads(CFG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        user = {}
    for k, v in (user.get("tasks") or {}).items():
        if k in out and isinstance(v, dict):
            if v.get("model", None) in MODELS:
                out[k]["model"] = v["model"]
            if v.get("effort", None) in EFFORTS:
                out[k]["effort"] = v["effort"]
    return out


def lean_on() -> bool:
    try:
        return json.loads(CFG.read_text(encoding="utf-8")).get("lean", True) is not False
    except (OSError, ValueError):
        return True


def save(tasks: dict[str, dict[str, str]], lean: bool | None = None) -> None:
    clean = {k: {"model": v.get("model", ""), "effort": v.get("effort", "")} for k, v in tasks.items()
             if k in DEFAULTS and v.get("model", "") in MODELS and v.get("effort", "") in EFFORTS}
    lean = lean_on() if lean is None else lean
    CFG.write_text(json.dumps({"lean": lean, "tasks": clean}, ensure_ascii=False, indent=2), encoding="utf-8")


def reset() -> None:
    CFG.unlink(missing_ok=True)


def task_from_caller(depth: int = 2) -> str:
    """Đoán tác vụ từ module đã gọi (vd seo.py -> seo)."""
    try:
        f = sys._getframe(depth)
        name = Path(f.f_code.co_filename).stem
    except (ValueError, AttributeError):
        return "other"
    return MODULE_TASK.get(name, "other")


def flags(task: str | None) -> list[str]:
    c = load().get(task or "other") or load()["other"]
    out = []
    if c["model"]:
        out += ["--model", c["model"]]
        if c["model"] in ("opus", "fable"):
            out += ["--fallback-model", FALLBACK]
    if c["effort"]:
        out += ["--effort", c["effort"]]
    return out


def cmd(task: str | None, *extra: str) -> list[str]:
    """["claude", "-p", "--no-session-persistence", <gọn>, <model/effort>, *extra]."""
    lean = ["--system-prompt", LEAN_PROMPT, *LEAN_FLAGS] if lean_on() else []
    return ["claude", "-p", "--no-session-persistence", *lean, *flags(task), *extra]


# ---------------------------------------------------------------- hết lượt Claude
class ClaudeLimit(BaseException):
    """Hết lượt Claude (giới hạn 5 giờ/tuần) khi đang chạy pipeline. Cố ý kế thừa BaseException để các `except Exception` "bỏ qua
    bước phụ" rải trong mã KHÔNG nuốt nó: video dừng đúng chỗ, ghi trạng thái chờ rồi làm tiếp sau (pipeline.main bắt riêng)."""

    def __init__(self, msg: str = "", reset_at: str = ""):
        super().__init__(msg)
        self.msg, self.reset_at = msg, reset_at


class ClaudeLimitError(RuntimeError):
    """Cùng sự việc nhưng ngoài pipeline (thao tác trên giao diện): lỗi thường để giao diện báo cho người dùng."""


EXIT_LIMIT = 77  # mã thoát của pipeline.py khi dừng vì hết lượt Claude
LIMIT_RE = re.compile(r"usage limit|limit reached|hit your limit|reached your .{0,30}limit|5-hour limit|weekly limit|session limit|"
                      r"quota (?:exceeded|exhausted)|out of (?:extra )?usage|credit balance|rate limit|hết lượt", re.I)
_probe_lock = threading.Lock()
_limit_state: dict = {"until": 0.0, "msg": "", "reset": ""}


def _reset_hint(text: str) -> str:
    """Giờ có lại lượt nếu thông báo của Claude Code có ghi (dạng epoch sau dấu | hoặc 'resets 3pm'); không thì để trống."""
    m = re.search(r"\|\s*(\d{10})\b", text)
    if m:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(int(m.group(1))))
    m = re.search(r"resets?\s+(?:at\s+)?([0-9]{1,2}(?::[0-9]{2})?\s*(?:am|pm)?(?:\s*\([^)]*\))?)", text, re.I)
    return m.group(1).strip() if m else ""


def _raise_limit(text: str):
    text = re.sub(r"\s+", " ", text).strip()[:300]
    reset = _reset_hint(text)
    _limit_state.update(until=time.time() + 300, msg=text, reset=reset)
    msg = "Hết lượt Claude, chờ" + (f" (có lại khoảng {reset})" if reset else "") + (f": {text}" if text else "")
    if os.environ.get("VIDAT_JOB"):  # đang trong pipeline
        raise ClaudeLimit(msg, reset)
    raise ClaudeLimitError(msg)


def _probe_ok() -> bool:
    """Gọi thử một câu rất ngắn (haiku): còn lượt thì trả lời được."""
    try:
        r = subprocess.run(["claude", "-p", "--no-session-persistence", "--max-turns", "1", "--tools", "", "--model", "haiku",
                            "--system-prompt", LEAN_PROMPT, *LEAN_FLAGS], input="Trả lời đúng một từ: OK", capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=90)
    except Exception:  # noqa: BLE001
        return True  # không thử được thì không kết luận hết lượt
    if r.returncode == 0 and r.stdout.strip() and not LIMIT_RE.search(r.stdout[:200]):
        return True
    _raise_text = (r.stdout + " " + r.stderr).strip()
    _limit_state["probe_text"] = _raise_text
    return False


def check(r) -> None:
    """Gọi ngay sau mỗi lệnh `claude -p` (r = CompletedProcess). Hết lượt thì ném ClaudeLimit/ClaudeLimitError, còn lại không làm gì.
    Nhận biết: thông báo giới hạn trong đầu ra (khi lệnh lỗi hoặc đầu ra ngắn), hoặc đầu ra rỗng/lệnh lỗi rồi gọi thử một câu
    ngắn cũng không được. Thử giả lập: đặt biến môi trường VIDAT_FAKE_LIMIT=1."""
    if os.environ.get("VIDAT_FAKE_LIMIT") == "1":
        _raise_limit("Claude AI usage limit reached|" + str(int(time.time()) + 3600) + " (giả lập)")
    out, err = (getattr(r, "stdout", "") or ""), (getattr(r, "stderr", "") or "")
    rc = getattr(r, "returncode", 0)
    text = f"{out[:500]} {err[:500]}"
    short_text = len(out.strip()) < 300 and not out.lstrip().startswith(("{", "["))  # JSON hợp lệ thì không phải thông báo giới hạn
    if (rc != 0 or short_text) and LIMIT_RE.search(text):
        _raise_limit(text)
    if rc != 0 or not out.strip():
        if time.time() < _limit_state["until"]:  # vừa xác nhận hết lượt cách đây ít phút: khỏi thử lại
            _raise_limit(_limit_state["msg"])
        with _probe_lock:
            if not _probe_ok():
                _raise_limit(_limit_state.get("probe_text", "") or text)


def table() -> list[list[str]]:
    """Bảng cho giao diện: [tên tác vụ, model, effort, đề xuất, lý do]."""
    cur = load()
    return [[v[0], cur[k]["model"], cur[k]["effort"], f"{v[1]} / {v[2]}", v[3]] for k, v in DEFAULTS.items()]


def save_table(rows) -> str:
    """Lưu bảng giao diện (list hàng hoặc DataFrame). Trả thông báo."""
    if hasattr(rows, "values"):
        rows = rows.values.tolist()
    by_label = {v[0]: k for k, v in DEFAULTS.items()}
    tasks, bad = {}, []
    for r in rows:
        k = by_label.get(str(r[0]).strip())
        if not k:
            continue
        m, e = str(r[1] or "").strip().lower(), str(r[2] or "").strip().lower()
        if m not in MODELS or e not in EFFORTS:
            bad.append(f"{r[0]} ({m or '-'}/{e or '-'})")
            continue
        tasks[k] = {"model": m, "effort": e}
    save({**load(), **tasks})
    msg = "✅ Đã lưu. Áp dụng cho lần gọi Claude tiếp theo (không cần khởi động lại)."
    if bad:
        msg += (" ⚠ Bỏ qua (giá trị không hợp lệ): " + "; ".join(bad)
                + f". Model: {', '.join(m for m in MODELS if m)} hoặc để trống; effort: {', '.join(e for e in EFFORTS if e)} "
                  "hoặc để trống.")
    return msg
