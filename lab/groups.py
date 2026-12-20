"""Nhóm nội dung (sức khỏe, tài chính, game...) và hồ sơ kênh: quy tắc cho từng bước của tool lấy từ đây, không gắn cứng.

- Danh mục nhóm: content_groups.json (tóm tắt chính sách YouTube/TikTok/Facebook theo nhóm, có link và ngày kiểm tra).
- Mỗi chủ đề chính (kênh) khai báo: group (nhóm chính), group2 (nhóm phụ, tùy chọn), audience (khán giả), senior
  (khán giả lớn tuổi: đọc chậm, chữ to), tone (giọng điệu), profile (quy tắc riêng của kênh, Claude soạn, bạn sửa được).
- block(cat, "script"|"review"|"ads"|"qa"|"sources"|"comments"|"kit"|"localize"|"image") trả khối quy tắc chèn vào prompt.

  python groups.py list
  python groups.py profile <id chủ đề>     # Claude soạn hồ sơ kênh từ nhóm + định hướng
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "content_groups.json"
DEFAULT = "chung"
_cache: dict | None = None


def catalog() -> dict:
    global _cache
    if _cache is None:
        _cache = json.loads(CATALOG.read_text(encoding="utf-8"))
    return _cache


def choices() -> list[tuple[str, str]]:
    return [(g["name"], g["id"]) for g in catalog()["groups"]]


def group(gid: str | None) -> dict:
    gs = {g["id"]: g for g in catalog()["groups"]}
    return gs.get(gid or DEFAULT) or gs[DEFAULT]


def groups_of(cat: dict | None) -> list[dict]:
    cat = cat or {}
    out = [group(cat.get("group"))]
    if cat.get("group2") and cat["group2"] != out[0]["id"]:
        out.append(group(cat["group2"]))
    return out


def senior(cat: dict | None) -> bool:
    return bool((cat or {}).get("senior"))


def made_for_kids(cat: dict | None) -> bool:
    return any(g.get("made_for_kids") for g in groups_of(cat))


def yt_category(cat: dict | None) -> str:
    return groups_of(cat)[0].get("yt_category") or "22"


VERIFY_RANK = {"none": 0, "basic": 1, "strict": 2}


def verify(cat: dict | None) -> str:
    return max((g.get("verify", "basic") for g in groups_of(cat)), key=lambda v: VERIFY_RANK.get(v, 1))


def disclaimer(cat: dict | None, lang: str = "vi") -> str:
    for g in groups_of(cat):
        d = g.get("disclaimer")
        if d:
            return d.get(lang) or d.get("vi") or ""
    return ""


def affiliate(cat: dict | None) -> tuple[bool, str]:
    allowed = all(g.get("affiliate", {}).get("allowed", True) for g in groups_of(cat))
    note = " ".join(g.get("affiliate", {}).get("note", "") for g in groups_of(cat)).strip()
    return allowed, note


def seasons(cat: dict | None) -> str:
    return " ".join(g.get("seasons", "") for g in groups_of(cat)).strip()


def audience(cat: dict | None) -> str:
    cat = cat or {}
    a = (cat.get("audience") or "").strip() or "người xem phổ thông"
    return a + (" (lớn tuổi)" if senior(cat) and "tuổi" not in a else "")


def _lines(items: list[str]) -> str:
    return "\n".join(f"- {x}" for x in items if x)


def block(cat: dict | None, purpose: str, lang: str = "vi") -> str:
    """Khối quy tắc theo nhóm nội dung + hồ sơ kênh cho một bước. Rỗng nếu không có gì đặc biệt."""
    gs = groups_of(cat)
    cat = cat or {}
    names = " + ".join(g["name"] for g in gs)
    out: list[str] = []
    writing = [w for g in gs for w in g.get("writing", [])]
    forbidden = [f for g in gs for f in g.get("forbidden", [])]
    ads = " ".join(g.get("ads", "") for g in gs).strip()
    visual = " ".join(g.get("visual", "") for g in gs).strip()
    aud = audience(cat)
    tone = (cat.get("tone") or "").strip()
    senior_rule = ("Khán giả lớn tuổi: câu ngắn, rõ, dễ nghe; xưng hô tôn trọng, ấm áp." if senior(cat) else "")
    prof = (cat.get("profile") or "").strip()
    if purpose in ("script", "review", "localize", "repurpose"):
        out.append(f"NHÓM NỘI DUNG CỦA KÊNH: {names}. Khán giả: {aud}." + (f" Giọng điệu: {tone}." if tone else ""))
        out += [_lines(writing + ([senior_rule] if senior_rule else []))]
        if forbidden:
            out.append("TUYỆT ĐỐI TRÁNH:\n" + _lines(forbidden))
        if purpose == "review" and ads:
            out.append("Rủi ro quảng cáo riêng của nhóm: " + ads)
        if purpose in ("script", "review"):
            v = verify(cat)
            out.append({"strict": "Mức kiểm chứng: CHẶT. Mọi khẳng định quan trọng phải khớp nguồn chính thức ("
                                  + "; ".join(g.get("sources_hint", "") for g in gs if g.get("sources_hint")) + ").",
                        "basic": "Mức kiểm chứng: cơ bản. Không bịa số liệu, tên người, trích dẫn.",
                        "none": "Nội dung chủ yếu sáng tạo/giải trí: không cần nguồn, nhưng không trình bày hư cấu như sự thật."}[v])
            ok, note = affiliate(cat)
            out.append("\"products\": " + (f"chỉ đồ dùng hữu ích liên quan trực tiếp. {note}" if ok else "để trống [] (nhóm này không gắn bán hàng)."))
    elif purpose == "ads":
        if ads or forbidden:
            out.append(f"Kênh thuộc nhóm {names}, rủi ro hay gặp: {ads} " + ("; ".join(forbidden)))
    elif purpose in ("qa", "image"):
        if visual:
            out.append(f"Hình ảnh nhóm {names}: {visual}")
        if senior(cat):
            out.append("Khán giả lớn tuổi: động tác, đồ vật trong hình phải an toàn cho người cao tuổi.")
    elif purpose == "sources":
        out.append(f"Nhóm {names}. Nguồn ưu tiên: " + ("; ".join(g.get("sources_hint", "") for g in gs if g.get("sources_hint"))
                                                    or "nguồn gốc có uy tín của lĩnh vực"))
    elif purpose == "comments":
        c = " ".join(g.get("comments", "") for g in gs).strip()
        if c:
            out.append(f"Quy tắc trả lời của nhóm {names}: {c}")
    elif purpose == "kit":
        d = disclaimer(cat, lang)
        ok, note = affiliate(cat)
        out.append(f"Nhóm {names}." + (f" Câu nhắc bắt buộc: \"{d}\"." if d else "")
                   + ("" if ok else " Không gắn sản phẩm/affiliate.") + (f" {note}" if ok and note else ""))
    if prof and purpose in ("script", "review", "localize", "repurpose", "ads", "comments"):
        out.append("QUY TẮC RIÊNG CỦA KÊNH:\n" + prof)
    txt = "\n".join(x for x in out if x.strip())
    return ("\n\n" + txt) if txt else ""


PROFILE_PROMPT = """Soạn HỒ SƠ QUY TẮC cho kênh video "{name}".
Định hướng kênh: {desc}
Nhóm nội dung: {groups}. Khán giả: {aud}. Giọng điệu mong muốn: {tone}.
Quy tắc chung của nhóm (đã có sẵn, KHÔNG chép lại):
{rules}

Viết 5-10 gạch đầu dòng tiếng Việt, CỤ THỂ cho kênh này (không chung chung): cách xưng hô, độ dài câu, kiểu ví dụ, điều
khán giả này hay hiểu sai, chủ đề nhạy cảm riêng của ngách cần tránh, cách kết video, điều làm kênh khác kênh khác.
Chỉ trả về các gạch đầu dòng, mỗi dòng bắt đầu bằng "- "."""


def make_profile(cat: dict) -> str:
    from analyzer import ask_claude_text

    gs = groups_of(cat)
    rules = block(cat | {"profile": ""}, "script")
    txt = ask_claude_text(PROFILE_PROMPT.format(name=cat.get("channel") or cat["name"], desc=cat.get("desc") or "(chưa có)",
                                                groups=" + ".join(g["name"] for g in gs), aud=audience(cat),
                                                tone=cat.get("tone") or "(tự chọn hợp khán giả)", rules=rules), timeout=600)
    return "\n".join(x.rstrip() for x in txt.splitlines() if x.strip().startswith("- "))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    import topics as T

    if len(sys.argv) > 1 and sys.argv[1] == "profile":
        cat = T.require(sys.argv[2])
        print(make_profile(cat))
        return
    for name, gid in choices():
        g = group(gid)
        print(f"{gid:20} {name}  (YouTube cat {g['yt_category']}, kiểm chứng {g['verify']}"
              + (", DÀNH CHO TRẺ EM" if g.get("made_for_kids") else "") + ")")


if __name__ == "__main__":
    main()
