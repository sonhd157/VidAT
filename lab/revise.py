"""Sửa video theo ghi chú của người duyệt: Claude áp ghi chú vào kịch bản (lời, chữ lớn, prompt hình), chỉ những cảnh bị
đổi mới đọc lại / tạo lại hình, rồi biên tập-kiểm chứng lại và dựng lại video. Video quay về trạng thái "chờ duyệt".

  python revise.py <slug> "Cảnh 12 nói chậm hơn, bỏ chữ 'rẻ tiền'; ảnh cảnh 5 thêm tay vịn"
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from analyzer import ask_claude  # noqa: E402
import review_desk as R  # noqa: E402

PROMPT = """Bạn là biên tập viên video. Người duyệt yêu cầu sửa video "{title}" như sau:

GHI CHÚ CỦA NGƯỜI DUYỆT:
{note}

Kịch bản hiện tại (mỗi cảnh: số, lời đọc, chữ lớn, prompt hình):
{scenes}

Hãy áp đúng ghi chú, sửa ÍT cảnh nhất có thể, giữ giọng văn và độ dài tương đương. Nếu ghi chú nói về hình ảnh thì sửa
"image_prompt" (ảnh) hoặc "flow_prompt" (clip) bằng tiếng Anh, giữ nguyên phong cách và nhân vật. Không thêm khẳng định
y khoa mới. Chỉ trả JSON:
{{"summary": "đã sửa gì (tiếng Việt, 1-3 câu)", "title": "(chỉ khi ghi chú yêu cầu đổi tiêu đề)",
 "revised": [{{"scene": n, "text": "lời MỚI đầy đủ (nếu đổi)", "big": "(nếu đổi)", "image_prompt": "(nếu đổi)",
               "flow_prompt": "(nếu đổi)"}}]}}
"""


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def apply(slug: str, note: str) -> dict:
    job = R.JOBS / slug
    sp = job / "script.json"
    s = json.loads(sp.read_text(encoding="utf-8"))
    rows = []
    for k, sc in enumerate(s["scenes"], 1):
        pic = sc.get("flow_prompt") or sc.get("image_prompt") or ""
        rows.append(f"{k}. {sc['text']} | chữ lớn: {sc.get('big', '')} | hình: {pic[:220]}")
    res = ask_claude(PROMPT.format(title=s.get("title", ""), note=note, scenes="\n".join(rows)), timeout=900)
    changed_text, changed_pic = [], []
    for rv in res.get("revised", []) or []:
        try:
            k = int(rv.get("scene", 0)) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= k < len(s["scenes"]):
            continue
        sc = s["scenes"][k]
        txt = re.sub(r"\s+", " ", str(rv.get("text") or "")).strip()
        if txt and not txt.startswith("(") and txt != sc["text"]:
            sc["text"] = txt
            changed_text.append(k + 1)
        big = str(rv.get("big") or "").strip()
        if big and not big.startswith("("):
            sc["big"] = big
        for key, folder, ext in (("image_prompt", "img", "jpg"), ("flow_prompt", "flow", "mp4")):
            v = str(rv.get(key) or "").strip()
            if v and not v.startswith("(") and v != sc.get(key):
                sc[key] = v
                (job / folder / f"scene-{k + 1}.{ext}").unlink(missing_ok=True)
                if folder == "flow":  # clip mới hỏng thì vẫn có ảnh khớp prompt mới
                    (job / "img" / f"scene-{k + 1}.jpg").unlink(missing_ok=True)
                changed_pic.append(k + 1)
    t = str(res.get("title") or "").strip()
    if t and not t.startswith("("):
        s["title"] = t
    s["reviewed"] = False  # biên tập + kiểm chứng lại phần đã sửa
    s["reviewer_note"] = {"note": note, "scenes": sorted(set(changed_text + changed_pic))}
    (job / "review.json").unlink(missing_ok=True)
    sp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"summary": res.get("summary", ""), "text": changed_text, "pictures": sorted(set(changed_pic))}


def main() -> None:
    ap = argparse.ArgumentParser(description="Sửa video theo ghi chú người duyệt")
    ap.add_argument("slug")
    ap.add_argument("note")
    ap.add_argument("--no-render", action="store_true", help="chỉ sửa kịch bản, chưa dựng lại")
    a = ap.parse_args()
    R.mark_fix(a.slug, a.note)
    log("Claude áp ghi chú vào kịch bản...")
    ch = apply(a.slug, a.note)
    log(f"Đã sửa: {ch['summary']}")
    log(f"  cảnh đổi lời: {ch['text'] or 'không'} | cảnh tạo lại hình: {ch['pictures'] or 'không'}")
    if a.no_render:
        return
    r = subprocess.run([sys.executable, "-u", str(ROOT / "pipeline.py"), "--slug", a.slug, "--from-stage", "review"],
                       cwd=ROOT)
    if r.returncode == 0:
        R.reset_pending(a.slug)
        log("Video đã dựng lại, quay về Hộp duyệt (chờ duyệt).")
    else:
        log("Dựng lại lỗi, xem log phía trên.")
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
