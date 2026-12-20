"""Ghi chi phí từng video (jobs/<video>/usage.json): lượt gọi Claude, credit/ảnh/clip Flow, thời gian từng bước.

pipeline.py đặt biến môi trường VIDAT_JOB; mọi lệnh con (Claude, Flow) ghi vào đúng video đó."""
from __future__ import annotations

import json
import os
from pathlib import Path


def _file() -> Path | None:
    j = os.environ.get("VIDAT_JOB")
    return Path(j) / "usage.json" if j and Path(j).is_dir() else None


def note(stage_seconds: dict | None = None, **inc) -> None:
    f = _file()
    if not f:
        return
    try:
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except Exception:  # noqa: BLE001
        d = {}
    for k, v in inc.items():
        d[k] = round(d.get(k, 0) + v, 2)
    for k, v in (stage_seconds or {}).items():
        d.setdefault("stage_seconds", {})[k] = round(d.get("stage_seconds", {}).get(k, 0) + v, 1)
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
