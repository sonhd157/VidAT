"""Affiliate theo từng video: mã theo dõi riêng trong link, và chèn link của BẠN vào mô tả video dài đã đăng.

- Link khai báo ở tab Chủ đề chính có chỗ `{video}` (vd ...?sub_id={video}) thì mỗi video nhận một mã riêng; bảng mã ở
  topics/<id>/link-codes.json để đối chiếu với báo cáo hoa hồng của sàn.
- Chèn vào video đã đăng: chỉ video dài (link trong mô tả Shorts không bấm được), luôn kèm câu công khai, chỉ chạy khi
  bạn bấm; `preview` chỉ đọc.

  python affiliate.py preview <id chủ đề>
  python affiliate.py apply <id chủ đề>
"""
from __future__ import annotations

import hashlib
import json
import sys

import topics as T
from storage import JOBS

LIMIT = 5000  # độ dài mô tả tối đa của YouTube


def code_of(slug: str) -> str:
    return "v" + hashlib.sha1(slug.encode("utf-8")).hexdigest()[:8]


def with_codes(tid: str | None, slug: str, items: list[dict]) -> list[dict]:
    """Thay {video} trong link bằng mã của video; ghi bảng mã."""
    if not tid or not any("{video}" in a.get("url", "") for a in items):
        return items
    code = code_of(slug)
    f = T.ASSETS / tid / "link-codes.json"
    book = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    book[code] = slug
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(book, ensure_ascii=False, indent=2), encoding="utf-8")
    return [{**a, "url": a["url"].replace("{video}", code)} for a in items]


def block(job, items: list[dict]) -> str:
    from i18n import job_lang, t as tr

    lg = job_lang(job)
    lines = [f"- {a['name']}: {a['url']}".replace("<", "").replace(">", "") for a in items]
    return tr(lg, "products") + "\n" + "\n".join(lines) + "\n" + tr(lg, "disclosure")


def candidates(tid: str) -> list[dict]:
    """Video dài đã đăng có link khớp lời đọc (chưa xét mô tả đang có trên YouTube)."""
    import groups
    import monetize
    from analytics import published_jobs

    cat = T.require(tid)
    links = cat.get("affiliate_links") or []
    if not links or not groups.affiliate(cat)[0]:
        return []
    out = []
    for job in published_jobs(tid):
        sf = job / "script.json"
        if not sf.exists():
            continue
        script = json.loads(sf.read_text(encoding="utf-8"))
        if script.get("format") != "long":
            continue
        items = monetize.match_affiliates(script, links)
        if items:
            vid = json.loads((job / "meta.json").read_text(encoding="utf-8"))["youtube"]["id"]
            out.append({"slug": job.name, "id": vid, "items": items})
    return out


def plan(tid: str) -> tuple[list[dict], object]:
    """(video cần chèn, dịch vụ YouTube). Bỏ video đã có link đó, hoặc chèn vào sẽ quá dài. Chỉ đọc."""
    import youtube_upload as Y

    cand = candidates(tid)
    if not cand:
        return [], None
    yt = Y.bound_service(tid)[0]
    snips = {}
    for n in range(0, len(cand), 50):
        r = yt.videos().list(part="snippet", id=",".join(c["id"] for c in cand[n:n + 50])).execute()
        snips.update({i["id"]: i["snippet"] for i in r.get("items", [])})
    out = []
    for c in cand:
        sn = snips.get(c["id"])
        if not sn:
            continue  # video đã bị xóa trên kênh
        desc = sn.get("description", "")
        # link đã có (kể cả khi mã theo dõi khác): bỏ qua theo phần trước {video}
        new = [a for a in c["items"] if a["url"].split("{video}")[0] not in desc]
        if not new:
            continue
        add = block(JOBS / c["slug"], with_codes(None, c["slug"], new))
        preview = add.replace("{video}", code_of(c["slug"]))
        if len(desc) + 2 + len(preview) > LIMIT:
            continue
        out.append({**c, "items": new, "snippet": sn, "title": sn.get("title", c["slug"])})
    return out, yt


def apply(tid: str, log=print) -> int:
    rows, yt = plan(tid)
    done = 0
    for c in rows:
        job = JOBS / c["slug"]
        items = with_codes(tid, c["slug"], c["items"])
        sn = c["snippet"]
        body = {k: sn[k] for k in ("title", "description", "categoryId", "tags", "defaultLanguage",
                                   "defaultAudioLanguage") if k in sn}
        body["description"] = sn.get("description", "").rstrip() + "\n\n" + block(job, items)
        yt.videos().update(part="snippet", body={"id": c["id"], "snippet": body}).execute()
        mf = job / "meta.json"
        meta = json.loads(mf.read_text(encoding="utf-8"))
        meta["description"] = body["description"]
        meta["affiliate_links"] = (meta.get("affiliate_links") or []) + items
        mf.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        done += 1
        log(f"  đã chèn {len(items)} link vào: {c['title']}")
    return done


def preview_md(tid: str) -> str:
    cat = T.require(tid)
    import groups
    import links

    ok, note = groups.affiliate(cat)
    if not ok:
        return "Nhóm nội dung của kênh này không gắn link bán hàng/affiliate." + (f" {note}" if note else "")
    lines = []
    if not cat.get("affiliate_links"):
        lines.append("Kênh chưa có link nào. Thêm ở tab **Chủ đề chính → Kiếm tiền: link tiếp thị liên kết**.")
    else:
        rows, _ = plan(tid)
        if rows:
            lines.append(f"**{len(rows)} video dài** sẽ được chèn link (kèm câu công khai):")
            lines += [f"- {c['title']}: " + ", ".join(a["name"] for a in c["items"]) for c in rows]
        else:
            lines.append("Không có video dài đã đăng nào cần chèn thêm link.")
    miss = links.missing_products(tid)
    if miss:
        lines += ["", "**Kịch bản hay nhắc tới nhưng bạn chưa có link:** "
                  + ", ".join(f"{p} ({n} video)" for p, n in miss)]
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("preview", "apply"):
        sys.exit("python affiliate.py preview|apply <id chủ đề>")
    print(preview_md(sys.argv[2]) if sys.argv[1] == "preview" else f"Đã chèn vào {apply(sys.argv[2])} video")
