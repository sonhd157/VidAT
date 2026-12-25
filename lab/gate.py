"""Cổng kiểm tra trước khi đăng: soát KHUNG HÌNH của video đã render (chữ đè/bị cắt, khung trống, hình lỗi) và ghi đúng
mốc thời gian cần người duyệt xem vào frames.md (tự thành mục trong checklist duyệt). Không sửa video, không chặn dựng.

Số liệu trong lời đọc đã có sources.py đối chiếu; phần này chỉ xem hình.

  python gate.py <slug> [--force]
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageStat

MAX_FRAMES = 30  # video dài nhiều cảnh: lấy đều, mỗi lần gọi Claude vẫn đọc hết được
BLANK_STD = 6.0  # độ lệch chuẩn điểm ảnh dưới mức này: gần như một màu

PROMPT = """Bạn soát khung hình của một video {kind} trước khi đăng YouTube. Dùng công cụ Read đọc LẦN LƯỢT từng ảnh dưới
đây (mỗi ảnh là một thời điểm trong video, khung đã hoàn thiện kèm phụ đề, nhãn AI, logo nếu có):

{files}

CHỈ báo lỗi người xem chắc chắn nhận ra:
- chữ đè lên chữ, hoặc chữ đè lên phần hình quan trọng làm khó đọc/khó hiểu;
- chữ hoặc hình chính bị cắt mất ở mép khung;
- khung gần như trống (chỉ nền, chưa có gì để xem);
- hình lỗi rõ (vật thể méo, người thiếu/thừa tay, chữ vô nghĩa trong ảnh).
KHÔNG báo góp ý thẩm mỹ, màu sắc, bố cục "có thể đẹp hơn". Hình đang chuyển cảnh mờ chồng nhau thì bỏ qua.
Chỉ trả JSON: {{"issues": [{{"file": "f03.jpg", "problem": "mô tả ngắn bằng tiếng Việt"}}]}} (không lỗi: {{"issues": []}})"""


def clock(sec: float) -> str:
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


def sample_times(timing: dict, limit: int = MAX_FRAMES) -> list[float]:
    """Mỗi cảnh một khung ở 70% thời lượng (lúc đồ họa đã hiện đủ); quá nhiều cảnh thì lấy đều."""
    times = [s["start"] + s["dur"] * 0.7 for s in timing.get("scenes", [])]
    if len(times) > limit:
        times = [times[round(i * (len(times) - 1) / (limit - 1))] for i in range(limit)]
    return times


def is_blank(path: Path) -> bool:
    with Image.open(path) as im:
        w, h = im.size
        mid = im.convert("L").crop((0, int(h * 0.2), w, int(h * 0.75)))  # bỏ dải tiêu đề/phụ đề
        return ImageStat.Stat(mid).stddev[0] < BLANK_STD


def run(job: Path, *, log=print, ask=None, force: bool = False) -> list[dict] | None:
    video, tf = job / f"{job.name}.mp4", job / "timing.json"
    if not video.exists() or not tf.exists():
        log("  chưa có MP4: bỏ qua soát khung hình")
        return None
    out_f = job / "frames.json"
    stamp = f"{video.stat().st_size}-{int(video.stat().st_mtime)}"
    if out_f.exists() and not force:
        old = json.loads(out_f.read_text(encoding="utf-8"))
        if old.get("video") == stamp:
            log("  khung hình của bản MP4 này đã soát")
            return old["issues"]
    timing = json.loads(tf.read_text(encoding="utf-8"))
    d = job / "frames"
    d.mkdir(exist_ok=True)
    for old_frame in d.glob("f*.jpg"):
        old_frame.unlink()
    frames: dict[str, float] = {}
    for n, t in enumerate(sample_times(timing), 1):
        name = f"f{n:02d}.jpg"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale='if(gt(iw,ih),960,540)':-2", str(d / name)], capture_output=True, timeout=120)
        if (d / name).exists():
            frames[name] = t
    if not frames:
        log("  không lấy được khung hình")
        return None
    issues = [{"second": t, "problem": "khung gần như trống"} for f, t in frames.items() if is_blank(d / f)]
    meta_f = job / "script.json"
    long = meta_f.exists() and json.loads(meta_f.read_text(encoding="utf-8")).get("format") == "long"
    log(f"Soát khung hình: Claude xem {len(frames)} khung...")
    res = (ask or _ask)(PROMPT.format(kind="dài ngang 16:9" if long else "Shorts dọc 9:16",
                                      files="\n".join(f"- `{f}` (giây {t:.0f})" for f, t in frames.items())), d)
    for i in res.get("issues", []):
        name = Path(str(i.get("file", ""))).name
        if name in frames and i.get("problem"):
            issues.append({"second": frames[name], "problem": str(i["problem"]).strip()[:200]})
    issues.sort(key=lambda x: x["second"])
    out_f.write_text(json.dumps({"video": stamp, "frames": len(frames), "issues": issues}, ensure_ascii=False, indent=2),
                     encoding="utf-8")
    write_md(job, issues, len(frames))
    log(f"  {len(issues)} chỗ cần xem" + (" -> frames.md" if issues else ""))
    return issues


def write_md(job: Path, issues: list[dict], n: int) -> None:
    lines = [f"# Soát khung hình ({n} khung)", ""]
    lines += [f"- [ ] Hình ở {clock(i['second'])}: {i['problem']}" for i in issues] or ["Không thấy lỗi hình."]
    (job / "frames.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _ask(prompt: str, cwd: Path) -> dict:
    import llm

    __import__("usage").note(claude_calls=1)
    r = subprocess.run(llm.cmd("frames", "--max-turns", "40", "--tools", "Read", "--allowedTools", "Read"),
                       input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                       cwd=str(cwd))
    llm.check(r)
    t = r.stdout
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise RuntimeError("Claude không trả JSON: " + (t or r.stderr)[:300])
    return json.loads(t[a:b + 1])


if __name__ == "__main__":
    from storage import JOBS

    if len(sys.argv) < 2:
        sys.exit("python gate.py <slug> [--force]")
    run(JOBS / sys.argv[1], force="--force" in sys.argv)
