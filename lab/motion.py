"""Cảnh đồ họa chuyển động (motion graphics) cho cảnh không có ảnh/clip.

Khi Flow hết lượt, cần người dùng, hoặc chạy --no-flow, các cảnh không có ảnh/clip trước đây chỉ có hình tròn mặc định.
Module này gọi Claude MỘT lần cho cả video: mỗi cảnh thiếu hình được chọn một mẫu đồ họa và điền nội dung
từ đúng lời đọc của cảnh đó. compose.py dựng các mẫu bằng HTML/GSAP (cùng hệ "thẻ" với card).

Mẫu: kinetic, icons, quote, question, timeline, bars, keyword + checklist, steps, compare, stat (của card).
Kết quả lưu vào script.json: scenes[i]["mg"]. Cảnh có ảnh/clip sau này (chạy lại từ media) vẫn ưu tiên ảnh/clip.

Chống bịa số: mọi chữ số trong mẫu phải có trong lời đọc của cảnh; sai thì bỏ mẫu đó.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TYPES = ("kinetic", "icons", "quote", "question", "timeline", "bars", "keyword", "line", "columns",
         "checklist", "steps", "compare", "stat")
CENTER = ("kinetic", "quote", "question", "keyword")  # khối giữa khung, không tiêu đề
BGS = 4  # số kiểu nền (compose.py: .card.bg0 .. .bg3)

PROMPT = """Bạn là người dựng đồ họa chuyển động (motion graphics) cho video {fmt}, ngôn ngữ "{lang}".
Các cảnh dưới đây KHÔNG có ảnh/clip; mỗi cảnh cần một khung đồ họa chữ + biểu tượng, dựng bằng code, hiện cùng lời đọc.
Chủ đề video: {title}

Cảnh cần đồ họa (số thứ tự, lời đọc):
{scenes}

Chọn cho MỖI cảnh một mẫu, nội dung LẤY TỪ ĐÚNG LỜI ĐỌC của cảnh đó (không thêm ý, không thêm số liệu):
- "kinetic": {{"lines": ["2-3 dòng, mỗi dòng ≤ 5 từ, tóm câu chính"], "em": "1 từ trong lines cần nhấn"}}
- "icons": {{"title": "≤ 6 từ", "items": [{{"icon": "1 emoji", "label": "≤ 3 từ"}}, ...2-4 mục]}}
- "quote": {{"text": "câu nói ≤ 16 từ có trong lời đọc", "by": "người nói nếu lời đọc nêu tên, không thì để trống"}}
- "question": {{"text": "câu hỏi ≤ 12 từ"}}
- "timeline": {{"title": "≤ 6 từ", "items": [{{"when": "≤ 12 ký tự (sáng, bước 1, 7 giờ...)", "what": "≤ 6 từ"}}, ...2-4]}}
- "bars": {{"title": "≤ 6 từ", "unit": "đơn vị", "items": [{{"label": "≤ 3 từ", "value": số}}, ...2-4]}}
  CHỈ khi lời đọc nêu rõ từng con số; không có số thì không dùng.
- "line": {{"title": "≤ 6 từ", "unit": "$ hoặc % hoặc để trống", "points": [{{"x": "nhãn mốc (năm, bước) ≤ 10 ký tự", "y": số}}, ...3-7 điểm theo thời gian]}}
  Biểu đồ đường vẽ dần (đi xuống đỏ, đi lên vàng): cho giá/giá trị thay đổi theo thời gian (đỉnh -> đáy -> hồi phục).
- "columns": {{"title": "≤ 6 từ", "unit": "$ hoặc % hoặc để trống", "items": [{{"label": "≤ 3 từ", "value": số, "down": true nếu là mất mát}}, ...2-5]}}
  Cột đứng so sánh các giá trị (vd số tiền sau 10/20/30 năm, bắt đầu sớm và muộn).
- "keyword": {{"word": "1-3 từ then chốt", "sub": "≤ 8 từ giải thích"}}
- "checklist" / "steps": {{"title": "≤ 6 từ", "items": ["mỗi ý ≤ 7 từ", ...2-4]}}
- "compare": {{"title": "≤ 6 từ", "do": ["≤ 3 ý nên"], "dont": ["≤ 3 ý tránh"]}}
- "stat": {{"value": "con số có trong lời đọc", "label": "≤ 10 từ", "source": "nguồn nếu lời đọc nêu"}}

Quy tắc:
- ƯU TIÊN HÌNH DỮ LIỆU: cảnh nào lời đọc nêu từ 2 con số trở lên về thay đổi theo thời gian hoặc so sánh thì BẮT BUỘC dùng
  line / columns / bars (hoặc stat nếu một con số), KHÔNG dùng keyword hay quote. Giá trị y/value là số THẬT trong lời đọc
  (đổi chữ thành số: "twenty-two hundred" -> 2200; "seven percent" -> 7); không tự tính thêm, không làm tròn khác lời đọc.
  keyword chỉ dùng cho câu chốt, tối đa 1/5 số cảnh.
- Đa dạng: hai cảnh liền nhau KHÔNG cùng mẫu; cả video không dùng một mẫu quá 1/3 số cảnh.
- Hợp nội dung: liệt kê -> checklist/icons; trình tự/thời gian -> steps/timeline; đúng-sai -> compare;
  câu hỏi tu từ -> question; câu chốt/lời khuyên -> keyword/kinetic; trích lời -> quote.
- Emoji đơn giản, dễ hiểu (🍎 💧 🛏️ 🚶 ⏰ ❤️ ...), không dùng logo, cờ hay biểu tượng thương hiệu.
- Các ý theo đúng thứ tự lời đọc.

Chỉ trả JSON: {{"scenes": [{{"i": số thứ tự cảnh, "type": "...", ...các trường của mẫu}}]}}"""


def _short(x, n: int = 60) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()[:n]


UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
         "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
         "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90, "half": 0, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "tenth": 10}
SCALE = {"hundred": 100, "thousand": 1000, "million": 10 ** 6, "billion": 10 ** 9, "trillion": 10 ** 12}


def spoken_numbers(text: str) -> set[int]:
    """Số viết bằng chữ tiếng Anh trong lời đọc ("twenty-five", "ten thousand", "nineteen twenty-nine", "twenty-two hundred")
    -> tập giá trị số (cả dạng năm, cả dạng ghép), để đối chiếu với chữ số trong mẫu đồ họa."""
    out: set[int] = set()
    for seg in re.split(r"[,.;:!?()\"“”]+|\s[—–]\s", text.lower().replace("-", " ")):  # số không nối qua dấu câu
        out |= _spoken_run(re.findall(r"[a-z]+", seg))
    for v in list(out):
        if v >= 1000:
            out.update({v // 1000, v // 10 ** 6})
    return out


def _spoken_run(toks: list[str]) -> set[int]:
    out: set[int] = set()
    i = 0
    while i < len(toks):
        if toks[i] not in UNITS and toks[i] not in SCALE:
            i += 1
            continue
        j = i
        while j < len(toks) and (toks[j] in UNITS or toks[j] in SCALE or (toks[j] == "and" and j + 1 < len(toks)
                                                                       and (toks[j + 1] in UNITS or toks[j + 1] in SCALE))):
            j += 1
        run = [t for t in toks[i:j] if t != "and"]
        total = cur = 0
        for t in run:
            if t in UNITS:
                cur += UNITS[t]
                out.add(UNITS[t])
            else:
                s = SCALE[t]
                if s == 100:
                    cur = max(cur, 1) * 100
                else:
                    total += max(cur, 1) * s
                    cur = 0
                    out.add(s)
            out.add(total + cur)
        # năm / số ghép kiểu "nineteen twenty-nine" (19|29), "twenty twenty-six", "twenty-two hundred"
        vals = [UNITS[t] for t in run if t in UNITS]
        if 2 <= len(vals) <= 4 and run[0] in UNITS and 10 <= UNITS[run[0]] <= 20 and "hundred" not in run:
            out.add(UNITS[run[0]] * 100 + sum(vals[1:]))
        i = j
    return out


def _digits_ok(m: dict, text: str) -> bool:
    """Mọi cụm chữ số trong mẫu phải xuất hiện trong lời đọc (chữ số hoặc số viết bằng chữ): chống bịa số."""
    have = set(re.findall(r"\d+", text.replace(".", "").replace(",", "")))
    have |= {str(v) for v in spoken_numbers(text)}
    blob = json.dumps({k: v for k, v in m.items() if k not in ("type", "bg")}, ensure_ascii=False)
    for d in re.findall(r"\d+(?:[.,]\d+)?", blob):
        if d.replace(".", "").replace(",", "") not in have:
            return False
    return True


def _icon(x) -> str:
    x = str(x or "").strip()
    return x if x and len(x) <= 8 and not re.search(r"[\w<>&\"']", x) else "•"


def _fnum(x) -> float | None:
    try:
        v = float(str(x).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None
    return int(v) if v == int(v) else round(v, 2)


def clean(m, text: str) -> dict | None:
    """Kiểm và cắt ngắn một mẫu; sai dạng hoặc có số không có trong lời đọc -> None."""
    if not isinstance(m, dict) or m.get("type") not in TYPES:
        return None
    t = m["type"]
    out: dict = {"type": t}
    if t in ("checklist", "steps", "compare", "stat"):
        from compose import clean_card
        c = clean_card(m)
        if not c:
            return None
        out = c
    elif t == "kinetic":
        lines = [_short(x, 40) for x in m.get("lines", []) if str(x).strip()][:3]
        if not lines:
            return None
        em = _short(m.get("em"), 30)
        out.update(lines=lines, em=em if em and any(em.lower() in ln.lower() for ln in lines) else "")
    elif t == "icons":
        items = [{"icon": _icon(x.get("icon")), "label": _short(x.get("label"), 28)}
                 for x in m.get("items", []) if isinstance(x, dict) and str(x.get("label", "")).strip()][:4]
        if len(items) < 2:
            return None
        out.update(title=_short(m.get("title"), 48), items=items)
    elif t == "quote":
        tx = _short(m.get("text"), 120)
        if not tx:
            return None
        out.update(text=tx, by=_short(m.get("by"), 40))
    elif t == "question":
        tx = _short(m.get("text"), 90)
        if not tx:
            return None
        out.update(text=tx if tx.endswith("?") else tx + "?")
    elif t == "timeline":
        items = [{"when": _short(x.get("when"), 14), "what": _short(x.get("what"), 48)}
                 for x in m.get("items", []) if isinstance(x, dict) and str(x.get("what", "")).strip()][:4]
        if len(items) < 2:
            return None
        out.update(title=_short(m.get("title"), 48), items=items)
    elif t == "bars":
        items = []
        for x in m.get("items", []):
            try:
                v = float(str(x.get("value")).replace(",", "."))
            except (TypeError, ValueError, AttributeError):
                return None
            if v < 0 or not str(x.get("label", "")).strip():
                return None
            items.append({"label": _short(x.get("label"), 28), "value": int(v) if v == int(v) else round(v, 2)})
        if not 2 <= len(items) <= 4 or max(i["value"] for i in items) <= 0:
            return None
        out.update(title=_short(m.get("title"), 48), unit=_short(m.get("unit"), 14), items=items)
    elif t == "columns":
        items = []
        for x in m.get("items", []):
            v = _fnum(x.get("value") if isinstance(x, dict) else None)
            if v is None or v < 0 or not str(x.get("label", "")).strip():
                return None
            items.append({"label": _short(x.get("label"), 24), "value": v, **({"down": True} if x.get("down") else {})})
        if not 2 <= len(items) <= 5 or max(i["value"] for i in items) <= 0:
            return None
        out.update(title=_short(m.get("title"), 48), unit=_short(m.get("unit"), 8), items=items)
    elif t == "line":
        pts = []
        for x in m.get("points", []):
            v = _fnum(x.get("y") if isinstance(x, dict) else None)
            if v is None or not str(x.get("x", "")).strip():
                return None
            pts.append({"x": _short(x.get("x"), 14), "y": v})
        if not 3 <= len(pts) <= 7:
            return None
        out.update(title=_short(m.get("title"), 48), unit=_short(m.get("unit"), 8), points=pts)
    elif t == "keyword":
        w = _short(m.get("word"), 32)
        if not w:
            return None
        out.update(word=w, sub=_short(m.get("sub"), 70))
    return out if _digits_ok(out, text) else None


def fallback(sc: dict) -> dict | None:
    """Không có mẫu từ Claude: dùng tiêu đề cảnh ("big") làm từ khóa, không có thì để hình mặc định."""
    big = _short(sc.get("big"), 32)
    return {"type": "keyword", "word": big, "sub": ""} if big and _digits_ok({"w": big}, sc.get("text", "")) else None


def plan(job: Path, script: dict, has_media, log=print, ask=None) -> int:
    """Điền scenes[i]["mg"] cho cảnh thiếu ảnh/clip (chưa có card/mg). Ghi lại script.json. Trả số cảnh đã điền."""
    scenes = script.get("scenes", [])
    todo = [i for i, sc in enumerate(scenes) if not sc.get("card") and not sc.get("mg") and not has_media(i)]
    if not todo:
        return 0
    if ask is None:
        from analyzer import ask_claude as ask
    lines = "\n".join(f"{i + 1}. {_short(scenes[i].get('text'), 600)}" for i in todo)
    got: dict[int, dict] = {}
    try:
        res = ask(PROMPT.format(fmt="dài 16:9" if script.get("format") == "long" else "ngắn dọc 9:16",
                                lang=script.get("lang", "vi"), title=_short(script.get("title"), 120), scenes=lines))
        for m in res.get("scenes", []) if isinstance(res, dict) else []:
            try:
                i = int(m.get("i")) - 1
            except (TypeError, ValueError):
                continue
            if i in todo and (c := clean(m, scenes[i].get("text", ""))):
                got[i] = c
    except Exception as e:  # noqa: BLE001
        log(f"Đồ họa chuyển động: Claude lỗi ({str(e)[:120]}), dùng mẫu từ khóa")
    n = 0
    prev_type = None
    for k, i in enumerate(todo):
        c = got.get(i) or fallback(scenes[i])
        if not c:
            continue
        if prev_type == c["type"] and todo[k - 1] == i - 1:
            log(f"  cảnh {i + 1}: trùng mẫu {c['type']} với cảnh trước (giữ, khác nền)")
        c["bg"] = k % BGS
        scenes[i]["mg"] = c
        prev_type = c["type"]
        n += 1
    (job / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    kinds = {}
    for i in todo:
        if scenes[i].get("mg"):
            kinds[scenes[i]["mg"]["type"]] = kinds.get(scenes[i]["mg"]["type"], 0) + 1
    log(f"Đồ họa chuyển động: {n}/{len(todo)} cảnh thiếu hình ({', '.join(f'{k} {v}' for k, v in kinds.items())})")
    return n


OVER_TYPES = ("checklist", "steps", "compare", "stat", "timeline", "bars", "columns", "line", "icons")
OVER_MAX = 0.2  # tối đa 1/5 số cảnh ảnh có đồ họa đè lên

OVER_PROMPT = """Bạn dựng đồ họa thông tin ĐÈ LÊN ẢNH cho video {fmt}, ngôn ngữ "{lang}". Chủ đề: {title}

Các cảnh có ảnh (số thứ tự, lời đọc):
{scenes}

CHỈ chọn cảnh mà người xem cần NHÌN THẤY thông tin mới nhớ được: con số, so sánh, danh sách, các bước. Cảnh kể chuyện,
cảm xúc, chào hỏi thì để nguyên ảnh. Bảng phải có con số hoặc ít nhất 3 mục; chỉ 1-2 ý thì để nguyên ảnh. Chọn tối đa {limit} cảnh, không chọn hai cảnh liền nhau; không có cảnh đáng thì trả rỗng.
Nội dung lấy từ đúng lời đọc của cảnh, không thêm ý, không thêm số liệu. Mẫu:
- "checklist" / "steps": {{"title": "≤ 6 từ", "items": ["mỗi ý ≤ 7 từ", ...2-4]}}
- "compare": {{"title": "≤ 6 từ", "do": ["≤ 3 ý nên"], "dont": ["≤ 3 ý tránh"]}}
- "stat": {{"value": "con số có trong lời đọc", "label": "≤ 10 từ", "source": "nguồn nếu lời đọc nêu"}}
- "icons": {{"title": "≤ 6 từ", "items": [{{"icon": "1 emoji", "label": "≤ 3 từ"}}, ...2-4]}}
- "timeline": {{"title": "≤ 6 từ", "items": [{{"when": "≤ 12 ký tự", "what": "≤ 6 từ"}}, ...2-4]}}
- "bars" / "columns": {{"title": "≤ 6 từ", "unit": "đơn vị", "items": [{{"label": "≤ 3 từ", "value": số}}, ...2-4]}} (chỉ khi lời đọc nêu từng số)
- "line": {{"title": "≤ 6 từ", "unit": "$ hoặc %", "points": [{{"x": "mốc", "y": số}}, ...3-7]}}

Chỉ trả JSON: {{"scenes": [{{"i": số thứ tự cảnh, "type": "...", ...các trường của mẫu}}]}}"""


def worth(c: dict | None) -> bool:
    """Đủ thông tin để đáng che ảnh: có con số, hoặc từ 3 mục trở lên."""
    if not c:
        return False
    if c.get("type") in ("stat", "bars", "columns", "line"):
        return True
    return len(c.get("items", [])) + len(c.get("do", [])) + len(c.get("dont", [])) >= 3


def plan_overlay(job: Path, script: dict, has_image, log=print, ask=None) -> int:
    """Điền scenes[i]["ov"] cho vài cảnh ảnh giàu thông tin. Gọi Claude một lần, ghi vào script.json (không hỏi lại)."""
    scenes = script.get("scenes", [])
    todo = [i for i, sc in enumerate(scenes) if not sc.get("card") and has_image(i)]
    if not todo or script.get("overlay_done"):
        return 0
    if ask is None:
        from analyzer import ask_claude as ask
    limit = max(1, round(len(todo) * OVER_MAX))
    lines = "\n".join(f"{i + 1}. {_short(scenes[i].get('text'), 600)}" for i in todo)
    res = ask(OVER_PROMPT.format(fmt="dài 16:9" if script.get("format") == "long" else "ngắn dọc 9:16",
                                 lang=script.get("lang", "vi"), title=_short(script.get("title"), 120),
                                 scenes=lines, limit=limit))
    used: list[int] = []
    for m in res.get("scenes", []) if isinstance(res, dict) else []:
        try:
            i = int(m.get("i")) - 1
        except (TypeError, ValueError, AttributeError):
            continue
        if len(used) >= limit or i not in todo or any(abs(i - u) <= 1 for u in used):
            continue
        if m.get("type") in OVER_TYPES and (c := clean(m, scenes[i].get("text", ""))) and worth(c):
            scenes[i]["ov"] = c
            used.append(i)
    script["overlay_done"] = True
    (job / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Đồ họa đè lên ảnh: {len(used)} cảnh ({', '.join(str(i + 1) + ' ' + scenes[i]['ov']['type'] for i in sorted(used))})")
    return len(used)


def clear(job: Path) -> int:
    """Xóa mọi mẫu mg (để Claude chọn lại)."""
    f = job / "script.json"
    s = json.loads(f.read_text(encoding="utf-8"))
    n = sum(1 for sc in s.get("scenes", []) if sc.pop("mg", None))
    f.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    return n
