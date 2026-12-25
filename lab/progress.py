"""Tiến độ dựng video: pipeline ghi jobs/<video>/progress.json, giao diện đọc để hiện "video nào đang dựng, bao nhiêu %".

Phần trăm = trọng số các bước đã xong + phần đã làm của bước hiện tại (vd số đoạn render). Chỉ là ước lượng.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from storage import JOBS

LABELS = {"script": "Viết kịch bản", "review": "Biên tập, kiểm chứng", "tts": "Giọng đọc", "media": "Ảnh/clip",
          "qa": "Kiểm tra hình", "compose": "Dựng khung", "check": "Kiểm tra dựng", "render": "Render video",
          "frames": "Soát khung hình",
          "thumb": "Thumbnail", "kit": "Bộ kiếm tiền", "seo": "SEO", "sources": "Nguồn", "meta": "Mô tả đăng",
          "ads": "Kiểm tra quảng cáo", "publish": "Đăng"}
WEIGHT = {"script": 6, "review": 5, "tts": 8, "media": 30, "qa": 3, "compose": 5, "check": 3, "render": 30, "frames": 2,
          "thumb": 2, "kit": 2, "seo": 2, "sources": 2, "meta": 1, "ads": 1, "publish": 1}
STALE_S = 6 * 3600  # không cập nhật quá lâu thì coi như treo/đã chết


def _file(job: Path) -> Path:
    return job / "progress.json"


def _read(job: Path) -> dict:
    try:
        return json.loads(_file(job).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(job: Path, d: dict) -> None:
    d["updated"] = time.time()
    tmp = _file(job).with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _file(job))
    except OSError:
        pass  # tiến độ chỉ để xem, không được làm hỏng việc dựng


def pct_of(stages: list[str], done: set[str] | list[str], cur: str | None, frac: float) -> int:
    tot = sum(WEIGHT.get(s, 1) for s in stages) or 1
    got = sum(WEIGHT.get(s, 1) for s in stages if s in done)
    if cur in stages and cur not in done:
        got += WEIGHT.get(cur, 1) * max(0.0, min(1.0, frac))
    return min(99, int(100 * got / tot))


def start(job: Path, stages: list[str]) -> None:
    old = _read(job)
    ok = {k: v for k, v in (old.get("ok") or {}).items() if k not in stages}  # bước sắp làm lại thì không còn "xong"
    if "ok" not in old:  # job cũ chưa có sổ bước đã xong: suy từ các file đã có, trừ các bước sắp làm lại
        ok = {k: "" for k in _infer_done(job) if k not in stages}
    _write(job, {"pid": os.getpid(), "stages": stages, "done": [], "stage": None, "frac": 0.0, "detail": "",
                 "pct": 0, "state": "run", "started": time.time(), "ok": ok})


def begin(job: Path, stage: str, stages: list[str] | None = None) -> None:
    d = _read(job)
    if stages is not None:
        d["stages"] = stages
    d.update(pid=os.getpid(), stage=stage, frac=0.0, detail="", state="run", stage_started=time.time())
    d.setdefault("started", time.time())
    d["pct"] = pct_of(d.get("stages", [stage]), d.get("done", []), stage, 0)
    _write(job, d)


def step(job: Path, frac: float, detail: str = "") -> None:
    """Tiến độ bên trong bước hiện tại (0-1)."""
    d = _read(job)
    if not d:
        return
    d["frac"], d["detail"] = frac, detail
    d["pct"] = pct_of(d.get("stages", []), d.get("done", []), d.get("stage"), frac)
    _write(job, d)


def end(job: Path, stage: str) -> None:
    d = _read(job)
    if not d:
        return
    if stage not in d.setdefault("done", []):
        d["done"].append(stage)
    d.setdefault("ok", {})[stage] = time.strftime("%Y-%m-%dT%H:%M:%S")  # bền qua các lần chạy: biết phiên trước xong đến đâu
    d.update(frac=0.0, detail="")
    d["pct"] = pct_of(d.get("stages", []), d["done"], None, 0)
    _write(job, d)


def finish(job: Path, state: str = "done", msg: str = "") -> None:
    """state: done | failed | waiting (chờ hình)."""
    d = _read(job)
    if not d:
        return
    d.update(state=state, detail=msg[:200], pct=100 if state == "done" else d.get("pct", 0))
    _write(job, d)


def alive(pid: int) -> bool:
    """Tiến trình PYTHON mang số này còn chạy không. Chỉ xét python*: sau khi tắt máy/bị ngắt, Windows cấp lại số cũ cho
    chương trình khác, khóa hàng đợi/khóa job còn sót sẽ bị tưởng là đang chạy."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FI", "IMAGENAME eq python*", "/NH"], capture_output=True,
                           text=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return str(pid) in r.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def running() -> list[dict]:
    """Các video đang dựng ngay lúc này (tiến trình còn sống, vừa cập nhật)."""
    out = []
    if not JOBS.exists():
        return out
    now = time.time()
    for jf in JOBS.glob("*/progress.json"):
        d = _read(jf.parent)
        if d.get("state") != "run" or now - d.get("updated", 0) > STALE_S or not alive(int(d.get("pid", 0))):
            continue
        d["slug"] = jf.parent.name
        out.append(d)
    return sorted(out, key=lambda x: x.get("started", 0))


def _fmt_t(s: float) -> str:
    s = int(max(0, s))
    return f"{s // 3600}g{s % 3600 // 60:02d}p" if s >= 3600 else f"{s // 60}p{s % 60:02d}s"


def _title(slug: str) -> str:
    try:
        m = json.loads((JOBS / slug / "meta.json").read_text(encoding="utf-8"))
        return m.get("title") or slug
    except (OSError, ValueError):
        return slug


def _bar(pct: int) -> str:
    return (f'<div style="background:#2a2f3a;border-radius:6px;height:10px;margin:4px 0">'
            f'<div style="width:{pct}%;background:#3ddc84;height:10px;border-radius:6px"></div></div>')


def banner() -> str:
    """HTML thanh tiến độ cho giao diện; chuỗi rỗng khi không có video nào đang dựng."""
    rows = []
    for d in running():
        st = d.get("stage")
        el = time.time() - d.get("started", time.time())
        eta = ""
        if 8 <= d["pct"] < 99 and el > 30:
            eta = f" · còn khoảng {_fmt_t(el * (100 - d['pct']) / d['pct'])}"
        det = f" ({d['detail']})" if d.get("detail") else ""
        rows.append(f'<div style="margin:6px 0"><b>{d["slug"]}</b> — {d["pct"]}% · '
                    f'{LABELS.get(st, st or "...")}{det} · đã chạy {_fmt_t(el)}{eta}{_bar(d["pct"])}</div>')
    if not rows:
        return ""
    return ('<div style="border:1px solid #3ddc84;border-radius:8px;padding:6px 12px">'
            f'<b>🎬 Đang dựng {len(rows)} video</b>{"".join(rows)}</div>')


ORDER = ["script", "review", "tts", "media", "qa", "compose", "check", "render", "frames", "thumb", "kit", "seo", "sources", "meta", "ads",
         "publish"]


def _infer_done(job: Path) -> list[str]:
    """Job cũ (chưa có sổ `ok`): bước xong = bước có file kết quả, cộng mọi bước đứng trước nó."""
    def has(*names):
        return all((job / n).exists() for n in names)

    meta = {}
    try:
        meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    art = {"script": has("script.json"), "review": has("review.json"), "tts": has("timing.json", "narration.mp3"),
           "compose": has("project/index.html"), "check": has("check.log"), "render": has("render.json"),
           "thumb": bool(meta.get("thumbnail")) or has("thumbs/list.json"), "kit": has("kit.json"), "seo": has("seo.json"),
           "sources": has("sources.json"), "meta": has("meta.json"), "ads": has("ads.json"), "publish": bool(meta.get("youtube"))}
    hi = max((ORDER.index(k) for k, v in art.items() if v), default=-1)
    return ORDER[:hi + 1]  # pipeline chạy tuần tự: mọi bước đứng trước bước đã có kết quả đều đã đi qua (có bước không tạo file)


def stage_states(slug: str) -> dict:
    """{"states": {bước: done|error|wait|run|todo}, "resume": bước nên chạy tiếp (hoặc None nếu đã xong hết), "why": giải thích}."""
    job = JOBS / slug
    d = _read(job)
    try:
        jd = json.loads((job / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        jd = {}
    ok = set((d.get("ok") or {}).keys()) if "ok" in d else set(_infer_done(job))
    if "meta" in ok:  # video dựng trước khi có bước soát khung hình: không coi là còn dang dở
        ok.add("frames")
    st = {s: ("done" if s in ok else "todo") for s in ORDER}
    why, resume = "", None
    wc, err = jd.get("waiting_claude") or {}, jd.get("last_error") or {}
    running = d.get("state") == "run" and any(x["slug"] == slug for x in running_cached())
    if running and d.get("stage") in st:
        st[d["stage"]] = "run"
        why = "đang dựng"
    elif wc.get("stage") in st:
        resume, why = wc["stage"], "hết lượt Claude, chờ"
        st[resume] = "wait"
    elif err.get("stage") in st:
        resume, why = err["stage"], "lỗi: " + str(err.get("msg", ""))[:120]
        st[resume] = "error"
    elif jd.get("waiting_media"):
        resume, why = "media", "chờ hình Flow"
        st["media"] = "wait"
    elif d.get("state") == "run":  # tiến trình đã chết giữa chừng (tắt máy, đóng cửa sổ...)
        resume, why = d.get("stage") if d.get("stage") in st else None, "bị ngắt giữa chừng (tắt máy hoặc đóng chương trình)"
        if resume:
            st[resume] = "error"
    if resume is None and not running:
        resume = next((s for s in ORDER if st[s] == "todo"), None)
        why = why or ("chưa chạy tới" if resume else "đã xong hết")
    return {"states": st, "resume": resume, "why": why}


def running_cached() -> list[dict]:
    return running()


def status_line(slug: str) -> str:
    """Một dòng trạng thái của một video (dùng ở Thư viện/Duyệt)."""
    d = _read(JOBS / slug)
    if not d:
        return ""
    s = d.get("state")
    if s == "run" and any(x["slug"] == slug for x in running()):
        return f"🎬 Đang dựng: {d.get('pct', 0)}% · {LABELS.get(d.get('stage'), d.get('stage'))}"
    return {"waiting_claude": "⏸ Hết lượt Claude, chờ (làm tiếp từ bước dừng)", "done": "✅ Dựng xong", "failed": f"❌ Dựng lỗi ở bước {LABELS.get(d.get('stage'), d.get('stage'))}",
            "waiting": "⏸ Chờ hình"}.get(s, "⚠ Tiến trình dựng đã dừng giữa chừng" if s == "run" else "")
