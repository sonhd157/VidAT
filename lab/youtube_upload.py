"""Đăng video lên YouTube qua YouTube Data API v3 chính thức (OAuth, miễn phí).

    python youtube_upload.py auth <chủ-đề-id>          # kết nối kênh YouTube cho một chủ đề chính (mở trình duyệt)
    python youtube_upload.py status <chủ-đề-id>        # xem chủ đề đang nối với kênh nào
    python youtube_upload.py upload <slug> [--privacy private|unlisted|public] [--publish-at 2026-12-25T19:00:00+07:00]
    python youtube_upload.py upload <slug> --dry-run   # chỉ in dữ liệu sẽ gửi, không đăng

Mỗi chủ đề chính (topics.py) có kênh YouTube riêng. Video chỉ được đăng lên kênh của đúng chủ đề nó thuộc về:
tool kiểm tra ID kênh của token khớp với kênh đã gắn cho chủ đề, lệch thì từ chối.

Cần file lab/client_secret.json (OAuth client loại "Desktop app" tạo trong Google Cloud Console, bật
YouTube Data API v3); một client dùng chung cho mọi kênh. Token mỗi chủ đề ở lab/.youtube/<id>.json (giữ kín).

Lưu ý của Google: dự án API chưa qua kiểm duyệt (audit) thì mọi video đăng qua API bị khóa ở chế độ RIÊNG TƯ.
Tool mặc định đăng riêng tư; bạn xem lại trong YouTube Studio rồi tự chuyển sang công khai.
Video luôn được khai báo "nội dung tổng hợp/chỉnh sửa" (containsSyntheticMedia) vì có dùng AI.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from storage import JOBS  # noqa: E402
CLIENT_SECRET = ROOT / "client_secret.json"
sys.path.insert(0, str(ROOT))
import topics as T  # noqa: E402
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly",  # chỉ đọc số liệu kênh (analytics.py)
          "https://www.googleapis.com/auth/youtube.force-ssl"]  # tải phụ đề (captions) + thêm vào danh sách phát (SEO)
CATEGORY = {"education": "27", "people": "22", "howto": "26", "entertainment": "24", "science": "28"}


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


class NeedSetup(RuntimeError):
    pass


AUTH_SCOPES: list[str] | None = None  # auth --min: chỉ 2 quyền cốt lõi (đăng + đọc kênh) để tìm nguyên nhân lỗi 400
AUTH_PROMPT = "select_account consent"
BROWSER_FILE = Path(__file__).resolve().parent / "browser.txt"  # (tùy chọn) trình duyệt/hồ sơ dùng để cấp quyền Google


def chrome_profiles() -> list[tuple[str, str, str]]:
    """Các hồ sơ Chrome trên máy: (thư mục, tên hồ sơ, email đăng nhập)."""
    f = Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/User Data/Local State"
    try:
        info = json.loads(f.read_text(encoding="utf-8"))["profile"]["info_cache"]
    except Exception:  # noqa: BLE001
        return []
    return [(k, v.get("name", ""), v.get("user_name", "")) for k, v in info.items()]


def _browser_name(tid: str | None = None) -> str | None:
    """Trình duyệt mở trang cấp quyền Google. Mặc định Chrome (không dùng trình duyệt mặc định của Windows).
    Chrome nhiều hồ sơ, chọn hồ sơ theo thứ tự: trường chrome_profile của chủ đề (vd "Profile 2") -> dòng "chrome:Profile 2"
    trong lab/browser.txt (hoặc biến VIDAT_BROWSER) -> hồ sơ Chrome dùng gần nhất. Xem tên hồ sơ: youtube_upload.py profiles.
    browser.txt cũng nhận đường dẫn .exe của trình duyệt khác, hoặc 'default' = trình duyệt mặc định của Windows."""
    import webbrowser

    want = os.environ.get("VIDAT_BROWSER") or (BROWSER_FILE.read_text(encoding="utf-8").strip() if BROWSER_FILE.exists() else "")
    if want.lower() == "default":
        return None
    prof = ((T.get(tid) or {}).get("chrome_profile") or "").strip() if tid else ""
    if want.lower().startswith("chrome:"):
        prof, want = prof or want[7:].strip(), ""
    cands = [want] if want else [os.path.join(os.environ.get(k, ""), r"Google\Chrome\Application\chrome.exe")
                                 for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for c in cands:
        if c and os.path.exists(c):
            cmd = [c] + ([f"--profile-directory={prof}"] if prof and "chrome" in os.path.basename(c).lower() else [])
            webbrowser.register("vidat-auth", None, webbrowser.GenericBrowser(cmd))
            if prof:
                log(f"Mở Chrome hồ sơ '{prof}'")
            return "vidat-auth"
    return None


OPEN_BROWSER = True  # auth --no-browser: chỉ in link, bạn tự dán vào trình duyệt/cửa sổ ẩn danh bạn chọn


def credentials(tid: str, interactive: bool = False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    TOKEN = T.token_path(tid)
    TOKEN.parent.mkdir(exist_ok=True)
    creds = None if interactive or not TOKEN.exists() else Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except Exception as e:  # noqa: BLE001  (token hết hạn/bị thu hồi -> cần kết nối lại)
            log(f"Token hết hạn hoặc bị thu hồi ({e.__class__.__name__}).")
    if not interactive:
        raise NeedSetup(f"Chủ đề '{tid}' chưa kết nối YouTube (hoặc phiên hết hạn). Kết nối lại trong tab Chủ đề chính.")
    if not CLIENT_SECRET.exists():
        raise NeedSetup(f"Thiếu {CLIENT_SECRET.name}. Xem README mục 'Đăng YouTube' để tạo OAuth client.")
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), AUTH_SCOPES or SCOPES)
    creds = flow.run_local_server(host="127.0.0.1", port=0, open_browser=OPEN_BROWSER,
                                  authorization_prompt_message="Mở trình duyệt để cấp quyền: {url}",
                                  success_message="Đã kết nối YouTube. Có thể đóng tab này.", timeout_seconds=300,
                                  prompt=AUTH_PROMPT)
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return creds


def service(tid: str, interactive: bool = False):
    from googleapiclient.discovery import build

    return build("youtube", "v3", credentials=credentials(tid, interactive), cache_discovery=False)


def channel_info(yt) -> tuple[str, str]:
    r = yt.channels().list(part="snippet", mine=True).execute()
    items = r.get("items") or []
    if not items:
        raise NeedSetup("Tài khoản vừa chọn chưa có kênh YouTube.")
    return items[0]["id"], items[0]["snippet"]["title"]


def connect(tid: str) -> None:
    cat = T.require(tid)
    yt = service(tid, interactive=True)
    cid, title = channel_info(yt)
    other = T.channel_owner(cid, except_tid=tid)
    if other:
        log(f"Lưu ý: kênh '{title}' cũng đang gắn với chủ đề '{other['name']}'.")
    old = cat.get("youtube", {}).get("channel_id")
    if old and old != cid:
        log(f"Đổi kênh của chủ đề '{cat['name']}': {cat['youtube'].get('channel_title')} -> {title}")
    T.set_youtube(tid, cid, title)
    log(f"Đã kết nối kênh: {title} ({cid}) cho chủ đề '{cat['name']}'")


def bound_service(tid: str):
    """Service của chủ đề, chỉ khi token đúng kênh đã gắn cho chủ đề."""
    cat = T.require(tid)
    want = cat.get("youtube", {}).get("channel_id")
    if not want:
        raise NeedSetup(f"Chủ đề '{cat['name']}' chưa kết nối kênh YouTube.")
    yt = service(tid)
    cid, title = channel_info(yt)
    if cid != want:
        raise SystemExit(f"TỪ CHỐI: token của chủ đề '{cat['name']}' đang trỏ kênh '{title}' ({cid}), "
                         f"không phải kênh đã gắn '{cat['youtube'].get('channel_title')}'. Kết nối lại cho đúng kênh.")
    return yt, cat, title


def check_api(e: BaseException) -> None:
    """Dự án Google Cloud chưa bật API: báo cách bật bằng tiếng Việt thay vì lỗi 403 khó hiểu."""
    s = str(e)
    if "has not been used in project" not in s and "accessNotConfigured" not in s and "SERVICE_DISABLED" not in s:
        return
    m = re.search(r"https://console\.developers\.google\.com/apis/api/[\w./-]+\?project=\d+", s)
    link = m.group(0) if m else "https://console.cloud.google.com/apis/library"
    raise NeedSetup(f"Dự án Google Cloud chưa bật API cần dùng. Mở {link} , bấm Enable (Bật), đợi vài phút rồi bấm lại.")


def clean_tag(h: str) -> str:
    return re.sub(r"[<>#]", "", h).strip()


def build_body(meta: dict, privacy: str, publish_at: str | None, category: str, lang: str, kids: bool = False) -> dict:
    title = re.sub(r"[<>]", "", meta.get("title", "Video")).strip()[:100]
    hs = [clean_tag(h) for h in meta.get("hashtags", []) if clean_tag(h)]
    hashtags = " ".join("#" + t.replace(" ", "") for t in hs)
    tags, total = [], 0  # tags từ bước SEO (<= 500 ký tự), thiếu thì dùng hashtag
    for t in (meta.get("tags") or []) + hs:
        t = re.sub(r"[<>,]", "", t).strip()
        if t and t.lower() not in [x.lower() for x in tags] and total + len(t) + 1 <= 495:
            tags.append(t)
            total += len(t) + 1
    desc = re.sub(r"[<>]", "", meta.get("description", "")).strip()
    if hashtags and hashtags not in desc:
        desc = f"{desc}\n\n{hashtags}"
    status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": bool(kids), "containsSyntheticMedia": True,
              "embeddable": True, "license": "youtube"}
    if publish_at:
        # YouTube chỉ hẹn giờ được khi video đang ở chế độ riêng tư
        status["privacyStatus"] = "private"
        status["publishAt"] = datetime.fromisoformat(publish_at).isoformat()
    return {"snippet": {"title": title, "description": desc[:5000], "tags": tags[:30],
                        "categoryId": CATEGORY.get(category, category), "defaultLanguage": lang,
                        "defaultAudioLanguage": lang},
            "status": status}


def add_to_playlist(yt, tid: str, name: str, vid: str, lang: str) -> str:
    """Danh sách phát theo trụ cột nội dung (công khai, giúp người xem xem tiếp và YouTube hiểu chủ đề kênh)."""
    cat = T.get(tid) or {}
    known = dict(cat.get("playlists") or {})
    pid = known.get(name)
    if not pid:  # tìm danh sách cùng tên trên kênh trước khi tạo mới
        r = yt.playlists().list(part="snippet", mine=True, maxResults=50).execute()
        pid = next((p["id"] for p in r.get("items", []) if p["snippet"]["title"].strip().lower() == name.lower()), None)
    if not pid:
        r = yt.playlists().insert(part="snippet,status", body={
            "snippet": {"title": name[:150], "defaultLanguage": lang,
                        "description": f"{name} - kênh {cat.get('channel') or cat.get('name', '')}"},
            "status": {"privacyStatus": "public"}}).execute()
        pid = r["id"]
    known[name] = pid
    T.update_fields(tid, playlists=known)
    yt.playlistItems().insert(part="snippet", body={"snippet": {"playlistId": pid, "resourceId": {
        "kind": "youtube#video", "videoId": vid}}}).execute()
    return pid


def upload(slug: str, privacy: str = "private", publish_at: str | None = None, category: str = "auto",
           dry_run: bool = False, force: bool = False) -> dict:
    job = JOBS / slug
    meta_file = job / "meta.json"
    if not meta_file.exists():
        raise SystemExit(f"Không thấy {meta_file}")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    video = job / meta.get("video", f"{slug}.mp4")
    if not video.exists():
        raise SystemExit(f"Không thấy video {video}")
    tid = T.job_category(job)
    cat = T.get(tid)
    if not cat:
        raise NeedSetup("Video chưa gắn chủ đề chính (Thư viện → gắn chủ đề) nên không biết đăng lên kênh nào.")
    if meta.get("youtube", {}).get("id") and not force:
        log(f"Video này đã đăng: {meta['youtube']['url']} (thêm --force để đăng lại)")
        return meta["youtube"]
    lang = json.loads((job / "script.json").read_text(encoding="utf-8")).get("lang", "vi") \
        if (job / "script.json").exists() else "vi"
    import groups as G

    if category in (None, "", "auto"):
        category = G.yt_category(cat)  # danh mục YouTube theo nhóm nội dung của kênh
    body = build_body(meta, privacy, publish_at, category, lang, kids=G.made_for_kids(cat))
    if dry_run:
        print(json.dumps(body, ensure_ascii=False, indent=2))
        log(f"(thử khô) chủ đề '{cat['name']}' -> kênh {cat.get('youtube', {}).get('channel_title') or '(chưa kết nối)'}")
        log(f"(thử khô) sẽ đăng {video.name} ({video.stat().st_size // 1024} KB), không gửi gì lên YouTube")
        return {}
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    yt, cat, ch_title = bound_service(tid)
    log(f"Chủ đề '{cat['name']}' -> kênh YouTube: {ch_title}")
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media, notifySubscribers=False)
    resp, tries = None, 0
    log(f"Đang tải lên {video.name} ({video.stat().st_size // 1024} KB)...")
    while resp is None:
        try:
            st, resp = req.next_chunk()
            if st:
                log(f"  {int(st.progress() * 100)}%")
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and tries < 5:
                tries += 1
                time.sleep(2 ** tries)
                continue
            msg = e.content.decode("utf-8", "replace")[:400] if hasattr(e, "content") else str(e)
            if "quotaExceeded" in msg or "uploadLimitExceeded" in msg:
                raise SystemExit("YouTube báo hết hạn mức đăng hôm nay. Thử lại ngày mai.")
            raise SystemExit(f"YouTube từ chối: {msg}")
    vid = resp["id"]
    got = resp.get("status", {}).get("privacyStatus", privacy)
    long = meta.get("format") == "long"
    url = f"https://youtu.be/{vid}" if long else f"https://youtube.com/shorts/{vid}"
    thumb = job / meta["thumbnail"] if meta.get("thumbnail") else None
    if thumb and thumb.exists():  # thumbnails.set dùng được với quyền youtube.upload; kênh cần xác minh số điện thoại
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
            log("Đã đặt thumbnail")
        except HttpError as e:
            log(f"Chưa đặt được thumbnail (kênh cần xác minh số điện thoại?): {str(e)[:160]}")
    srt = job / meta["subtitles"] if meta.get("subtitles") else job / "subtitles.srt"
    if srt.exists():  # phụ đề do mình viết: YouTube lập chỉ mục, tốt cho tìm kiếm hơn phụ đề tự động
        try:
            yt.captions().insert(part="snippet", body={"snippet": {"videoId": vid, "language": lang,
                                                                   "name": "Tiếng Việt" if lang == "vi" else "English",
                                                                   "isDraft": False}},
                                 media_body=MediaFileUpload(str(srt), mimetype="application/octet-stream")).execute()
            log("Đã tải phụ đề lên (captions)")
        except HttpError as e:
            log(f"Chưa tải được phụ đề (kết nối lại kênh để cấp quyền mới?): {str(e)[:160]}")
    try:  # phụ đề ngôn ngữ khác đã dịch sẵn ở Thư viện (subs.py)
        import subs

        subs.push(yt, job, vid, log)
    except HttpError as e:
        log(f"Chưa tải được phụ đề dịch (vào Thư viện bấm lại 'Tạo phụ đề'): {str(e)[:160]}")
    playlist_id = None
    if meta.get("playlist"):
        try:
            playlist_id = add_to_playlist(yt, tid, meta["playlist"], vid, lang)
            log(f"Đã thêm vào danh sách phát: {meta['playlist']}")
        except HttpError as e:
            log(f"Chưa thêm được vào danh sách phát: {str(e)[:160]}")
    info = {"channel": ch_title, "channel_id": cat["youtube"]["channel_id"], "category": tid, "id": vid, "url": url, "studio": f"https://studio.youtube.com/video/{vid}/edit",
            "privacy": got, "publish_at": body["status"].get("publishAt"), "playlist_id": playlist_id, "uploaded": datetime.now().isoformat(timespec="seconds")}
    meta["youtube"] = info
    meta["status"] = f"ĐÃ TẢI LÊN YOUTUBE ({got})" + (f", hẹn giờ {info['publish_at']}" if info["publish_at"] else "")
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Đã tải lên: {info['url']} (chế độ: {got})")
    if got != privacy and not publish_at:
        log("YouTube giữ video ở chế độ riêng tư (dự án API chưa qua kiểm duyệt). Vào YouTube Studio để công khai.")
    return info


def update_title_thumb(slug: str, title: str, thumb: Path | None) -> str:
    """Đổi tiêu đề (và thumbnail nếu có) của video đã đăng; chỉ trên đúng kênh của chủ đề. Ghi lịch sử vào meta.json."""
    from googleapiclient.http import MediaFileUpload

    job = JOBS / slug
    meta_file = job / "meta.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    vid = meta.get("youtube", {}).get("id")
    if not vid:
        raise SystemExit("Video chưa đăng")
    yt, cat, ch_title = bound_service(T.job_category(job))
    items = yt.videos().list(part="snippet", id=vid).execute().get("items", [])
    if not items:
        raise SystemExit("Không tìm thấy video trên kênh (đã bị xóa?)")
    sn = items[0]["snippet"]
    old = sn.get("title", "")
    body = {"id": vid, "snippet": {k: sn[k] for k in ("title", "description", "categoryId", "tags", "defaultLanguage",
                                                       "defaultAudioLanguage") if k in sn}}
    body["snippet"]["title"] = title[:100]
    yt.videos().update(part="snippet", body=body).execute()
    done = [f"tiêu đề: '{old}' -> '{title}'"]
    if thumb:
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
        done.append("thumbnail mới")
    meta.setdefault("opt_history", []).append({"at": datetime.now().isoformat(timespec="seconds"), "old_title": old,
                                               "title": title, "thumb": thumb.name if thumb else None})
    meta["title"] = title
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Kênh {ch_title}: đã đổi " + ", ".join(done))
    return "Đã đổi " + ", ".join(done)


def explain(e: BaseException) -> str:
    """Lỗi kết nối thường gặp -> câu tiếng Việt nói rõ phải làm gì (kèm lỗi gốc)."""
    raw = f"{e.__class__.__name__}: {e}"
    low = raw.lower()
    pid = ""
    try:
        pid = json.loads(CLIENT_SECRET.read_text(encoding="utf-8")).get("installed", {}).get("project_id", "")
    except Exception:  # noqa: BLE001
        pass
    if "accessnotconfigured" in low or "has not been used in project" in low or "api has not been" in low or "is disabled" in low:
        hint = (f"YouTube Data API v3 chưa được BẬT trong dự án Google Cloud '{pid or '?'}'. Mở "
                f"https://console.cloud.google.com/apis/library/youtube.googleapis.com?project={pid} , bấm Enable, "
                "đợi 1-2 phút rồi kết nối lại.")
    elif "access_denied" in low or "access blocked" in low:
        hint = ("Google từ chối: Gmail đang đăng nhập chưa có trong 'Test users' của màn hình đồng ý (Google Auth Platform → "
                "Audience → Test users → Add users), hoặc bạn bấm Hủy. Thêm đúng Gmail rồi kết nối lại.")
    elif "scope has changed" in low or "scope" in low and "changed" in low:
        hint = ("Bạn chưa tích ĐỦ các quyền ở màn hình cho phép của Google (có các ô quyền, phải tích hết). Kết nối lại và "
                "tích tất cả.")
    elif "invalid_client" in low or "deleted_client" in low or "unauthorized_client" in low:
        hint = "client_secret.json không đúng hoặc OAuth client đã bị xóa. Tạo client loại Desktop app mới và nạp lại file JSON."
    elif "timeout" in low or "timed out" in low:
        hint = "Quá 5 phút không hoàn tất trên trình duyệt. Bấm kết nối lại và làm hết các bước trong 5 phút."
    elif "redirect_uri_mismatch" in low:
        hint = "OAuth client không phải loại Desktop app (cần loại Desktop app, không phải Web application)."
    elif "quota" in low:
        hint = "Hết hạn mức API hôm nay, thử lại sau."
    else:
        hint = "Lỗi chưa gặp trước đây, xem lỗi gốc ở trên và gửi tôi."
    return f"(lỗi gốc: {raw[:350]})\n=> {hint}"


def main() -> None:
    ap = argparse.ArgumentParser(description="Đăng video lên YouTube (API chính thức)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    au = sub.add_parser("auth")
    au.add_argument("category")
    au.add_argument("--min", action="store_true", help="chỉ xin 2 quyền cốt lõi (đăng video, đọc kênh); dùng khi Google báo lỗi 400")
    au.add_argument("--no-browser", action="store_true", help="không tự mở trình duyệt, chỉ in link để bạn dán vào trình duyệt tự chọn")
    sub.add_parser("profiles", help="liệt kê hồ sơ Chrome (để chọn chrome_profile)")
    sub.add_parser("status").add_argument("category")
    up = sub.add_parser("upload")
    up.add_argument("slug")
    up.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    up.add_argument("--publish-at", help="hẹn giờ công khai, ISO 8601 có múi giờ, vd 2026-12-25T19:00:00+07:00")
    up.add_argument("--category", default="auto", help="auto = theo nhóm nội dung của kênh; hoặc education/people/howto/entertainment/science hoặc mã số")
    up.add_argument("--dry-run", action="store_true")
    up.add_argument("--force", action="store_true", help="đăng lại dù đã đăng")
    a = ap.parse_args()
    try:
        if a.cmd == "auth":
            global OPEN_BROWSER
            global AUTH_SCOPES, AUTH_PROMPT
            OPEN_BROWSER = not a.no_browser
            if a.min:
                AUTH_SCOPES, AUTH_PROMPT = SCOPES[:2], "consent"
                log("Chế độ --min: chỉ xin quyền đăng video và đọc kênh (chưa có số liệu Analytics/phụ đề; kết nối lại đầy đủ sau).")
            try:
                connect(a.category)
            except (NeedSetup, SystemExit):
                raise
            except Exception as e:  # noqa: BLE001  (hết 5 phút chờ, bị từ chối quyền...)
                raise NeedSetup("Chưa kết nối được. " + explain(e))
        elif a.cmd == "profiles":
            for d, n, mail in chrome_profiles():
                print(f"{d:12} {n}  {mail}")
        elif a.cmd == "status":
            _, cat, title = bound_service(a.category)
            log(f"Chủ đề '{cat['name']}' -> kênh {title}")
        else:
            upload(a.slug, a.privacy, a.publish_at, a.category, a.dry_run, a.force)
    except NeedSetup as e:
        log(f"CẦN THIẾT LẬP: {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
