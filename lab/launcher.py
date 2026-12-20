"""Chạy app.py ở nền (không cửa sổ console), ghi log ra app.log và tự khởi động lại nếu app tắt bất thường.

VidAT.bat gọi file này bằng pythonw.exe. Tắt app: nút "Tắt VidAT" trong tab Cài đặt (app thoát với mã 0 -> launcher
dừng theo). App thoát với mã khác 0 (crash) thì khởi động lại sau 3 giây, tối đa 5 lần trong 10 phút.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "app.log"
PY = ROOT / "venv" / "Scripts" / "python.exe"
RESTART = 75  # app thoát với mã này = xin khởi động lại (vd sau khi đổi thư mục lưu dữ liệu)
NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def note(msg: str) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [launcher] {msg}\n")


def main() -> None:
    if LOG.exists() and LOG.stat().st_size > 5_000_000:  # giữ log gọn
        LOG.replace(ROOT / "app.old.log")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    restarts: list[float] = []
    first = True
    while True:
        note("khởi động app.py")
        with LOG.open("a", encoding="utf-8") as out:
            args = [str(PY), "-u", "app.py"] + ([] if first else ["--no-browser"])
            code = subprocess.call(args, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, creationflags=NOWIN)
        first = False
        if code == RESTART:
            note("khởi động lại theo yêu cầu (đổi cài đặt)")
            continue
        if code == 0:
            note("app đã tắt theo yêu cầu")
            return
        now = time.time()
        restarts = [t for t in restarts if now - t < 600] + [now]
        if len(restarts) > 5:
            note(f"app thoát lỗi (mã {code}) quá 5 lần trong 10 phút, dừng hẳn. Xem lỗi phía trên trong app.log")
            return
        note(f"app thoát bất thường (mã {code}), khởi động lại sau 3 giây")
        time.sleep(3)


if __name__ == "__main__":
    main()
