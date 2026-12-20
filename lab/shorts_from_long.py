"""Cắt ý từ một video dài thành nhiều Shorts 9:16 (mỗi Short một mẹo/một ý, dẫn về video gốc).

Claude đọc kịch bản video dài đã biên tập, chọn N ý "đứng một mình được", rồi mỗi ý chạy pipeline Shorts như bình
thường (kịch bản mới ngắn gọn, giọng VieNeu, ảnh Flow 9:16 0 credit, kiểm chứng). Short dùng cùng chủ đề chính nên
chỉ đăng được lên đúng kênh.

  python shorts_from_long.py <slug video dài> --count 3
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from storage import JOBS  # noqa: E402
sys.path.insert(0, str(ROOT))
from analyzer import ask_claude  # noqa: E402
import topics as T  # noqa: E402

PROMPT = """Bạn là biên tập viên YouTube. Dưới đây là kịch bản video dài "{title}" của kênh "{channel}".
Chọn {n} ý có thể đứng một mình thành Shorts 30-45 giây hữu ích (một mẹo, một sai lầm hay gặp, một động tác), mỗi ý
khác nhau, đúng nội dung đã kiểm chứng trong kịch bản (không thêm khẳng định y khoa mới).
Với mỗi ý, viết "topic": một câu mô tả chủ đề Short đủ rõ để người viết kịch bản làm tiếp, kèm ý chính phải nói, và
nhắc cuối video mời xem video đầy đủ "{title}" trên kênh.
Chỉ trả JSON: {{"shorts":[{{"topic":"...","why":"vì sao ý này hấp dẫn"}}]}}

KỊCH BẢN:
{body}
"""


def main() -> None:
    argv = sys.argv[1:]
    extra: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description="Cắt Shorts từ video dài")
    ap.add_argument("slug")
    ap.add_argument("--count", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true", help="chỉ in các ý Short, không tạo video")
    a = ap.parse_args(argv)
    job = JOBS / a.slug
    s = json.loads((job / "script.json").read_text(encoding="utf-8"))
    tid = T.job_category(job)
    cat = T.get(tid)
    if not cat:
        sys.exit("Video dài chưa gắn chủ đề chính: gắn trước để Shorts đăng đúng kênh.")
    body = "\n".join(f"- {('[' + sc['chapter'] + '] ') if sc.get('chapter') else ''}{sc['text']}" for sc in s["scenes"])
    res = ask_claude(PROMPT.format(title=s["title"], channel=cat.get("channel") or cat["name"], n=a.count, body=body),
                     timeout=600)
    shorts = res.get("shorts", [])[: a.count]
    for i, sh in enumerate(shorts, 1):
        print(f"{i}. {sh['topic']}\n   ({sh.get('why', '')})", flush=True)
    if a.dry_run:
        return
    for i, sh in enumerate(shorts, 1):
        slug = f"{a.slug}-short{i}"
        print(f"=== Short {i}/{len(shorts)} -> jobs/{slug}", flush=True)
        subprocess.run([sys.executable, "-u", str(ROOT / "pipeline.py"), sh["topic"], "--slug", slug, "--category", tid,
                        "--lang", s.get("lang", "vi"), "--format", "short", "--parent", a.slug, *extra], cwd=ROOT)


if __name__ == "__main__":
    main()
