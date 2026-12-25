"""Công trình 3D cắt lớp (phong cách hình `cutaway3d`): hồ sơ đo đạc -> một mô hình chung -> cú máy từng cảnh.

Khác cảnh code thường (explainer.py, mỗi cảnh một hình riêng), ở đây cả video dùng MỘT công trình:
1. research(): trước khi viết kịch bản, Claude tìm bản đo vẽ công khai (HABS/HAER/HALS, Viollet-le-Duc...) -> dossier.json:
   từng bộ phận, kích thước, nguồn, độ chắc chắn (measured / published / estimated).
2. script_block(): kịch bản chỉ được nêu con số có nguồn trong hồ sơ.
3. make_model(): Claude viết mô hình theo mét bằng bộ dựng của VidAT (vendor/.../runtime/cutaway.js), chụp nhiều góc,
   Claude xem ảnh và tự sửa -> code3d/model.js.
4. make_shots(): một lượt Claude lên cú máy cho mọi cảnh (JSON: góc máy, lát cắt, nhãn ngắn), chụp thử, xem và sửa.
5. render: mỗi cảnh một MP4 toàn khung (không chữ lớn, không phụ đề in vào hình; phụ đề đi theo file .srt).

Mô hình hoặc cú máy hỏng thì dừng video và báo rõ, không lẳng lặng thay bằng đồ họa khác.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import explainer as E

ID = "cutaway3d"
BG = "#1E342E"
SOLID = ("measured", "published")
MAX_LABELS = 3
# vùng dành cho hình; avoid = chỗ logo kênh, nhãn AI, dải phụ đề của trình phát (x0, y0, x1, y1)
VIEWS = {"16:9": {"x0": 90, "x1": 1830, "y0": 80, "y1": 960, "avoid": [[1680, 800, 1920, 1010], [1400, 0, 1920, 80], [380, 900, 1540, 1080]]},
         "9:16": {"x0": 60, "x1": 1020, "y0": 200, "y1": 1460, "avoid": [[560, 0, 1080, 100], [880, 900, 1080, 1920], [0, 1440, 1080, 1920]]}}
IMG_HOSTS = ("upload.wikimedia.org", "tile.loc.gov", "cdn.loc.gov", "archive.org", "www.nps.gov", "npgallery.nps.gov")


def active(args) -> bool:
    return getattr(args, "code_style", None) == ID and not getattr(args, "no_code3d", False)


def _ask(prompt: str, task: str, tools: str, cwd: Path, turns: int, timeout: int = 1500) -> str:
    """Hỏi Claude có công cụ (tìm web hoặc xem ảnh); trả nguyên văn."""
    import llm

    __import__("usage").note(claude_calls=1)
    r = subprocess.run(llm.cmd(task, "--max-turns", str(turns), "--tools", tools, "--allowedTools", tools), input=prompt,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, cwd=str(cwd))
    llm.check(r)
    if not r.stdout.strip():
        raise RuntimeError("Claude không trả lời: " + (r.stderr or "")[:300])
    return r.stdout


def _json(txt: str) -> dict:
    a, b = txt.find("{"), txt.rfind("}")
    if a < 0 or b <= a:
        raise RuntimeError("Claude không trả JSON: " + txt[:200])
    return json.loads(txt[a:b + 1])


# ------------------------------------------------------------------ 1. hồ sơ đo đạc
RESEARCH = """Bạn là nhà nghiên cứu kiến trúc cho một kênh YouTube dựng 3D cắt lớp công trình từ BẢN ĐO VẼ CÔNG KHAI.
Đề tài video: "{topic}".{angle}

Dùng WebSearch và WebFetch (mở tối đa khoảng 14 trang). Trang nào từ chối truy cập tự động thì bỏ qua, tìm nguồn khác.
1. Xác định MỘT công trình cụ thể, có thật, đúng đề tài. Đề tài chung chung thì chọn công trình có số liệu đo đạc tốt nhất.
   Không phải công trình xây dựng thì trả {{"building": ""}}.
2. Ưu tiên nguồn đo đạc: hồ sơ HABS/HAER/HALS (Library of Congress), National Park Service, hồ sơ di sản quốc gia
   (Historic England, Mérimée...), sách kiến trúc đã hết bản quyền (Viollet-le-Duc, có bản dịch trên Wikisource, archive.org).
   Tìm thêm trang chứa ảnh BẢN VẼ đo đạc (mặt cắt, mặt bằng), lấy link ảnh trực tiếp nếu có (ưu tiên upload.wikimedia.org).
3. Ghi từng bộ phận nhìn thấy được khi cắt lớp: móng, tường, sàn, vòm, cầu thang, mái, thiết bị; vật liệu, vị trí, quan hệ với
   phần bên cạnh; kích thước kèm nguồn.
"basis" của mỗi kích thước: "measured" (từ bản đo vẽ/khảo sát), "published" (trang chính thống nêu), "estimated" (bạn suy ra
để dựng được mô hình; phải ghi rõ, KHÔNG được coi là sự thật). Cần đủ kích thước để dựng: chỗ thiếu thì ước lượng hợp lý, ghi estimated.
KHÔNG bịa URL: chỉ ghi URL bạn đã mở được hoặc thấy trong kết quả tìm kiếm.
Chỉ trả JSON (chữ trong hồ sơ bằng tiếng Anh, "m" là mét):
{{"building": "...", "place": "...", "built": "...", "type": "lighthouse|castle|bunker|...",
 "survey": {{"name": "vd HABS No. ...", "url": "https://..."}},
 "overall": "2-4 câu tả hình khối tổng thể, hướng cửa, địa hình",
 "parts": [{{"name": "...", "material": "...", "where": "vị trí, cao độ so với mặt đất, nối với phần nào", "purpose": "...",
   "dims": [{{"what": "...", "value": "đúng như nguồn, vd 7 ft 2 in", "m": 2.18, "basis": "measured|published|estimated", "url": "https://..."}}]}}],
 "facts": [{{"fact": "điều thú vị, đúng nguồn, giải thích VÌ SAO xây như vậy", "url": "https://..."}}],
 "unknown": ["điều nguồn không nói rõ hoặc các nguồn mâu thuẫn"],
 "drawings": [{{"title": "...", "image_url": "https://..."}}],
 "sources": [{{"name": "tổ chức - tên trang", "url": "https://..."}}]}}"""


def load(job: Path) -> dict | None:
    f = job / "dossier.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    except ValueError:
        return None


def research(job: Path, topic: str, angle: str = "", log=print) -> dict:
    """Hồ sơ đo đạc của công trình (dossier.json). Có sẵn thì dùng lại; xóa file để tìm lại."""
    if (d := load(job)) and d.get("parts"):
        log(f"  dùng lại hồ sơ đo đạc: {d.get('building')}")
        return d
    log("Tìm bản đo vẽ công khai của công trình (3-8 phút)...")
    d, err = None, ""
    for attempt in (1, 2):
        try:
            d = _json(_ask(RESEARCH.format(topic=topic, angle=f"\nGóc nhìn: {angle}" if angle else ""), "dossier",
                           "WebSearch,WebFetch", job, 45))
            break
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
            err = str(e)[:200]
            log(f"  lần {attempt}: {err}")
    if d is None:
        raise SystemExit(f"Chưa tìm được hồ sơ đo đạc ({err}). Chạy lại bước Kịch bản.")
    if not d.get("building") or not d.get("parts"):
        raise SystemExit("Đề tài này không phải một công trình cụ thể nên không dựng cắt lớp được. Đổi đề tài hoặc chọn phong cách hình khác.")
    _check_links(d, log)
    _drawings(job, d, log)
    (job / "dossier.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    dims = [x for p in d["parts"] for x in p.get("dims", [])]
    ok = sum(1 for x in dims if x.get("basis") in SOLID)
    log(f"Hồ sơ: {d['building']} ({d.get('survey', {}).get('name') or 'không có bản đo vẽ'}), {len(d['parts'])} bộ phận, "
        f"{ok}/{len(dims)} kích thước có nguồn, còn lại ước lượng")
    if ok < 3:
        log("  ⚠ rất ít kích thước có nguồn: mô hình chủ yếu là ước lượng, nên cân nhắc công trình khác")
    return d


def _check_links(d: dict, log) -> None:
    """Kích thước có link chết hoặc không có link thì hạ xuống 'estimated' (không được nói như sự thật)."""
    import sources

    urls = {u for u in [x.get("url") for p in d["parts"] for x in p.get("dims", [])] + [f.get("url") for f in d.get("facts", [])]
            + [s.get("url") for s in d.get("sources", [])] + [(d.get("survey") or {}).get("url")] if u}
    with ThreadPoolExecutor(8) as ex:
        alive = dict(zip(urls, ex.map(sources.url_alive, urls)))
    dead = {u for u, v in alive.items() if v is False}
    for p in d["parts"]:
        for x in p.get("dims", []):
            if x.get("basis") not in SOLID or not x.get("url") or x["url"] in dead:
                x["basis"] = "estimated"
    d["facts"] = [f for f in d.get("facts", []) if f.get("url") and f["url"] not in dead]
    d["sources"] = [s for s in d.get("sources", []) if s.get("url") and s["url"] not in dead]
    if (d.get("survey") or {}).get("url") in dead:
        d["survey"]["url"] = ""
    if dead:
        log(f"  bỏ {len(dead)} link không mở được")


def _drawings(job: Path, d: dict, log) -> None:
    """Tải tối đa 4 ảnh bản vẽ (chỉ từ kho công khai trong IMG_HOSTS) để Claude xem khi dựng mô hình. Không đưa vào video."""
    from PIL import Image

    out, n = job / "drawings", 0
    for x in d.get("drawings", [])[:8]:
        u = str(x.get("image_url") or "")
        if n >= 4 or urllib.parse.urlparse(u).scheme != "https" or urllib.parse.urlparse(u).hostname not in IMG_HOSTS:
            continue
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "VidAT/1.0 (desktop research tool)"})
            with urllib.request.urlopen(req, timeout=40) as r:
                raw = r.read(40_000_001)
            if len(raw) > 40_000_000:
                continue
            out.mkdir(exist_ok=True)
            tmp = out / "tmp.bin"
            tmp.write_bytes(raw)
            with Image.open(tmp) as im:
                im = im.convert("RGB")
                im.thumbnail((1900, 1900))
                n += 1
                im.save(out / f"drawing-{n}.jpg", quality=88)
            tmp.unlink()
            x["file"] = f"drawing-{n}.jpg"
        except Exception as e:  # noqa: BLE001
            (out / "tmp.bin").unlink(missing_ok=True)
            log(f"  không tải được bản vẽ ({str(e)[:80]})")
    if n:
        log(f"  {n} ảnh bản vẽ để đối chiếu khi dựng mô hình")


def solid_text(d: dict | None) -> str:
    """Mọi con số có nguồn (để lọc nhãn, kích thước trên hình)."""
    if not d:
        return ""
    return " ; ".join(str(x.get("value", "")) for p in d.get("parts", []) for x in p.get("dims", []) if x.get("basis") in SOLID)


def _facts(d: dict, urls: bool = False) -> str:
    L = [f"Công trình: {d['building']}, {d.get('place', '')}, xây {d.get('built', '')}. Khảo sát: {(d.get('survey') or {}).get('name', '')}.",
         str(d.get("overall", ""))]
    for p in d.get("parts", []):
        L.append(f"- {p.get('name')} ({p.get('material', '')}): {p.get('where', '')}. {p.get('purpose', '')}")
        L += [f"    · {x.get('what')}: {x.get('value')} (~{x.get('m')} m) [{x.get('basis')}]" + (f" {x.get('url')}" if urls else "") for x in p.get("dims", [])]
    L += ["Sự kiện có nguồn:"] + [f"- {f.get('fact')}" for f in d.get("facts", [])]
    if d.get("unknown"):
        L += ["Chưa rõ / mâu thuẫn:"] + [f"- {u}" for u in d["unknown"]]
    return "\n".join(L)


def script_block(d: dict) -> str:
    return ("\n\nHỒ SƠ ĐO ĐẠC CỦA CÔNG TRÌNH (nguồn duy nhất cho số liệu và sự kiện):\n" + _facts(d) + """

HÌNH CỦA VIDEO NÀY là MỘT mô hình 3D của đúng công trình trên, được cắt lớp, tách phần, máy quay lượn quanh. Vì vậy:
- Mỗi cảnh nói về thứ NHÌN THẤY được trên mô hình (một bộ phận, một lát cắt, một lối đi, một lực truyền xuống) và vì sao nó được xây như thế.
  Đi có trình tự: nhìn ngoài, cắt ra, đi từng lớp hoặc từng tầng, ghép lại để hiểu cả hệ thống.
- Con số, năm, kích thước: CHỈ dùng mục ghi [measured] hoặc [published] và mục "Sự kiện có nguồn". Mục [estimated] tuyệt đối không nói như
  sự thật (nói định tính hoặc bỏ). Điều chưa rõ thì nói thẳng là hồ sơ không ghi.
- Nói tên bộ phận bằng lời đủ rõ để người nghe không cần đọc chữ trên hình. Không viết "như bạn thấy ở nhãn".
- Bỏ các trường "card", "svg", "image_prompt", "flow_prompt", "thumbnail_prompt"; "big" để "". Các trường khác giữ như yêu cầu.""")


def finish_script(data: dict, d: dict, lang: str) -> None:
    """Dọn trường không dùng, ghi nguồn và câu công khai về phần ước lượng vào mô tả."""
    for s in data.get("scenes", []):
        for k in ("card", "svg", "image_prompt", "flow_prompt"):
            s.pop(k, None)
        s["big"] = ""
    data.pop("thumbnail_prompt", None)
    names = [f"{s.get('name', '')} {s.get('url', '')}".strip() for s in d.get("sources", [])]
    data["sources"] = list(dict.fromkeys(names))[:10]
    sv = re.split(r"[,(;]", (d.get("survey") or {}).get("name") or "")[0].strip()  # chỉ số hiệu, bỏ phần chú thích
    note = (f"Mô hình 3D dựng theo số liệu công khai{f' ({sv})' if sv else ''}; phần tài liệu không ghi rõ được đơn giản hóa hoặc ước lượng." if lang == "vi" else
            f"3D reconstruction based on publicly available records{f' ({sv})' if sv else ''}. Details the records do not cover are simplified or estimated.")
    if note not in data.get("description", ""):
        data["description"] = (data.get("description", "").rstrip() + "\n\n" + note).strip()


# ------------------------------------------------------------------ 2. mô hình chung
API = """BỘ DỰNG `K` (đơn vị MÉT, y hướng lên, mặt đất y=0; góc `az` độ: 0 = phía trước +z, 90 = bên phải +x, 180 = sau, 270 = trái).
`const p = K.part("id", {name:"Short name", mat:"vật liệu"})` lấy/tạo một PHẦN (id tiếng Anh không dấu). Mỗi thứ người xem cần gọi tên, tách rời hoặc
nhìn riêng là một phần riêng (8-20 phần). Hàm của phần `p` (gọi nhiều lần được; mọi hàm nhận thêm mat, tint "#hex"):
Vị trí đặt: x, y (ĐÁY của khối), z, ry (độ, xoay quanh trục đứng), trừ khi ghi khác.
- p.ring({r, r2, ri, ri2, h, openings:[{az,w,h,sill}], crenel:{n,gap,h}}) tường TRÒN rỗng: r ngoài ở đáy, r2 ngoài ở đỉnh, ri/ri2 trong. ri:0 = đặc.
- p.room({w, d, h, t, openings:{front:[..],back:[..],left:[..],right:[..]}, gable, ridge:"z"|"x", crenel:{w,gap,h}}) 4 tường kín góc, w (theo x) và d (theo z)
  là kích thước NGOÀI, t dày. Mỗi cửa {at (m, từ mép trái khi nhìn từ NGOÀI vào), w, h, sill (cao so với chân tường), arch:"round"|"pointed"|false}.
- p.wall({from:[x,z], to:[x,z], h, t, y, openings:[{at,w,h,sill,arch}], gable, crenel}) một bức tường thẳng (at tính từ `from`).
- p.slab({w, d, x, z, y, t, holes:[{x,z,r}|{x,z,w,d}]}) hoặc {r,...} hoặc {pts:[[x,z],..]} sàn; y là MẶT TRÊN; holes theo tọa độ thế giới.
- p.vault({span, len, t, rise, kind:"round"|"pointed", fill:true}) vòm cuốn, chạy dọc trục z cục bộ, y là chân vòm; span là thông thủy; fill lấp phẳng tới sàn trên.
- p.arch({span, d, t, rise, kind}) một vành cuốn đứng. p.dome({r, t, rise, oculus}) vòm bát úp, y là chân vòm.
- p.cone({r, h, t}) mái nón. p.gable({w, d, h, t, ridge}) mái dốc hai phía, y là chân mái. p.pyramid({w, d, h}).
- p.truss({w, h, y, x, z, b, ridge}) một vì kèo gỗ. p.beam({a:[x,y,z], b:[x,y,z], w, h}) thanh thẳng.
- p.spiral({r, ri, h, turns, steps, start(az), dir:1|-1, y, x, z}) thang xoắn. p.stairs({w, n, rise, run, x, y, z, ry}) thang thẳng, đi LÊN theo +z cục bộ
  (ry:180 = lên theo -z, ry:90 = lên theo +x).
- p.corbels({n, r, out, h, w, y}) công-xon quanh vòng tròn bán kính r. p.around({n, R, w,h,d | r,h, y, start}) lặp khối quanh vòng tròn.
- p.row({n, from:[x,y,z], to:[x,y,z], w,h,d | r,h}) lặp khối theo hàng (dầm sàn, cột, chấn song).
- p.box({w,h,d}) hộp (tâm ở x,z). p.cyl({r, r2, h}) trụ/nón cụt. p.lathe({pts:[[bán kính,y],...]}) tròn xoay từ đa giác KÍN.
- p.extrude({pts:[[x,y],..], holes:[[[x,y],..]], depth}) đùn đa giác đứng, dày theo z.
Bối cảnh: K.ground({size hoặc w,d, depth, holes, round, mat:"grass"|"gravel"|"rock"}) (khoét holes đúng chỗ hầm, móng, hào; depth sâu hơn hầm),
K.rock({r, r2, h, y}) mỏm đá (đỉnh ở y), K.water({size, y, round, holes}) nước tĩnh (hào, hồ), K.tree({x,z,h}),
K.sea({y, r}) BIỂN NỔI SÓNG kèm trời mây (công trình giữa biển hoặc sát biển: hải đăng, pháo đài biển; KHÔNG dùng cùng K.water; y = mực nước,
r = bán kính đảo đá/chân công trình tại mực nước, đá phải nhô trên y),
K.person({x,y,z,ry,pose,mood,coat,hat,beard,woman}) người 1,75 m có mặt và quần áo. y là mặt sàn; ry hướng mặt (0 = nhìn ra phía người xem);
pose "stand"|"sit"|"walk"|"point"|"work"|"talk"; action "talk"|"eat"|"stir"|"idle" (người cử động: nói, ăn, khuấy nồi); mood "neutral"|"smile"|"worried"|"surprised"; coat "#hex"; hat "cap"|"brim"|"none"; beard, woman true|false.
Đặt 3-8 người làm ĐÚNG việc của nơi đó (nấu ăn, trực đèn, ngồi ăn), quay mặt vào nhau hoặc chéo ra phía trước (không quay lưng về az 0), không đứng xuyên đồ đạc. Trang phục hợp thời đại.
K.lamp({x,y,z,range,power}) đèn ấm trong phòng (tối đa 6; mỗi phòng/tầng chính một đèn, giữa phòng, dưới trần).
Vật liệu: ashlar, limestone, granite, sandstone, rubble, brick, concrete, plaster, whitewash, timber, slate, tile, lead, iron, copper, brass, glass, earth, grass, gravel, rock, water.
QUY TẮC KHỐI: hai phần không chiếm cùng chỗ (tường trong nằm hẳn trong lòng tường ngoài, sàn chạm mặt trong tường, hở hoặc lún ≤ 0,02 m); không để hai mặt trùng khít
cùng mặt phẳng. Chỗ người đi qua (cầu thang xuyên sàn) phải khoét lỗ sàn. Tường tròn nhiều lớp dùng nhiều ring."""

MODEL = """Bạn dựng mô hình 3D kiến trúc bằng JavaScript cho video cắt lớp. Mô hình này dùng cho TOÀN BỘ video nên phải đúng tỉ lệ, đúng cấu tạo bên trong,
nhìn ra ngay là đúng công trình đó.

{facts}
{drawings}
Kịch bản sẽ nói tới (mọi bộ phận được nhắc phải có trong mô hình, là một phần riêng nếu cần chỉ vào):
{script}

{api}

Yêu cầu:
- Dùng ĐÚNG kích thước mét trong hồ sơ; chỗ estimated thì theo tỉ lệ hợp lý. Mặt đẹp nhất để cắt (thấy nhiều phòng, cầu thang nhất) quay về phía trước (az 0).
- Phòng có người hoặc được quay bên trong phải BÀY ĐỒ như đang dùng: kệ, thùng, hòm, chén bát, nồi, nến, quần áo treo, giường tầng (5-12 món\n  mỗi phòng, khối nhỏ, sát tường, chừa lối đi); đèn K.lamp đặt gần nơi người làm việc.\n- Chi tiết đủ để thật: bậu cửa, dầm sàn, lan can, bệ, gờ mái, đồ đạc hoặc thiết bị chính trong phòng (khối đơn giản), nhưng không thêm bộ phận không có trong hồ sơ
  mà người xem sẽ tưởng là thật.
- Chỉ dùng K, Math và các hàm trên; được dùng const, for, hàm mũi tên. KHÔNG import, KHÔNG dùng window/document/THREE, không số ngẫu nhiên. 60-220 dòng.
{feedback}
Chỉ trả phần THÂN hàm build(K) trong một khối ```js, không giải thích."""

CHECK_MODEL = """Bạn kiểm tra mô hình 3D cắt lớp trước khi quay video. Dùng công cụ Read mở ảnh `{sheet}` (lưới {n} khung, đánh số từ trái sang phải, trên xuống dưới):
{views}{drawings}

{facts}

Kích thước hộp bao từng phần (mét, [x,y,z] nhỏ nhất và lớn nhất):
{parts}

Mã hiện tại:
```js
{code}
```

{api}

Tìm lỗi THẤY ĐƯỢC hoặc sai số liệu: phần lơ lửng, xuyên nhau, lệch vị trí, tỉ lệ sai hồ sơ, cầu thang không tới nơi hoặc đâm vào sàn, cửa bị bịt, phòng rỗng vô lý, hầm không
khoét đất, không ra dáng công trình thật. Mặt cắt tô đỏ (tường), cam (gỗ, kim loại), nâu (đất) là cố ý. Bỏ qua chuyện nhỏ về thẩm mỹ.
Nếu đạt: chỉ trả đúng một dòng `OK`. Nếu cần sửa: ghi tối đa 6 gạch đầu dòng nêu lỗi, rồi TOÀN BỘ thân hàm build(K) đã sửa trong một khối ```js."""

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>cutaway</title></head><body><script type="module">
import { ExplainerStage } from "/core/runtime/stage.js";
import { createCutaway } from "/core/runtime/cutaway.js";
const SHOTS = __SHOTS__, VIEW = __VIEW__;
const stage = new ExplainerStage({ id: "cutaway", title: "cutaway", duration: __DUR__, fps: 30, bg: "__BG__" });
const cut = createCutaway(stage, { view: VIEW, bg: "__BG__", build(K) {
__BODY__
} });
window.CUT_INFO = cut.info(); window.CUT_WARN = cut.warns; window.SHOT = 0;
stage.start((t) => { const s = SHOTS[window.SHOT]; cut.render(s, t, s.dur || __DUR__); });
</script></body></html>
"""

STD_VIEWS = [({"cam": [{"az": 35, "el": 16}]}, "nhìn ngoài, trước-phải"), ({"cam": [{"az": 215, "el": 22}]}, "nhìn ngoài, sau-trái"),
             ({"cam": [{"az": 12, "el": 8}], "cut": {"type": "half", "az": 0, "from": 1}}, "cắt đôi, nhìn từ trước"),
             ({"cam": [{"az": 102, "el": 10}], "cut": {"type": "half", "az": 90, "from": 1}}, "cắt đôi, nhìn từ bên phải"),
             ({"cam": [{"az": 45, "el": 30}], "cut": {"type": "quarter", "az": 45, "from": 1}}, "cắt góc phần tư"),
             ({"cam": [{"az": 20, "el": 62}], "cut": {"type": "level", "from": 1}}, "cắt ngang giữa chiều cao, nhìn từ trên")]


def page(body: str, shots: list[dict], aspect: str, dur: float = 10, view: dict | None = None) -> str:
    js = lambda x: json.dumps(x, ensure_ascii=False).replace("</", "<\\/")  # noqa: E731
    return (PAGE.replace("__SHOTS__", js(shots)).replace("__VIEW__", js(view or VIEWS[aspect])).replace("__DUR__", f"{dur:.3f}")
            .replace("__BG__", BG).replace("__BODY__", body))


def check_js(body: str) -> str | None:
    """None nếu mã mô hình hợp lệ (cùng bộ lọc hộp cát với cảnh code)."""
    if not body.strip() or len(body) > 40000:
        return "mã rỗng hoặc quá dài (tối đa 40000 ký tự)"
    bare = re.sub(r"//[^\n]*|/\*.*?\*/", "", body, flags=re.S)
    if m := E.FORBIDDEN_ANYWHERE.search(bare):
        return f"có thành phần bị cấm: `{m.group(0).strip()}`"
    if re.search(r"\b(THREE|while)\b", bare):
        return "không dùng THREE hoặc while"
    return None


def _js(txt: str) -> str:
    m = re.findall(r"```(?:js|javascript)?\s*\n(.*?)```", txt, re.S)
    return (max(m, key=len) if m else txt).strip()


def sheet(out: Path, body: str, shots: list[dict], times: list[tuple[int, float]], aspect: str, name: str, cols: int = 2,
          view: dict | None = None) -> dict:
    """Chụp nhiều khung trong một lần mở trình duyệt; ghép lưới có số thứ tự -> out/<name>.jpg."""
    from PIL import Image, ImageDraw, ImageFont

    out.mkdir(parents=True, exist_ok=True)
    html, frames = out / f"{name}.html", out / f"{name}-frames"
    html.write_text(page(body, shots, aspect, dur=max([10.0] + [q.get("dur", 0) for q in shots]), view=view), encoding="utf-8")
    shutil.rmtree(frames, ignore_errors=True)
    r = E._node(["core/render/cutsheet.mjs", str(html), str(frames), aspect, ",".join(f"{i}:{t:.2f}" for i, t in times)], 300)
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ready": False, "errors": [(r.stderr or r.stdout or "không chạy được trình duyệt")[-300:]], "warns": [], "texts": []}
    if res.get("files"):
        tw, th = (800, 450) if aspect == "16:9" else (405, 720)
        rows = -(-len(res["files"]) // cols)
        im = Image.new("RGB", (cols * tw, rows * th))
        dr, font = ImageDraw.Draw(im), ImageFont.load_default(28)
        for k, f in enumerate(res["files"]):
            with Image.open(f) as q:
                x, y = k % cols * tw, k // cols * th
                im.paste(q.resize((tw, th)), (x, y))
                dr.text((x + 10, y + 8), str(k + 1), fill="#FFD27A", font=font)
        im.save(out / f"{name}.jpg", quality=88)
    return res


def _drawing_note(job: Path, d: dict) -> str:
    fs = [x for x in d.get("drawings", []) if x.get("file") and (job / "drawings" / x["file"]).exists()]
    if not fs:
        return ""
    return "\nBản vẽ đo đạc để đối chiếu (mở bằng Read trước khi làm):\n" + "\n".join(
        f"- {(job / 'drawings' / x['file']).as_posix()}: {x.get('title', '')}" for x in fs) + "\n"


def make_model(job: Path, d: dict, script: dict, log=print, progress=None) -> str:
    """Thân hàm build(K) đã chạy được và đã được Claude xem ảnh. Lưu code3d/model.js, model.json (khóa theo hồ sơ + lời đọc)."""
    out = job / "code3d"
    out.mkdir(parents=True, exist_ok=True)
    f, meta = out / "model.js", out / "model.json"
    key = hashlib.sha1(json.dumps([d.get("building"), d.get("parts")], ensure_ascii=False).encode()).hexdigest()[:16]
    if f.exists() and meta.exists() and json.loads(meta.read_text("utf-8")).get("key") == key:
        return f.read_text(encoding="utf-8")
    facts, draw = _facts(d), _drawing_note(job, d)
    text = "\n".join(f"{i}. {s['text']}" for i, s in enumerate(script["scenes"], 1))[:12000]
    good, info, feedback, body = "", {}, "", ""
    shots = [v for v, _ in STD_VIEWS]
    times = [(i, 9.9) for i in range(len(shots))]
    fixes = 0
    for attempt in range(1, 6):
        if progress:
            progress(0.04 * attempt, f"dựng mô hình 3D, lần {attempt}")
        if not body:
            log(f"Mô hình 3D: Claude dựng {d['building']} (lần {attempt})...")
            body = _js(_ask(MODEL.format(facts=facts, drawings=draw, script=text, api=API, feedback=feedback), "cut_model", "Read", job, 14))
        err = check_js(body)
        res = {} if err else sheet(out, body, shots, times, "16:9", "model-check")
        if not err and (not res.get("ready") or res.get("errors")):
            err = "; ".join(res.get("errors") or ["trang không sẵn sàng, có thể lỗi cú pháp"])[:500]
        if err:
            log(f"  lần {attempt}: mã lỗi ({err[:160]})")
            feedback = f"\nLẦN TRƯỚC LỖI: {err}\nMã lần trước:\n```js\n{body[:16000]}\n```\nSửa lỗi này, giữ phần còn lại.\n"
            body = ""
            if good and attempt >= 4:
                break
            continue
        good, info = body, res["info"]
        if fixes >= 2:  # đã sửa hai vòng: dùng bản này
            break
        log(f"  mô hình chạy được ({len(info['parts'])} phần, {info['tris']:,} tam giác), Claude xem ảnh để kiểm tra...")
        ans = _ask(CHECK_MODEL.format(sheet=(out / "model-check.jpg").as_posix(), n=len(shots), drawings=draw,
                                      views="\n".join(f"{i}. {t}" for i, (_, t) in enumerate(STD_VIEWS, 1)), facts=facts, code=body, api=API,
                                      parts="\n".join(f"{p['id']}: {p['min']} .. {p['max']}" for p in info["parts"])), "cut_check", "Read", job, 14)
        if "```" not in ans:
            log("  mô hình đạt")
            break
        fixes += 1
        for ln in [q for q in ans.split("```")[0].splitlines() if q.strip().startswith(("-", "*", "•"))][:6]:
            log("   sửa: " + ln.strip()[:150])
        body = _js(ans)
    if not good:
        raise SystemExit("Chưa dựng được mô hình 3D của công trình (mã lỗi nhiều lần). Chạy lại bước Dựng, hoặc đổi phong cách hình của video.")
    f.write_text(good, encoding="utf-8")
    meta.write_text(json.dumps({"key": key, "info": info}, ensure_ascii=False), encoding="utf-8")
    return good


# ------------------------------------------------------------------ 3. cú máy từng cảnh
SHOT_DOC = """Một CÚ MÁY là JSON:
{"cam": [khóa, khóa, (khóa)], "cut": {...}, "show"/"hide"/"ghost"/"focus": ["id",..], "build": ["id",..], "explode": {"amount": 0.3-1, "ids": [..]},
 "labels": [{"part":"id","text":"Gallery","t":0.4}], "measure": [{"a":[x,y,z],"b":[x,y,z],"text":"30 ft","t":0.5}],
 "path": {"kind":"people|water|smoke|force|light","pts":[[x,y,z],...],"t0":0.15}, "light":"day"|"night",
 "weather":"clear"|"overcast"|"storm", "splash":{"az":độ,"height":m,"t":0.2}, "beam":{"at":[x,y,z],"len":m}}
HOẶC cảnh sơ đồ 2D (không quay mô hình): {"card": {"kind":..., "title":"tối đa 6 từ", ...}}
- cam: 2-3 khóa, máy lượn êm từ khóa đầu tới khóa cuối suốt cảnh. Khóa {"az":độ, "el":độ cao -5..75, "look":"id" | ["id","id"] | [x,y,z] | bỏ trống = cả công trình,
  "zoom":0.8-2}: tự canh khung vừa phần được nhìn. Đi vào trong phòng: {"pos":[x,y,z], "look":[x,y,z] hoặc "id", "fov":50} (đứng trong lòng phòng, cao mắt 1,6 m
  trên sàn; cảnh trong phòng thì mọi khóa đều có pos và không cắt). Mỗi cảnh lệch góc 15-50 độ hoặc đẩy vào/lùi ra rõ; không đứng yên, không quay quá 90 độ.
- cut: {"type":"half","az":A} bỏ nửa phía A; {"type":"quarter","az":A} bỏ góc phần tư quanh hướng A; {"type":"level","y":m} bỏ phần trên cao độ y (nhìn mặt bằng, el 45-70);
  "at":[x,z] vị trí lát cắt (mặc định giữa công trình); "from":0,"to":1,"t0":0.05,"t1":0.45: lưỡi cắt chạy vào trong cảnh; "from":1 = đã cắt sẵn từ đầu; "to":0,"from":1 = khép lại;
  "keep":["id"] phần không bị cắt (vd cầu thang, máy móc). KHÔNG bao giờ đưa vỏ hay tường của phòng muốn nhìn vào trong (phòng kín, hộp treo...) vào keep, kẻo thành khối hộp đặc. HƯỚNG NHÌN PHẢI Ở PHÍA BỊ CẮT: |az máy - az cắt| ≤ 40, nếu không sẽ thấy mặt ngoài.
- show: chỉ hiện các phần này (đất, nước luôn hiện); hide: giấu; ghost: làm trong mờ để thấy bên trong; focus: phần khác tối đi; build: các phần mọc lên lần lượt;
  explode: các phần tách nhau theo chiều cao.
- weather: chỉ có tác dụng ngoại cảnh. Mô hình có biển thì mặc định "overcast"; "storm" (sóng lớn, mưa, gió) khi lời nói về bão, gió, sóng; "clear" = nền trơn không biển.
  splash: sóng đập vào chân công trình bắn cao (chỉ khi có biển), az = phía bị đập (chọn phía máy nhìn thấy), height đúng nghĩa lời đọc. beam: tia đèn quét (hải đăng), at = tâm đèn.
- Người: cảnh trong phòng nên đi GẦN người (pos cách người 1,5-3 m, cao mắt, fov 38-50, nhìn vào mặt: look = [x, y sàn + 1.5, z] của người) để thấy nét mặt.
  Đừng để người đứng chắn thứ đang nói tới.
- card (tối đa khoảng 1/6 số cảnh, không ở cảnh đầu và cuối, chỉ khi sơ đồ nói rõ hơn mô hình):
  "bars": {"items":[{"label":"...","value":số,"text":"số kèm đơn vị"}]} so sánh 2-4 đại lượng;
  "rings": {"items":[{"label":"tầng/phòng","outer":đường kính ngoài m,"inner":đường kính trong m,"text":"cao độ"}]} 2-4 mặt cắt ngang cho thấy tường dày mỏng;
  "people": {"items":[{"label":"3 keepers","count":3}]}; "list": {"items":[{"label":"...","text":"...","hot":true}]} tối đa 7 dòng;
  "quote": {"text":"trích ĐÚNG NGUYÊN VĂN một đoạn trong lời đọc của cảnh","by":""}.
  Số trên thẻ phải là số lời đọc nói hoặc số có nguồn.
- labels: tên ngắn 1-3 từ. measure: thước đo giữa hai điểm trên mô hình. path: mũi tên chạy theo đường (đường người đi, nước, khói, lực truyền xuống)."""

SHOTS = """Bạn là đạo diễn hình cho video {fmt} dựng 3D cắt lớp "{title}". Cả video dùng MỘT mô hình 3D đã dựng xong; bạn chỉ lên cú máy cho từng cảnh.

Các phần của mô hình (id, tên, hộp bao mét [x,y,z] nhỏ nhất .. lớn nhất; y=0 là mặt đất; az 0 = nhìn từ +z, 90 = từ +x):
{parts}
Dùng Read xem ảnh mô hình: {sheet} (1-2 nhìn ngoài, 3 cắt đôi từ trước, 4 cắt đôi từ phải, 5 cắt góc, 6 cắt ngang).

{doc}

NHÃN: người xem nghe tiếng Anh hoặc đọc phụ đề ngôn ngữ của họ, nên chữ trên hình càng ít càng tốt.
- Tối đa khoảng MỘT PHẦN BA số cảnh có nhãn; mỗi cảnh thường 1, nhiều nhất 2 nhãn, mỗi nhãn 1-3 từ, ngôn ngữ "{lang}".
- Chỉ đặt nhãn khi nhìn hình và nghe lời vẫn không biết đó là bộ phận nào (từ chuyên môn, hai phần giống nhau). Không nhắc lại nhãn đã dùng ở cảnh trước, không ghi câu, không ghi tiêu đề.
- measure là chữ nên cũng tính vào hạn mức trên: chỉ cho 2-4 con số quan trọng nhất của cả video, khi chính lời đọc của cảnh đó nói con số ấy; ghi gọn đúng như
  lời đọc ("193 ft", không "193.20 ft"). Số có nguồn: {numbers}. Hai đầu a, b đặt đúng chỗ của kích thước trên mô hình và nằm trọn trong khung.

KỂ BẰNG HÌNH:
- Hình phải cho thấy đúng thứ câu đang nói, đúng lúc: nói về phần nào thì look/focus vào phần đó; nói về đường đi, nước, khói, sức nặng thì dùng path.
- Cảnh 1: nhìn ngoài rồi lưỡi cắt chạy vào ngay (móc người xem). Xen kẽ toàn cảnh, cận cảnh, trong phòng, mặt bằng; hai cảnh liền nhau không cùng kiểu cắt và góc máy,
  nhưng cảnh sau nên bắt đầu gần chỗ cảnh trước kết thúc khi vẫn nói về cùng một phần (khi đó cut "from":1).
- Cảnh cuối: ghép lại nguyên vẹn hoặc ánh đèn ban đêm.

Các cảnh (số. thời lượng, lời đọc):
{scenes}
{extra}
Chỉ trả JSON: {{"shots": [{{"i": 1, "cam": [...], ...}}, ...]}}, đủ mọi cảnh trên."""

CHECK_SHOTS = """Bạn duyệt hình cho video 3D cắt lớp. Dùng Read mở {sheet}: mỗi cảnh hai khung liền nhau (giữa cảnh, cuối cảnh), đánh số khung như bảng dưới.
{rows}

Các phần của mô hình (id, hộp bao mét):
{parts}

{doc}

Tìm cảnh HỎNG: không thấy thứ lời đang nói, bị tường che, máy nằm trong tường hoặc dưới đất, khung gần như trống, công trình quá nhỏ hoặc tràn khung làm mất ý, nhãn chỉ
sai chỗ hoặc thừa, thước đo sai chỗ. Cảnh ổn thì bỏ qua, không sửa vì sở thích. Mặt cắt đỏ/cam/nâu là cố ý.
{warns}
Chỉ trả JSON: {{"fix": [{{"i": số cảnh, "why": "lỗi ngắn gọn", "shot": {{cú máy mới đầy đủ}}}}]}} ("fix": [] nếu mọi cảnh đều ổn)."""


def _f(v, lo: float, hi: float, d=None):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return d
    return max(lo, min(hi, v)) if v == v else d


def _pt(v):
    return [round(_f(q, -500, 500, 0.0), 3) for q in v] if isinstance(v, list) and len(v) == 3 and all(isinstance(q, (int, float)) for q in v) else None


def _box(parts: list[dict]):
    """Hộp bao mặt bằng của công trình (bỏ sân, nước, đá, cây): để biết máy quay đang ở trong hay ngoài."""
    ps = [p for p in parts if p["id"] not in ("ground", "water", "rock", "trees", "people")]
    tall = max(ps, key=lambda p: (p["max"][1] - p["min"][1]) ** 2 * max(0, (p["max"][0] - p["min"][0]) * (p["max"][2] - p["min"][2])) ** 0.5, default=None)
    return tall and [tall["min"][0], tall["max"][0], tall["min"][2], tall["max"][2]]


def _within(pos, box) -> bool:
    """Máy đứng trong công trình thì không cắt (mất tường đang nhìn); đứng ngoài thì lát cắt vẫn giữ."""
    return bool(pos) and (box is None or (box[0] <= pos[0] <= box[1] and box[2] <= pos[2] <= box[3]))


def strikes(shots: list[dict], starts: list[float]) -> list[list[float]]:
    """Sét cho cảnh bão: mỗi cảnh một lần, cách lần trước ít nhất 9 giây. Trả giây tính trong cảnh (hình và tiếng dùng chung)."""
    out, last = [], -99.0
    for i, (s, a) in enumerate(zip(shots, starts)):
        at = 0.9 + (i * 7919 % 13) * 0.12
        if s.get("weather") == "storm" and a + at - last >= 9 and at < s.get("dur", 6) - 1.5:
            out.append([round(at, 2)])
            last = a + at
        else:
            out.append([])
    return out


def _card(c, spoken: str, solid: str) -> dict | None:
    """Thẻ sơ đồ 2D hợp lệ; số không có nguồn hoặc trích dẫn không có trong lời đọc thì bỏ cả thẻ."""
    import motion

    if not isinstance(c, dict) or c.get("kind") not in ("bars", "rings", "people", "list", "quote"):
        return None
    cut = lambda v, n: re.sub(r"\s+", " ", str(v or "")).strip()[:n]  # noqa: E731
    src = f"{spoken} ; {solid}"
    ok = lambda t: motion._digits_ok({"s": [t]}, src)  # noqa: E731
    out = {"kind": c["kind"], "title": cut(c.get("title"), 48)}
    if not ok(out["title"]):
        out["title"] = ""
    if c["kind"] == "quote":
        norm = lambda t: re.sub(r"[^\w]+", " ", t.lower()).strip()  # noqa: E731
        out["text"] = cut(c.get("text"), 180)
        out["by"] = cut(c.get("by"), 40)
        return out if out["text"] and norm(out["text"]) in norm(spoken) and ok(out["by"]) else None
    items = []
    for q in (c.get("items") if isinstance(c.get("items"), list) else [])[:7 if c["kind"] == "list" else 4]:
        if not isinstance(q, dict):
            continue
        it = {"label": cut(q.get("label"), 34), "text": cut(q.get("text"), 28)}
        if not it["label"] or not ok(it["label"]) or not ok(it["text"]):
            return None
        if c["kind"] == "bars":
            it["value"] = _f(q.get("value"), 0, 1e9)
            if it["value"] is None or not ok(it["text"] or str(q.get("value"))):
                return None
        if c["kind"] == "rings":
            it["outer"], it["inner"] = _f(q.get("outer"), 0.1, 500), _f(q.get("inner"), 0, 500, 0.0)
            if it["outer"] is None:
                return None
        if c["kind"] == "people":
            it["count"] = int(_f(q.get("count"), 1, 12, 1))
            if not ok(str(it["count"])):
                return None
        if c["kind"] == "list":
            it["hot"] = q.get("hot") is True
        items.append(it)
    out["items"] = items
    return out if items else None


def clean_shot(s: dict, ids: set[str], spoken: str, solid: str, dur: float, box=None) -> dict:
    """Chỉ giữ trường hợp lệ; nhãn và thước đo có số không nguồn thì bỏ."""
    import motion

    s = s if isinstance(s, dict) else {}
    known = lambda v: [q for q in (v if isinstance(v, list) else [v]) if q in ids or q == "people"]  # noqa: E731
    out: dict = {"dur": round(dur, 3), "cam": []}
    if card := _card(s.get("card"), spoken, solid):
        return {"dur": out["dur"], "cam": [], "card": card}
    for k in (s.get("cam") if isinstance(s.get("cam"), list) else [])[:4]:
        if not isinstance(k, dict):
            continue
        look = _pt(k.get("look")) or known(k.get("look"))
        q = {"look": look} if look else {}
        if p := _pt(k.get("pos")):
            q |= {"pos": p, "fov": _f(k.get("fov"), 28, 75, 52)}
        else:
            q |= {"az": _f(k.get("az"), -720, 720, 30), "el": _f(k.get("el"), -15, 85, 16), "zoom": _f(k.get("zoom"), 0.6, 2.6, 1)}
        out["cam"].append(q)
    if not out["cam"]:
        out["cam"] = [{"az": 25, "el": 14}, {"az": 55, "el": 18}]
    if len({("pos" in q) for q in out["cam"]}) > 1:  # đi xuyên tường: giữ kiểu của khóa cuối
        inside = "pos" in out["cam"][-1]
        out["cam"] = [q for q in out["cam"] if ("pos" in q) == inside]
    if len(out["cam"]) == 1:  # không đứng yên
        a = dict(out["cam"][0])
        if "pos" in a:
            a["fov"] = a["fov"] * 0.86
        else:
            a["az"], a["zoom"] = a["az"] + 18, a["zoom"] * 1.06
        out["cam"].append(a)
    c = s.get("cut")
    if isinstance(c, dict) and c.get("type") in ("half", "quarter", "level") and not _within(out["cam"][-1].get("pos"), box):
        q = {"type": c["type"], "from": _f(c.get("from"), 0, 1, 0), "to": _f(c.get("to"), 0, 1, 1), "t0": _f(c.get("t0"), 0, 0.9, 0.05),
             "t1": _f(c.get("t1"), 0.05, 1, 0.45), "keep": known(c.get("keep") or [])}
        if c["type"] == "level":
            q["y"] = _f(c.get("y"), -100, 500, None)
            if q["y"] is None:
                q.pop("y")
        else:
            q["az"] = _f(c.get("az"), -720, 720, 0)
            if isinstance(c.get("at"), list) and len(c["at"]) == 2:
                q["at"] = [_f(v, -500, 500, 0) for v in c["at"]]
        out["cut"] = q
    for k in ("show", "hide", "ghost", "focus", "build"):
        if s.get(k) and (v := known(s[k])):
            out[k] = v
    if isinstance(s.get("explode"), dict):
        out["explode"] = {"amount": _f(s["explode"].get("amount"), 0, 1.2, 0.6)} | ({"ids": v} if (v := known(s["explode"].get("ids") or [])) else {})
    ok_num = lambda t: motion._digits_ok({"s": [t]}, f"{spoken} ; {solid}")  # noqa: E731
    for l in (s.get("labels") if isinstance(s.get("labels"), list) else [])[:MAX_LABELS]:
        t = re.sub(r"\s+", " ", str(l.get("text") or "")).strip() if isinstance(l, dict) else ""
        if t and len(t) <= 26 and len(t.split()) <= 4 and ok_num(t) and (l.get("part") in ids or _pt(l.get("at"))):
            out.setdefault("labels", []).append({"text": t, "t": _f(l.get("t"), 0, 0.85, 0.3)} | ({"part": l["part"]} if l.get("part") in ids else {"at": _pt(l["at"])}))
    for m in (s.get("measure") if isinstance(s.get("measure"), list) else [])[:2]:
        if isinstance(m, dict) and (a := _pt(m.get("a"))) and (b := _pt(m.get("b"))):
            t = str(m.get("text") or "").strip()
            if t and len(t) <= 18 and re.search(r"\d", t) and motion._digits_ok({"s": [t]}, spoken):  # chỉ số mà cảnh này đọc lên
                out.setdefault("measure", []).append({"a": a, "b": b, "text": t, "t": _f(m.get("t"), 0, 0.85, 0.45)})
    p = s.get("path")
    if isinstance(p, dict) and isinstance(p.get("pts"), list) and len(pts := [q for q in map(_pt, p["pts"]) if q]) > 1:
        out["path"] = {"kind": p.get("kind") if p.get("kind") in ("people", "water", "smoke", "force", "light") else "people", "pts": pts[:24], "t0": _f(p.get("t0"), 0, 0.8, 0.15)}
    if s.get("light") == "night":
        out["light"] = "night"
    if s.get("weather") in ("clear", "overcast", "storm"):
        out["weather"] = s["weather"]
    if isinstance(sp := s.get("splash"), dict):
        out["splash"] = {"az": _f(sp.get("az"), -720, 720, 0), "height": _f(sp.get("height"), 1, 60, 10), "t": _f(sp.get("t"), 0, 0.9, 0.15)}
    if isinstance(bm := s.get("beam"), dict) and (at := _pt(bm.get("at"))):
        out["beam"] = {"at": at, "len": _f(bm.get("len"), 5, 600, 80)}
    return out


def _trim_text(shots: list[dict]) -> None:
    """Giữ chữ trên hình ít: tối đa khoảng 40% số cảnh có nhãn hoặc thước đo, bỏ thước đo trước (lời đọc đã nói con số)."""
    cap = max(2, round(len(shots) * 0.4))
    busy = lambda: [s for s in shots if s.get("labels") or s.get("measure")]  # noqa: E731
    over = len(busy()) - cap
    only = [s for s in busy() if s.get("measure") and not s.get("labels")]
    if over > 0 and only:  # rải đều các thước đo được giữ lại
        keep = max(0, len(only) - over)
        kept = {round(k * (len(only) - 1) / max(1, keep - 1)) for k in range(keep)}
        for k, s in enumerate(only):
            if k not in kept:
                s.pop("measure")
    cards = [i for i, s in enumerate(shots) if s.get("card")]
    for i in cards[max(1, round(len(shots) / 5)):]:  # quá nhiều thẻ: trả lại cú lượn quanh mô hình
        shots[i] = {"dur": shots[i]["dur"], "cam": [{"az": 25, "el": 14}, {"az": 55, "el": 18}]}
    seen: set[str] = set()
    for s in shots:  # nhãn đã dùng ở cảnh trước thì thôi
        ls = [l for l in s.get("labels", []) if l["text"].lower() not in seen]
        seen |= {l["text"].lower() for l in ls}
        if ls:
            s["labels"] = ls
        else:
            s.pop("labels", None)


def review_shots(job: Path, d: dict, script: dict, body: str, shots: list[dict], idx: list[int], need: list[float], aspect: str, name: str, log=print) -> None:
    """Chụp thử các cảnh `idx`, Claude xem và sửa; cảnh vừa sửa được chụp lại xem thêm một lượt. Sửa thẳng vào `shots`."""
    out = job / "code3d"
    parts = json.loads((out / "model.json").read_text("utf-8"))["info"]["parts"]
    ids, solid, texts = {p["id"] for p in parts}, solid_text(d), [s["text"] for s in script["scenes"]]
    plist = "\n".join(f"{p['id']} ({p['name']}): {p['min']} .. {p['max']}" for p in parts)
    for turn in (1, 2):
        res = sheet(out, body, shots, [(i, shots[i]["dur"] * k) for i in idx for k in (0.55, 0.97)], aspect, name if turn == 1 else name + "-lai", 4)
        if not res.get("files"):
            raise SystemExit(f"Không chụp thử được cú máy: {'; '.join(res.get('errors', []))[:300]}")
        rows = "\n".join(f"Khung {2 * k + 1}-{2 * k + 2} = cảnh {i + 1}: \"{texts[i]}\" | {json.dumps({q: v for q, v in shots[i].items() if q != 'dur'}, ensure_ascii=False)}"
                         for k, i in enumerate(idx))
        warns = res.get("warns", []) + res.get("errors", [])
        try:
            fix = _json(_ask(CHECK_SHOTS.format(sheet=(out / f"{name if turn == 1 else name + '-lai'}.jpg").as_posix(), rows=rows, parts=plist, doc=SHOT_DOC,
                                                warns=("Máy báo: " + "; ".join(warns[:8])) if warns else ""), "cut_check", "Read", job, 6)).get("fix", [])
        except (RuntimeError, ValueError) as e:
            log(f"  chưa duyệt được hình cảnh {[i + 1 for i in idx]} ({str(e)[:100]}), giữ bản hiện có")
            return
        again = []
        for m in fix if isinstance(fix, list) else []:
            if isinstance(m, dict) and str(m.get("i", "")).isdigit() and int(m["i"]) - 1 in idx and isinstance(m.get("shot"), dict):
                i = int(m["i"]) - 1
                shots[i] = clean_shot(m["shot"], ids, texts[i], solid, need[i], _box(parts))
                again.append(i)
                log(f"   sửa cảnh {i + 1}{' (lần 2)' if turn == 2 else ''}: {str(m.get('why', ''))[:120]}")
        idx = sorted(set(again))
        if not idx:
            return


def make_shots(job: Path, d: dict, script: dict, body: str, need: list[float], aspect: str, log=print, progress=None) -> list[dict]:
    """Cú máy cho mọi cảnh (code3d/shots.json, khóa theo lời đọc + mô hình), đã chụp thử và sửa."""
    out = job / "code3d"
    f = out / "shots.json"
    texts = [s["text"] for s in script["scenes"]]
    key = hashlib.sha1(json.dumps([texts, body, aspect], ensure_ascii=False).encode()).hexdigest()[:16]
    if f.exists() and (old := json.loads(f.read_text("utf-8"))).get("key") == key and len(old["shots"]) == len(texts):
        return [s | {"dur": round(n, 3)} for s, n in zip(old["shots"], need)]
    parts = json.loads((out / "model.json").read_text("utf-8"))["info"]["parts"]
    ids, solid, lang = {p["id"] for p in parts}, solid_text(d), script.get("lang", "en")
    plist = "\n".join(f"{p['id']} ({p['name']}): {p['min']} .. {p['max']}" for p in parts)
    raw: dict[int, dict] = {}
    for lo in range(0, len(texts), 24):
        idx = range(lo, min(len(texts), lo + 24))
        if progress:
            progress(0.25, f"lên cú máy cảnh {idx[0] + 1}-{idx[-1] + 1}")
        log(f"Cú máy: Claude lên hình cho cảnh {idx[0] + 1}-{idx[-1] + 1}...")
        extra = f"\nCú máy cảnh ngay trước đó: {json.dumps(raw.get(lo - 1), ensure_ascii=False)}\n" if lo else ""
        prompt = SHOTS.format(fmt="ngang 16:9" if aspect == "16:9" else "dọc 9:16", title=script.get("title", ""), parts=plist, doc=SHOT_DOC, lang=lang,
                              sheet=(out / "model-check.jpg").as_posix(), numbers=solid[:1500] or "(không có số nào)", extra=extra,
                              scenes="\n".join(f"{i + 1}. ({need[i]:.0f}s) {texts[i]}" for i in idx))
        for attempt in (1, 2):
            try:
                for m in _json(_ask(prompt, "cut_shots", "Read", job, 6)).get("shots", []):
                    if isinstance(m, dict) and str(m.get("i", "")).isdigit() and int(m["i"]) - 1 in idx:
                        raw[int(m["i"]) - 1] = m
                break
            except (RuntimeError, ValueError) as e:
                log(f"  lần {attempt}: {str(e)[:140]}")
    miss = [i + 1 for i in range(len(texts)) if i not in raw]
    if len(miss) > len(texts) // 3:
        raise SystemExit("Claude chưa lên được cú máy cho phần lớn số cảnh. Chạy lại bước Dựng.")
    if miss:
        log(f"  cảnh {miss} không có cú máy riêng, dùng cú lượn quanh mặc định")
    shots = [clean_shot(raw.get(i, {}), ids, texts[i], solid, need[i], _box(parts)) for i in range(len(texts))]
    _trim_text(shots)
    for lo in range(0, len(texts), 10):  # xem thử từng nhóm 10 cảnh
        if progress:
            progress(0.3 + 0.1 * lo / len(texts), f"xem thử cảnh {lo + 1}-{min(len(texts), lo + 10)}")
        review_shots(job, d, script, body, shots, list(range(lo, min(len(texts), lo + 10))), need, aspect, f"shots-{lo // 10 + 1}", log)
    _trim_text(shots)
    f.write_text(json.dumps({"key": key, "shots": shots}, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(1 for s in shots if s.get("labels") or s.get("measure"))
    log(f"Cú máy: {len(shots)} cảnh, {n} cảnh có nhãn")
    return shots


# ------------------------------------------------------------------ 4. dựng
def make_scenes(job: Path, proj: Path, script: dict, timing: dict, xfade: float, log=print, progress=None) -> int:
    """Dựng mọi cảnh thành MP4 toàn khung, chép vào proj/assets/flow/scene-N.mp4. Cảnh không đổi thì dùng lại."""
    if why := E.status():
        raise SystemExit(f"Chưa dựng được 3D cắt lớp: {why}")
    d = load(job)
    if not d:
        raise SystemExit("Video này chưa có hồ sơ đo đạc (dossier.json). Chạy lại từ bước Kịch bản để tìm số liệu công trình.")
    tms, total = timing["scenes"], timing["total"]
    aspect = "16:9" if script.get("format") == "long" else "9:16"
    need = [(total if i == len(tms) - 1 else min(total, tms[i + 1]["start"] + xfade)) - tms[i]["start"] + 0.1 for i in range(len(tms))]
    need = [round(n * E.FPS) / E.FPS for n in need]
    out = job / "code3d"
    body = make_model(job, d, script, log, progress)
    shots = make_shots(job, d, script, body, need, aspect, log, progress)
    thumbs(job, script, body, log)
    hits = strikes(shots, [float(t["start"]) for t in tms])
    shots = [s | {"clock": round(float(tms[i]["start"]), 3)} | ({"strikes": hits[i]} if hits[i] else {}) for i, s in enumerate(shots)]
    (proj / "assets" / "flow").mkdir(parents=True, exist_ok=True)
    engine = b"".join((E.ENGINE / "core" / "runtime" / f).read_bytes() for f in ("cutaway.js", "cutaway-world.js"))
    done, lock = [0], threading.Lock()

    def one(i: int) -> bool:
        n, html, mp4, meta = i + 1, out / f"cut-{i + 1}.html", out / f"scene-{i + 1}.mp4", out / f"scene-{i + 1}.json"
        src = page(body, [shots[i]], aspect, need[i])
        key = hashlib.sha1(src.encode() + engine).hexdigest()
        ok = mp4.exists() and meta.exists() and json.loads(meta.read_text("utf-8")).get("cut") == key
        if not ok:
            html.write_text(src, encoding="utf-8")
            tmp = out / f"scene-{n}.tmp.mp4"
            for _ in range(2):
                tmp.unlink(missing_ok=True)
                try:
                    r = E._node(["core/render/render-video.mjs", str(html), "--aspect", aspect, "--fps", str(E.FPS), "--duration", f"{need[i]:.3f}", "--out", str(tmp)], 1800)
                    err = (r.stderr or r.stdout)[-200:]
                    ok = r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 10_000
                except subprocess.TimeoutExpired:
                    err = "quá 30 phút"
                if ok:
                    break
                log(f"  cảnh {n}: dựng lỗi ({err})")
            if ok:
                tmp.replace(mp4)
                meta.write_text(json.dumps({"cut": key}), encoding="utf-8")
        if ok:
            shutil.copy(mp4, proj / "assets" / "flow" / f"scene-{n}.mp4")
        with lock:
            done[0] += 1
            if progress:
                progress(0.4 + 0.6 * done[0] / len(shots), f"dựng 3D cảnh {done[0]}/{len(shots)}")
        return ok

    log(f"Dựng 3D: {len(shots)} cảnh, {E.WORKERS} cảnh cùng lúc")
    with ThreadPoolExecutor(max_workers=E.WORKERS) as ex:
        res = list(ex.map(one, range(len(shots))))
    if not all(res):
        raise SystemExit(f"Cảnh {[i + 1 for i, r in enumerate(res) if not r]} dựng lỗi. Chạy lại bước Dựng, các cảnh đã xong được giữ.")
    log(f"Dựng 3D xong {len(res)} cảnh")
    return len(res)


def thumbs(job: Path, script: dict, body: str, log=print) -> None:
    """Ảnh nền thumbnail chụp từ chính mô hình (công trình ở nửa phải, nửa trái để chữ). Chỉ video dài, chưa có thì mới làm."""
    img = job / "img"
    if script.get("format") != "long" or (img / "thumb.jpg").exists():
        return
    views = [{"dur": 10, "cam": [{"az": 28, "el": 12}], "cut": {"type": "quarter", "az": 30, "from": 1}},
             {"dur": 10, "cam": [{"az": 10, "el": 6}], "cut": {"type": "half", "az": 0, "from": 1}, "light": "night"},
             {"dur": 10, "cam": [{"az": 330, "el": 18}], "cut": {"type": "half", "az": 340, "from": 1}}]
    res = sheet(job / "code3d", body, views, [(i, 9.0) for i in range(3)], "16:9", "thumbs", 3, view={"x0": 900, "x1": 1880, "y0": 50, "y1": 1030, "avoid": []})
    if len(res.get("files", [])) != 3:
        log("  chưa chụp được ảnh nền thumbnail")
        return
    img.mkdir(exist_ok=True)
    names = ["thumb.jpg", "thumb2.jpg", "thumb3.jpg"]
    for f, n in zip(res["files"], names):
        shutil.copy(f, img / n)
    text = (script.get("thumbnail_text") or script.get("title") or "").strip()
    if not (job / "thumbs.json").exists():
        (job / "thumbs.json").write_text(json.dumps([{"text": text, "bg": f"img/{n}"} for n in names], ensure_ascii=False), encoding="utf-8")
