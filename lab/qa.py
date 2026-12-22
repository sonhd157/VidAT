"""Bước "qa": Claude xem từng ảnh/clip Flow trước khi dựng, bắt lỗi hình AI và tự tạo lại ảnh lỗi nặng (0 credit).

Lỗi nặng (major) = người xem bình thường nhận ra ngay khi xem ở tốc độ thường, HOẶC sai/nguy hiểm về nội dung:
  bàn tay/ngón dị dạng rõ, mặt méo, chữ lạ to và dễ thấy, hình không khớp lời đọc, động tác/đồ vật không an toàn
  (người già đứng trên ghế đẩu, sàn ướt không có tay vịn...), hình gợi ý sai về y khoa, có logo/thương hiệu lạ.
Lỗi nhẹ (minor) = chỉ thấy khi soi kỹ: ngón hơi lạ ở góc, chữ nguệch ngoạc nhỏ trên giấy...

- Ảnh lỗi nặng: tạo lại 1 lần với prompt đã sửa rồi kiểm lại; vẫn lỗi thì đưa vào checklist duyệt.
- Clip lỗi nặng: không tự tạo lại (tốn credit) -> checklist "xem lại cảnh N" để người duyệt quyết định.
- Kết quả: qa.json (bộ nhớ đệm theo file: chỉ kiểm lại ảnh/clip đã đổi), qa.md (checklist cho Hộp duyệt).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

BATCH = 10  # số hình mỗi lần hỏi Claude

PROMPT = """Bạn là người kiểm duyệt hình ảnh cho kênh YouTube "{channel}" (khán giả: {audience}). Hình do AI tạo, sẽ hiện
khoảng {secs} giây mỗi cảnh trong video. Dùng công cụ Read đọc LẦN LƯỢT từng file dưới đây (ảnh clip là 3 khung hình
ghép ngang: đầu - giữa - cuối clip), so với lời đọc của cảnh đó, rồi đánh giá.

{items}

Tiêu chí:
- "major" (lỗi nặng) CHỈ khi: người xem bình thường nhận ra ngay ở tốc độ xem thường (tay/ngón dị dạng rõ, mặt méo, người
  thừa/thiếu chi, chữ lạ to dễ thấy), HOẶC hình không khớp/ngược nghĩa lời đọc, HOẶC hành động/đồ vật không an toàn hay
  sai về chuyên môn theo quy tắc của kênh bên dưới, HOẶC có logo/thương hiệu/chữ ký lạ (KHÔNG tính dấu ✦ hay chữ "Veo" nhỏ ở góc dưới phải: tool tự che/cắt).
- Cảnh có ghi "nhân vật chuẩn": đọc thêm file ảnh chuẩn đó; nhân vật trong hình KHÁC rõ ảnh chuẩn (tuổi, kiểu/màu tóc,
  kính, trang phục, nét mặt) -> "major" và ghi rõ khác ở đâu; fix_prompt mô tả lại đúng ngoại hình chuẩn.
- "minor": lỗi chỉ thấy khi soi kỹ. "ok": không có gì đáng kể.
- Với lỗi nặng ở ẢNH: viết "fix_prompt" tiếng Anh = prompt mới đầy đủ (giữ phong cách, nhân vật, bố cục) đã tránh lỗi đó
  (vd tay để ngoài khung hoặc cầm vật, không có chữ, thêm tay vịn...).

Chỉ trả JSON:
{{"results": [{{"scene": n, "kind": "image|clip", "verdict": "ok|minor|major", "problems": ["tiếng Việt, ngắn"],
  "fix_prompt": "(chỉ khi ảnh major)"}}]}}
{rules}"""


def _key(p: Path) -> str:
    st = p.stat()
    return f"{p.name}:{st.st_size}:{int(st.st_mtime)}"


def _media(job: Path, script: dict) -> list[tuple[int, str, Path]]:
    out = []
    for i, _ in enumerate(script["scenes"], 1):
        clip = job / "flow" / f"scene-{i}.mp4"
        img = next((job / "img" / f"scene-{i}{e}" for e in (".jpg", ".png", ".webp")
                    if (job / "img" / f"scene-{i}{e}").exists()), None)
        if clip.exists():
            out.append((i, "clip", clip))
        elif img:
            out.append((i, "image", img))
    th = job / "img" / "thumb.jpg"
    if th.exists():
        out.append((0, "image", th))
    return out


def _preview(src: Path, kind: str, dst: Path, run) -> bool:
    """Ảnh thu nhỏ cho Claude đọc (ít token): ảnh rộng 768; clip = 3 khung ghép ngang."""
    if kind == "image":
        r = run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", "scale=768:-2", "-q:v", "4", str(dst)])
    else:
        r = run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf",
                 "fps=1/2.7,scale=512:-2,tile=3x1", "-frames:v", "1", "-q:v", "4", str(dst)])
    return r.returncode == 0 and dst.exists()


def run_qa(job: Path, args, *, log, run, extract_json, category) -> None:
    def _refs(prompt: str) -> tuple:
        import cast as C

        proj, refs = C.refs_for((category or {}).get("id"), prompt)
        return (refs, proj)

    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    if getattr(args, "no_qa", False):
        log("Bỏ qua kiểm tra hình (--no-qa)")
        return
    media = _media(job, script)
    if not media:
        log("Không có ảnh/clip Flow nào để kiểm")
        return
    cache_f = job / "qa.json"
    cache = json.loads(cache_f.read_text(encoding="utf-8")) if cache_f.exists() else {"files": {}, "regenerated": []}
    long = script.get("format") == "long"
    secs = "8-12" if long else "4-6"
    chan = category["name"] if category else "của tôi"
    audience = __import__("groups").audience(category) + ". " + ((category or {}).get("desc") or "")

    import cast as C

    tid = (category or {}).get("id")

    def check(items: list[tuple[int, str, Path]]) -> dict[str, dict]:
        prev_dir = job / "qa"
        prev_dir.mkdir(exist_ok=True)
        for f in C.ref_images(tid, " ".join(sc.get("image_prompt", "") for sc in script["scenes"])):
            shutil.copy(f, prev_dir / f"ref-{f.name}")  # ảnh chuẩn nhân vật CỦA KÊNH NÀY để so
        got: dict[str, dict] = {}
        for b in range(0, len(items), BATCH):
            part = items[b:b + BATCH]
            lines = []
            for i, kind, p in part:
                name = f"{'clip' if kind == 'clip' else 'img'}-{i}.jpg"
                if not _preview(p, kind, prev_dir / name, run):
                    continue
                sc = script["scenes"][i - 1] if i else {"text": "(thumbnail của video: " + script.get("title", "") + ")"}
                refs = [f"`ref-{f.name}`" for f in C.ref_images(tid, sc.get("image_prompt", "") or sc.get("flow_prompt", ""))]
                lines.append(f"- Cảnh {i} ({'clip' if kind == 'clip' else 'ảnh'}): file `{name}` | lời đọc: {sc['text'][:300]}"
                             + (f" | nhân vật chuẩn: {', '.join(refs)}" if refs else ""))
            if not lines:
                continue
            prompt = PROMPT.format(channel=chan, audience=audience[:300], secs=secs, items="\n".join(lines),
                                   rules=__import__("groups").block(category, "qa"))
            res = None
            for attempt in (1, 2):
                __import__('usage').note(claude_calls=1)
                r = run(__import__("llm").cmd("qa", "--max-turns", str(len(lines) + 8),
                         "--tools", "Read", "--allowedTools", "Read"), cwd=prev_dir, timeout=1200, input=prompt)
                __import__("llm").check(r)
                try:
                    res = extract_json(r.stdout)
                    break
                except Exception as e:  # noqa: BLE001
                    log(f"  QA lần {attempt}: không đọc được JSON ({e})")
            for x in (res or {}).get("results", []):
                try:
                    n = int(x.get("scene", -1))
                except (TypeError, ValueError):
                    continue
                for i, kind, p in part:
                    if i == n:
                        got[_key(p)] = {"scene": i, "kind": kind, "verdict": str(x.get("verdict", "ok")).lower(),
                                        "problems": x.get("problems") or [], "fix_prompt": x.get("fix_prompt") or ""}
            log(f"  đã kiểm {min(b + BATCH, len(items))}/{len(items)} hình")
        return got

    todo = [m for m in media if _key(m[2]) not in cache["files"]]
    log(f"Claude kiểm tra {len(todo)} ảnh/clip mới (đã kiểm trước đó: {len(media) - len(todo)})")
    cache["files"].update(check(todo))

    # tạo lại ảnh lỗi nặng (0 credit), mỗi cảnh tối đa 1 lần
    redo = []
    for i, kind, p in media:
        r = cache["files"].get(_key(p), {})
        if kind == "image" and r.get("verdict") == "major" and r.get("fix_prompt") and i not in cache["regenerated"]:
            redo.append((i, p, r["fix_prompt"]))
    if redo and not getattr(args, "no_flow", False):
        from flow_client import FlowSession, FlowNeedsUser, FlowQuotaError

        style = script.get("style", "")
        log(f"Tạo lại {len(redo)} ảnh lỗi nặng bằng Flow (0 credit): cảnh {[i for i, _, _ in redo]}")
        try:
            with FlowSession(headless=args.headless, max_credits_per_item=args.max_credits,
                             aspect="16:9" if long else "9:16") as fs:
                fs.new_project()
                fs.credits_left()  # mở/đóng menu tài khoản một lần: tránh lỗi ở ảnh đầu tiên của dự án mới
                for i, p, fix in redo:
                    tmp = p.with_name(p.stem + ".new.jpg")
                    try:
                        try:
                            fs.make_image(f"{style} {fix}".strip(), tmp, *_refs(fix))
                        except (FlowNeedsUser, FlowQuotaError):
                            raise
                        except Exception as e1:  # noqa: BLE001
                            log(f"  cảnh {i}: lần 1 lỗi ({str(e1).splitlines()[0]}), thử lại")
                            fs.back_to_project()
                            fs.make_image(f"{style} {fix}".strip(), tmp, *_refs(fix))
                        bak = job / "qa" / f"rejected-{p.name}"
                        shutil.move(str(p), bak)
                        shutil.move(str(tmp), p.with_suffix(".jpg"))
                        if i:
                            script["scenes"][i - 1]["image_prompt"] = fix
                        else:
                            script["thumbnail_prompt"] = fix
                        cache["regenerated"].append(i)
                    except (FlowNeedsUser, FlowQuotaError):
                        raise
                    except Exception as e:  # noqa: BLE001
                        log(f"  cảnh {i}: tạo lại lỗi ({str(e).splitlines()[0]}), giữ ảnh cũ")
                        tmp.unlink(missing_ok=True)
                        try:
                            fs.back_to_project()
                        except Exception:  # noqa: BLE001
                            pass
        except (FlowNeedsUser, FlowQuotaError) as e:
            log(f"  Không tạo lại được ({e}); ảnh lỗi được đưa vào checklist duyệt")
        (job / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
        media = _media(job, script)
        again = [m for m in media if _key(m[2]) not in cache["files"]]
        if again:
            log(f"Kiểm lại {len(again)} ảnh vừa tạo lại")
            cache["files"].update(check(again))

    # tổng hợp
    now = {_key(p): (i, kind) for i, kind, p in media}
    cache["files"] = {k: v for k, v in cache["files"].items() if k in now}  # bỏ kết quả của file cũ đã thay
    rows = sorted(cache["files"].values(), key=lambda r: r["scene"])
    major = [r for r in rows if r["verdict"] == "major"]
    minor = [r for r in rows if r["verdict"] == "minor"]
    fixed = sorted(set(cache["regenerated"]))
    summary = (f"{len(rows)} hình đã kiểm: {len(major)} lỗi nặng còn lại, {len(minor)} lỗi nhẹ"
               + (f"; đã tự tạo lại cảnh {fixed}" if fixed else ""))
    cache["summary"] = summary
    cache_f.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")

    def name(r):
        return "Thumbnail" if r["scene"] == 0 else f"Cảnh {r['scene']} ({'clip' if r['kind'] == 'clip' else 'ảnh'})"

    md = ["# Kiểm tra hình AI", "", summary, ""]
    if major:
        md += ["## Phải xem lại trước khi duyệt", ""]
        md += [f"- [ ] {name(r)}: {'; '.join(r['problems']) or 'lỗi nặng'} - xem lại, ổn thì tích, không thì Yêu cầu sửa"
               for r in major]
        md.append("")
    if minor:
        md += ["## Lỗi nhẹ (chỉ thấy khi soi kỹ, không bắt buộc)", ""]
        md += [f"- {name(r)}: {'; '.join(r['problems'])}" for r in minor]
    (job / "qa.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    log(f"QA: {summary} -> qa.md")
