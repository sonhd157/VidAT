"""Kiểm chứng nguồn (bước "sources"): tìm trang chính thức của từng nguồn, đối chiếu các khẳng định chính của video.

1. Claude Code (gói của bạn, công cụ WebSearch + WebFetch) chọn 5-8 khẳng định quan trọng nhất trong kịch bản (số liệu,
   lời khuyên), tìm TRANG CHÍNH THỨC của các nguồn theo nhóm nội dung của kênh (content_groups.json), mở trang
   và đối chiếu: ủng hộ / chưa rõ / mâu thuẫn, kèm link + trích ngắn.
2. Tool tự mở lại từng link (không tin URL do AI ghi): link chết (404, không phân giải) bị loại.
3. Mô tả video ghi "Nguồn tham khảo" bằng link thật; khẳng định chưa rõ / mâu thuẫn vào checklist duyệt (sources.md).

Kết quả: sources.json, sources.md. Chạy lại chỉ khi lời thoại đổi (khóa theo nội dung).
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"

PROMPT = """Bạn kiểm chứng nội dung cho video YouTube {lang_name} "{title}" (kênh {channel}).
Kịch bản (số cảnh: lời đọc):
{script}

Nguồn tác giả gợi ý: {sources}

Việc cần làm, dùng WebSearch và WebFetch (mở tối đa khoảng 10 trang, ưu tiên trang chính thức):
1. Chọn 5-8 KHẲNG ĐỊNH quan trọng nhất cần kiểm chứng (số liệu, nguyên nhân, lời khuyên, thông tin an toàn). Bỏ qua câu
   cảm xúc, câu dẫn chuyện. Ghi số cảnh.
2. Với các nguồn gợi ý: tìm TRANG CHÍNH THỨC của chính tổ chức đó ({prefer}). Mở trang để chắc nó tồn tại và đúng chủ
   đề. Không tìm được thì bỏ. Có thể thêm nguồn chính thống khác nếu nó xác nhận khẳng định tốt hơn.
3. Với từng khẳng định: "supported" (trang chính thống nói đúng ý), "unclear" (không tìm thấy hoặc chỉ gần đúng),
   "contradicted" (nguồn chính thống nói khác). Kèm url đã mở và trích ngắn <= 25 từ (ngôn ngữ gốc); nếu chưa đúng hẳn,
   "fix" là cách sửa câu ngắn gọn bằng tiếng Việt.
KHÔNG bịa URL: chỉ ghi URL bạn đã thực sự mở được bằng WebFetch.
Chỉ trả JSON:
{{"sources": [{{"name": "tên tổ chức - tên trang", "url": "https://...", "lang": "en|vi"}}],
  "claims": [{{"scene": 3, "claim": "...", "status": "supported|unclear|contradicted", "url": "...", "quote": "...",
              "fix": "..."}}]}}"""


def _key(script: dict) -> str:
    return hashlib.sha1(json.dumps([s["text"] for s in script["scenes"]], ensure_ascii=False).encode()).hexdigest()[:16]


def url_alive(url: str) -> bool | None:
    """True: mở được; None: trang chặn máy (403/429) nhưng có tồn tại; False: link chết / không phân giải."""
    if not re.match(r"https?://", url or ""):
        return False
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": UA, "Accept-Language": "vi,en"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status < 400
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429, 503):
                return None
            if method == "HEAD" and e.code in (405, 400, 404):
                continue  # vài máy chủ không nhận HEAD
            return False
        except Exception:  # noqa: BLE001
            if method == "HEAD":
                continue
            return False
    return False


def _ask(prompt: str, cwd: Path, timeout: int = 1200, task: str | None = None) -> dict:
    import llm

    __import__('usage').note(claude_calls=1)
    r = subprocess.run(llm.cmd(task or llm.task_from_caller(), "--max-turns", "30",
                        "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch,WebFetch"),
                       input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, cwd=str(cwd))
    llm.check(r)
    t = r.stdout
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise RuntimeError("Claude không trả JSON: " + (t or r.stderr)[:300])
    return json.loads(t[a:b + 1])


def verify(job: Path, cat: dict | None, *, log) -> dict | None:
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    out_f = job / "sources.json"
    key = _key(script)
    if out_f.exists():
        old = json.loads(out_f.read_text(encoding="utf-8"))
        if old.get("key") == key:
            log("  nguồn đã kiểm chứng cho lời thoại này (xóa sources.json để làm lại)")
            return old
    rows = [f"{i}: {s['text']}" for i, s in enumerate(script["scenes"], 1)]
    text = "\n".join(rows)
    if len(text) > 14000:  # video dài: giữ đủ ý, cắt bớt mỗi cảnh
        text = "\n".join(r[:260] for r in rows)[:14000]
    sugg = list(dict.fromkeys((script.get("review") or {}).get("sources", []) + script.get("sources", [])))
    import groups as G

    if G.verify(cat) == "none" and not sugg:
        log("  nhóm nội dung sáng tạo/giải trí, kịch bản không nêu nguồn: bỏ qua kiểm chứng")
        return None
    prefer = "; ".join(g.get("sources_hint", "") for g in G.groups_of(cat) if g.get("sources_hint")) or "trang chính thức"
    log("Kiểm chứng nguồn: Claude tìm trang chính thức và đối chiếu khẳng định (1-4 phút)...")
    try:
        res = _ask(PROMPT.format(lang_name=__import__("i18n").LANG_NAME.get(script.get("lang", "vi"), "tiếng Việt"), title=script.get("title", ""), channel=(cat or {}).get("name", ""), script=text,
                                 sources="; ".join(sugg) or "(không có)", prefer=prefer), job)
    except Exception as e:  # noqa: BLE001
        log(f"  chưa kiểm chứng được nguồn ({str(e)[:160]}); mô tả giữ tên nguồn như cũ")
        return None
    srcs, dead = [], []
    for s in res.get("sources", []):
        alive = url_alive(s.get("url", ""))
        if alive is False:
            dead.append(s.get("url"))
            continue
        s["checked"] = "ok" if alive else "trang chặn máy, Claude đã mở được"
        if s["url"] not in [x["url"] for x in srcs]:
            srcs.append(s)
    claims = []
    for c in res.get("claims", []):
        if c.get("url") and url_alive(c["url"]) is False:
            dead.append(c["url"])
            c["status"], c["note"] = "unclear", "link Claude ghi không mở được"
            c["url"] = ""
        claims.append(c)
    data = {"key": key, "sources": srcs, "claims": claims, "dead_links": dead}
    out_f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    n = {k: sum(1 for c in claims if c.get("status") == k) for k in ("supported", "unclear", "contradicted")}
    log(f"  {len(srcs)} nguồn có link thật ({len(dead)} link chết bị loại); khẳng định: {n['supported']} có nguồn, "
        f"{n['unclear']} chưa rõ, {n['contradicted']} mâu thuẫn")
    write_md(job, data)
    return data


def write_md(job: Path, data: dict) -> None:
    lab = {"unclear": "chưa tìm thấy nguồn xác nhận", "contradicted": "NGUỒN CHÍNH THỐNG NÓI KHÁC"}
    L = ["# Kiểm chứng nguồn", ""]
    bad = [c for c in data["claims"] if c.get("status") in lab]
    if bad:
        L += ["## Phải xem lại", ""]
        for c in bad:
            fix = f" Gợi ý sửa: {c['fix']}" if c.get("fix") else ""
            L.append(f"- [ ] Cảnh {c.get('scene', '?')}: \"{c.get('claim', '')[:140]}\" - {lab[c['status']]}.{fix}")
        L.append("")
    L += ["## Có nguồn", ""] + [f"- Cảnh {c.get('scene', '?')}: {c.get('claim', '')[:120]} ({c.get('url', '')})"
                                for c in data["claims"] if c.get("status") == "supported"]
    L += ["", "## Nguồn (đã mở được)", ""] + [f"- {s['name']}: {s['url']}" for s in data["sources"]]
    (job / "sources.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def description_block(job: Path) -> str:
    f = job / "sources.json"
    if not f.exists():
        return ""
    srcs = json.loads(f.read_text(encoding="utf-8")).get("sources", [])[:6]
    if not srcs:
        return ""
    from i18n import job_lang, t as tr

    return tr(job_lang(job), "sources") + "\n" + "\n".join(f"- {s['name']}: {s['url']}" for s in srcs)
