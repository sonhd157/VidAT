"""Bình luận YouTube: đọc (API chính thức), Claude soạn trả lời nháp, gom câu hỏi người xem thành ý tưởng video.

Không tự gửi gì: trả lời chỉ được đăng khi bạn tích chọn và bấm Gửi ở tab Bình luận.

    python comments.py fetch <chủ-đề-id>       # tải bình luận mới của các video đã đăng
    python comments.py draft <chủ-đề-id>       # Claude soạn trả lời cho bình luận chưa trả lời
    python comments.py ideas <chủ-đề-id>       # gom câu hỏi -> topics/<id>/comment-ideas.md
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from storage import JOBS  # noqa: E402
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402
from analytics import published_jobs  # noqa: E402

DRAFT_PROMPT = """Bạn là người quản lý cộng đồng của kênh YouTube "{channel}" ({audience}). Giọng: ấm áp, tôn trọng, ngắn gọn,
xưng "kênh"/"mình", gọi người xem là "bác"/"anh chị"/"bạn" theo cách họ tự xưng. Video: "{title}".
Trả lời bằng ĐÚNG ngôn ngữ người bình luận dùng (bình luận tiếng Anh thì trả lời tiếng Anh tự nhiên, xưng "we"); lý do/ghi
chú cho người duyệt vẫn viết tiếng Việt.

Bình luận chưa trả lời (id: nội dung):
{comments}

Với MỖI bình luận, trả "action":
- "reply": soạn trả lời 1-3 câu, cảm ơn cụ thể theo nội dung (không văn mẫu lặp lại), trả lời câu hỏi bằng thông tin chung
  đúng nguồn chính thống; câu hỏi về trường hợp riêng cần chuyên gia (bệnh, đầu tư, pháp lý...) -> không tư vấn cá nhân,
  khuyên hỏi người có chuyên môn một cách ân cần. Không hứa hẹn, không quảng cáo, không chèn link.
- "skip": spam, quảng cáo, xúc phạm, hoặc không cần trả lời (chỉ emoji). Ghi lý do ngắn.
- "flag": cần chủ kênh tự xem (khiếu nại, thông tin sai cần đính chính, tình huống khẩn cấp -> nhắc gọi số cấp cứu).
{rules}
Đánh dấu "question": true nếu bình luận là câu hỏi/nhu cầu có thể làm video riêng.
Chỉ trả JSON: {{"items": [{{"id": "...", "action": "reply|skip|flag", "reply": "...", "reason": "...", "question": false}}]}}"""

IDEAS_PROMPT = """Kênh YouTube "{channel}" ({audience}). Dưới đây là các câu hỏi/nhu cầu người xem để lại trong bình luận
(video: bình luận). Gom thành tối đa 8 Ý TƯỞNG VIDEO mới có giá trị thật, mỗi ý tưởng trả lời nhiều người hỏi nhất có thể.
Không lặp video đã có: {done}.
Bình luận:
{rows}
Chỉ trả JSON: {{"ideas": [{{"title": "tiêu đề làm việc", "why": "bao nhiêu người hỏi, hỏi gì", "format": "long|short",
"minutes": 6}}]}}"""


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def _file(job: Path) -> Path:
    return job / "comments.json"


def load(job: Path) -> dict:
    f = _file(job)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"threads": {}}


def save(job: Path, data: dict) -> None:
    _file(job).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch(tid: str) -> int:
    import youtube_upload as Y

    yt, cat, ch_title = Y.bound_service(tid)
    my_id = cat["youtube"]["channel_id"]
    new = 0
    for job in published_jobs(tid):
        meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
        vid = meta["youtube"]["id"]
        data = load(job)
        token = None
        while True:
            r = yt.commentThreads().list(part="snippet,replies", videoId=vid, maxResults=100, order="time",
                                         textFormat="plainText", pageToken=token).execute()
            for th in r.get("items", []):
                top = th["snippet"]["topLevelComment"]["snippet"]
                if top.get("authorChannelId", {}).get("value") == my_id:
                    continue
                replied = any(rp["snippet"].get("authorChannelId", {}).get("value") == my_id
                              for rp in (th.get("replies") or {}).get("comments", []))
                old = data["threads"].get(th["id"], {})
                if th["id"] not in data["threads"]:
                    new += 1
                data["threads"][th["id"]] = {**old, "author": top.get("authorDisplayName", ""), "text": top.get("textDisplay", ""),
                                            "at": top.get("publishedAt", ""), "likes": top.get("likeCount", 0),
                                            "replied": replied or old.get("sent", False)}
            token = r.get("nextPageToken")
            if not token or len(data["threads"]) > 500:
                break
        data["video_id"] = vid
        save(job, data)
    log(f"Kênh {ch_title}: {new} bình luận mới")
    return new


def draft(tid: str) -> int:
    from analyzer import ask_claude

    cat = T.require(tid)
    n = 0
    for job in published_jobs(tid):
        data = load(job)
        todo = {k: v for k, v in data["threads"].items() if not v.get("replied") and not v.get("action")}
        if not todo:
            continue
        title = json.loads((job / "meta.json").read_text(encoding="utf-8")).get("title", "")
        items = list(todo.items())
        for k in range(0, len(items), 25):
            chunk = items[k:k + 25]
            res = ask_claude(DRAFT_PROMPT.format(channel=cat["name"], audience=(cat.get("desc") or "")[:200], title=title,
                                                 rules=__import__("groups").block(cat, "comments"),
                                                 comments="\n".join(f"{i}: {v['text'][:500]}" for i, v in chunk)), timeout=400)
            for it in res.get("items", []):
                th = data["threads"].get(str(it.get("id")))
                if th is None:
                    continue
                th.update(action=it.get("action", "flag"), draft=str(it.get("reply") or "").strip(),
                          reason=it.get("reason", ""), question=bool(it.get("question")))
                n += 1
        save(job, data)
    log(f"Đã soạn {n} trả lời/nhận định (chưa gửi gì)")
    return n


def pending(tid: str) -> list[dict]:
    """Các bình luận chưa trả lời (kèm nháp) để hiện ở giao diện."""
    rows = []
    for job in published_jobs(tid):
        data = load(job)
        for k, v in data["threads"].items():
            if not v.get("replied"):
                rows.append({"slug": job.name, "id": k, **v})
    order = {"flag": 0, "reply": 1, None: 2, "skip": 3}
    return sorted(rows, key=lambda r: (order.get(r.get("action"), 2), r.get("at", "")))


def send(tid: str, slug: str, thread_id: str, text: str) -> str:
    """Đăng 1 trả lời (chỉ gọi khi người dùng bấm Gửi)."""
    import youtube_upload as Y

    text = (text or "").strip()
    if not text:
        return "trống"
    yt, _, _ = Y.bound_service(tid)
    yt.comments().insert(part="snippet", body={"snippet": {"parentId": thread_id, "textOriginal": text}}).execute()
    job = JOBS / slug
    data = load(job)
    th = data["threads"].get(thread_id, {})
    th.update(replied=True, sent=True, sent_text=text, sent_at=datetime.now().isoformat(timespec="seconds"))
    data["threads"][thread_id] = th
    save(job, data)
    return "đã gửi"


def ideas(tid: str) -> Path | None:
    from analyzer import ask_claude

    cat = T.require(tid)
    rows, done = [], []
    for job in published_jobs(tid):
        title = json.loads((job / "meta.json").read_text(encoding="utf-8")).get("title", "")
        done.append(title)
        for v in load(job)["threads"].values():
            if v.get("question") or "?" in v.get("text", ""):
                rows.append(f"[{title[:50]}] {v['text'][:300]}")
    if len(rows) < 3:
        log(f"Mới có {len(rows)} câu hỏi từ bình luận, cần ít nhất 3")
        return None
    res = ask_claude(IDEAS_PROMPT.format(channel=cat["name"], audience=(cat.get("desc") or "")[:200],
                                         done="; ".join(done[:40]), rows="\n".join(rows[:200])), timeout=400)
    out = ROOT / "topics" / tid / "comment-ideas.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    L = [f"# Ý tưởng từ bình luận ({datetime.now():%d/%m/%Y})", ""]
    for k, it in enumerate(res.get("ideas", []), 1):
        L.append(f"{k}. **{it.get('title')}** ({it.get('format', 'long')}, ~{it.get('minutes', 6)} phút): {it.get('why', '')}")
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    (out.with_suffix(".json")).write_text(json.dumps(res.get("ideas", []), ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"{len(res.get('ideas', []))} ý tưởng -> {out}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Bình luận YouTube: đọc, soạn trả lời, gom ý tưởng")
    ap.add_argument("cmd", choices=["fetch", "draft", "ideas"])
    ap.add_argument("category")
    a = ap.parse_args()
    {"fetch": fetch, "draft": draft, "ideas": ideas}[a.cmd](a.category)


if __name__ == "__main__":
    main()
