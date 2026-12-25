"""Âm thanh ngoại cảnh cho video 3D cắt lớp: gió, mưa, biển, sóng đập, sấm, tiếng trong phòng.

Tổng hợp bằng numpy (không tải file, không vướng bản quyền), khớp với từng cú máy trong code3d/shots.json:
sóng đập trùng lúc bọt bắn lên, sấm đi sau chớp (cùng danh sách sét cutaway.strikes()),
trong phòng thì tiếng ngoài trời nghe đục và có tiếng lửa lách tách.

Nghe thử: python ambience.py <thư mục job> <file.wav>
"""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

import numpy as np

import cutaway

SR = 48000
CYCLE = 4.6  # giây giữa hai đợt sóng bắn, giống createSplash


def _noise(rng, n: int, lo: float, hi: float, slope: float = 0.0) -> np.ndarray:
    """Nhiễu trong dải [lo, hi] Hz, mép mềm; slope < 0 thiên về trầm. Trả biên độ hiệu dụng 1."""
    m = 1 << max(1, int(np.ceil(np.log2(max(2, n)))))
    f = np.fft.rfftfreq(m, 1 / SR)
    g = np.maximum(f, 20.0) ** slope
    g *= 1 / (1 + (lo / np.maximum(f, 1.0)) ** 4) / (1 + (f / hi) ** 4)
    x = np.fft.irfft(np.fft.rfft(rng.standard_normal(m)) * g, m)[:n]
    return (x / (x.std() + 1e-12)).astype(np.float32)


def _lfo(t: np.ndarray, rng, *periods: float) -> np.ndarray:
    """Dao động chậm không lặp lại, khoảng 0..1."""
    x = sum(np.sin(2 * np.pi * t / p + rng.uniform(0, 6.28)) for p in periods) / len(periods)
    return 0.5 + 0.5 * x


def _add(buf: np.ndarray, at: float, x: np.ndarray) -> None:
    a = int(at * SR)
    if a < len(buf):
        x = x[max(0, -a): len(buf) - a]
        a = max(0, a)
        buf[a:a + len(x)] += x


def _env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    return (np.minimum(1, t / max(1e-3, attack)) ** 2 * np.exp(-np.maximum(0, t - attack) / decay)).astype(np.float32)


def _crash(rng, power: float) -> np.ndarray:
    """Một con sóng đập: tiếng ầm trầm, rồi bọt nước tung xèo xèo."""
    n = int(3.6 * SR)
    boom = _noise(rng, n, 30, 260, -0.6) * _env(n, 0.07, 0.55) * 1.0
    body = _noise(rng, n, 180, 1400, -0.4) * _env(n, 0.22, 0.7) * 0.7
    hiss = _noise(rng, n, 1500, 8000, -0.2) * np.roll(_env(n, 0.45, 0.9), int(0.18 * SR)) * 0.42
    hiss[: int(0.18 * SR)] = 0
    fade = np.minimum(1, np.linspace(6, 0, n)).astype(np.float32)
    return (boom + body + hiss) * fade * power


def _thunder(rng, near: float) -> np.ndarray:
    """Sấm: tiếng xé ngắn (sét gần) rồi ì ầm kéo dài, dội nhiều đợt."""
    n = int(6.5 * SR)
    t = np.arange(n) / SR
    rumble = _noise(rng, n, 22, 140, -0.9) * _env(n, 0.12, 1.7)
    roll = np.ones(n, np.float32) * 0.35
    for _ in range(6):
        c, w = rng.uniform(0.1, 3.2), rng.uniform(0.09, 0.32)
        roll += (rng.uniform(0.4, 1.0) * np.exp(-((t - c) / w) ** 2)).astype(np.float32)
    mid = _noise(rng, n, 120, 700, -0.5) * _env(n, 0.05, 0.9) * roll * 0.4
    crack = _noise(rng, n, 700, 6000) * _env(n, 0.004, 0.09) * 0.55 * near
    fade = np.minimum(1, np.linspace(4, 0, n)).astype(np.float32)
    return (rumble * roll * 1.25 + mid + crack) * fade


def _lowpass(x: np.ndarray, hz: float) -> np.ndarray:
    m = 1 << int(np.ceil(np.log2(len(x))))
    f = np.fft.rfftfreq(m, 1 / SR)
    return np.fft.irfft(np.fft.rfft(x, m) / (1 + (f / hz) ** 2), m)[: len(x)].astype(np.float32)


def _scene_info(job: Path) -> tuple[list[dict], bool]:
    shots = json.loads((job / "code3d" / "shots.json").read_text("utf-8"))["shots"]
    sea = "K.sea(" in (job / "code3d" / "model.js").read_text("utf-8")
    return shots, sea


def build(job: Path, starts: list[float], total: float, out: Path) -> Path | None:
    """Ghi WAV stereo dài `total` giây. Trả None nếu video không có ngoại cảnh (không biển, không thời tiết)."""
    try:
        shots, sea = _scene_info(job)
    except (OSError, ValueError, KeyError):
        return None
    if len(shots) != len(starts) or not (sea or any(s.get("weather") in ("overcast", "storm") for s in shots)):
        return None
    n = int(total * SR)
    t = np.arange(n, dtype=np.float64) / SR
    ends = starts[1:] + [total]

    def kind(s: dict) -> str:
        w = s.get("weather")
        return w if w in ("overcast", "storm") else ("overcast" if sea and w != "clear" else "quiet")

    def gain(values: list[float]) -> np.ndarray:
        """Âm lượng theo từng cảnh, chuyển mềm trong 0,5 giây."""
        g = np.zeros(n, np.float32)
        for a, b, v in zip(starts, ends, values):
            g[int(a * SR): int(b * SR)] = v
        k = int(0.5 * SR)
        c = np.cumsum(np.concatenate([np.full(k // 2, g[0]), g, np.full(k - k // 2, g[-1])]), dtype=np.float64)
        return ((c[k:] - c[:-k]) / k).astype(np.float32)[:n]

    kinds = [kind(s) for s in shots]
    inside = [any("pos" in q for q in s.get("cam", [])) for s in shots]
    card = [bool(s.get("card")) for s in shots]
    sides = []
    for side in (0, 1):  # hai kênh dùng nhiễu khác nhau cho rộng tiếng
        rng = np.random.default_rng(1234 + side)
        pick = lambda storm, calm, quiet=0.0: gain([{"storm": storm, "overcast": calm, "quiet": quiet}[k] for k in kinds])  # noqa: E731
        wind = (_noise(rng, n, 90, 750, -0.5) * (0.35 + 0.65 * _lfo(t, rng, 7.3, 3.1, 11.7))
                + _noise(rng, n, 480, 620) * (_lfo(t, rng, 5.2, 2.3) ** 4) * 0.4).astype(np.float32)
        rain = (_noise(rng, n, 2200, 9000, -0.2) * (0.8 + 0.2 * _lfo(t, rng, 4.1, 1.7))).astype(np.float32)
        swell = (_noise(rng, n, 35, 520, -0.6) * (0.3 + 0.7 * _lfo(t, rng, 6.7, 4.3) ** 1.5)).astype(np.float32)
        wash = (_noise(rng, n, 500, 3500, -0.4) * (_lfo(t, rng, 5.6, 3.4) ** 3)).astype(np.float32)
        out_air = wind * pick(0.34, 0.12, 0.04) + rain * pick(0.085, 0.0)
        water = (swell * pick(0.42, 0.24) + wash * pick(0.2, 0.09)) if sea else np.zeros(n, np.float32)
        hits = np.zeros(n, np.float32)
        r2 = np.random.default_rng(99)  # hai kênh cùng thời điểm, khác chất tiếng
        if sea:
            for s, k, a, b in zip(shots, kinds, starts, ends):
                sp = s.get("splash")
                if sp:  # đúng lúc bọt bắn lên
                    at = a + float(sp.get("t", 0.15)) * (b - a)
                    while at < b - 0.2:
                        _add(hits, at - 0.05, _crash(rng, 0.95 * min(1.3, 0.5 + float(sp.get("height", 10)) / 20)))
                        at += CYCLE
                elif k != "quiet":  # sóng xa
                    at = a + r2.uniform(0.4, 2.0)
                    while at < b:
                        _add(hits, at, _crash(rng, r2.uniform(0.25, 0.55) if k == "storm" else r2.uniform(0.08, 0.2)))
                        at += r2.uniform(3.2, 6.5)
        outdoor = out_air + water + hits
        thunder = np.zeros(n, np.float32)
        r3 = np.random.default_rng(7)
        for a, hit in zip(starts, cutaway.strikes([s | {"dur": b - q} for s, q, b in zip(shots, starts, ends)], starts)):
            for at in hit:
                near = r3.uniform(0.45, 1.0)
                _add(thunder, a + at + 0.2 + (1 - near) * 1.1, _thunder(rng, near) * float(0.55 + 0.45 * near))
        # trong phòng: ngoài trời nghe đục qua tường đá, thêm tiếng lửa
        wall = gain([1.0 if v else 0.0 for v in inside])
        x = outdoor * (1 - wall) + _lowpass(outdoor, 320) * wall * 0.75 + thunder * (1 - 0.45 * wall) + _lowpass(thunder, 220) * wall * 0.3
        if any(inside):
            crack = np.zeros(n, np.float32)
            for _ in range(int(total * 7)):
                m = int(rng.uniform(0.002, 0.012) * SR)
                _add(crack, rng.uniform(0, total), _noise(rng, m, 1200, 6500) * _env(m, 0.0005, m / SR / 3) * float(rng.uniform(0.04, 0.3) ** 1.5 * 1.6))
            x += (crack + _noise(rng, n, 60, 420, -0.5) * 0.035) * wall
        sides.append(x * gain([0.35 if c else 1.0 for c in card]))
    y = np.stack(sides, 1)
    y = np.tanh(y * 0.55) * 0.9  # nén đỉnh, không vỡ tiếng
    fade = np.minimum(1, np.minimum(t / 0.6, (total - t) / 1.2)).clip(0, 1).astype(np.float32)
    y *= fade[:, None]
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes((y * 32767).astype(np.int16).tobytes())
    return out


if __name__ == "__main__":
    j = Path(sys.argv[1])
    tm = json.loads((j / "timing.json").read_text("utf-8"))
    print(build(j, [s["start"] for s in tm["scenes"]], tm["total"], Path(sys.argv[2])))
