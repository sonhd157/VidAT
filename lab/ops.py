"""Vận hành tin cậy: kiểm tra sức khỏe trước khi chạy, báo về điện thoại (tùy chọn), sao lưu cấu hình.

  python ops.py health [--category <id>] [--flow]   # kiểm tra môi trường (--flow: mở Flow kiểm tra đăng nhập)
  python ops.py notify "tiêu đề" "nội dung"         # gửi thử thông báo
  python ops.py backup                              # sao lưu cấu hình vào backups/

Thông báo (ops.json, KHÔNG đưa lên git):
  {"ntfy": {"server": "https://ntfy.sh", "topic": "<tên khó đoán>"},
   "telegram": {"token": "<bot token>", "chat_id": "<chat id>"}}
Chỉ gửi trạng thái ngắn (tên video, xong/lỗi), không gửi nội dung video hay thông tin đăng nhập.
Mọi sự kiện luôn được ghi vào jobs/ops-events.log dù có bật thông báo hay không.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from storage import JOBS  # noqa: E402
CFG = ROOT / "ops.json"
EVENTS = JOBS / "ops-events.log"
BACKUPS = ROOT / "backups"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
IMAGE = "hyperframes-renderer"
MIN_FREE_GB = 8  # video dài 1080p cần vài GB tạm khi render


# ---------------------------------------------------------------- cấu hình
def load_cfg() -> dict:
    return json.loads(CFG.read_text(encoding="utf-8")) if CFG.exists() else {}


def save_cfg(cfg: dict) -> None:
    CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def night_max(cat: str, default: int = 2) -> int:
    """Số video tối đa mỗi lần chạy hàng đợi theo lịch của kênh (ops.json night_max, đặt ở tab Lịch nội dung)."""
    try:
        return max(1, min(10, int(load_cfg().get("night_max", {}).get(cat, default))))
    except (ValueError, TypeError, OSError):
        return default


def set_night_max(cat: str, n: int) -> None:
    cfg = load_cfg()
    cfg.setdefault("night_max", {})[cat] = max(1, min(10, int(n)))
    save_cfg(cfg)


def suggest_topic() -> str:
    """Tên kênh ntfy khó đoán (ai biết tên này đều đọc được thông báo)."""
    return "vidat-" + secrets.token_hex(8)


# ---------------------------------------------------------------- thông báo
def event(level: str, title: str, msg: str = "") -> None:
    JOBS.mkdir(exist_ok=True)
    with EVENTS.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\t{level}\t{title}\t{msg.replace(chr(10), ' | ')}\n")


def notify(title: str, msg: str = "", level: str = "info") -> list[str]:
    """Ghi sự kiện + gửi tới các kênh đã cấu hình. Trả về danh sách kênh đã gửi được (lỗi gửi không làm hỏng việc chính)."""
    event(level, title, msg)
    cfg, sent = load_cfg(), []
    icon = {"error": "⛔", "warn": "⚠", "ok": "✅"}.get(level, "ℹ")
    n = cfg.get("ntfy") or {}
    if n.get("topic"):
        try:
            url = (n.get("server") or "https://ntfy.sh").rstrip("/") + "/" + urllib.parse.quote(n["topic"])
            # header HTTP chỉ nhận ASCII: tiêu đề tiếng Việt nằm trong thân tin
            req = urllib.request.Request(url, data=f"{icon} {title}\n{msg}".strip().encode("utf-8"), method="POST",
                                         headers={"Title": "VidAT", "Priority": "high" if level == "error" else "default",
                                                  "Tags": {"error": "rotating_light", "warn": "warning",
                                                           "ok": "white_check_mark"}.get(level, "clapper")})
            urllib.request.urlopen(req, timeout=15).read()
            sent.append("ntfy")
        except Exception as e:  # noqa: BLE001
            event("warn", "Gửi ntfy lỗi", str(e)[:200])
    t = cfg.get("telegram") or {}
    if t.get("token") and t.get("chat_id"):
        try:
            data = urllib.parse.urlencode({"chat_id": t["chat_id"], "text": f"VidAT {icon} {title}\n{msg}".strip()}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{t['token']}/sendMessage", data=data, timeout=15).read()
            sent.append("telegram")
        except Exception as e:  # noqa: BLE001
            event("warn", "Gửi Telegram lỗi", str(e)[:200].replace(t["token"], "***"))
    return sent


def recent_events(n: int = 30) -> list[str]:
    if not EVENTS.exists():
        return []
    return EVENTS.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]


# ---------------------------------------------------------------- kiểm tra sức khỏe
def _run(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NOWIN,
                              encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return None


def docker_ok() -> bool:
    r = _run(["docker", "info", "--format", "{{.ServerVersion}}"], 25)
    return bool(r and r.returncode == 0 and r.stdout.strip())


def docker_desktop_exe() -> Path | None:
    d = shutil.which("docker")
    cands = []
    if d:  # ...\DockerDesktop\resources\bin\docker.exe -> ...\DockerDesktop\Docker Desktop.exe
        base = Path(d).resolve().parents[2]
        cands += [base / "Docker Desktop.exe", base / "frontend" / "Docker Desktop.exe"]
    cands += [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe",
              Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "DockerDesktop" / "Docker Desktop.exe"]
    return next((c for c in cands if c.exists()), None)


def start_docker(wait_s: int = 240, log=print) -> bool:
    """Docker chưa chạy -> mở Docker Desktop (ứng dụng của bạn) và chờ engine sẵn sàng."""
    if docker_ok():
        return True
    exe = docker_desktop_exe()
    if not exe:
        return False
    log(f"Docker chưa chạy, đang mở Docker Desktop ({exe.name})...")
    subprocess.Popen([str(exe)], creationflags=NOWIN | getattr(subprocess, "DETACHED_PROCESS", 0),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    while time.time() - t0 < wait_s:
        time.sleep(10)
        if docker_ok():
            log(f"  Docker sẵn sàng sau {int(time.time() - t0)} giây")
            return True
    return False


def free_gb(path: Path) -> float:
    return shutil.disk_usage(path).free / 1e9


def flow_login_ok() -> tuple[bool, str]:
    """Mở Chrome riêng của Flow (ẩn) kiểm tra còn đăng nhập. Mất khoảng 15-30 giây."""
    try:
        from flow_client import FlowSession

        with FlowSession(headless=True) as s:
            s.check()
        return True, "còn đăng nhập"
    except Exception as e:  # noqa: BLE001
        return False, str(e).splitlines()[0][:200]


def health(category: str | None = None, flow: bool = False, need_upload: bool = False,
           fix: bool = False, log=print) -> list[dict]:
    """Danh sách {name, level: ok|warn|error, msg, blocks}. blocks: hàng đợi không nên chạy khi mục này lỗi."""
    out: list[dict] = []

    def add(name, level, msg, blocks=False):
        out.append({"name": name, "level": level, "msg": msg, "blocks": blocks and level == "error"})

    ok = docker_ok() or (fix and start_docker(log=log))
    add("Docker", "ok" if ok else "error", "đang chạy" if ok else "chưa chạy: mở Docker Desktop", True)
    if ok:
        r = _run(["docker", "images", IMAGE, "--format", "{{.Tag}}"], 20)
        tags = r.stdout.split() if r and r.returncode == 0 else []
        add("Image render", "ok" if tags else "warn",
            f"có sẵn ({', '.join(tags)})" if tags else f"chưa có {IMAGE}: lần render đầu sẽ tự dựng (lâu hơn)")

    c = shutil.which("claude")
    r = _run([c, "--version"], 30) if c else None
    add("Claude Code", "ok" if r and r.returncode == 0 else "error",
        (r.stdout.strip().splitlines() or ["?"])[0] if r and r.returncode == 0 else "không chạy được lệnh `claude`", True)

    vpy = ROOT / "venv-vieneu" / "Scripts" / "python.exe"
    hub = Path.home() / ".cache" / "huggingface" / "hub" / "models--pnnbao-ump--VieNeu-TTS-v3-Turbo"
    if vpy.exists() and hub.exists():
        add("Giọng VieNeu", "ok", "đã cài, mô hình có sẵn offline")
    else:
        add("Giọng VieNeu", "warn", "chưa cài/chưa tải mô hình (video tiếng Việt sẽ dùng Edge)")
    npx = shutil.which("npx")
    add("Giọng tiếng Anh (Kokoro)", "ok" if npx else "warn",
        "chạy qua hyperframes tts (offline sau lần tải đầu)" if npx else "không thấy npx (Node.js)")

    import storage

    good, why = storage.status()
    add("Thư mục dữ liệu", "ok" if good else "error", why.replace("`", ""), True)
    base = storage.data_root() if good else ROOT
    gb = free_gb(base)
    add(f"Ổ trống ({base.drive or base.anchor})", "ok" if gb >= MIN_FREE_GB * 2 else "warn" if gb >= MIN_FREE_GB else "error",
        f"còn {gb:.1f} GB" + ("" if gb >= MIN_FREE_GB * 2 else f" (nên ≥ {MIN_FREE_GB * 2} GB)"), True)

    prof = ROOT / ".flow-profile"
    if not prof.exists():
        add("Google Flow", "warn", "chưa đăng nhập: hàng đợi sẽ cho video chờ hình (sát giờ đăng thì dựng bằng đồ họa)")
    elif flow:
        good, why = flow_login_ok()
        add("Google Flow", "ok" if good else "warn", why if good else f"{why} -> video chờ hình hoặc dùng đồ họa, đăng nhập lại ở Cài đặt")
    else:
        add("Google Flow", "ok", "có profile (chưa mở kiểm tra đăng nhập)")

    music = list((ROOT / "music").glob("*.mp3")) + list((ROOT / "music").glob("*.m4a")) if (ROOT / "music").exists() else []
    add("Nhạc nền", "ok" if music else "warn", f"{len(music)} bài" if music else "chưa có file trong music/ (video không có nhạc)")

    if category:
        sys.path.insert(0, str(ROOT))
        import topics as T

        cat = T.get(category)
        if not cat:
            add("Chủ đề chính", "error", f"không có chủ đề '{category}'", True)
        else:
            yt = (cat.get("youtube") or {}).get("title")
            add("Kênh YouTube", "ok" if yt else ("error" if need_upload else "warn"),
                f"đã kết nối: {yt}" if yt else "chưa kết nối (chỉ làm video, chưa đăng được)", need_upload)
    return out


def blocking(items: list[dict]) -> list[dict]:
    return [i for i in items if i["blocks"]]


def flow_ok(items: list[dict]) -> bool:
    return next((i["level"] == "ok" for i in items if i["name"] == "Google Flow"), True)


def health_md(items: list[dict]) -> str:
    ic = {"ok": "✅", "warn": "⚠", "error": "⛔"}
    return "\n".join(f"- {ic[i['level']]} **{i['name']}**: {i['msg']}" for i in items)


# ---------------------------------------------------------------- sao lưu
SKIP_NAMES = {"facebook.json", "website.json"}  # token Page Facebook, token website: không sao lưu


def backup(keep: int = 10) -> Path:
    """Sao lưu cấu hình chủ đề, lịch, bài học, trạng thái duyệt/đăng. KHÔNG gồm token (Flow, YouTube, Facebook) hay video."""
    BACKUPS.mkdir(exist_ok=True)
    out = BACKUPS / f"vidat-{datetime.now():%Y%m%d-%H%M%S}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in ("topics.json", "brand.json"):
            if (ROOT / f).exists():
                z.write(ROOT / f, f)
        tdir = ROOT / "topics"
        if tdir.exists():
            for f in tdir.rglob("*"):
                if f.is_file() and f.name not in SKIP_NAMES and f.stat().st_size < 20_000_000:
                    z.write(f, f.relative_to(ROOT))
        if JOBS.exists():
            for d in JOBS.iterdir():
                for name in ("job.json", "meta.json", "script.json", "usage.json"):
                    f = d / name
                    if d.is_dir() and f.exists():
                        z.write(f, Path("jobs") / f.relative_to(JOBS))
    for old in sorted(BACKUPS.glob("vidat-*.zip"))[:-keep]:
        old.unlink(missing_ok=True)
    return out


def list_backups() -> list[str]:
    return sorted((f.name for f in BACKUPS.glob("vidat-*.zip")), reverse=True) if BACKUPS.exists() else []


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Vận hành: kiểm tra, thông báo, sao lưu")
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("health")
    h.add_argument("--category")
    h.add_argument("--flow", action="store_true", help="mở Flow kiểm tra đăng nhập")
    h.add_argument("--fix", action="store_true", help="tự mở Docker Desktop nếu chưa chạy")
    n = sub.add_parser("notify")
    n.add_argument("title")
    n.add_argument("msg", nargs="?", default="")
    sub.add_parser("backup")
    a = ap.parse_args()
    if a.cmd == "health":
        items = health(a.category, flow=a.flow, fix=a.fix)
        print(health_md(items))
        sys.exit(1 if blocking(items) else 0)
    elif a.cmd == "notify":
        s = notify(a.title, a.msg)
        print("Đã gửi qua: " + (", ".join(s) if s else "(chưa cấu hình kênh nào, chỉ ghi jobs/ops-events.log)"))
    elif a.cmd == "backup":
        print(backup())
