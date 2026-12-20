"""Thư mục lưu dữ liệu của tool: video, ảnh, clip, âm thanh, báo cáo phân tích và file tạm.

Mặc định nằm ngay trong lab\\ (jobs\\, analysis\\). Đặt sang ổ khác (vd ổ cứng gắn ngoài) ở tab Cài đặt hoặc:
  python storage.py set "F:\\VidAT-data" [--move]     # --move: chuyển dữ liệu hiện có sang
  python storage.py show
Cấu hình lưu ở lab\\storage.json (không đưa lên git). Cấu hình chủ đề, token, lịch... vẫn nằm trong lab\\.

Ổ ngoài chưa cắm (hoặc đổi ký tự ổ): tool dừng và báo, KHÔNG tự ghi về chỗ khác để dữ liệu không bị chia đôi.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CFG = ROOT / "storage.json"
SUBDIRS = ("jobs", "analysis", "library")  # dữ liệu được chuyển khi đổi thư mục; "tmp" chỉ là file tạm


class StorageMissing(RuntimeError):
    pass


def configured() -> Path | None:
    env = os.environ.get("VIDAT_DATA")
    if env:
        return Path(env)
    if CFG.exists():
        d = json.loads(CFG.read_text(encoding="utf-8")).get("data_dir")
        return Path(d) if d else None
    return None


def data_root() -> Path:
    return configured() or ROOT


DATA = data_root()
JOBS = DATA / "jobs"
ANALYSIS = DATA / "analysis"
LIBRARY = DATA / "library"  # ảnh/clip Flow đã duyệt của từng kênh, dùng lại (library.py); không bị dọn tự động
TMP = DATA / "tmp" if configured() else None  # chỉ đổi thư mục tạm khi đã đặt thư mục riêng


def apply_temp() -> None:
    """File tạm của tiến trình này và mọi tiến trình con (ffmpeg, npx, Claude, Gradio) -> thư mục dữ liệu."""
    if not TMP or not Path(TMP.anchor).exists():
        return
    try:
        TMP.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    for k in ("TEMP", "TMP", "TMPDIR"):
        os.environ[k] = str(TMP)
    os.environ["GRADIO_TEMP_DIR"] = str(TMP / "gradio")
    import tempfile

    tempfile.tempdir = None


apply_temp()


def status() -> tuple[bool, str]:
    """(dùng được không, mô tả)."""
    d = configured()
    if not d:
        return True, f"Mặc định trong thư mục dự án: `{ROOT}`"
    if not Path(d.anchor).exists():
        return False, f"Không thấy ổ `{d.anchor}` (ổ ngoài chưa cắm hoặc đổi ký tự ổ). Thư mục đã đặt: `{d}`"
    if not d.exists():
        return False, f"Không thấy thư mục `{d}` (ổ đã đổi hoặc thư mục bị xóa/đổi tên)"
    try:
        u = shutil.disk_usage(d)
        free = f", còn trống {u.free / 1e9:.0f} GB"
    except OSError:
        free = ""
    return True, f"`{d}`{free}"


def require() -> None:
    ok, msg = status()
    if not ok:
        raise StorageMissing("Thư mục lưu dữ liệu không dùng được: " + msg.replace("`", ""))
    for p in (JOBS, ANALYSIS) + ((TMP,) if TMP else ()):
        p.mkdir(parents=True, exist_ok=True)


def env(base: dict | None = None) -> dict:
    """Biến môi trường cho tiến trình con: file tạm (ffmpeg, npx, Gradio...) nằm trong thư mục dữ liệu."""
    e = dict(os.environ if base is None else base)
    if TMP:
        TMP.mkdir(parents=True, exist_ok=True)
        for k in ("TEMP", "TMP", "TMPDIR"):
            e[k] = str(TMP)
        e["GRADIO_TEMP_DIR"] = str(TMP / "gradio")
    return e


def _size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def set_dir(new: str | Path | None, move: bool = False, log=print) -> Path:
    """Đặt thư mục dữ liệu mới (None/"" = về mặc định). move=True: chép dữ liệu sang, kiểm tra đủ dung lượng rồi mới
    chuyển cấu hình và xóa bản cũ; lỗi giữa chừng thì giữ nguyên bản cũ và cấu hình cũ."""
    old = data_root()
    target = Path(new).expanduser() if new else ROOT
    if not target.is_absolute():
        raise ValueError("Cần đường dẫn đầy đủ, vd F:\\VidAT-data")
    if not Path(target.anchor).exists():
        raise ValueError(f"Không thấy ổ {target.anchor}")
    target = target.resolve()
    if ROOT in target.parents:
        raise ValueError("Thư mục dữ liệu riêng phải nằm ngoài thư mục dự án lab\\")
    lock = old / "jobs" / ".batch.json"
    if lock.exists():
        raise ValueError("Hàng đợi đang chạy: đợi xong rồi hãy đổi thư mục")
    if target == old.resolve():
        log("Thư mục không đổi")
        return target
    target.mkdir(parents=True, exist_ok=True)
    moved: list[tuple[Path, Path]] = []
    if move:
        items = [(old / s / x.name, target / s / x.name) for s in SUBDIRS if (old / s).exists()
                 for x in sorted((old / s).iterdir())]
        clash = [str(b) for a, b in items if b.exists()]
        if clash:
            raise ValueError(f"Thư mục mới đã có {len(clash)} mục trùng tên, vd {clash[0]}. Chọn thư mục trống.")
        need = sum(_size(a) for a, _ in items)
        free = shutil.disk_usage(target).free
        if need > free * 0.95:
            raise ValueError(f"Không đủ chỗ: cần {need / 1e9:.1f} GB, ổ mới còn {free / 1e9:.1f} GB")
        log(f"Chép {len(items)} mục ({need / 1e9:.2f} GB) sang {target}...")
        try:
            for k, (a, b) in enumerate(items, 1):
                b.parent.mkdir(parents=True, exist_ok=True)
                part = b.with_name(b.name + ".partial")
                if a.is_dir():
                    shutil.copytree(a, part)
                else:
                    shutil.copy2(a, part)
                if _size(part) != _size(a):
                    raise OSError(f"bản chép của {a.name} không khớp dung lượng")
                part.rename(b)
                moved.append((a, b))
                log(f"  {k}/{len(items)} {a.parent.name}\\{a.name}")
        except Exception:
            for _, b in moved:  # bỏ bản chép dở, giữ nguyên dữ liệu cũ
                shutil.rmtree(b, ignore_errors=True) if b.is_dir() else b.unlink(missing_ok=True)
            for _, b in items:
                p = b.with_name(b.name + ".partial")
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            raise
    CFG.write_text(json.dumps({"data_dir": "" if target == ROOT else str(target)}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    for s in SUBDIRS:
        (target / s).mkdir(parents=True, exist_ok=True)
    log(f"Đã đặt thư mục dữ liệu: {target}")
    for a, _ in moved:  # đã chép và kiểm xong -> xóa bản cũ
        shutil.rmtree(a, ignore_errors=True) if a.is_dir() else a.unlink(missing_ok=True)
    if moved:
        log(f"Đã chuyển {len(moved)} mục, xóa bản cũ ở {old}")
    if old != ROOT and not move:
        log(f"Dữ liệu cũ vẫn ở {old} (không tự chuyển)")
    return target


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Thư mục lưu dữ liệu của VidAT")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set")
    s.add_argument("path", nargs="?", default="", help="để trống = về mặc định trong lab\\")
    s.add_argument("--move", action="store_true", help="chuyển dữ liệu hiện có sang")
    sub.add_parser("show")
    a = ap.parse_args()
    if a.cmd == "set":
        set_dir(a.path or None, move=a.move)
    else:
        ok, msg = status()
        print(("OK: " if ok else "LỖI: ") + msg.replace("`", ""))
        print(f"jobs: {JOBS}\nanalysis: {ANALYSIS}\ntmp: {TMP or '(tạm của hệ thống)'}")


if __name__ == "__main__":
    main()
