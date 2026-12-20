"""Đăng video lên Facebook Page của chủ đề chính qua Graph API chính thức (Meta).

Thiết lập một lần cho mỗi chủ đề (bạn tự làm, tool không đăng nhập thay):
  1. developers.facebook.com -> tạo app (loại Business), thêm sản phẩm "Facebook Login for Business".
  2. Graph API Explorer: chọn app + Page của bạn, cấp quyền pages_show_list, pages_read_engagement,
     pages_manage_posts, publish_video -> lấy Page access token (đổi sang token dài hạn).
  3. Dán Page ID + token vào tab Chủ đề chính -> Facebook. Token lưu ở topics/<id>/facebook.json (không lên git).

    python facebook_upload.py check <chủ-đề-id>
    python facebook_upload.py upload <video-slug> [--publish] [--dry-run]

Mặc định đăng dạng NHÁP (Reels: video_state=DRAFT; video dài: published=false) để bạn xem lại trên Meta Business Suite.
Shorts -> Reels (/video_reels, 3 bước start/upload/finish); video dài -> /videos.
Reels theo tài liệu Meta (developers.facebook.com/docs/video-api/guides/reels-publishing, đọc 20/12/2026): 3-90 giây,
24-60 hình/giây, dọc 9:16 (tối thiểu 540x960), tối đa 30 Reels đăng qua API mỗi 24 giờ cho một Page; khai báo AI bằng
is_ai_generated=true (tool luôn bật vì video có giọng đọc/hình AI).
Tự đăng Reels nháp sau khi duyệt: bật ở tab Chủ đề chính (facebook.json "auto"), chạy sau khi có bản render cuối.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
from storage import JOBS  # noqa: E402
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402

API = os.environ.get("VIDAT_FB_API", "v27.0")
REELS_PER_DAY = 30
REELS_MIN_S, REELS_MAX_S = 3, 90
GRAPH = f"https://graph.facebook.com/{API}"
GRAPH_VIDEO = f"https://graph-video.facebook.com/{API}"


class NeedSetup(Exception):
    pass


def cfg_file(tid: str) -> Path:
    return ROOT / "topics" / tid / "facebook.json"


def load_cfg(tid: str) -> dict:
    f = cfg_file(tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _err(r: requests.Response) -> str:
    try:
        e = r.json().get("error", {})
        return f"{e.get('message', r.text[:200])} (mã {e.get('code')})"
    except Exception:  # noqa: BLE001
        return r.text[:200]


def save_cfg(tid: str, page_id: str, token: str) -> str:
    """Kiểm tra token đúng Page rồi lưu. Trả tên Page."""
    T.require(tid)
    page_id, token = (page_id or "").strip(), (token or "").strip()
    if not page_id or not token:
        raise NeedSetup("Cần cả Page ID và Page access token.")
    r = requests.get(f"{GRAPH}/{page_id}", params={"fields": "id,name", "access_token": token}, timeout=30)
    if r.status_code != 200:
        raise NeedSetup("Facebook từ chối: " + _err(r))
    info = r.json()
    if info.get("id") != page_id:
        raise NeedSetup(f"Token trả về Page {info.get('id')}, không phải {page_id}.")
    f = cfg_file(tid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"page_id": page_id, "page_name": info.get("name", ""), "token": token,
                             "auto": bool(load_cfg(tid).get("auto")),
                             "saved": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return info.get("name", page_id)


def set_auto(tid: str, on: bool) -> None:
    c = load_cfg(tid)
    if not c.get("token"):
        raise NeedSetup("Kết nối Facebook Page cho chủ đề này trước.")
    c["auto"] = bool(on)
    cfg_file(tid).write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")


def probe(video: Path) -> dict:
    import subprocess

    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(video)],
                       capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    st = (d.get("streams") or [{}])[0]
    num, _, den = str(st.get("r_frame_rate", "0/1")).partition("/")
    return {"w": int(st.get("width") or 0), "h": int(st.get("height") or 0),
            "fps": float(num or 0) / float(den or 1), "dur": float((d.get("format") or {}).get("duration") or 0)}


def reel_problems(v: dict) -> list[str]:
    """Video có đạt yêu cầu Reels của Meta không."""
    out = []
    if not REELS_MIN_S <= v["dur"] <= REELS_MAX_S:
        out.append(f"dài {v['dur']:.0f} giây (Reels cần {REELS_MIN_S}-{REELS_MAX_S} giây)")
    if not 24 <= v["fps"] <= 60:
        out.append(f"{v['fps']:.0f} hình/giây (Reels cần 24-60; bản xem nhanh 12 hình/giây chưa đăng được)")
    if v["w"] < 540 or v["h"] < 960 or v["w"] > v["h"]:
        out.append(f"khung {v['w']}x{v['h']} (Reels cần dọc, tối thiểu 540x960)")
    return out


def _posts_file(tid: str) -> Path:
    return ROOT / "topics" / tid / "facebook-posts.json"


def reels_last_24h(tid: str) -> int:
    f = _posts_file(tid)
    ts = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    now = datetime.now()
    return sum(1 for t in ts if (now - datetime.fromisoformat(t)).total_seconds() < 86400)


def _count_reel(tid: str) -> None:
    f = _posts_file(tid)
    ts = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    now = datetime.now()
    ts = [t for t in ts if (now - datetime.fromisoformat(t)).total_seconds() < 7 * 86400] + [now.isoformat(timespec="seconds")]
    f.write_text(json.dumps(ts), encoding="utf-8")


def reel_caption(job: Path, meta: dict) -> str:
    """Chú thích Reels: bản viết riêng cho Reels (sản phẩm phụ) nếu có, luôn kèm câu khai báo AI."""
    f = job / "social" / "reels.txt"
    text = f.read_text(encoding="utf-8").strip() if f.exists() else ""
    if not text:
        return caption(meta)
    note = "Nội dung có sử dụng hình ảnh/giọng đọc tạo bằng AI."
    yt = (meta.get("youtube") or {}).get("url")
    return (text + (f"\n\nXem trên YouTube: {yt}" if yt else "") + "\n\n" + note)[:5000]


def check(tid: str) -> str:
    c = load_cfg(tid)
    if not c.get("token"):
        raise NeedSetup(f"Chủ đề '{tid}' chưa kết nối Facebook Page.")
    r = requests.get(f"{GRAPH}/{c['page_id']}", params={"fields": "id,name", "access_token": c["token"]}, timeout=30)
    if r.status_code != 200:
        raise NeedSetup("Token Facebook không dùng được nữa (hết hạn/thu hồi?): " + _err(r))
    if r.json().get("id") != c["page_id"]:
        raise SystemExit("TỪ CHỐI: token không thuộc Page đã gắn cho chủ đề.")
    return r.json().get("name", c["page_id"])


def caption(meta: dict) -> str:
    tags = " ".join("#" + h.lstrip("#").replace(" ", "") for h in meta.get("hashtags", [])[:6]
                    if h.lstrip("#").lower() not in ("shorts", "short", "youtubeshorts"))  # hashtag riêng YouTube
    text = meta.get("description", "").strip()
    text = __import__("re").sub(r"(?<!\w)#(shorts|youtubeshorts)\b", "", text, flags=__import__("re").I).strip()
    note = "Nội dung có sử dụng hình ảnh/giọng đọc tạo bằng AI."
    if note.lower()[:20] not in text.lower():
        text += "\n\n" + note
    return (text + ("\n\n" + tags if tags and tags not in text else "")).strip()[:5000]


def upload(slug: str, publish: bool = False, dry_run: bool = False) -> dict:
    job = JOBS / slug
    meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    tid = T.job_category(job)
    if not tid:
        raise SystemExit("Video chưa gắn chủ đề chính: không biết đăng lên Page nào.")
    if (meta.get("approval") or {}).get("status") != "approved":
        raise SystemExit("Video chưa được duyệt (tab Duyệt).")
    rj = job / "render.json"
    if rj.exists() and json.loads(rj.read_text(encoding="utf-8")).get("mode") == "preview":
        raise SystemExit("Đây là bản xem nhanh; chờ render bản cuối xong rồi đăng.")
    if (meta.get("facebook") or {}).get("id"):
        return meta["facebook"]
    video = job / meta.get("video", f"{slug}.mp4")
    short = meta.get("format", "short") != "long"
    body = {"title": meta.get("title", "")[:250], "description": reel_caption(job, meta) if short else caption(meta)}
    if short:
        bad = reel_problems(probe(video))
        if bad:
            raise SystemExit("Video chưa đạt yêu cầu Reels: " + "; ".join(bad))
        n = reels_last_24h(tid)
        if n >= REELS_PER_DAY:
            raise SystemExit(f"Page đã nhận {n} Reels qua API trong 24 giờ qua (Meta giới hạn {REELS_PER_DAY}); thử lại sau.")
        body["is_ai_generated"] = "true"
    if dry_run:
        print(json.dumps({"endpoint": "video_reels" if short else "videos", "publish": publish,
                          "file": str(video), "size_mb": round(video.stat().st_size / 1e6, 1), **body},
                         ensure_ascii=False, indent=2))
        return {}
    page_name = check(tid)
    c = load_cfg(tid)
    pid, tok = c["page_id"], c["token"]
    if short:
        r = requests.post(f"{GRAPH}/{pid}/video_reels", data={"upload_phase": "start", "access_token": tok}, timeout=60)
        if r.status_code != 200:
            raise SystemExit("Reels start lỗi: " + _err(r))
        vid, url = r.json()["video_id"], r.json()["upload_url"]
        with open(video, "rb") as fh:
            r = requests.post(url, data=fh, timeout=1800, headers={
                "Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(video.stat().st_size)})
        if r.status_code != 200:
            raise SystemExit("Tải video lên lỗi: " + _err(r))
        r = requests.post(f"{GRAPH}/{pid}/video_reels", timeout=120, data={
            "upload_phase": "finish", "video_id": vid, "access_token": tok,
            "video_state": "PUBLISHED" if publish else "DRAFT", **body})
        if r.status_code != 200 or not r.json().get("success", True):
            raise SystemExit("Reels finish lỗi: " + _err(r))
        _count_reel(tid)
    else:
        with open(video, "rb") as fh:
            r = requests.post(f"{GRAPH_VIDEO}/{pid}/videos", timeout=3600, files={"source": (video.name, fh, "video/mp4")},
                              data={"access_token": tok, "published": "true" if publish else "false", **body})
        if r.status_code != 200:
            raise SystemExit("Đăng video lỗi: " + _err(r))
        vid = r.json().get("id")
    info = {"id": vid, "page": page_name, "state": "published" if publish else "draft",
            "at": datetime.now().isoformat(timespec="seconds"), "kind": "reel" if short else "video",
            "ai_label": short}
    if short:  # Meta xử lý video + kiểm tra bản quyền sau khi nhận: hỏi trạng thái vài lần
        import time

        for _ in range(12):
            time.sleep(10)
            s = requests.get(f"{GRAPH}/{vid}", params={"fields": "status", "access_token": tok}, timeout=30)
            st = (s.json().get("status") or {}) if s.status_code == 200 else {}
            if st.get("video_status") in ("ready", "error") or (st.get("processing_phase") or {}).get("status") == "complete":
                break
        info["status"] = {k: st.get(k) for k in ("video_status", "publishing_phase", "copyright_check_status") if st.get(k)}
    meta["facebook"] = info
    (job / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Đã đăng {'Reel' if short else 'video'} lên Page '{page_name}' ({info['state']}), id {vid}")
    return info


def main() -> None:
    ap = argparse.ArgumentParser(description="Đăng video lên Facebook Page của chủ đề chính")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("category")
    u = sub.add_parser("upload")
    u.add_argument("slug")
    u.add_argument("--publish", action="store_true", help="đăng công khai ngay (mặc định: nháp)")
    u.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        if a.cmd == "check":
            print("Page:", check(a.category))
        else:
            upload(a.slug, a.publish, a.dry_run)
    except NeedSetup as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
