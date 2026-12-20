"""Đăng bài lên website riêng qua MCP (Streamable HTTP + Bearer token). Đặc tả: docs/website-mcp.md.

- Cấu hình theo kênh: topics/<id>/website.json {url, token, category, tools (ánh xạ tên công cụ), auto}. Không lên git.
- Mỗi kênh chỉ đăng vào đúng website/chuyên mục đã khai báo. Luôn gửi dạng NHÁP; không tự xuất bản, không xóa bài.
- Bài viết: site/article.json nếu có (bước sản phẩm phụ soạn), không thì dựng từ kịch bản. Luôn xuất file vào site/
  (article.html, article.md, post.json) để đăng tay khi website chưa sẵn sàng.

  python website.py check <id chủ đề>
  python website.py export <slug>
  python website.py publish <slug> [--dry-run]
"""
from __future__ import annotations

import base64
import html
import json
import mimetypes
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import topics as T
from storage import JOBS

ROOT = Path(__file__).resolve().parent
TOOLS = ("list_categories", "upload_media", "create_post", "update_post", "get_post", "create_shortlink", "get_link_stats")


class NeedSetup(Exception):
    pass


# ---------------------------------------------------------------- cấu hình
def cfg_file(tid: str) -> Path:
    return T.ASSETS / tid / "website.json"


def load_cfg(tid: str) -> dict:
    f = cfg_file(tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save_cfg(tid: str, url: str, token: str | None, category: str, tools: str | dict | None = None,
             auto: bool = False) -> dict:
    if not T.get(tid):
        raise ValueError(f"Không có chủ đề {tid}")
    old = load_cfg(tid)
    url = (url or "").strip()
    if url and not re.match(r"^https?://", url):
        raise ValueError("Địa chỉ MCP phải bắt đầu bằng http:// hoặc https://")
    if url.startswith("http://") and not re.match(r"^http://(127\.0\.0\.1|localhost)(:|/)", url):
        raise ValueError("Website thật phải dùng https:// (http chỉ cho máy chủ thử trên máy)")
    if isinstance(tools, str):
        tools = json.loads(tools) if tools.strip() else {}
    cfg = {"url": url, "token": (token or "").strip() or old.get("token", ""), "category": (category or "").strip(),
           "tools": {k: v for k, v in (tools or {}).items() if k in TOOLS and v}, "auto": bool(auto)}
    f = cfg_file(tid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


# ---------------------------------------------------------------- MCP client tối giản
class MCP:
    def __init__(self, url: str, token: str, names: dict | None = None, timeout: int = 120):
        self.url, self.token, self.names, self.timeout = url, token, names or {}, timeout
        self.session: str | None = None
        self._id = 0

    def _post(self, payload: dict) -> dict | None:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.url, data=data, method="POST", headers={
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {self.token}", "MCP-Protocol-Version": "2025-06-18",
            **({"Mcp-Session-Id": self.session} if self.session else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                self.session = r.headers.get("Mcp-Session-Id") or self.session
                body = r.read().decode("utf-8", "replace")
                ctype = r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            if e.code in (401, 403):
                raise NeedSetup(f"Website từ chối token ({e.code}). Kiểm tra lại token của kênh.") from e
            raise RuntimeError(f"Website trả lỗi HTTP {e.code}: {msg}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"Không kết nối được website MCP ({self.url}): {e.reason}") from e
        if "id" not in payload:
            return None
        if "text/event-stream" in ctype:
            msgs = [json.loads(line[5:].strip()) for line in body.splitlines() if line.startswith("data:") and line[5:].strip()]
            msg = next((m for m in msgs if m.get("id") == payload["id"]), msgs[-1] if msgs else {})
        else:
            msg = json.loads(body) if body.strip() else {}
        if msg.get("error"):
            raise RuntimeError(f"MCP lỗi: {msg['error'].get('message')}")
        return msg.get("result") or {}

    def rpc(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        return self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})

    def start(self) -> dict:
        info = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "VidAT", "version": "1.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return info

    def tools(self) -> list[str]:
        if not hasattr(self, "_tools"):
            self._tools = [t["name"] for t in self.rpc("tools/list").get("tools", [])]
        return self._tools

    def call(self, tool: str, args: dict) -> dict:
        res = self.rpc("tools/call", {"name": self.names.get(tool, tool), "arguments": args})
        text = " ".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        if res.get("isError"):
            raise RuntimeError(f"Website báo lỗi ở {tool}: {text[:300]}")
        if isinstance(res.get("structuredContent"), dict):
            return res["structuredContent"]
        try:
            return json.loads(text) if text.strip() else {}
        except json.JSONDecodeError:
            return {"text": text}


def client(tid: str) -> tuple[MCP, dict]:
    cfg = load_cfg(tid)
    if not cfg.get("url") or not cfg.get("token"):
        raise NeedSetup("Kênh chưa khai báo website (tab Chủ đề chính → Website riêng).")
    c = MCP(cfg["url"], cfg["token"], cfg.get("tools"))
    c.start()
    return c, cfg


def check(tid: str) -> str:
    c, cfg = client(tid)
    have = c.tools()
    need = [cfg.get("tools", {}).get(t, t) for t in ("upload_media", "create_post", "update_post")]
    miss = [n for n in need if n not in have]
    if miss:
        raise RuntimeError(f"Website thiếu công cụ: {', '.join(miss)} (có: {', '.join(have) or 'không có'})")
    cats = c.call("list_categories", {}).get("categories", [])
    ids = {str(x.get("id")) for x in cats} | {str(x.get("name")) for x in cats}
    if cfg.get("category") and cfg["category"] not in ids:
        raise RuntimeError(f"Không thấy chuyên mục '{cfg['category']}' trên website (có: "
                           + ", ".join(str(x.get("id")) for x in cats[:15]) + ")")
    short = all(cfg.get("tools", {}).get(t, t) in have for t in ("create_shortlink", "get_link_stats"))
    return (f"{len(have)} công cụ, {len(cats)} chuyên mục; đăng vào chuyên mục '{cfg.get('category') or '(mặc định)'}'; "
            + ("có link rút gọn đếm lượt bấm" if short else "chưa có công cụ link rút gọn (tùy chọn)"))


# ---------------------------------------------------------------- bài viết
def _slug(text: str) -> str:
    s = unicodedata.normalize("NFKD", text.replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()[:80] or "bai-viet"


def _j(f: Path) -> dict:
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def build_article(job: Path) -> dict:
    """Bài viết từ site/article.json (sản phẩm phụ) hoặc dựng thẳng từ kịch bản đã duyệt."""
    import groups as G
    from i18n import t as tr

    s, m, seo = _j(job / "script.json"), _j(job / "meta.json"), _j(job / "seo.json")
    cat = T.get(T.job_category(job))
    lg = s.get("lang", "vi")
    art = _j(job / "site" / "article.json")
    e = html.escape
    if art.get("html"):
        body = art["html"]
    else:
        parts, cur = [], {"h": None, "p": []}
        for sc in s.get("scenes", []):
            if sc.get("chapter") and cur["p"]:
                parts.append(cur)
                cur = {"h": None, "p": []}
            if sc.get("chapter") and sc["chapter"] not in ("Mở đầu",):
                cur["h"] = sc["chapter"]
            c = sc.get("card") or {}
            if c.get("items"):
                cur["p"].append("<ul>" + "".join(f"<li>{e(i)}</li>" for i in c["items"]) + "</ul>")
            cur["p"].append(f"<p>{e(sc['text'])}</p>")
        parts.append(cur)
        body = "\n".join((f"<h2>{e(p['h'])}</h2>\n" if p["h"] else "") + "\n".join(p["p"]) for p in parts if p["p"])
    srcs = [x for x in _j(job / "sources.json").get("sources", []) if x.get("url")]
    if srcs:
        body += f"\n<h2>{e(tr(lg, 'sources').rstrip(':'))}</h2>\n<ul>" + "".join(
            f'<li><a href="{e(x["url"])}" rel="nofollow noopener">{e(x.get("name") or x["url"])}</a></li>' for x in srcs) + "</ul>"
    aff = _j(job / "kit.json").get("affiliate") or []
    if aff and G.affiliate(cat)[0]:  # link affiliate của bạn (link riêng cho vị trí "bài viết" nếu có) + câu công khai
        from links import url_for

        body += (f"\n<h2>{e(tr(lg, 'products').lstrip('🛒 ').rstrip(':'))}</h2>\n<ul>"
                 + "".join(f'<li><a href="{e(url_for(a, "article"))}" rel="sponsored nofollow noopener">{e(a["name"])}</a></li>'
                           for a in aff) + f"</ul>\n<p><small>{e(tr(lg, 'disclosure'))}</small></p>")
    must = G.disclaimer(cat, lg)
    if must:
        body += f"\n<p><em>{e(must)}</em></p>"
    flow = any((job / d).exists() and any((job / d).iterdir()) for d in ("img", "flow"))
    body += f"\n<p><small>{e(tr(lg, 'ai_note', parts=tr(lg, 'parts') + (tr(lg, 'parts_flow') if flow else '')))}</small></p>"
    title = art.get("title") or m.get("title") or s.get("title", "")
    yt = m.get("youtube") or {}
    channel = (cat or {}).get("channel") or (cat or {}).get("name", "")
    ld = [{"@context": "https://schema.org", "@type": "Article", "headline": title[:110], "inLanguage": lg,
           "description": (art.get("seo_description") or seo.get("description_intro") or s.get("description", ""))[:160],
           "author": {"@type": "Organization", "name": channel}}]
    if yt.get("id"):
        import seo_site

        ld.append(seo_site.video_ld({"id": yt["id"], "url": yt.get("url") or f"https://youtu.be/{yt['id']}", "title": title,
                                     "desc": m.get("description") or s.get("description", ""),
                                     "date": yt.get("publish_at") or yt.get("uploaded") or ""}, channel))
    return {
        "title": title, "slug": art.get("slug") or _slug(title), "content": body, "content_format": "html",
        "excerpt": art.get("excerpt") or (seo.get("description_intro") or s.get("description", ""))[:300],
        "tags": (art.get("tags") or seo.get("tags") or m.get("tags") or [])[:15],
        "seo": {"title": art.get("seo_title") or title[:65],
                "description": art.get("seo_description") or (seo.get("description_intro") or s.get("description", ""))[:160],
                "keywords": [k for k in [seo.get("primary_keyword"), *(seo.get("secondary_keywords") or [])] if k][:8]},
        "video": {"youtube_url": (m.get("youtube") or {}).get("url"), "facebook_url": (m.get("facebook") or {}).get("url")},
        "jsonld": ld, "status": "draft", "source": {"tool": "VidAT", "job": job.name, "ai_assisted": True},
        "_cover": str(job / m["thumbnail"]) if m.get("thumbnail") and (job / m["thumbnail"]).exists() else None,
        "_audio": str(job / "site" / "podcast.mp3") if (job / "site" / "podcast.mp3").exists() else None,
    }


def export(slug: str, log=print) -> Path:
    job = JOBS / slug
    a = build_article(job)
    d = job / "site"
    d.mkdir(exist_ok=True)
    page = (f"<!doctype html><html lang=\"vi\"><meta charset=\"utf-8\"><title>{html.escape(a['title'])}</title>"
            f"<meta name=\"description\" content=\"{html.escape(a['seo']['description'])}\">"
            + "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in a["jsonld"])
            + "<body>"
            f"<h1>{html.escape(a['title'])}</h1>\n{a['content']}</body></html>")
    (d / "article.html").write_text(page, encoding="utf-8")
    md = re.sub(r"<h2>(.*?)</h2>", r"\n## \1\n", a["content"])
    md = re.sub(r"<li>(.*?)</li>", r"- \1\n", md)
    md = re.sub(r'<a href="([^"]+)"[^>]*>(.*?)</a>', r"[\2](\1)", md)
    md = html.unescape(re.sub(r"<[^>]+>", "", md))
    (d / "article.md").write_text(f"# {a['title']}\n\n{md.strip()}\n", encoding="utf-8")
    (d / "post.json").write_text(json.dumps({k: v for k, v in a.items() if not k.startswith("_")}, ensure_ascii=False,
                                            indent=2), encoding="utf-8")
    log(f"  bài viết -> {d}")
    return d


def live_status(c: MCP, post_id: str) -> str | None:
    """Trạng thái bài trên website: "draft", "published"...; None = website báo không có bài (đã xóa);
    "unknown" = website không có get_post. Lỗi mạng thì báo lỗi (không đoán, tránh tạo bài trùng)."""
    if c.names.get("get_post", "get_post") not in c.tools():
        return "unknown"
    try:
        return str(c.call("get_post", {"id": post_id}).get("status") or "unknown")
    except RuntimeError as e:
        if "báo lỗi ở get_post" in str(e):
            return None
        raise


def _upload(c: MCP, path: str, alt: str) -> str | None:
    p = Path(path)
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    r = c.call("upload_media", {"filename": p.name, "mime": mime, "alt": alt,
                                "data_base64": base64.b64encode(p.read_bytes()).decode()})
    return str(r.get("id")) if r.get("id") is not None else None


def publish(slug: str, dry_run: bool = False, log=print) -> dict:
    job = JOBS / slug
    tid = T.job_category(job)
    cat = T.get(tid)
    if not cat:
        raise NeedSetup("Video chưa gắn chủ đề chính nên không biết đăng lên website nào.")
    export(slug, log)
    a = build_article(job)
    meta_f = job / "meta.json"
    meta = _j(meta_f)
    old = meta.get("website") or {}
    cfg = load_cfg(tid)
    if old.get("site") and cfg.get("url") and old["site"] != cfg["url"]:
        raise RuntimeError(f"Bài này đã gửi lên website khác ({old['site']}); không đăng sang website của kênh khác.")
    post = {k: v for k, v in a.items() if not k.startswith("_")}
    post["category"] = cfg.get("category") or None
    if dry_run:
        log(json.dumps({**post, "content": post["content"][:300] + "..."}, ensure_ascii=False, indent=1))
        log(f"(thử khô) kênh '{cat['name']}' -> {cfg.get('url') or '(chưa khai báo website)'}; không gửi gì")
        return {}
    c, cfg = client(tid)
    log(f"Kênh '{cat['name']}' -> {cfg['url']} (chuyên mục {cfg.get('category') or 'mặc định'})")
    if old.get("id"):
        st = live_status(c, old["id"])
        if st not in (None, "draft", "unknown"):
            log(f"⚠ Bài trên website đang ở trạng thái '{st}' (bạn đã xuất bản): không tự sửa. Bản mới ở {job / 'site'}.")
            return old
        if st is None:
            old = {}  # bài nháp cũ đã bị xóa trên website: tạo lại
    if a["_cover"]:
        post["cover_media_id"] = _upload(c, a["_cover"], a["title"])
    if a["_audio"]:
        try:
            post["audio_media_id"] = _upload(c, a["_audio"], a["title"])
        except Exception as e:  # noqa: BLE001
            log(f"  không tải được podcast lên website ({str(e)[:120]}); bài vẫn đăng")
    if old.get("id"):
        r = c.call("update_post", {"id": old["id"], **{k: v for k, v in post.items() if k != "status"}})
        log("  đã cập nhật bài nháp cũ (không tạo bài trùng)")
    else:
        r = c.call("create_post", post)
    info = {"id": str(r.get("id") or old.get("id")), "url": r.get("url") or old.get("url"),
            "status": r.get("status", "draft"), "site": cfg["url"], "updated": datetime.now().isoformat(timespec="seconds")}
    meta["website"] = info
    meta_f.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"✅ Bài {info['status']}: {info['url']}")
    return info


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 3:
        print(__doc__)
        return
    cmd, arg = sys.argv[1], sys.argv[2]
    try:
        if cmd == "check":
            print(check(arg))
        elif cmd == "export":
            export(arg)
        elif cmd == "publish":
            publish(arg, dry_run="--dry-run" in sys.argv)
        else:
            print(__doc__)
    except NeedSetup as e:
        print(f"⚠ {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
