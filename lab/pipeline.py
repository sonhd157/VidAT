#!/usr/bin/env python
"""Pipeline tự động: chủ đề -> script (Claude Code) -> giọng đọc (Edge TTS/Kokoro) -> HyperFrames -> MP4.

Không dùng API key. Bước script gọi `claude -p` bằng subscription của bạn.
Mỗi bước có checkpoint trong jobs/<slug>/, chạy lại bằng `--from-stage`.
Không tự đăng video: chỉ tạo MP4 + metadata để bạn duyệt.

Dùng:
  venv\\Scripts\\python.exe pipeline.py "Vì sao cầu thép chừa khe hở" --lang vi --scenes 5
  venv\\Scripts\\python.exe pipeline.py --script my_script.json --slug demo   # bỏ qua bước LLM
  venv\\Scripts\\python.exe pipeline.py --slug demo --from-stage compose      # làm lại từ bước dựng
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from storage import JOBS  # noqa: E402
sys.path.insert(0, str(ROOT))
import cutaway  # noqa: E402
import topics as T  # noqa: E402
import progress  # noqa: E402
SKELETON = ROOT / "skeleton"
HF_VERSION = "0.10.50"
STAGES = ["script", "review", "tts", "media", "qa", "compose", "check", "render", "frames", "thumb", "kit", "seo", "sources", "meta", "ads", "publish"]
MUSIC = ROOT / "music"  # nhạc nền tùy chọn (mp3/m4a): music/<id chủ đề>/ hoặc music/
GAP = 0.25  # giây nghỉ giữa các cảnh
VOICES = {"vi": "vi-VN-HoaiMyNeural", "en": "en-US-AriaNeural"}
KOKORO_VOICE = "af_heart"  # chỉ tiếng Anh, chạy offline (dự phòng khi Edge TTS lỗi)

ENV = dict(os.environ, DO_NOT_TRACK="1", HYPERFRAMES_NO_TELEMETRY="1")
ENV["HYPERFRAMES_PYTHON"] = sys.executable


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def slugify(text: str) -> str:
    # "đ" không tách được bằng NFKD nên phải đổi tay, nếu không sẽ mất chữ ("vận động" -> "van-ong")
    s = unicodedata.normalize("NFKD", text.replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    if len(s) > 40:  # cắt ở ranh giới từ, không cắt ngang chữ
        s = s[:41].rsplit("-", 1)[0][:40]
    return (s or "video") + "-" + time.strftime("%m%d")


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 900,
        input: str | None = None) -> subprocess.CompletedProcess:
    exe = shutil.which(cmd[0])
    if exe:
        cmd = [exe] + cmd[1:]
    return subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, input=input)


def ffprobe_duration(path: Path) -> float:
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
    return float(r.stdout.strip())


# ---------------------------------------------------------------- stage 1: script
PROMPT = """Bạn là biên kịch video ngắn dọc (YouTube Shorts/TikTok) {lang_name}. Chủ đề: "{topic}".
Viết kịch bản {n} cảnh, tổng khoảng 30-45 giây đọc. Chỉ trả về MỘT đối tượng JSON, không giải thích, không markdown.

Quy tắc:
- Cảnh 1 là câu móc (hook) gây tò mò. Cảnh cuối chốt ý, không kêu gọi like/follow kiểu sáo rỗng.
- Mỗi cảnh "text" 1-2 câu, tối đa 20 từ, ngôn ngữ tự nhiên khi đọc to.
- Chỉ nêu sự thật bạn chắc chắn. Không bịa số liệu, tên, trích dẫn. Không biết thì nói chung hơn.
- "big": chữ lớn hiển thị trên hình, tối đa 4 từ.
- "highlight": các từ/cụm làm nổi bật, PHẢI xuất hiện nguyên văn trong "text".
- "svg": (tùy chọn) NỘI DUNG bên trong thẻ <svg viewBox="0 0 640 360"> minh họa ý của cảnh bằng hình học
  đơn giản (rect, circle, path, line, g). Chỉ dùng màu #ffb703, #8ea2d9, #ffffff, #5b6fb5. KHÔNG dùng <text>,
  <script>, <image>, font, filter. Không có thì bỏ trường này.
- "card": (tùy chọn) THẺ ĐỒ HỌA THÔNG TIN dựng bằng code thay cho hình, cho cảnh có nội dung liệt kê, các bước, so sánh
  nên/tránh hoặc một con số có nguồn. Dạng: {{"type": "checklist|steps|compare|stat", "title": "≤ 6 từ",
  "items": ["mỗi ý ≤ 7 từ", ...tối đa 4]}}; compare dùng "do": [≤ 3 ý], "dont": [≤ 3 ý] thay "items"; stat dùng
  "value": "1/3", "label": "≤ 10 từ", "source": "tên tổ chức" (CHỈ số liệu bạn chắc chắn từ nguồn chính thống).
  Các ý phải theo đúng thứ tự lời đọc trong "text". Cảnh có "card" thì KHÔNG cần svg/image_prompt/flow_prompt.
  Dùng "card" cho TỐI ĐA 1 cảnh (không phải cảnh 1).
- "flow_prompt": (tùy chọn, tối đa 1 cảnh) mô tả clip cần dựng bằng Google Flow, CHỈ khi cảnh đó thật sự cần
  hình ảnh thật mà đồ họa không làm được. Mặc định bỏ.
{flow_rule}
- Nội dung phải cân bằng, nhân văn, không bêu xấu hay khuôn mẫu hóa bất kỳ nhóm người nào.

Định dạng:
{{"title": "...", "description": "...", "hashtags": ["#..."],
  "scenes": [{{"text": "...", "big": "...", "highlight": ["..."], "svg": "...", "flow_prompt": "..."}}]}}"""


PROMPT_LONG = """Bạn là biên kịch kiêm biên tập viên YouTube {lang_name}, làm video DÀI 16:9 có giá trị thật cho người xem.
Chủ đề: "{topic}". Độ dài mục tiêu khoảng {minutes} phút đọc: tổng khoảng {words} tiếng (từ) trong mọi "text",
chia khoảng {n} cảnh, mỗi cảnh {scene_words} tiếng. Chỉ trả về MỘT đối tượng JSON, không giải thích, không markdown.

Cấu trúc:
1. Mở đầu (≤ 25 giây): nêu đúng vấn đề/thắc mắc thật của người xem và hứa hẹn giá trị cụ thể. Không giật tít, không hù dọa.
2. 3-6 phần nội dung. Mỗi phần trả lời một câu hỏi rõ ràng, có ví dụ đời thường, cách làm được ngay.
3. Tóm tắt 3-5 ý chính dễ nhớ.
4. Kết gọn, đúng giọng kênh; mời người xem chia sẻ ý kiến/kinh nghiệm ở bình luận (không van xin like/đăng ký).

Quy tắc:
- Không bịa số liệu, tên người, nghiên cứu, trích dẫn. Không chắc thì nói định tính. Không xưng là chuyên gia.
  Quy tắc riêng theo nhóm nội dung của kênh ở cuối đề bài là BẮT BUỘC.
- Câu rõ, dễ nghe khi đọc to, đúng giọng điệu kênh. Mỗi video phải có góc nhìn và ví dụ riêng, không văn mẫu.
- Cảnh đầu tiên của mỗi phần có "chapter" (tên phần ≤ 6 từ); cảnh 1 có "chapter": "Mở đầu"; cảnh đầu phần tóm tắt có
  "chapter": "Tóm tắt". Các cảnh khác không có "chapter".
- "big": cụm chữ ngắn hiện trên màn hình (≤ 6 từ) khi cảnh có ý chính đáng nhớ, còn lại "".
- "highlight": từ/cụm nhấn mạnh, PHẢI có nguyên văn trong "text".
{visual_rule}
- "card": (tùy chọn) THẺ ĐỒ HỌA THÔNG TIN dựng bằng code thay cho hình, cho cảnh có nội dung liệt kê, các bước, so sánh
  nên/tránh hoặc một con số có nguồn. Dạng: {{"type": "checklist|steps|compare|stat", "title": "≤ 6 từ",
  "items": ["mỗi ý ≤ 7 từ", ...tối đa 5]}}; compare dùng "do": [≤ 3 ý], "dont": [≤ 3 ý] thay "items"; stat dùng
  "value": "1/3", "label": "≤ 10 từ", "source": "tên tổ chức" (CHỈ số liệu bạn chắc chắn từ nguồn chính thống).
  Các ý phải theo đúng thứ tự lời đọc trong "text". Cảnh có "card" thì KHÔNG cần svg/image_prompt/flow_prompt.
  Dùng "card" cho khoảng 10-15% số cảnh (tóm tắt, danh sách việc cần làm, so sánh, số liệu), KHÔNG dùng cho cảnh có
  "chapter" và không hai cảnh "card" liền nhau.
- Ngoài cùng: "title" (≤ 70 ký tự, rõ lợi ích, không giật tít), "description" (3-5 câu), "hashtags" (3-5),
  "thumbnail_text" (≤ 5 từ), "thumbnail_prompt" (tiếng Anh, ảnh 16:9 hợp phong cách kênh, nhân vật chính ở NỬA PHẢI, nửa trái trống
  để đặt chữ, không chữ trong ảnh), "style" (tiếng Anh: phong cách hình thống nhất + mô tả NGẮN các nhân vật hư cấu lặp lại:
  tuổi, tóc, trang phục), "products" (0-3 nhóm đồ dùng hữu ích liên quan trực tiếp, có thể gắn affiliate; theo quy tắc nhóm ở cuối đề bài),
  "sources" (tên tổ chức/tài liệu có thật, uy tín để người duyệt đối chiếu; nội dung hư cấu thì []).

Định dạng:
{{"title": "...", "description": "...", "hashtags": ["#..."], "thumbnail_text": "...", "thumbnail_prompt": "...",
  "style": "...", "products": ["..."], "sources": ["..."],
  "scenes": [{{"chapter": "...", "text": "...", "big": "...", "highlight": ["..."], {scene_fields}}}]}}"""

VISUAL_IMAGE_LONG = """- Mỗi cảnh có "image_prompt" (tiếng Anh, 16:9): bối cảnh + hành động của nhân vật trong "style", thể hiện đúng ý cảnh,
  ánh sáng hợp phong cách kênh, KHÔNG chữ trong hình, không người thật, không hình ghê rợn/gây sợ. Đa dạng góc máy
  (toàn cảnh, trung cảnh, cận đồ vật/bàn tay) để video không đơn điệu."""

VISUAL_VIDEO_LONG = """- Mỗi cảnh có "flow_prompt" (tiếng Anh): MỘT cú máy 8 giây, 16:9, điện ảnh, chậm rãi: bối cảnh, nhân vật trong "style",
  hành động đơn giản, chuyển động máy quay, ánh sáng. KHÔNG chữ, KHÔNG lời thoại/khẩu hình, không người thật. Vì clip chỉ 8 giây,
  "text" mỗi cảnh tối đa {scene_words} tiếng. Tối đa {n_img} cảnh (tóm tắt, liệt kê) có thể dùng "image_prompt" thay cho
  "flow_prompt" (không có cả hai)."""


IMAGE_RULE = """- BẮT BUỘC: thêm trường "style" ở cấp ngoài (tiếng Anh): phong cách hình minh họa thống nhất + mô tả NGẮN các nhân vật
  hư cấu lặp lại (tuổi, tóc, trang phục) để ảnh các cảnh nhất quán. Mỗi cảnh (trừ cảnh có flow_prompt) có
  "image_prompt" (tiếng Anh, 9:16): bối cảnh + hành động của nhân vật, KHÔNG chữ trong hình, không người thật,
  không mô tả khuôn mặt giống ai. Ảnh phải thể hiện đúng ý của cảnh."""

FLOW_RULE = """- BẮT BUỘC: cảnh 1 (hook) có "flow_prompt" bằng TIẾNG ANH để dựng clip 8 giây dọc 9:16 trong Google Flow:
  một cảnh điện ảnh mô tả bối cảnh, ánh sáng, chuyển động camera. KHÔNG có chữ/phụ đề trong hình, KHÔNG có người
  thật hay nhân vật có thật, chỉ người hư cấu chung chung (nhìn từ phía sau hoặc xa), không có lời thoại."""


def extract_json(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Không thấy JSON trong phản hồi")
    return json.loads(text[start : end + 1])


def validate_script(d: dict) -> dict:
    scenes = d.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("script thiếu 'scenes'")
    for i, s in enumerate(scenes):
        if not str(s.get("text", "")).strip():
            raise ValueError(f"cảnh {i + 1} thiếu text")
        s["text"] = re.sub(r"\s+", " ", str(s["text"])).strip()
        s["big"] = str(s.get("big") or "").strip()
        if s.get("chapter") is not None:
            s["chapter"] = str(s["chapter"]).strip()
        s["highlight"] = [h for h in s.get("highlight", []) if h and h in s["text"]]
        card = __import__("compose").clean_card(s.get("card"))
        if card and not s.get("chapter") and i > 0:
            s["card"] = card
        else:
            s.pop("card", None)
    d.setdefault("title", "Video")
    d.setdefault("description", "")
    d.setdefault("hashtags", [])
    return d


WPM = 215  # số tiếng/phút sau khi giảm tốc giọng đọc cho video dài (ước tính trên VieNeu)


def long_plan(args) -> tuple[int, int, int]:
    """(tổng số tiếng, số cảnh, số tiếng/cảnh) cho video dài."""
    words = int(args.minutes * WPM)
    per_scene_s = 8.6 if args.visual == "video" else 11.5
    n = max(6, round(args.minutes * 60 / per_scene_s))
    return words, n, max(14, round(words / n))


def stage_script(job: Path, args) -> None:
    out = job / "script.json"
    if args.script:
        data = json.loads(Path(args.script).read_text(encoding="utf-8"))
    else:
        lang_name = {"vi": "tiếng Việt", "en": "tiếng Anh"}[args.lang]
        if args.format == "long":
            words, n, sw = long_plan(args)
            if args.visual == "video":
                rule = VISUAL_VIDEO_LONG.format(scene_words=sw + 3, n_img=max(2, n // 8))
                fields = '"flow_prompt": "..."'
            else:
                rule = VISUAL_IMAGE_LONG
                fields = '"image_prompt": "..."'
            prompt = PROMPT_LONG.format(lang_name=lang_name, topic=args.topic, minutes=args.minutes, words=words, n=n,
                                        scene_words=f"{max(10, sw - 8)}-{sw + 6}", visual_rule=rule, scene_fields=fields)
        else:
            flow_rule = (FLOW_RULE if args.flow else "") + ("\n" + IMAGE_RULE if args.images else "")
            prompt = PROMPT.format(lang_name=lang_name, topic=args.topic, n=args.scenes, flow_rule=flow_rule)
        cat = T.get(args.category)
        if cat:
            prompt += (f"\n\nVideo thuộc kênh chủ đề \"{cat['name']}\"."
                       + (f" Định hướng kênh: {cat['desc']}" if cat.get("desc") else "")
                       + " Giữ đúng ngách, khán giả và giọng điệu của kênh.")
            from analytics import insights_text

            if cat.get("cast"):
                prompt += ("\n\nBẢN SẮC HÌNH ẢNH CỐ ĐỊNH CỦA KÊNH (bắt buộc): dùng ĐÚNG phong cách và dàn nhân vật hư cấu dưới đây, "
                           "không tự đặt phong cách/nhân vật mới; mỗi image_prompt/flow_prompt gọi nhân vật bằng TÊN và giữ "
                           "nguyên ngoại hình, trang phục đã mô tả. Trường \"style\" chép nguyên văn đoạn này:\n"
                           + __import__("styles").image_style(cat["cast"], getattr(args, "code_style", None)))
            import dedupe

            have = dedupe.titles_for_prompt(cat["id"], job.name)
            if have:
                prompt += ("\n\nKÊNH ĐÃ CÓ CÁC VIDEO: " + have + ". Video này phải KHÁC rõ: góc nhìn, ví dụ, tình huống, câu mở "
                           "đầu và cách diễn đạt mới; không lặp lại câu chữ hay dàn ý của video cũ (YouTube hạn chế kiếm tiền "
                           "với nội dung lặp lại).")
                near = dedupe.similar_titles(args.topic or "", cat["id"], job.name)
                if near:
                    log(f"  ⚠ chủ đề gần giống video đã có: '{near[0][1][:60]}' ({near[0][2]:.0%})")
            lessons = insights_text(cat["id"])
            if lessons:
                prompt += "\n\n" + lessons
                log("  áp dụng bài học từ số liệu kênh (topics/<id>/insights.md)")
        prompt += __import__("groups").block(cat, "script", args.lang)
        avoid = __import__("audit").avoid_block(cat.get("id"))  # khuôn lặp đã phát hiện ở lần kiểm tra rập khuôn
        if avoid:
            prompt += avoid
            log("  áp dụng quy tắc tránh lặp khuôn (tab Kiếm tiền, kiểm tra rập khuôn)")
        prompt += plan_prompt(plan_info(job), args.lang)
        if cutaway.active(args):  # 3D cắt lớp: tìm số liệu đo đạc TRƯỚC, kịch bản chỉ nói điều có nguồn
            prompt += cutaway.script_block(cutaway.research(job, args.topic, plan_info(job).get("angle", ""), log))
        log("Gọi Claude Code (subscription) viết kịch bản...")
        last = ""
        for attempt in range(1, 3):
            __import__('usage').note(claude_calls=1)
            r = run(__import__("llm").cmd("script", "--max-turns", "1", "--tools", ""), cwd=job,
                    timeout=1200, input=prompt)
            __import__("llm").check(r)
            last = r.stdout
            try:
                data = extract_json(r.stdout)
                break
            except Exception as e:  # noqa: BLE001
                log(f"  lần {attempt}: không đọc được JSON ({e}); stderr={r.stderr[:200]!r}")
        else:
            (job / "script.raw.txt").write_text(last, encoding="utf-8")
            raise SystemExit("Claude không trả JSON hợp lệ (xem script.raw.txt). Có thể dùng --script tự viết.")
    data = validate_script(data)
    data["lang"] = args.lang
    data["format"] = args.format
    data["visual"] = args.visual if args.format == "long" else ("image" if args.images else "svg")
    cat = T.get(args.category)
    if cat and cat.get("cast"):
        # bản sắc hình cố định của kênh (theo phong cách đã chọn), không để mỗi video một kiểu
        data["style_base"] = cat["cast"]
        data["style"] = __import__("styles").image_style(cat["cast"], getattr(args, "code_style", None))
    if not args.script and not getattr(args, "no_hook", False):
        improve_hook(data, cat)
    if cutaway.active(args):
        cutaway.finish_script(data, cutaway.research(job, args.topic or data.get("title", ""), log=log), args.lang)
    import dedupe

    dedupe.check_script(job, data, (cat or {}).get("id"), log)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Script: {len(data['scenes'])} cảnh -> {out.name}")


HOOK_PROMPT = """Bạn tối ưu CÂU MỞ ĐẦU cho video YouTube {fmt} tiếng {lang} của kênh "{channel}" ({audience}).
Tiêu đề: "{title}". Chữ trên thumbnail: "{thumb}".
Mở đầu hiện tại (cảnh 1): "{hook}"
Các cảnh tiếp theo: {rest}

30 giây đầu quyết định người xem ở lại hay bỏ đi. Viết 3 phương án KHÁC KIỂU cho cảnh 1 (vd: câu hỏi đúng nỗi lo thật;
một tình huống đời thường cụ thể; lời hứa giá trị rõ ràng + nhắc trước video có gì). Mỗi phương án dài xấp xỉ bản gốc
({n} từ, ±20%), cùng ý và cùng hình minh họa, khớp lời hứa của tiêu đề/thumbnail, nói được to tự nhiên.
TUYỆT ĐỐI không giật tít, không hù dọa, không hứa chữa khỏi, không bịa số liệu.
Chấm bản gốc và 3 phương án theo thang 1-10 cho: cụ thể, tò mò thật, khớp tiêu đề, trung thực, dễ nghe; "total" là trung bình.
Chỉ trả JSON: {{"candidates": [{{"text": "...", "big": "≤ 6 từ", "scores": {{"cu_the": 0, "to_mo": 0, "khop": 0,
"trung_thuc": 0, "de_nghe": 0}}, "total": 0}}], "original_total": 0, "best": 0, "why": "..."}}
("best" là chỉ số 1-3 của phương án tốt nhất, hoặc 0 nếu giữ bản gốc)."""


def improve_hook(data: dict, cat: dict | None) -> None:
    """Viết 3 câu mở đầu khác kiểu, chấm điểm cùng bản gốc, dùng câu tốt nhất (bản gốc nếu không hơn rõ ràng)."""
    from analyzer import ask_claude

    sc = data["scenes"][0]
    rest = " / ".join(x["text"][:160] for x in data["scenes"][1:4])
    try:
        res = ask_claude(task="hook", prompt=HOOK_PROMPT.format(
            fmt="dài" if data.get("format") == "long" else "Shorts", lang="Việt" if data.get("lang", "vi") == "vi" else "Anh",
            channel=(cat or {}).get("name", ""), audience=((cat or {}).get("desc") or "")[:160],
            title=data.get("title", ""), thumb=data.get("thumbnail_text", ""), hook=sc["text"], rest=rest,
            n=len(sc["text"].split())), timeout=300)
    except Exception as e:  # noqa: BLE001
        log(f"  bỏ qua tối ưu mở đầu ({str(e)[:120]})")
        return
    cands = [c for c in res.get("candidates", []) if str(c.get("text", "")).strip()]
    best = int(res.get("best") or 0)
    orig = float(res.get("original_total") or 0)
    data["hooks"] = {"original": {"text": sc["text"], "big": sc.get("big", ""), "total": orig},
                     "candidates": cands, "why": res.get("why", "")}
    if 1 <= best <= len(cands) and float(cands[best - 1].get("total") or 0) >= orig + 0.5:
        c = cands[best - 1]
        sc["text"] = re.sub(r"\s+", " ", str(c["text"])).strip()
        if str(c.get("big") or "").strip():
            sc["big"] = str(c["big"]).strip()[:40]
        sc["highlight"] = [h for h in sc.get("highlight", []) if h in sc["text"]]
        data["hooks"]["chosen"] = best
        log(f"  mở đầu: dùng phương án {best} ({c.get('total')}/10 so với bản gốc {orig}/10)")
    else:
        data["hooks"]["chosen"] = 0
        log(f"  mở đầu: giữ bản gốc ({orig}/10)")


# ---------------------------------------------------------------- stage 1b: biên tập + kiểm chứng
REVIEW_PROMPT = """Bạn là biên tập viên kiêm người kiểm chứng (fact-checker) khó tính cho kênh YouTube "{channel}".
{mine}
Đọc kịch bản video (JSON, cảnh đánh số từ 1) và làm 4 việc:
1) Tìm khẳng định sai/lệch so với nguồn chính thức của lĩnh vực, số liệu không chắc, lời khuyên có thể gây hại, câu gây hoang mang.
   Sửa cho đúng, an toàn (ưu tiên nói định tính).
2) Giá trị: chỗ chung chung, sáo rỗng, lặp ý -> làm cụ thể, thực hành được.
3) Văn phong: câu rõ, đúng giọng điệu kênh, dễ nghe khi đọc to.
4) Rủi ro chính sách YouTube/TikTok/Facebook (thông tin sai lệch có hại, giật tít, nội dung rập khuôn, điều nhóm nội dung
   của kênh cấm) và đạo đức.
Giữ nguyên số cảnh, thứ tự, và độ dài mỗi cảnh xấp xỉ như cũ. Chỉ trả về MỘT đối tượng JSON:
{{"verdict": "đạt|cần sửa", "score": 1-10, "summary": "2-3 câu",
 "issues": [{{"scene": n, "type": "sai|không chắc|rủi ro|văn phong|giá trị", "problem": "...", "fix": "..."}}],
 "revised": [{{"scene": n, "text": "văn bản MỚI ĐẦY ĐỦ của cảnh", "big": "(tùy chọn)", "highlight": ["phải có trong text"], "image_prompt": "(tùy chọn: prompt ảnh MỚI nếu hình cũ không còn khớp/không an toàn, tiếng Anh)", "flow_prompt": "(tùy chọn: prompt clip MỚI, tiếng Anh)"}}],
 "title": "(tùy chọn) tiêu đề tốt hơn, không giật tít",
 "checklist": ["điều người duyệt PHẢI tự kiểm trước khi đăng"],
 "sources": ["nguồn chính thống có thật nên đối chiếu"],
 "disclaimer": "1 câu miễn trừ ngắn cho mô tả video nếu nhóm nội dung cần (không cần thì \"\")"}}
Chỉ đưa vào "revised" những cảnh thật sự cần sửa.

<script>
{script}
</script>"""


def stage_review(job: Path, args) -> None:
    """Claude đóng vai biên tập/kiểm chứng: sửa cảnh sai/kém, ghi review.md (danh sách việc người duyệt phải kiểm)."""
    if args.no_review:
        log("Bỏ qua bước biên tập (--no-review)")
        return
    sp = job / "script.json"
    script = json.loads(sp.read_text(encoding="utf-8"))
    if (job / "review.json").exists() and script.get("reviewed"):
        log("  đã biên tập trước đó (xóa review.json để làm lại)")
        return
    cat = T.get(args.category)
    mine = f"Định hướng kênh: {cat['desc']}" if cat and cat.get("desc") else ""
    slim = {"title": script.get("title"), "scenes": [{"scene": k, "chapter": sc.get("chapter", ""), "text": sc["text"],
                                                       "big": sc.get("big", "")} for k, sc in enumerate(script["scenes"], 1)]}
    prompt = REVIEW_PROMPT.format(channel=cat["name"] if cat else "của tôi", mine=mine,
                                  script=json.dumps(slim, ensure_ascii=False, indent=1))
    prompt += __import__("i18n").viewer_note(script.get("lang", "vi"))
    prompt += ("\n\nQUẢNG CÁO: viết sao cho video thân thiện quảng cáo: không hứa hẹn quá mức, không giật gân gây sợ hãi, "
               "không mô tả đồ họa máu me/chấn thương, không từ ngữ thô hay gợi dục, không miệt thị ai; nêu vấn đề trong "
               "cảnh nào thì sửa luôn cảnh đó.")
    prompt += __import__("groups").block(cat, "review", script.get("lang", "vi"))
    prompt += ("\n\nĐỘ DÀI: cảnh nào sửa thì giữ số từ gần như cũ (±15%); muốn thêm ý an toàn thì bỏ bớt chữ thừa trong cảnh "
               "đó, không làm video dài ra.")
    if cutaway.active(args) and (dossier := cutaway.load(job)):
        prompt += cutaway.script_block(dossier) + "\nĐối chiếu kịch bản với hồ sơ này; nó đáng tin hơn trí nhớ của bạn."
    rn = script.get("reviewer_note")
    if rn:  # vòng sửa theo ghi chú người duyệt: không viết lại cả bài
        prompt += (f"\n\nLƯU Ý: người duyệt vừa yêu cầu \"{rn['note']}\" và các cảnh {rn['scenes']} đã được sửa theo đó. "
                   "Giữ nguyên ý người duyệt. CHỈ đưa vào \"revised\" cảnh có lỗi sai sự thật, rủi ro an toàn/chính sách; "
                   "KHÔNG sửa văn phong hay viết lại các cảnh khác.")
    log("Claude Code biên tập + kiểm chứng kịch bản...")
    rv = None
    for attempt in range(1, 3):
        __import__('usage').note(claude_calls=1)
        r = run(__import__("llm").cmd("review", "--max-turns", "1", "--tools", ""), cwd=job,
                timeout=1200, input=prompt)
        __import__("llm").check(r)
        try:
            rv = extract_json(r.stdout)
            break
        except Exception as e:  # noqa: BLE001
            log(f"  lần {attempt}: không đọc được JSON ({e})")
    if rv is None:
        log("  biên tập lỗi, giữ nguyên kịch bản (hãy tự duyệt kỹ)")
        return
    (job / "script.orig.json").write_text(sp.read_text(encoding="utf-8"), encoding="utf-8")
    changed = 0
    for rv_sc in rv.get("revised", []) or []:
        try:
            k = int(rv_sc.get("scene", 0)) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= k < len(script["scenes"]) and str(rv_sc.get("text", "")).strip():
            sc = script["scenes"][k]
            sc["text"] = re.sub(r"\s+", " ", str(rv_sc["text"])).strip()
            if rv_sc.get("big") is not None and not str(rv_sc["big"]).startswith("("):
                sc["big"] = str(rv_sc["big"]).strip()
            if isinstance(rv_sc.get("highlight"), list):
                sc["highlight"] = rv_sc["highlight"]
            for key in ("image_prompt", "flow_prompt"):  # hình phải khớp lời đã sửa
                v = str(rv_sc.get(key) or "").strip()
                if v and not v.startswith("(") and sc.get(key):
                    sc[key] = v
            changed += 1
    if rv.get("title") and not str(rv["title"]).startswith("("):
        script["title"] = rv["title"]
    script["reviewed"] = True
    script.pop("reviewer_note", None)
    script["review"] = {"verdict": rv.get("verdict"), "score": rv.get("score"), "disclaimer": rv.get("disclaimer", ""),
                        "sources": rv.get("sources", [])}
    script = validate_script(script)
    sp.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    (job / "review.json").write_text(json.dumps(rv, ensure_ascii=False, indent=2), encoding="utf-8")
    L = [f"# Biên tập & kiểm chứng: {script.get('title')}", "",
         f"Đánh giá: **{rv.get('verdict')}** ({rv.get('score')}/10). Đã tự sửa {changed} cảnh.", "", rv.get("summary", ""),
         "", "## Người duyệt PHẢI tự kiểm trước khi đăng", ""] + [f"- [ ] {x}" for x in rv.get("checklist", [])]
    L += ["- [ ] Xem hết video có tiếng, kiểm hình khớp lời, không có chi tiết sai/kỳ lạ trong ảnh/clip AI",
          "- [ ] Bật nhãn nội dung tổng hợp (Altered or synthetic content) khi đăng", "",
          "## Vấn đề đã phát hiện", ""]
    L += [f"- Cảnh {x.get('scene')} [{x.get('type')}]: {x.get('problem')} -> {x.get('fix')}" for x in rv.get("issues", [])]
    L += ["", "## Nguồn nên đối chiếu", ""] + [f"- {x}" for x in dict.fromkeys(rv.get("sources", []) + script.get("sources", []))]
    (job / "review.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    log(f"Biên tập xong: {rv.get('verdict')} ({rv.get('score')}/10), sửa {changed} cảnh -> review.md")


# ---------------------------------------------------------------- stage 2: tts
async def _edge_save(text: str, voice: str, path: Path, rate: str) -> None:
    import edge_tts

    await edge_tts.Communicate(text, voice, rate=rate).save(str(path))


VOICES_DIR = Path(__file__).resolve().parent / "voices"
PIPER_DEFAULT = "vi_VN-vais1000-medium"
PIPER_PACE = 1.45  # Piper mặc định đọc nhanh hơn Edge ~27%: kéo dài để phụ đề kịp đọc


class EdgeFailed(RuntimeError):
    pass


def edge_scene(text: str, voice: str, rate: str, path: Path, attempts: int) -> None:
    """Edge TTS có thử lại, chờ tăng dần. Hết lượt -> EdgeFailed."""
    err = None
    for attempt in range(1, attempts + 1):
        try:
            if path.exists():
                path.unlink()
            asyncio.run(_edge_save(text, voice, path, rate))
            if path.exists() and path.stat().st_size > 1000:
                return
        except Exception as e:  # noqa: BLE001
            err = e
        log(f"  Edge TTS lần {attempt} lỗi: {str(err)[:80]}")
        if attempt < attempts:
            time.sleep(min(5 * attempt, 30))
    raise EdgeFailed(str(err))


def rate_to_length_scale(rate: str) -> float:
    """'+10%' (Edge) -> length_scale của Piper (nhỏ hơn = nhanh hơn)."""
    m = re.match(r"([+-]?\d+)%", rate or "+0%")
    pct = int(m.group(1)) if m else 0
    return round(PIPER_PACE / (1 + pct / 100), 3)


_PIPER = {}


def piper_scene(text: str, voice_name: str, rate: str, path: Path) -> None:
    """Giọng Piper offline (voices/<tên>.onnx) -> mp3."""
    import wave
    from piper_tts import PiperVoice, SynthesisConfig

    model = VOICES_DIR / f"{voice_name}.onnx"
    if not model.exists():
        raise SystemExit(f"Thiếu giọng Piper {model}. Xem README (mục Giọng đọc).")
    if voice_name not in _PIPER:
        _PIPER[voice_name] = PiperVoice.load(str(model))
    wav = path.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        _PIPER[voice_name].synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=rate_to_length_scale(rate)))
    r = run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-ar", "24000", "-b:a", "64k", str(path)])
    wav.unlink(missing_ok=True)
    if r.returncode or not path.exists():
        raise SystemExit(f"ffmpeg đổi wav->mp3 lỗi: {r.stderr[:200]}")


def kokoro_scene(text: str, path: Path) -> None:
    wav = path.with_suffix(".wav")
    r = run(["npx", "--yes", f"hyperframes@{HF_VERSION}", "tts", text, "--voice", KOKORO_VOICE,
             "--output", str(wav), "--json"], timeout=300)
    if not wav.exists():
        raise SystemExit(f"Kokoro lỗi: {r.stdout[:150]}")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), str(path)])
    wav.unlink(missing_ok=True)


VIENEU_DEFAULT = "Thiện Minh"
VIENEU_PY = Path(__file__).resolve().parent / "venv-vieneu" / "Scripts" / "python.exe"


def atempo_from_rate(rate: str) -> float:
    m = re.match(r"([+-]?\d+)%", rate or "+0%")
    return round(1 + (int(m.group(1)) if m else 0) / 100, 3)


def vieneu_all(texts: list[str], voice: str, rate: str, audio: Path) -> None:
    """Đọc mọi cảnh bằng VieNeu-TTS (venv-vieneu, nạp mô hình 1 lần) -> sN.mp3."""
    if not VIENEU_PY.exists():
        raise SystemExit(f"Chưa cài VieNeu ({VIENEU_PY}). Xem README (mục Giọng đọc).")
    batch = {"voice": None if voice.startswith("ref=") else voice,
             "ref_audio": voice[4:] if voice.startswith("ref=") else None, "items": [{"text": t, "out": str(audio / f"s{i}.wav")} for i, t in enumerate(texts)
                                       if not (audio / f"s{i}.mp3").exists()]}
    bf = audio / "vieneu-batch.json"
    bf.write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([str(VIENEU_PY), "-I", "-X", "utf8", str(Path(__file__).resolve().parent / "vieneu_tts.py"), str(bf)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5400,
                       env={**os.environ, "HF_HUB_DISABLE_TELEMETRY": "1"})
    bf.unlink(missing_ok=True)
    if r.returncode:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-4:])
        raise SystemExit(f"VieNeu lỗi:\n{tail}")
    tempo = atempo_from_rate(rate)
    for i in range(len(texts)):
        wav, mp3 = audio / f"s{i}.wav", audio / f"s{i}.mp3"
        if mp3.exists() and not wav.exists():
            continue
        af = ["-af", f"atempo={tempo}"] if tempo != 1 else []
        rr = run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), *af, "-ar", "24000", "-b:a", "96k", str(mp3)])
        wav.unlink(missing_ok=True)
        if rr.returncode or not mp3.exists():
            raise SystemExit(f"ffmpeg đổi wav->mp3 lỗi: {rr.stderr[:200]}")
        log(f"  cảnh {i + 1}: vieneu ({voice})")


def stage_tts(job: Path, args) -> None:
    """Cả video dùng MỘT giọng.
    --tts vieneu (mặc định, tiếng Việt): VieNeu offline, ổn định.  --tts edge: chỉ Edge (cần mạng).
    --tts auto: Edge trước, Edge hỏng thì đọc lại TOÀN BỘ bằng giọng offline (VieNeu / Kokoro cho tiếng Anh).
    --tts piper: Piper offline (chất lượng thấp, chỉ để dự phòng cuối)."""
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    lang = script.get("lang", args.lang)
    audio = job / "audio"
    audio.mkdir(exist_ok=True)
    texts = [sc["text"] for sc in script["scenes"]]
    eng_file = audio / "engine.txt"
    prev = eng_file.read_text(encoding="utf-8").strip() if eng_file.exists() else ""

    edge_id = f"edge:{args.voice or VOICES[lang]}"
    cat = T.get(getattr(args, "category", None)) or {}
    ref = cat.get("voice_ref") if lang == "vi" and cat.get("voice_ref") and Path(cat["voice_ref"]).exists() else None
    vn_voice = f"ref={ref}" if ref and args.vieneu_voice == VIENEU_DEFAULT else args.vieneu_voice
    offline_id = f"vieneu:{vn_voice}" if lang == "vi" else "kokoro"
    mode = args.tts
    if lang != "vi" and mode in ("vieneu", "piper"):
        mode = "auto" if mode == "vieneu" else mode
    if mode == "piper":
        targets = [f"piper:{args.piper_voice}" if lang == "vi" else "kokoro"]
    elif mode == "vieneu":
        targets = [offline_id]
    elif mode == "edge":
        targets = [edge_id]
    else:  # auto
        targets = [edge_id, offline_id]

    def missing(i):
        p = audio / f"s{i}.mp3"
        return not p.exists() or p.stat().st_size < 1000

    if prev not in targets:  # đổi giọng/engine: đọc lại hết
        for f in audio.glob("s*.mp3"):
            f.unlink()
        prev = ""
    said = audio / "texts.json"  # lời đã đọc: cảnh nào sửa lời (biên tập/yêu cầu sửa) thì đọc lại đúng cảnh đó
    if said.exists():
        old = json.loads(said.read_text(encoding="utf-8"))
        for i, t in enumerate(texts):
            if i >= len(old) or old[i] != t:
                (audio / f"s{i}.mp3").unlink(missing_ok=True)
        for f in audio.glob("s*.mp3"):
            if f.stem[1:].isdigit() and int(f.stem[1:]) >= len(texts):
                f.unlink()
    if prev and not any(missing(i) for i in range(len(texts))):
        engine = prev
        log(f"  dùng lại giọng đã có ({engine})")
    else:
        engine = ""
        for tid in ([prev] if prev else []) + [t for t in targets if t != prev]:
            kind = tid.split(":", 1)[0]
            try:
                if kind == "edge":
                    for i, t in enumerate(texts):
                        if missing(i):
                            edge_scene(t, tid.split(":", 1)[1], args.rate, audio / f"s{i}.mp3",
                                       attempts=8 if mode == "edge" else 4)
                            log(f"  cảnh {i + 1}: edge")
                elif kind == "vieneu":
                    vieneu_all(texts, tid.split(":", 1)[1], args.rate, audio)
                elif kind == "piper":
                    for i, t in enumerate(texts):
                        piper_scene(t, tid.split(":", 1)[1], args.rate, audio / f"s{i}.mp3")
                        log(f"  cảnh {i + 1}: piper")
                else:
                    for i, t in enumerate(texts):
                        kokoro_scene(t, audio / f"s{i}.mp3")
                        log(f"  cảnh {i + 1}: kokoro")
                engine = tid
                break
            except EdgeFailed:
                if tid == targets[-1]:
                    raise SystemExit("Edge TTS không phản hồi. Thử lại sau, hoặc chọn giọng VieNeu (--tts vieneu).")
                log(f"  Edge TTS không ổn định -> đọc lại cả video bằng {targets[-1]}")
                for f in audio.glob("s*.mp3"):
                    f.unlink()
    eng_file.write_text(engine, encoding="utf-8")
    said.write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")

    long = script.get("format") == "long"
    gap = 0.55 if long else GAP
    timings, t = [], 0.0
    for i in range(len(texts)):
        d = ffprobe_duration(audio / f"s{i}.mp3")
        timings.append({"start": round(t, 3), "dur": round(d, 3)})
        t += d + gap
        if long and i + 1 < len(texts) and script["scenes"][i + 1].get("chapter"):
            t += 0.9  # nghỉ lâu hơn khi sang phần mới (thẻ chương hiện ra)
    total = round(t - gap + (2.5 if long else 0.4), 3)
    # ghép toàn bộ audio với độ trễ đúng nhịp từng cảnh
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for i in range(len(timings)):
        cmd += ["-i", str(audio / f"s{i}.mp3")]
    delays = ";".join(f"[{i}]adelay={int(tm['start'] * 1000)}|{int(tm['start'] * 1000)}[a{i}]"
                      for i, tm in enumerate(timings))
    mix = "".join(f"[a{i}]" for i in range(len(timings)))
    cmd += ["-filter_complex", f"{delays};{mix}amix=inputs={len(timings)}:normalize=0[o]", "-map", "[o]",
            str(job / "narration.mp3")]
    r = run(cmd)
    if r.returncode:
        raise SystemExit(f"ffmpeg ghép audio lỗi: {r.stderr[:300]}")
    (job / "timing.json").write_text(json.dumps({"scenes": timings, "total": total, "voice": engine}, indent=2),
                                     encoding="utf-8")
    log(f"TTS xong ({engine}): tổng {total:.1f}s")


def pick_music(job: Path, args) -> Path | None:
    if args.no_music or not MUSIC.exists():
        return None
    dirs = [MUSIC / args.category] if args.category and (MUSIC / args.category).is_dir() else []
    files = sorted(f for d in dirs + [MUSIC] for f in d.glob("*") if f.suffix.lower() in (".mp3", ".m4a", ".wav", ".ogg"))
    if not files:
        return None
    return files[sum(map(ord, job.name)) % len(files)]  # cố định theo video, khác nhau giữa các video


SFX = ROOT / "sfx"


def whoosh() -> Path:
    """Tiếng 'whoosh' nhẹ cho chuyển cảnh, tự tạo bằng ffmpeg (nhiễu hồng lọc dải + quét tần số), không tải file nào."""
    f = SFX / "whoosh.wav"
    if not f.exists():
        SFX.mkdir(exist_ok=True)
        run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=0.7:amplitude=0.9",
             "-af", "highpass=f=250,lowpass=f=5200,bandpass=f=1400:width_type=o:w=2.2,"
                    "afade=t=in:st=0:d=0.32:curve=exp,afade=t=out:st=0.34:d=0.36:curve=exp,"
                    "aecho=0.6:0.4:40:0.25,volume=2.2,aformat=channel_layouts=stereo",
             "-ar", "48000", str(f)])
    return f


def loudnorm(src: Path, dst: Path, target: float = -14.0) -> bool:
    """Chuẩn hóa âm lượng 2 lượt (EBU R128) về -14 LUFS, đỉnh -1.5 dBTP: chuẩn YouTube/TikTok, video không nhỏ hơn kênh khác."""
    # nén nhẹ trước (giọng đọc có đỉnh cao): không có bước này loudnorm bị giới hạn đỉnh, chỉ đạt ~-15.5 LUFS
    pre = "acompressor=threshold=0.08:ratio=3:attack=5:release=150:makeup=1.5,alimiter=limit=0.89:level=false"
    r = run(["ffmpeg", "-v", "info", "-i", str(src), "-af",
             f"{pre},loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], timeout=900)
    txt = r.stderr
    a, b = txt.rfind("{"), txt.rfind("}")
    try:
        m = json.loads(txt[a:b + 1])
    except Exception:  # noqa: BLE001
        return False
    if float(m.get("input_i", "-70")) < -60:  # gần như im lặng: không chuẩn hóa
        return False
    af = (f"{pre},loudnorm=I={target}:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    r = run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-af", af, "-ar", "48000", "-b:a", "192k", str(dst)],
            timeout=900)
    return r.returncode == 0


def master_audio(job: Path, args) -> Path:
    """Âm thanh cuối: giọng đọc + nhạc nền (tự hạ khi có lời) + whoosh ở chỗ chuyển cảnh -> chuẩn -14 LUFS.

    Chạy ở bước dựng nên đổi nhạc/whoosh chỉ cần chạy lại từ bước Dựng (không đọc lại giọng)."""
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    timing = json.loads((job / "timing.json").read_text(encoding="utf-8"))
    total, tms = timing["total"], timing["scenes"]
    long = script.get("format") == "long"
    inputs = ["-i", str(job / "narration.mp3")]
    chains, mixes = [], ["[v]"]
    m = pick_music(job, args)
    sc_used = False
    if m:
        inputs += ["-stream_loop", "-1", "-i", str(m)]
        fade = max(0.0, total - 3)
        chains.append(f"[1:a]volume={args.music_volume},atrim=0:{total},afade=t=in:d=2,afade=t=out:st={fade}:d=3[m]")
        chains.append("[m][sc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[md]")
        mixes.append("[md]")
        sc_used = True
    # 3D cắt lớp có ngoại cảnh: gió, mưa, sóng, sấm khớp từng cú máy (ambience.py); tự nhỏ lại khi có lời
    amb = None
    if cutaway.active(args) and not getattr(args, "no_sfx", False):
        import ambience
        try:
            amb = ambience.build(job, [t["start"] for t in tms], total, job / "ambience.wav")
        except Exception as e:  # noqa: BLE001
            log(f"  chưa tạo được âm thanh ngoại cảnh: {str(e)[:160]}")
    if amb:
        idx = inputs.count("-i")
        inputs += ["-i", str(amb)]
        chains.append(f"[{idx}:a]volume=0.62[amb];[amb][sca]sidechaincompress=threshold=0.04:ratio=2.5:attack=30:release=600[ambd]")
        mixes.append("[ambd]")
    # whoosh: Shorts mỗi lần chuyển cảnh; video dài chỉ khi sang chương mới (50 cảnh mà whoosh liên tục sẽ gây mệt)
    at = [tm["start"] for k, (sc, tm) in enumerate(zip(script["scenes"], tms))
          if k > 0 and (not long or sc.get("chapter"))]
    if at and not amb and not getattr(args, "no_sfx", False):
        idx = inputs.count("-i")
        inputs += ["-i", str(whoosh())]
        vol = 0.22 if long else 0.32
        chains.append(f"[{idx}:a]volume={vol},asplit={len(at)}" + "".join(f"[w{k}]" for k in range(len(at))))
        for k, t0 in enumerate(at):
            d = max(0, int((t0 - 0.3) * 1000))
            chains.append(f"[w{k}]adelay={d}|{d}[wd{k}]")
        chains.append("".join(f"[wd{k}]" for k in range(len(at))) + f"amix=inputs={len(at)}:normalize=0[sfx]")
        mixes.append("[sfx]")
    taps = ["[v]"] + (["[sc]"] if sc_used else []) + (["[sca]"] if amb else [])
    head = "[0:a]" + ("aformat=channel_layouts=stereo," if amb else "") + (f"asplit={len(taps)}" if len(taps) > 1 else "anull") + "".join(taps)
    fc = ";".join([head] + chains + ["".join(mixes) + f"amix=inputs={len(mixes)}:normalize=0:duration=longest,"
                                                       f"atrim=0:{total}[o]"])
    raw = job / "mix-raw.wav"
    r = run(["ffmpeg", "-y", "-v", "error"] + inputs + ["-filter_complex", fc, "-map", "[o]", str(raw)], timeout=900)
    out = job / "soundtrack.mp3"
    out.unlink(missing_ok=True)
    mixed = r.returncode == 0
    if not mixed:
        log(f"  trộn âm thanh lỗi, dùng giọng đọc trơn: {r.stderr[:200]}")
        raw = job / "narration.mp3"
        m, at, amb = None, [], None
    ok = loudnorm(raw, out)
    if raw.name == "mix-raw.wav":
        raw.unlink(missing_ok=True)
    if not ok:
        log("  chưa chuẩn hóa được âm lượng, dùng bản trộn gốc")
        return out if out.exists() else job / "narration.mp3"
    log(f"  âm thanh: -14 LUFS" + (f", nhạc {m.name}" if m else ", chưa có nhạc (thả file vào music/)") + (", có ngoại cảnh" if amb else "")
        + (f", {len(at)} whoosh" if at and not amb and not getattr(args, 'no_sfx', False) else ""))
    return out


# ---------------------------------------------------------------- chờ hình (Flow hết lượt / cần người dùng)
WAIT_URGENT_H = 48   # còn ít hơn chừng này giờ tới khung đăng đã định: không chờ, dựng bằng đồ họa
WAIT_MAX_DAYS = 3    # đã chờ quá chừng này ngày: thôi chờ
DEFER_STAGES = ("kit", "seo", "sources")  # việc chỉ cần Claude, làm trước trong lúc chờ hình


def _job_json(job: Path) -> dict:
    f = job / "job.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def waiting_info(job: Path) -> dict:
    return _job_json(job).get("waiting_media") or {}


def media_urgent(job: Path, now: datetime | None = None) -> str:
    """Lý do không nên chờ hình nữa ('' = vẫn chờ được)."""
    now = now or datetime.now().astimezone()
    slot = plan_info(job).get("slot") or ""
    if slot:
        try:
            at = datetime.fromisoformat(slot)
            at = at if at.tzinfo else at.astimezone()
            if (at - now).total_seconds() < WAIT_URGENT_H * 3600:
                return f"còn dưới {WAIT_URGENT_H} giờ tới giờ đăng đã định ({slot[:16].replace('T', ' ')})"
        except ValueError:
            pass
    since = waiting_info(job).get("since")
    if since:
        try:
            s = datetime.fromisoformat(since)
            s = s if s.tzinfo else s.astimezone()
            if (now - s).total_seconds() > WAIT_MAX_DAYS * 86400:
                return f"đã chờ hình quá {WAIT_MAX_DAYS} ngày"
        except ValueError:
            pass
    return ""


def _set_waiting(job: Path, kind: str | None, msg: str = "") -> None:
    jf = job / "job.json"
    d = _job_json(job)
    if kind is None:
        if d.pop("waiting_media", None) is None:
            return
    else:
        old = d.get("waiting_media") or {}
        d["waiting_media"] = {"kind": kind, "msg": msg[:300], "since": old.get("since") or time.strftime("%Y-%m-%dT%H:%M:%S"),
                              "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "tries": int(old.get("tries", 0)) + 1}
    jf.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _try_defer(job: Path, args, kind: str, msg: str) -> bool:
    """Flow không dùng được: chờ hình (True) hay dựng ngay bằng đồ họa (False)."""
    if getattr(args, "flow_limit", "wait") != "wait" or args.only_stage or args.strict_flow:
        return False
    why = media_urgent(job)
    if why:
        log(f"  Không chờ hình: {why} -> cảnh thiếu hình dùng đồ họa chuyển động")
        return False
    _set_waiting(job, kind, msg)
    args._defer = True
    log(f"  ⏸ CHỜ HÌNH: {msg[:160]}. Làm trước phần chỉ cần Claude; lần chạy hàng đợi sau (Flow ổn) sẽ làm tiếp từ "
        f"bước Ảnh/clip Flow. Quá {WAIT_MAX_DAYS} ngày hoặc sát giờ đăng ({WAIT_URGENT_H} giờ) thì dựng bằng đồ họa.")
    return True


# ---------------------------------------------------------------- stage 2b: media (Google Flow)
def hybrid_middle(args, script: dict) -> set[int]:
    """Chế độ ghép (--hybrid, cần cảnh code): ảnh Flow cho cảnh đầu và cuối, code vẽ các cảnh giữa. Trả chỉ số cảnh giữa."""
    if not getattr(args, "hybrid", False) or getattr(args, "no_code3d", False):
        return set()
    return set(range(1, len(script.get("scenes", [])) - 1))


def stage_media(job: Path, args) -> None:
    if cutaway.active(args):
        log("Phong cách 3D cắt lớp: hình dựng từ mô hình ở bước Dựng, không dùng Flow")
        _flow_issue(job, None)
        return
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    import styles as ST
    base = script.get("style_base") or script.get("style", "")
    style = ST.image_style(base, getattr(args, "code_style", None))  # ảnh Flow cùng phong cách đã chọn
    if style != script.get("style", ""):  # ghi lại để kiểm tra ảnh, thumbnail, thư viện dùng cùng phong cách
        script.update(style_base=base, style=style)
        (job / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    long = script.get("format") == "long"
    video_mode = script.get("visual") == "video"
    if not getattr(args, "no_library", False):  # dùng lại ảnh/clip đã duyệt của kênh trước khi gọi Flow
        try:
            import library

            library.reuse(job, script, log=log, clips=bool(args.flow or video_mode))
        except Exception as e:  # noqa: BLE001
            log(f"  thư viện kênh lỗi (bỏ qua, tạo mới bằng Flow): {str(e)[:160]}")
    todo = []
    middle = hybrid_middle(args, script)
    for i, sc in enumerate(script["scenes"], 1):
        if i - 1 in middle:
            continue  # cảnh này code vẽ
        vid = job / "flow" / f"scene-{i}.mp4"
        has_img = any((job / "img" / f"scene-{i}{e}").exists() for e in (".jpg", ".png", ".webp"))
        if sc.get("card"):
            continue  # thẻ đồ họa thông tin dựng bằng code: không cần ảnh/clip Flow
        if sc.get("flow_prompt") and (args.flow or video_mode) and not vid.exists() and not has_img:
            todo.append(("video", i, f"{style} {sc['flow_prompt']}".strip() if video_mode else sc["flow_prompt"], vid))
        elif sc.get("image_prompt") and not has_img and not vid.exists():
            todo.append(("image", i, f"{style} {sc['image_prompt']}".strip(), job / "img" / f"scene-{i}.jpg"))
    if long and script.get("thumbnail_prompt") and not (job / "img" / "thumb.jpg").exists():
        todo.insert(0, ("image", 0, f"{style} {script['thumbnail_prompt']}".strip(), job / "img" / "thumb.jpg"))
    if not todo:
        log("Không có ảnh/video nào cần tạo")
        _flow_issue(job, None)
        return
    if args.no_flow:
        log(f"--no-flow: bỏ qua {len(todo)} mục Flow, cảnh đó dùng đồ họa")
        return
    if getattr(args, "defer_media", False):  # hàng đợi đã biết Flow không dùng được: chờ hình hoặc dựng bằng đồ họa
        if not _try_defer(job, args, "defer", "Flow chưa dùng được trong lần chạy này"):
            log(f"  bỏ qua {len(todo)} mục Flow lần này, cảnh thiếu hình dùng đồ họa chuyển động")
            _set_waiting(job, None)
        return
    from flow_client import FlowNeedsUser, FlowQuotaError

    n_vid = sum(1 for t in todo if t[0] == "video")
    log(f"Flow: {len(todo) - n_vid} ảnh (0 credit) + {n_vid} clip (model {args.video_model}, "
        f"ngân sách tổng {args.flow_budget} credit)")
    failed = []
    dbg = job / "flow-debug"
    shutil.rmtree(dbg, ignore_errors=True)
    try:
        _flow_items(job, args, todo, long, failed, dbg)
    except FlowNeedsUser as e:
        # chưa đăng nhập / CAPTCHA / giao diện Flow đổi: video vẫn ra bằng đồ họa (hoặc chờ hình), người duyệt được nhắc rõ
        if args.strict_flow:
            raise
        failed[:] = sorted({i for _, i, _, out in todo if not out.exists()} - {0})
        _flow_issue(job, "needs_user", str(e), failed, dbg)
        if _try_defer(job, args, "needs_user", f"Flow cần bạn: {e}"):
            return
        log(f"  ⛔ Flow cần bạn: {e} -> các cảnh chưa có media dùng đồ họa")
        return
    except FlowQuotaError as e:
        _flow_issue(job, "quota", str(e), failed, dbg)
        _try_defer(job, args, "quota", f"Flow hết lượt: {e}")
        return
    except Exception as e:  # noqa: BLE001  (Chrome không mở được, profile bị khóa...): vẫn ra video
        if args.strict_flow:
            raise
        log(f"  ⛔ Flow lỗi: {str(e).splitlines()[0][:200]} -> các cảnh chưa có media dùng đồ họa")
        failed[:] = sorted({i for _, i, _, out in todo if not out.exists()} - {0})
        _flow_issue(job, "needs_user", str(e).splitlines()[0][:300], failed, dbg)
        return
    if failed:
        log(f"Các cảnh {failed} không có media Flow, sẽ dùng đồ họa thay thế")
        _flow_issue(job, "items", "một số cảnh tạo ảnh/clip lỗi", failed, dbg)
    else:
        _flow_issue(job, None)
    _set_waiting(job, None)


def _flow_issue(job: Path, kind: str | None, msg: str = "", scenes: list[int] | None = None,
                dbg: Path | None = None) -> None:
    """flow-issue.md (vào checklist tab Duyệt) + job.json flow_issue (hàng đợi đọc để bỏ Flow cho video sau).
    kind=None: Flow đã ổn, xóa nhắc cũ."""
    jf = job / "job.json"
    d = json.loads(jf.read_text(encoding="utf-8")) if jf.exists() else {}
    if kind is None:
        (job / "flow-issue.md").unlink(missing_ok=True)
        if d.pop("flow_issue", None) is not None:
            jf.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        return
    scenes = scenes or []
    shots = sorted(p.name for p in dbg.glob("*.png")) if dbg and dbg.exists() else []
    what = {"needs_user": "Flow cần bạn xử lý (đăng nhập lại, CAPTCHA hoặc giao diện Flow đã đổi)",
            "quota": "Flow báo hết lượt tạo trong hôm nay", "items": "Một số cảnh Flow tạo lỗi"}[kind]
    lines = [f"# Flow: {what}", "", f"Chi tiết: {msg}", "",
             f"- [ ] {what}: cảnh {', '.join(map(str, scenes)) or '-'} đang chờ hình hoặc dùng đồ họa. Muốn có ảnh Flow: xử lý xong rồi "
             f"chạy lại từ bước **Ảnh/clip Flow** (Thư viện)."]
    if shots:
        lines += ["", "Ảnh chụp màn hình lúc lỗi (trong thư mục flow-debug của video): " + ", ".join(shots)]
    (job / "flow-issue.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    d["flow_issue"] = {"kind": kind, "msg": msg[:300], "scenes": scenes, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    jf.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _flow_items(job: Path, args, todo: list, long: bool, failed: list[int], dbg: Path) -> None:
    from flow_client import FlowSession, FlowNeedsUser, FlowBudgetError, FlowQuotaError
    import cast as C

    def img(prompt: str, out: Path) -> None:  # ảnh cảnh: gắn ảnh chuẩn nhân vật của ĐÚNG kênh này (nếu đã duyệt)
        proj, refs = C.refs_for(args.category, prompt)
        fs.make_image(prompt, out, refs=refs, ref_project=proj)

    with FlowSession(headless=args.headless, max_credits_per_item=args.max_credits, aspect="16:9" if long else "9:16",
                     video_model=args.video_model, budget=args.flow_budget) as fs:
        try:
            fs.new_project()
        except FlowNeedsUser:
            fs.snapshot(dbg / "new-project.png")
            raise
        left = fs.credits_left()
        if left is not None:
            log(f"  credit Flow còn: {left}")
        quota = None
        for kind, i, prompt, out in todo:
            if quota:
                failed.append(i)
                continue
            try:
                if kind == "video":
                    try:
                        fs.make_video(prompt, out)
                        continue
                    except FlowBudgetError as e:
                        log(f"  cảnh {i}: {e} -> dùng ảnh (0 credit) thay clip")
                        img(prompt, job / "img" / f"scene-{i}.jpg")
                        continue
                img(prompt, out)
            except FlowNeedsUser:
                fs.snapshot(dbg / f"scene-{i}-needs-user.png")
                raise
            except FlowQuotaError as e:
                quota = str(e)
                failed.append(i)
                log(f"  ⚠ {e} -> các cảnh còn lại dùng đồ họa; chạy lại từ bước Ảnh/clip Flow khi Flow hết hạn chế")
            except Exception as e:  # noqa: BLE001
                log(f"  cảnh {i} ({kind}) lỗi: {str(e).splitlines()[0]}")
                fs.snapshot(dbg / f"scene-{i}.png")
                try:
                    fs.back_to_project()
                    if kind == "video" and not out.exists():  # clip lỗi: thử ảnh để cảnh không trống
                        img(prompt, job / "img" / f"scene-{i}.jpg")
                    else:
                        failed.append(i)
                except Exception as e2:  # noqa: BLE001
                    failed.append(i)
                    log(f"  không khắc phục được: {str(e2).splitlines()[0]}")
        log(f"Flow: dùng khoảng {fs.spent} credit")
        __import__("usage").note(flow_credits=fs.spent)
        if quota:
            raise FlowQuotaError(quota)


def stage_qa(job: Path, args) -> None:
    """Claude kiểm tra ảnh/clip AI, tự tạo lại ảnh lỗi nặng (xem qa.py)."""
    import qa

    qa.run_qa(job, args, log=log, run=run, extract_json=extract_json, category=T.get(args.category))


# ---------------------------------------------------------------- stage 3: compose
def sanitize_svg(inner: str) -> str:
    inner = re.sub(r"<\s*(script|foreignObject|image|style|text|filter)\b.*?(</\s*\1\s*>|/>)", "", inner,
                   flags=re.I | re.S)
    inner = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*')", "", inner, flags=re.I)
    inner = re.sub(r"(href|xlink:href)\s*=\s*(\"[^\"]*\"|'[^']*')", "", inner, flags=re.I)
    return inner[:6000]


def default_art(i: int) -> str:
    return (f'<circle cx="320" cy="180" r="130" fill="none" stroke="#8ea2d9" stroke-width="10" opacity=".5"/>'
            f'<circle cx="320" cy="180" r="84" fill="none" stroke="#ffb703" stroke-width="14"/>'
            f'<circle cx="320" cy="180" r="30" fill="#ffb703"/>')


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_caption(text: str, highlight: list[str], cid: str) -> tuple[str, list[str]]:
    marked = []
    for m in re.finditer(r"\S+", text):
        w = m.group(0)
        hl = any(w.strip(".,!?;:\"'()").lower() in h.lower().split() or w.lower() in h.lower() for h in highlight)
        marked.append((w, hl))
    spans = [f'<span class="w{" hl" if hl else ""}" id="{cid}w{k}">{esc(w)}</span>' for k, (w, hl) in enumerate(marked)]
    return " ".join(spans), [w for w, _ in marked]


BRAND_FILE = Path(__file__).resolve().parent / "brand.json"


def load_brand(args) -> dict:
    """brand.json: {"channel": "Tên kênh", "logo": "đường/dẫn/logo.png"}; --channel/--logo ghi đè."""
    b = {"channel": "", "logo": ""}
    if BRAND_FILE.exists():
        b.update(json.loads(BRAND_FILE.read_text(encoding="utf-8")))
    cat = T.get(getattr(args, "category", None))
    if cat:  # chủ đề chính có tên kênh/logo riêng thì dùng của chủ đề
        if cat.get("channel"):
            b["channel"] = cat["channel"]
        if cat.get("logo"):
            b["logo"] = cat["logo"]
        b["accent"], b["ground"] = cat.get("accent", ""), cat.get("ground", "")  # bảng màu riêng của kênh (compose.recolor)
    if getattr(args, "channel", None):
        b["channel"] = args.channel
    if getattr(args, "logo", None):
        b["logo"] = args.logo
    if b["logo"] and not Path(b["logo"]).exists():
        log(f"Không thấy logo {b['logo']}, dùng chữ cái đầu tên kênh")
        b["logo"] = ""
    return b


def fit_clip(src: Path, dst: Path, need: float) -> None:
    """Clip Flow 8s -> đúng thời lượng cảnh: chậm lại tối đa 1,3 lần, thiếu nữa thì giữ khung cuối; bỏ tiếng."""
    d = ffprobe_duration(src)
    k = min(1.3, max(1.0, need / d))
    pad = max(0.0, need - d * k)
    vf = f"setpts={k:.4f}*PTS" + (f",tpad=stop_mode=clone:stop_duration={pad:.2f}" if pad > 0 else "") + ",fps=30,format=yuv420p"
    r = run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", vf, "-t", f"{need:.3f}", "-an", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "18", str(dst)], timeout=600)
    if r.returncode or not dst.exists():
        shutil.copy(src, dst)


def stage_compose(job: Path, args) -> None:
    script = json.loads((job / "script.json").read_text(encoding="utf-8"))
    timing = json.loads((job / "timing.json").read_text(encoding="utf-8"))
    proj = job / "project"
    if proj.exists():  # Windows/Docker đôi khi giữ thư mục gốc: xóa nội dung, bỏ qua lỗi
        shutil.rmtree(proj, ignore_errors=True)
    shutil.copytree(SKELETON, proj, dirs_exist_ok=True)
    (proj / "assets" / "flow").mkdir(parents=True, exist_ok=True)
    shutil.copy(master_audio(job, args), proj / "assets" / "narration.mp3")
    import compose as C

    tms = timing["scenes"]
    for f in (job / "flow").glob("scene-*.mp4") if (job / "flow").exists() else []:
        i = int(re.search(r"\d+", f.stem).group()) - 1
        if i >= len(tms):
            continue
        end = timing["total"] if i == len(tms) - 1 else min(timing["total"], tms[i + 1]["start"] + C.XFADE)
        fit_clip(f, proj / "assets" / "flow" / f.name, end - tms[i]["start"] + 0.1)
    (proj / "assets" / "img").mkdir(parents=True, exist_ok=True)
    for f in (job / "img").glob("scene-*.*") if (job / "img").exists() else []:
        shutil.copy(f, proj / "assets" / "img" / f.name)

    flow_list = []
    brand = load_brand(args)
    if brand["channel"] or brand["logo"]:
        # Logo kênh ở góc dưới-phải (đúng chỗ dấu ✦ của Flow). Nền tròn đặc để logo PNG trong suốt vẫn rõ.
        if brand["logo"]:
            src = Path(brand["logo"])
            (proj / "assets" / "brand").mkdir(parents=True, exist_ok=True)
            shutil.copy(src, proj / "assets" / "brand" / f"logo{src.suffix.lower()}")
            inner = f'<img src="assets/brand/logo{src.suffix.lower()}" alt="" />'
        else:
            inner = esc(brand["channel"].strip()[0].upper())
        brand["html"] = (f'<div id="brand" class="clip{"" if brand["logo"] else " mono"}" data-start="0" '
                         f'data-duration="__TOTAL__" data-track-index="6" data-layout-allow-safe-zone="true">{inner}</div>')

    def media_of(i):
        flow_file = proj / "assets" / "flow" / f"scene-{i + 1}.mp4"
        img_file = next((q for e in (".png", ".jpg", ".jpeg", ".webp")
                         if (q := proj / "assets" / "img" / f"scene-{i + 1}{e}").exists()), None)
        return flow_file, img_file

    cut3d = cutaway.active(args)
    middle = set(range(len(script["scenes"]))) if cut3d else hybrid_middle(args, script)
    if cut3d:
        cutaway.make_scenes(job, proj, script, timing, C.XFADE, log=log, progress=lambda f, d: progress.step(job, f, d))
    elif not getattr(args, "no_code3d", False) and not getattr(args, "no_motion", False):
        # cảnh thiếu hình mà sơ đồ/biểu đồ hoạt họa vẽ bằng code (explainer.py) rõ hơn thẻ chữ; lỗi thì để motion.py lo
        try:
            import explainer
            explainer.make_scenes(job, proj, script, timing, lambda i: media_of(i)[0].exists() or media_of(i)[1] is not None,
                                  C.XFADE, log=log, progress=lambda f, d: progress.step(job, f, d),
                                  style=getattr(args, "code_style", None) or "auto",
                                  style2=getattr(args, "code_style2", None) or "none",
                                  accent=(T.get(getattr(args, "category", None) or T.job_category(job)) or {}).get("accent") or "",
                                  force=middle, paper=bool(middle))
        except Exception as e:  # noqa: BLE001
            log(f"Cảnh code lỗi ({str(e)[:150]}), dùng đồ họa chuyển động")

    if not getattr(args, "no_motion", False):
        # cảnh không có ảnh/clip (Flow hết lượt, --no-flow...): đồ họa chuyển động thay hình tròn mặc định
        import motion
        try:
            motion.plan(job, script, lambda i: media_of(i)[0].exists() or media_of(i)[1] is not None, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"Đồ họa chuyển động lỗi ({str(e)[:150]}), dùng hình vẽ")

    overlay = not getattr(args, "no_overlay", False) and not getattr(args, "no_motion", False) and not middle
    if overlay:  # vài cảnh nhiều thông tin: đồ họa đè lên chính ảnh của cảnh
        import motion
        try:
            motion.plan_overlay(job, script, lambda i: media_of(i)[1] is not None and not media_of(i)[0].exists(), log=log)
        except Exception as e:  # noqa: BLE001
            log(f"Đồ họa đè lên ảnh lỗi ({str(e)[:150]}), giữ nguyên ảnh")

    def backdrop(i):
        """Ảnh nền cho đồ họa: của chính cảnh, không có thì cảnh gần nhất."""
        for j in sorted(range(len(timing["scenes"])), key=lambda j: (abs(j - i), j)):
            img = media_of(j)[1]
            if img:
                return f"assets/img/{img.name}"
        return ""

    def art_for(i, sc):
        tm = timing["scenes"][i]
        if sc.get("card") and not (i in middle and media_of(i)[0].exists()):
            return "card", backdrop(i) if overlay or middle else "", ""
        flow_file, img_file = media_of(i)
        if overlay and motion.worth(sc.get("ov")) and img_file and not flow_file.exists():
            return "card", f"assets/img/{img_file.name}", ""
        if sc.get("image_prompt") and not img_file and not flow_file.exists():
            flow_list.append(f"- Cảnh {i + 1} -> ảnh `img/scene-{i + 1}.png` (9:16): {script.get('style', '')} {sc['image_prompt']}".strip())
        if sc.get("flow_prompt") and not flow_file.exists():
            flow_list.append(f"- Cảnh {i + 1} -> lưu thành `scene-{i + 1}.mp4` (9:16, ~{tm['dur']:.0f}s): {sc['flow_prompt']}")
        if flow_file.exists():
            code = (job / "code3d" / flow_file.name).exists() and not (job / "flow" / flow_file.name).exists()
            return "code" if code else "video", f"assets/flow/scene-{i + 1}.mp4", ""
        if img_file:
            return "img", f"assets/img/{img_file.name}", ""
        if sc.get("mg") and not getattr(args, "no_motion", False):
            return "card", "", ""
        return "svg", "", sanitize_svg(sc["svg"]) if sc.get("svg") else default_art(i)

    index = C.build(job, proj, script, timing, args, brand, art_for, log, clean=cut3d)
    (proj / "index.html").write_text(index, encoding="utf-8")
    if flow_list:
        (job / "flow-prompts.md").write_text(
            "# Clip cần dựng bằng Google Flow (tùy chọn, tốn credit)\n"
            "Tạo clip trong Flow, tải về, đặt vào `flow/` của job rồi chạy lại `--from-stage compose`.\n\n"
            + "\n".join(flow_list) + "\n", encoding="utf-8")
        log(f"Có {len(flow_list)} cảnh gợi ý dùng Flow -> flow-prompts.md (không bắt buộc)")
    log("Đã dựng project HyperFrames")


# ---------------------------------------------------------------- stage 4/5: check + render
def hf(args_list: list[str], cwd: Path, timeout: int = 900) -> subprocess.CompletedProcess:
    return run(["npx", "--yes", f"hyperframes@{HF_VERSION}"] + args_list, cwd=cwd, timeout=timeout)


def hf_render(args_list: list[str], cwd: Path, job: Path, lo: float = 0.0, hi: float = 1.0,
              timeout: int = 1800, label: str = "") -> subprocess.CompletedProcess:
    """Như hf() nhưng đọc dòng ra theo thời gian thực để báo % render (progress.json); % tính từ chữ "NN%" hoặc
    "frame x/y" trong đầu ra của HyperFrames, nằm trong khoảng lo..hi của bước render."""
    import threading

    exe = shutil.which("npx") or "npx"
    p = subprocess.Popen([exe, "--yes", f"hyperframes@{HF_VERSION}"] + args_list, cwd=cwd, env=ENV, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    lines: list[str] = []
    t0, last = time.time(), 0.0

    def watchdog() -> None:
        while p.poll() is None:
            if time.time() - t0 > timeout:
                p.kill()
                return
            time.sleep(5)

    threading.Thread(target=watchdog, daemon=True).start()
    for ln in p.stdout:  # type: ignore[union-attr]
        lines.append(ln)
        f = None
        m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", ln)
        if m:
            f = min(float(m.group(1)), 100.0) / 100
        else:
            m2 = re.search(r"frame\s*(\d+)\s*/\s*(\d+)", ln, re.I)
            if m2 and int(m2.group(2)):
                f = int(m2.group(1)) / int(m2.group(2))
        if f is not None and time.time() - last > 1:
            last = time.time()
            progress.step(job, lo + (hi - lo) * f, f"{label}{int(f * 100)}%".strip())
    p.wait()
    return subprocess.CompletedProcess(p.args, p.returncode, "".join(lines), "")


def stage_check(job: Path, args) -> None:
    r = hf(["check"], job / "project", timeout=1200)
    out = r.stdout + r.stderr
    (job / "check.log").write_text(out, encoding="utf-8")
    if "Check passed" not in out:
        errs = [l for l in out.splitlines() if "✗" in l]
        log("check CHƯA đạt:\n  " + "\n  ".join(errs[:6]) + "\n  (chi tiết: check.log)")
        if args.strict:
            raise SystemExit(1)
    else:
        warns = len([l for l in out.splitlines() if "⚠" in l and "timeline_track_too_dense" not in l])
        log(f"check đạt ({warns} cảnh báo)")


CHUNK_S = 150  # video dài render từng đoạn 2,5 phút: nhiều luồng nhưng ổ tạm chỉ chứa khung hình của một đoạn


def render_workers(args) -> str:
    """Số luồng render: --workers, không thì ops.json render_workers (mặc định 4). Đo trên máy này: 4 luồng nhanh
    ~1,6 lần so với 'auto' (Docker 7 GB RAM nên HyperFrames tự chọn rất ít luồng)."""
    if args.workers and args.workers != "auto":
        return str(args.workers)
    try:
        import ops

        return str(ops.load_cfg().get("render_workers", 4))
    except Exception:  # noqa: BLE001
        return "4"


def render_chunks(job: Path, proj: Path, base: list[str], total: float) -> None:
    """Render từng đoạn rồi ghép hình (không mã hóa lại) + gắn nguyên bản âm thanh chủ (assets/narration.mp3)."""
    out = proj / "out"
    parts, t, i = [], 0.0, 0
    n = int(total // CHUNK_S) + (1 if total % CHUNK_S > 0.05 else 0)
    while t < total - 0.05:
        e = min(total, t + CHUNK_S)
        part = out / f"part-{i:02d}.mp4"
        part.unlink(missing_ok=True)
        log(f"  đoạn {i + 1}/{n}: {t:.0f}s-{e:.0f}s")
        progress.step(job, i / n, f"đoạn {i + 1}/{n}")
        r = hf_render(["render"] + base + ["--start", f"{t:g}", "--end", f"{e:g}", "--output", f"out/{part.name}"], proj,
                      job, i / n, (i + 1) / n, timeout=3 * 3600, label=f"đoạn {i + 1}/{n} ")
        if not part.exists():
            (job / "render.log").write_text(r.stdout + r.stderr, encoding="utf-8")
            raise SystemExit(f"Render đoạn {i + 1} lỗi, xem render.log")
        parts.append(part)
        t, i = e, i + 1
    lst = out / "parts.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    r = run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-i",
             str(proj / "assets" / "narration.mp3"), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
             "-b:a", "192k", "-af", "apad", "-shortest", "-movflags", "+faststart", str(out / "final.mp4")], timeout=1800)
    if r.returncode != 0:
        raise SystemExit(f"Ghép các đoạn render lỗi: {r.stderr[:300]}")
    for p in parts + [lst]:
        p.unlink(missing_ok=True)


def docker_sees(proj: Path) -> bool:
    """Docker Desktop có thấy đúng thư mục project không. Ổ USB cắm SAU khi Docker khởi động thì máy ảo chỉ thấy
    thư mục rỗng: render báo "No index.html file found"."""
    try:
        p = proj.resolve()
        # gắn gốc ổ đĩa (không gắn thẳng thư mục video: tránh Docker giữ khóa thư mục đó)
        rel = "/".join(p.relative_to(p.anchor).parts)
        r = subprocess.run(["docker", "run", "--rm", "--entrypoint", "test", "-v", f"{p.anchor}:/d:ro",
                            f"hyperframes-renderer:{HF_VERSION}", "-f", f"/d/{rel}/index.html"],
                           capture_output=True, text=True, timeout=120)
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return True  # không kiểm được thì cứ render như cũ


STAGE_DIR = ROOT / ".render-stage"  # ổ của mã nguồn (Docker luôn thấy), xóa sau mỗi lần render


def render_fast(job: Path, proj: Path, args) -> bool:
    """3D cắt lớp: ghép cảnh bằng ffmpeg + NVENC (ffrender.py), vài phút thay vì hơn nửa tiếng. Lỗi thì render như cũ."""
    if not cutaway.active(args):
        return False
    import ffrender

    n = len(json.loads((job / "timing.json").read_text(encoding="utf-8"))["scenes"])
    if not ffrender.usable(proj, n):
        return False
    log("Render bằng ffmpeg...")
    try:
        final = ffrender.render(job, proj, proj / "out" / "final.mp4", log=log, progress=lambda f, d: progress.step(job, f, d))
    except Exception as e:  # noqa: BLE001
        log(f"  render nhanh lỗi ({str(e)[:250]}), chuyển sang HyperFrames")
        return False
    dest = job / f"{job.name}.mp4"
    shutil.copy(final, dest)
    (job / "render.json").write_text(json.dumps({"mode": "final", "at": datetime.now().isoformat(timespec="seconds")}),
                                     encoding="utf-8")
    log(f"MP4: {dest} ({dest.stat().st_size / 1024:.0f} KB, {ffprobe_duration(dest):.1f}s)")
    return True


def stage_render(job: Path, args) -> None:
    proj = job / "project"
    (proj / "out").mkdir(exist_ok=True)
    if render_fast(job, proj, args):
        return
    mode = [] if args.no_docker else ["--docker"]
    log("Render" + (" bằng Docker..." if mode else " local..."))
    work = proj
    if mode and not docker_sees(proj):
        log("Docker không thấy thư mục dữ liệu (ổ ngoài cắm sau khi Docker Desktop chạy?): dựng tạm trong "
            f"{STAGE_DIR.name}/ rồi chép kết quả về. Khởi động lại Docker Desktop để render thẳng trên ổ ngoài.")
        work = STAGE_DIR / job.name
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(proj, work, ignore=shutil.ignore_patterns("out"))
        (work / "out").mkdir(exist_ok=True)
    try:
        _render(job, proj, work, mode, args)
    finally:
        if work != proj:
            shutil.rmtree(work, ignore_errors=True)


def _render(job: Path, proj: Path, work: Path, mode: list, args) -> None:
    long = json.loads((job / "script.json").read_text(encoding="utf-8")).get("format") == "long"
    preview = bool(getattr(args, "preview", False)) and not getattr(args, "final", False)
    extra = ["--fps", "30", "--crf", "20"] if long else []
    if preview:  # bản xem nhanh để duyệt: 12 hình/giây, chất lượng nháp (~2-2.5 lần nhanh hơn); bản cuối render khi duyệt
        extra = ["--fps", "12", "--quality", "draft"]
        log("Bản xem nhanh (12 hình/giây) để duyệt; bấm Duyệt sẽ render bản cuối 1080p 30 hình/giây rồi mới tải lên")
    workers = render_workers(args)
    extra += ["--workers", workers]
    final = work / "out" / "final.mp4"
    final.unlink(missing_ok=True)
    total = json.loads((job / "timing.json").read_text(encoding="utf-8")).get("total", 0) \
        if (job / "timing.json").exists() else 0
    if workers != "auto" and total > CHUNK_S * 1.3:
        render_chunks(job, work, mode + extra, total)
    else:
        r = hf_render(["render"] + mode + extra + ["--output", "out/final.mp4"], work, job,
                      timeout=4 * 3600 if long else 1800)
        if not final.exists():
            (job / "render.log").write_text(r.stdout + r.stderr, encoding="utf-8")
            raise SystemExit("Render lỗi, xem render.log")
    if work != proj:
        shutil.copy(final, proj / "out" / "final.mp4")
        final = proj / "out" / "final.mp4"
    dest = job / f"{job.name}.mp4"
    shutil.copy(final, dest)
    (job / "render.json").write_text(json.dumps({"mode": "preview" if preview else "final",
                                                 "at": datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")
    log(f"MP4: {dest} ({dest.stat().st_size / 1024:.0f} KB, {ffprobe_duration(dest):.1f}s)")


THUMB_HTML = """<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@800;900&display=swap" rel="stylesheet">
<style>*{margin:0;padding:0;box-sizing:border-box} body{width:1280px;height:720px;overflow:hidden;font-family:'Be Vietnam Pro',Arial}
.bg{position:absolute;inset:0;width:1280px;height:720px;object-fit:cover}
.sh{position:absolute;inset:0;background:linear-gradient(90deg,rgba(6,10,24,.92) 0%,rgba(6,10,24,.75) 38%,rgba(6,10,24,0) 66%)}
.t{position:absolute;left:56px;top:50%;transform:translateY(-50%);width:640px;color:#fff;font-weight:900;font-size:__FS__px;
line-height:1.04;text-transform:uppercase;text-shadow:0 6px 24px rgba(0,0,0,.6)}
.t b{color:#ffc53d} .bar{display:block;width:120px;height:12px;border-radius:6px;background:#ffc53d;margin-top:26px}
.lg{position:absolute;left:1096px;top:533px;width:128px;height:128px;border-radius:50%;overflow:hidden;
border:4px solid rgba(255,255,255,.9);background:#fff} .lg img{width:100%;height:100%;object-fit:cover}
/* kiểu B: chữ bên phải, ảnh lật để nhân vật sang trái */
.right .bg{transform:scaleX(-1)} .right .sh{background:linear-gradient(270deg,rgba(6,10,24,.92) 0%,rgba(6,10,24,.75) 38%,rgba(6,10,24,0) 66%)}
.right .t{left:auto;right:56px;text-align:right} .right .bar{margin-left:auto}
.right .lg{left:56px}
/* kiểu C: dải chữ lớn ở đáy, ảnh rõ phía trên */
.band .sh{background:linear-gradient(0deg,rgba(6,10,24,.95) 0%,rgba(6,10,24,.8) 30%,rgba(6,10,24,0) 58%)}
.band .t{top:auto;bottom:44px;transform:none;width:1000px;left:56px;line-height:1.22} .band .bar{display:none}
.band .t b{background:#ffc53d;color:#111;padding:0 14px;border-radius:10px;text-shadow:none}
</style></head><body class="__LAYOUT__"><img class="bg" src="__BG__"><div class="sh"></div><div class="t">__TXT__<span class="bar"></span></div>__LOGO__</body></html>"""

THUMB_PROMPT = """Video YouTube "{title}". Chữ thumbnail hiện tại: "{text}".
Cảnh có ảnh (số: nội dung ảnh): {scenes}
Đề xuất 3 thumbnail KHÁC NHAU để thử nghiệm (YouTube Test & Compare): mỗi cái 2-5 từ {lang_name}, khác góc (lợi ích rõ /
câu hỏi đúng nỗi lo / con số hoặc kết quả cụ thể có trong video), không giật tít, không hù dọa; chọn số cảnh có ảnh hợp
nhất (ưu tiên cận cảnh nhân vật, cảm xúc rõ). Cái 1 giữ gần chữ hiện tại.
Chỉ trả JSON: {{"thumbs": [{{"text": "...", "scene": 3}}]}}"""


def render_thumb(bg: Path, text: str, layout: str, brand: dict, out: Path, browser) -> None:
    words = text.strip().split()
    half = max(1, len(words) // 2)
    txt = (esc(" ".join(words[:half])) + "<br><b>" + esc(" ".join(words[half:])) + "</b>") if len(words) > 1 else esc(words[0])
    n = len(" ".join(words))
    fs = 92 if n <= 22 else 76 if n <= 34 else 62
    if layout == "band":
        fs = min(fs + 8, 100)
    logo = f'<div class="lg"><img src="{Path(brand["logo"]).resolve().as_uri()}"></div>' if brand.get("logo") else ""
    html = (THUMB_HTML.replace("__BG__", bg.resolve().as_uri()).replace("__TXT__", txt).replace("__FS__", str(fs))
            .replace("__LOGO__", logo).replace("__LAYOUT__", layout))
    page_file = out.with_suffix(".html")
    page_file.write_text(html, encoding="utf-8")
    pg = browser.new_page(viewport={"width": 1280, "height": 720})
    pg.goto(page_file.resolve().as_uri())
    pg.wait_for_timeout(1500)
    pg.screenshot(path=str(out), type="jpeg", quality=90)
    pg.close()
    page_file.unlink(missing_ok=True)


def stage_thumb(job: Path, args) -> None:
    """3 thumbnail 1280x720 khác chữ/ảnh/bố cục cho video dài (thử bằng Test & Compare trong YouTube Studio)."""
    s = json.loads((job / "script.json").read_text(encoding="utf-8"))
    if s.get("format") != "long":
        log("Shorts: không cần thumbnail riêng")
        return
    imgs = {int(re.search(r"\d+", p.stem).group()): p for p in sorted((job / "img").glob("scene-*.jpg"))} \
        if (job / "img").exists() else {}
    lf = job / "thumbs" / "list.json"
    if lf.exists() and any(t.get("custom") for t in json.loads(lf.read_text(encoding="utf-8"))):
        log("Đã có thumbnail riêng (tab Duyệt -> Tạo thumbnail riêng), giữ nguyên")
        return
    first = job / "img" / "thumb.jpg"
    bg0 = first if first.exists() else (next(iter(imgs.values()), None))
    if not bg0:
        log("Chưa có ảnh nền cho thumbnail, bỏ qua")
        return
    text0 = (s.get("thumbnail_text") or s["title"]).strip()
    plan = [{"text": text0, "bg": bg0}]
    tf = job / "thumbs.json"
    if tf.exists():
        plan = [{"text": t["text"], "bg": job / t["bg"]} for t in json.loads(tf.read_text(encoding="utf-8"))]
    elif imgs and not getattr(args, "no_review", False):
        from analyzer import ask_claude

        rows = "; ".join(f"{k}: {s['scenes'][k - 1].get('image_prompt', '')[:90]}" for k in list(imgs)[:40]
                         if k - 1 < len(s["scenes"]))
        try:
            res = ask_claude(task="thumb", prompt=THUMB_PROMPT.format(title=s.get("title", ""), text=text0, scenes=rows,
                                                 lang_name=__import__("i18n").LANG_NAME.get(s.get("lang", "vi"), "tiếng Việt")),
                             timeout=300)
            for k, t in enumerate(res.get("thumbs", [])[:3]):
                bg = imgs.get(int(t.get("scene") or 0)) or bg0
                plan.append({"text": str(t.get("text") or text0).strip()[:40], "bg": bg0 if k == 0 else bg})
            plan = plan[1:] if len(plan) > 1 else plan  # gợi ý của Claude thay bản mặc định
        except Exception as e:  # noqa: BLE001
            log(f"  chỉ làm 1 thumbnail ({str(e)[:100]})")
    layouts = ["", "right", "band"]
    brand = load_brand(args)
    (job / "thumbs").mkdir(exist_ok=True)
    from playwright.sync_api import sync_playwright

    outs = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True)
        for k, t in enumerate(plan[:3]):
            out = job / "thumbs" / f"thumb-{k + 1}.jpg"
            render_thumb(t["bg"], t["text"], layouts[k], brand, out, b)
            outs.append({"file": f"thumbs/{out.name}", "text": t["text"], "bg": str(Path(t["bg"]).relative_to(job))})
        b.close()
    tf.write_text(json.dumps([{"text": o["text"], "bg": o["bg"]} for o in outs], ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.copy(job / outs[0]["file"], job / "thumbnail.jpg")
    (job / "thumbs" / "list.json").write_text(json.dumps(outs, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Thumbnail: {len(outs)} kiểu -> thumbs/ (thumb-1 làm mặc định; thử cả 3 bằng Test & Compare trong YouTube Studio)")


def chapters(script: dict, timing: dict) -> list[str]:
    """Mốc chương cho mô tả YouTube: bắt đầu 00:00, >= 3 chương, mỗi chương >= 10s."""
    marks = []
    for sc, tm in zip(script["scenes"], timing["scenes"]):
        if sc.get("chapter"):
            t = 0 if not marks else int(tm["start"])
            if marks and t - marks[-1][0] < 10:
                continue
            # lời nhắc ghi mẫu tên chương tiếng Việt, đôi khi Claude chép nguyên vào video tiếng Anh
            name = {"Mở đầu": "Intro", "Tóm tắt": "Recap"}.get(sc["chapter"], sc["chapter"]) if script.get("lang") == "en" else sc["chapter"]
            marks.append((t, name))
    if len(marks) < 3:
        return []
    return [f"{t // 60:02d}:{t % 60:02d} {name}" for t, name in marks]


def stage_frames(job: Path, args) -> None:
    """Soát khung hình của MP4 (chữ đè, khung trống, hình lỗi) -> frames.md vào checklist duyệt (gate.py)."""
    if getattr(args, "no_qa", False):
        log("Bỏ qua soát khung hình (--no-qa)")
        return
    import gate

    try:
        gate.run(job, log=log)
    except Exception as e:  # noqa: BLE001  (soát hình lỗi không được làm hỏng video đã dựng)
        log(f"  không soát được khung hình: {str(e)[:200]}")


def stage_kit(job: Path, args) -> None:
    """Bộ kiếm tiền: link affiliate của bạn, bình luận ghim, bài cộng đồng, PDF quà tặng (xem monetize.py)."""
    if getattr(args, "no_kit", False):
        log("Bỏ qua bộ kiếm tiền (--no-kit)")
        return
    import monetize
    from analyzer import ask_claude

    monetize.build_kit(job, T.get(args.category), log=log, ask_claude=ask_claude)


def stage_seo(job: Path, args) -> None:
    """SEO: từ khóa từ gợi ý tìm kiếm YouTube + đối thủ, tiêu đề/mô tả/tags/hashtag/danh sách phát (xem seo.py)."""
    if getattr(args, "no_seo", False):
        log("Bỏ qua SEO (--no-seo)")
        return
    import seo
    from analyzer import ask_claude
    from analytics import insights_text

    cat = T.get(args.category)
    seo.optimize(job, cat, log=log, ask_claude=ask_claude, lessons=insights_text(cat["id"], 1200) if cat else "")


def stage_sources(job: Path, args) -> None:
    """Kiểm chứng nguồn: link trang chính thức thật vào mô tả, khẳng định chưa rõ vào checklist duyệt (sources.py)."""
    if getattr(args, "no_sources", False) or getattr(args, "no_review", False):
        log("Bỏ qua kiểm chứng nguồn")
        return
    import sources

    sources.verify(job, T.get(args.category), log=log)


def parent_of(job: Path) -> tuple[str | None, str | None]:
    """(url, tiêu đề) video dài gốc nếu job là Short cắt từ nó và video gốc đã đăng."""
    f = job / "job.json"
    par = json.loads(f.read_text(encoding="utf-8")).get("parent") if f.exists() else None
    pm = JOBS / (par or "") / "meta.json"
    if not par or not pm.exists():
        return None, None
    m = json.loads(pm.read_text(encoding="utf-8"))
    return m.get("youtube", {}).get("url"), m.get("title")


def stage_meta(job: Path, args) -> None:
    s = json.loads((job / "script.json").read_text(encoding="utf-8"))
    used_flow = any((job / d).exists() and any((job / d).iterdir()) for d in ("img", "flow"))
    from i18n import t as tr

    lg = s.get("lang", "vi")
    parts = tr(lg, "parts") + (tr(lg, "parts_flow") if used_flow else "")
    desc = s["description"].strip()
    tm = json.loads((job / "timing.json").read_text(encoding="utf-8")) if (job / "timing.json").exists() else None
    ch = chapters(s, tm) if tm and s.get("format") == "long" else []
    if ch:
        desc += "\n\n" + tr(lg, "chapters") + "\n" + "\n".join(ch)
    rev = s.get("review") or {}
    srcs, seen = [], set()
    for x in (rev.get("sources") or []) + (s.get("sources") or []):
        key = re.sub(r"[\W_]+", "", slugify(str(x)))[:40]  # bỏ trùng dù khác dấu gạch/khoảng trắng
        if key and key not in seen:
            seen.add(key)
            srcs.append(str(x).strip())
    srcs = srcs[:6]
    import sources as SRC

    linked = SRC.description_block(job)
    if linked:  # link trang chính thức đã kiểm chứng
        desc += "\n\n" + linked
    elif srcs:
        desc += "\n\n" + tr(lg, "refs") + "; ".join(srcs) + "."
    must = __import__("groups").disclaimer(T.get(args.category), lg)  # câu nhắc bắt buộc của nhóm nội dung
    if rev.get("disclaimer"):
        desc += "\n\n" + rev["disclaimer"]
    if must and must not in desc:
        desc += "\n\n" + must
    kit = json.loads((job / "kit.json").read_text(encoding="utf-8")) if (job / "kit.json").exists() else {}
    sj = json.loads((job / "seo.json").read_text(encoding="utf-8")) if (job / "seo.json").exists() else {}
    old0 = json.loads((job / "meta.json").read_text(encoding="utf-8")) if (job / "meta.json").exists() else {}
    if sj.get("description_intro"):  # 2 dòng đầu mô tả (hiện ở kết quả tìm kiếm) có từ khóa chính
        desc = sj["description_intro"] + "\n\n" + desc
    pinfo = plan_info(job)
    if pinfo.get("series"):
        desc += ("\n\n" + tr(lg, "series", name=pinfo["series"], ep=pinfo.get("episode") or 1)
                 + (tr(lg, "next_ep", t=pinfo["next_topic"]) if pinfo.get("next_topic") else ""))
    import monetize

    purl, ptitle = parent_of(job)
    extra = monetize.description_extras(job, kit, purl, ptitle)
    if extra:
        desc += "\n\n" + extra
    titles = sj.get("titles") or []
    pick = old0.get("seo_title_choice")  # tiêu đề người duyệt đã chọn/sửa thì giữ
    meta = {
        "title": (pick or (titles[0] if titles else s["title"]))[:100],
        "description": desc + "\n\n" + tr(lg, "ai_note", parts=parts),
        "ai_disclosure": ("Khi đăng: YouTube bật 'Altered or synthetic content'; TikTok bật nhãn 'AI-generated content'."
                          if used_flow else ""),
        "hashtags": (lambda hs: [h for i, h in enumerate(hs)  # hashtag ngắn, dễ đọc (3 cái đầu hiện trên tiêu đề)
                                 if len(h) <= 25 and h.lower() not in [x.lower() for x in hs[:i]]][:5])(
            (sj.get("hashtags") or []) + list(s["hashtags"])),
        "tags": sj.get("tags") or [],
        "playlist": sj.get("playlist") or "",
        "status": "CHỜ DUYỆT - chưa đăng",
        "video": f"{job.name}.mp4",
        "format": s.get("format", "short"),
    }
    if (job / "thumbnail.jpg").exists():
        meta["thumbnail"] = "thumbnail.jpg"
    if (job / "thumbs" / "list.json").exists():
        meta["thumbnails"] = json.loads((job / "thumbs" / "list.json").read_text(encoding="utf-8"))
    for k in ("pinned_comment", "community_post", "poll"):
        if kit.get(k):
            meta[k] = kit[k]
    if kit.get("pdf"):
        meta["handout_pdf"] = kit["pdf"]
    if kit.get("affiliate"):
        meta["affiliate_links"] = kit["affiliate"]
        pin = [a for a in kit["affiliate"] if (a.get("short") or {}).get("pinned_comment")][:2]
        if pin and meta.get("pinned_comment"):  # link riêng cho bình luận ghim: đo được vị trí nào hiệu quả
            meta["pinned_comment"] += ("\n\n" + "\n".join(f"🛒 {a['name']}: {a['short']['pinned_comment']}" for a in pin)
                                       + "\n" + tr(lg, "disclosure"))
    if (job / "subtitles.srt").exists():
        meta["subtitles"] = "subtitles.srt"
    if s.get("products"):
        meta["affiliate_ideas"] = s["products"]
    if rev:
        meta["review"] = {"verdict": rev.get("verdict"), "score": rev.get("score"), "file": "review.md"}
    old = json.loads((job / "meta.json").read_text(encoding="utf-8")) if (job / "meta.json").exists() else {}
    if old.get("youtube"):  # đã đăng: không làm mất link/trạng thái
        meta["youtube"], meta["status"] = old["youtube"], old.get("status", meta["status"])
    if (job / "qa.json").exists():
        q = json.loads((job / "qa.json").read_text(encoding="utf-8"))
        meta["qa"] = {"summary": q.get("summary", ""), "file": "qa.md"}
    if old.get("seo_title_choice"):
        meta["seo_title_choice"] = old["seo_title_choice"]
    if sj:
        import seo

        meta["seo"] = {"keyword": sj.get("primary_keyword"), "titles": titles,
                       "score": seo.audit(meta, job)["score"]}
    if old.get("approval"):  # dựng lại sau khi sửa: về "chờ duyệt", giữ lịch sử ghi chú
        meta["approval"] = {"status": "pending", "history": old["approval"].get("history", [])}
    cat = T.get(T.job_category(job))
    if cat:
        meta["category"] = {"id": cat["id"], "name": cat["name"]}
    (job / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log("Metadata -> meta.json (chưa đăng; hãy xem video và duyệt thủ công)")


def stage_publish(job: Path, args) -> None:
    """Tùy chọn: đăng YouTube (API chính thức). Mặc định riêng tư; lỗi đăng không làm hỏng video đã dựng."""
    if not args.upload:
        log("Không đăng (bật bằng --upload youtube)")
        return
    if "youtube" in args.upload:
        rj = job / "render.json"
        if rj.exists() and json.loads(rj.read_text(encoding="utf-8")).get("mode") == "preview":
            log("BỎ QUA ĐĂNG: đây là bản xem nhanh. Duyệt ở tab Duyệt để render bản cuối rồi tải lên.")
            return
        chk = job / "check.log"
        if chk.exists() and "✗" in chk.read_text(encoding="utf-8", errors="replace"):
            log("BỎ QUA ĐĂNG YOUTUBE: bước kiểm tra còn lỗi (xem check.log). Sửa rồi đăng lại từ Thư viện.")
            return
        import youtube_upload as Y

        try:
            Y.upload(job.name, args.privacy, args.publish_at, args.yt_category)
        except Y.NeedSetup as e:
            log(f"CHƯA ĐĂNG YOUTUBE: {e}")
        except SystemExit as e:
            log(f"ĐĂNG YOUTUBE LỖI: {e}")


def stage_ads(job: Path, args) -> None:
    """Độ thân thiện quảng cáo: tự sửa tiêu đề/mô tả/tags/thumbnail; lời đọc rủi ro cao -> sửa và dựng lại một lần."""
    if getattr(args, "no_ads", False):
        log("Bỏ qua kiểm tra quảng cáo (--no-ads)")
        return
    import adsafe

    again = os.environ.get("VIDAT_ADS_PASS") == "2" or getattr(args, "_ads_rerun", False)
    r = adsafe.check(job, autofix=True, scene_fix=not again, log=log)
    if r.get("scene_changed"):
        args._ads_rerun = True
        args._rerun_from = "tts"
        log("  lời đọc đã sửa theo chính sách quảng cáo -> đọc lại và dựng lại từ bước giọng đọc")


FUNCS = {"script": stage_script, "review": stage_review, "tts": stage_tts, "media": stage_media, "qa": stage_qa, "compose": stage_compose,
         "check": stage_check, "render": stage_render, "frames": stage_frames, "thumb": stage_thumb, "kit": stage_kit, "seo": stage_seo, "sources": stage_sources,
         "meta": stage_meta, "ads": stage_ads,
         "publish": stage_publish}


# Hai tiến trình (giao diện + hàng đợi qua đêm) không được dùng chung Chrome Flow hay render Docker cùng lúc.
LOCK_OF = {"media": "flow", "qa": "flow", "render": "render"}


class resource_lock:
    def __init__(self, name: str | None):
        self.f = JOBS / f".lock-{name}" if name else None

    def __enter__(self):
        if not self.f:
            return self
        waited = 0
        while True:
            try:
                fd = os.open(self.f, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    pid = int(self.f.read_text() or 0)
                except (OSError, ValueError):
                    pid = 0
                if not pid_alive(pid):
                    self.f.unlink(missing_ok=True)
                    continue
                if waited % 300 == 0:
                    log(f"  đợi tiến trình khác dùng xong {self.f.stem[6:]} (pid {pid})...")
                time.sleep(5)
                waited += 5

    def __exit__(self, *exc):
        if self.f:
            self.f.unlink(missing_ok=True)


def pid_alive(pid: int) -> bool:
    return progress.alive(pid)


# tùy chọn được nhớ theo job: chạy lại (sửa theo yêu cầu, hàng đợi, nút "chạy lại từ bước") không cần nhập lại
PERSIST = ["lang", "tts", "vieneu_voice", "piper_voice", "rate", "scenes", "format", "minutes", "visual", "flow_budget",
           "video_model", "no_review", "no_qa", "no_ads", "no_kit", "no_seo", "no_sources", "no_music", "no_sfx", "preview", "music_volume", "images", "no_flow", "flow", "max_credits",
           "style", "transition", "no_code3d", "code_style", "code_style2", "no_overlay", "hybrid"]


def remember_opts(job: Path, args, ap) -> None:
    """Giá trị không nhập trên dòng lệnh (= mặc định) lấy từ lần chạy trước của job; rồi lưu lại vào job.json."""
    f = job / "job.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    saved = d.get("opts", {})
    sp = job / "script.json"
    if not saved and sp.exists():  # job cũ chưa lưu tùy chọn: lấy định dạng từ kịch bản
        sc = json.loads(sp.read_text(encoding="utf-8"))
        saved = {k: v for k, v in (("format", sc.get("format")), ("visual", sc.get("visual")),
                                   ("lang", sc.get("lang"))) if v}
    for k in PERSIST:
        if k in saved and getattr(args, k) == ap.get_default(k):
            setattr(args, k, saved[k])
    # công tắc nguồn hình: video mới kế thừa từ kênh (topics.media_switches), job đã có tùy chọn giữ nguyên;
    # --use-flow / --code3d (từ app hoặc dòng lệnh) luôn thắng
    sw = T.media_switches(T.get(getattr(args, "category", None) or T.job_category(job)))
    if "no_flow" not in saved and not args.no_flow and not sw["flow"]:
        args.no_flow = True
    if "no_code3d" not in saved and not args.no_code3d and not sw["code3d"]:
        args.no_code3d = True
    if args.use_flow:
        args.no_flow = False
    if args.code3d:
        args.no_code3d = False
    if args.hybrid is None:
        args.hybrid = sw["hybrid"]
    if args.hybrid:  # ghép thì phải có cảnh code
        args.no_code3d = False
    if not args.code_style:  # phong cách cảnh code: chưa chọn thì theo kênh
        args.code_style = sw["code_style"]
    if not args.code_style2:
        args.code_style2 = sw["code_style2"]
    if args.format == "long" and args.rate == "+0%" and __import__("groups").senior(T.get(getattr(args, "category", None) or T.job_category(job))):
        args.rate = "-10%"  # chỉ kênh khán giả lớn tuổi đọc chậm hơn
    d["opts"] = {k: getattr(args, k) for k in PERSIST}
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def plan_info(job: Path) -> dict:
    f = job / "job.json"
    return (json.loads(f.read_text(encoding="utf-8")).get("plan") or {}) if f.exists() else {}


def save_plan_info(job: Path, args) -> None:
    """Thông tin từ lịch nội dung (series, tập, góc nhìn, khung giờ) lưu vào job.json để chạy lại vẫn giữ."""
    new = {k: v for k, v in (("series", args.series), ("episode", args.episode), ("next_topic", args.next_topic),
                             ("angle", args.angle), ("slot", args.planned_slot), ("item", args.plan_item)) if v}
    if not new:
        return
    f = job / "job.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    d["plan"] = {**(d.get("plan") or {}), **new}
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def plan_prompt(p: dict, lang: str) -> str:
    out = ""
    if p.get("angle"):
        out += f"\n\nGÓC NHÌN RIÊNG CỦA VIDEO NÀY (theo lịch nội dung): {p['angle']}"
    if p.get("series"):
        out += (f"\n\nVideo là TẬP {p.get('episode') or 1} của series \"{p['series']}\". Video phải tự đứng được (người xem "
                "chưa xem tập trước vẫn hiểu); tập > 1 chỉ nhắc tập trước bằng một câu ngắn nếu cần.")
        if p.get("next_topic"):
            out += (f" Câu CUỐI của cảnh cuối mời người xem xem tập sau về \"{p['next_topic']}\": một câu ngắn, tự nhiên "
                    "(vd \"Tập sau, mình sẽ cùng tìm hiểu ...\"), không ép, không hứa hẹn quá mức.")
    return out


def _set_waiting_claude(job: Path, stage: str | None, msg: str = "", reset_at: str = "") -> None:
    """job.json waiting_claude = video dừng vì hết lượt Claude ở bước `stage` (bền qua khi tắt máy); None = xóa."""
    d = _job_json(job)
    if stage is None:
        if d.pop("waiting_claude", None) is None:
            return
    else:
        old = d.get("waiting_claude") or {}
        d["waiting_claude"] = {"stage": stage, "msg": msg[:300], "reset_at": reset_at,
                               "since": old.get("since") or time.strftime("%Y-%m-%dT%H:%M:%S"),
                               "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (job / "job.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def mark_failed(job: Path, stage: str | None, err: BaseException | None) -> None:
    """job.json last_error = bước hỏng gần nhất (hàng đợi dùng để chạy lại đúng từ bước đó); None = chạy xong."""
    jf = job / "job.json"
    d = json.loads(jf.read_text(encoding="utf-8")) if jf.exists() else {}
    if stage:
        msg = str(err).strip().splitlines()[0][:300] if err and str(err).strip() else type(err).__name__
        d["last_error"] = {"stage": stage, "msg": msg, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    elif "last_error" in d:
        d.pop("last_error")
    else:
        return
    jf.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("topic", nargs="?", help="chủ đề video")
    ap.add_argument("--slug")
    ap.add_argument("--lang", choices=["vi", "en"], default="vi")
    ap.add_argument("--voice", help="giọng Edge TTS")
    ap.add_argument("--tts", choices=["vieneu", "auto", "edge", "piper"], default="vieneu",
                    help="vieneu: offline, ổn định (mặc định, tiếng Anh tự dùng auto); edge: chỉ Edge; "
                         "auto: Edge, lỗi thì cả video dùng giọng offline; piper: Piper offline")
    ap.add_argument("--vieneu-voice", default=VIENEU_DEFAULT, help="giọng VieNeu, ví dụ \"Thiện Minh\", \"Trúc Ly\"")
    ap.add_argument("--piper-voice", default=PIPER_DEFAULT, help="tên file giọng trong voices/ (không có .onnx)")
    ap.add_argument("--rate", default="+0%", help='tốc độ đọc, ví dụ "-10%%" (video dài mặc định -10%%)')
    ap.add_argument("--scenes", type=int, default=5, help="số cảnh (Shorts)")
    ap.add_argument("--format", choices=["short", "long"], default="short",
                    help="short: Shorts 9:16 ~30-45s; long: video dài 16:9 có chương, thumbnail")
    ap.add_argument("--minutes", type=float, default=8, help="độ dài mục tiêu cho video dài (phút)")
    ap.add_argument("--visual", choices=["image", "video"], default="image",
                    help="video dài: image = ảnh Flow + hiệu ứng (0 credit); video = chủ yếu clip Flow (tốn credit)")
    ap.add_argument("--flow-budget", type=int, default=300, help="tổng credit Flow tối đa cho cả video")
    ap.add_argument("--video-model", default="Veo 3.1 - Lite", help="model clip Flow (Veo 3.1 - Lite: 10 credit/8s)")
    ap.add_argument("--no-ads", action="store_true", help="bỏ qua kiểm tra độ thân thiện quảng cáo")
    ap.add_argument("--workers", default="auto", help="số luồng render; >1 nhanh hơn nhưng lưu tạm mọi khung hình (~2,3 GB mỗi phút 1080p) nên cần nhiều ổ trống")
    ap.add_argument("--no-review", action="store_true", help="bỏ bước biên tập/kiểm chứng bằng Claude")
    ap.add_argument("--no-sources", action="store_true", help="bỏ bước kiểm chứng nguồn (tìm link chính thức)")
    ap.add_argument("--no-seo", action="store_true", help="bỏ bước SEO (từ khóa, tiêu đề, tags)")
    ap.add_argument("--no-kit", action="store_true", help="bỏ bộ kiếm tiền (bình luận ghim, PDF, affiliate)")
    ap.add_argument("--parent", help="(nội bộ) slug video dài gốc khi đây là Short cắt từ nó")
    ap.add_argument("--no-qa", action="store_true", help="bỏ bước Claude kiểm tra ảnh/clip AI")
    ap.add_argument("--preview", action="store_true",
                    help="render bản xem nhanh (12 hình/giây) để duyệt; bản cuối render khi bấm Duyệt")
    ap.add_argument("--final", action="store_true", help="bắt buộc render bản cuối (bỏ qua --preview đã lưu)")
    ap.add_argument("--no-hook", action="store_true", help="không thử nhiều câu mở đầu")
    ap.add_argument("--no-sfx", action="store_true", help="không chèn tiếng whoosh khi chuyển cảnh")
    ap.add_argument("--no-music", action="store_true", help="không trộn nhạc nền (music/)")
    ap.add_argument("--music-volume", type=float, default=0.14, help="âm lượng nhạc nền (0-1)")
    ap.add_argument("--no-images", dest="images", action="store_false", help="không tạo ảnh nhân vật bằng Flow")
    ap.add_argument("--no-flow", action="store_true", help="bỏ qua hẳn bước Flow (chỉ đồ họa code)")
    ap.add_argument("--max-credits", type=int, default=30, help="tối đa credit Flow cho MỖI ảnh/video (mặc định 30)")
    ap.add_argument("--headless", action="store_true", help="chạy Chrome của Flow ẩn")
    ap.add_argument("--strict-flow", action="store_true",
                    help="Flow cần đăng nhập/CAPTCHA thì dừng hẳn (mặc định: chờ hình hoặc dùng đồ họa, ghi nhắc trong tab Duyệt)")
    ap.add_argument("--flow", action="store_true", help="thêm 1 clip video Flow cho cảnh hook (tốn credit)")
    ap.add_argument("--script", help="file script.json tự viết (bỏ qua bước Claude)")
    ap.add_argument("--from-stage", choices=STAGES, default="script")
    ap.add_argument("--only-stage", choices=STAGES)
    ap.add_argument("--no-docker", action="store_true")
    ap.add_argument("--strict", action="store_true", help="dừng nếu check không đạt")
    ap.add_argument("--style", choices=["karaoke", "pill", "bold", "minimal"], default="karaoke",
                    help="phong cách phụ đề")
    ap.add_argument("--transition", choices=["mix", "fade", "push", "zoom", "flash", "leak", "slide"], default="mix",
                    help="chuyển cảnh (mix: luân phiên)")
    ap.add_argument("--flow-limit", choices=["wait", "motion"], default="wait",
                    help="Flow hết lượt/cần đăng nhập: wait = chờ hình (làm phần Claude trước, hàng đợi sau làm tiếp), "
                         "motion = dựng ngay bằng đồ họa chuyển động")
    ap.add_argument("--defer-media", action="store_true",
                    help="(hàng đợi) Flow đang không dùng được: chờ hình thay vì gọi Flow")
    ap.add_argument("--no-motion", action="store_true", help="cảnh thiếu ảnh/clip dùng hình vẽ đơn giản thay đồ họa chuyển động (motion.py)")
    ap.add_argument("--no-library", action="store_true", help="không dùng lại ảnh/clip từ thư viện kênh (library.py)")
    ap.add_argument("--no-code3d", action="store_true",
                    help="cảnh thiếu hình không dựng bằng hình hoạt họa code (explainer.py), dùng thẻ đồ họa (motion.py)")
    ap.add_argument("--code-style", choices=__import__("styles").ids(),
                    help="phong cách hình của cảnh code (styles.py); bỏ trống = theo kênh")
    ap.add_argument("--hybrid", action=argparse.BooleanOptionalAction, default=None,
                    help="ghép: ảnh Flow cho cảnh đầu và cuối, cảnh code cho các cảnh giữa (mặc định theo kênh)")
    ap.add_argument("--no-overlay", action="store_true", help="không đè đồ họa số liệu/danh sách lên ảnh")
    ap.add_argument("--code-style2", choices=__import__("styles").ids() + ["none"],
                    help="phong cách phụ cho cảnh số liệu; none = không dùng; bỏ trống = theo kênh")
    ap.add_argument("--code3d", action="store_true",
                    help="bật cảnh code dù kênh đang tắt (mặc định theo công tắc của kênh, xem topics.media_switches)")
    ap.add_argument("--use-flow", action="store_true", help="bật Flow dù kênh đang tắt (mặc định theo công tắc của kênh)")
    ap.add_argument("--shorts-after", action="store_true",
                    help="video dài: làm xong thì cắt thêm 3 Shorts dẫn về video gốc (shorts_from_long.py)")
    ap.add_argument("--category", help="id chủ đề chính (topics.py list); video chỉ đăng lên kênh của chủ đề này")
    ap.add_argument("--series", help="tên series (lịch nội dung): kịch bản biết đây là tập mấy, danh sách phát = series")
    ap.add_argument("--episode", type=int, help="số tập trong series")
    ap.add_argument("--next-topic", help="chủ đề tập sau: cuối video nhắc người xem xem tiếp")
    ap.add_argument("--angle", help="góc nhìn riêng của video (từ lịch nội dung)")
    ap.add_argument("--planned-slot", help="khung giờ đăng đã định trong lịch nội dung (ISO)")
    ap.add_argument("--plan-item", help="(nội bộ) id mục trong lịch nội dung")
    ap.add_argument("--upload", choices=["youtube"], action="append",
                    help="tự đăng sau khi xong (YouTube, API chính thức; cần youtube_upload.py auth một lần)")
    ap.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private",
                    help="chế độ khi đăng YouTube (mặc định riêng tư để duyệt)")
    ap.add_argument("--publish-at", help="hẹn giờ công khai YouTube, vd 2026-12-25T19:00:00+07:00")
    ap.add_argument("--yt-category", default="education", help="danh mục YouTube")
    ap.add_argument("--channel", help="tên kênh (logo chữ cái góc dưới-phải; mặc định đọc brand.json)")
    ap.add_argument("--logo", help="file logo kênh (png/jpg/webp, nên vuông)")
    args = ap.parse_args()
    import storage

    try:
        storage.require()
    except storage.StorageMissing as e:
        sys.exit(f"⛔ {e}. Cắm ổ/kiểm tra lại ở tab Cài đặt → Thư mục lưu dữ liệu.")
    if args.format == "long" and args.rate == "+0%" and __import__("groups").senior(T.get(args.category)):
        args.rate = "-10%"  # kênh khán giả lớn tuổi: video dài đọc chậm hơn một chút

    if not args.slug:
        if not args.topic:
            ap.error("cần chủ đề hoặc --slug")
        args.slug = slugify(args.topic)
    job = JOBS / args.slug
    job.mkdir(parents=True, exist_ok=True)
    remember_opts(job, args, ap)
    if args.from_stage != "script" and not (job / "script.json").exists() and not args.script:
        raise SystemExit(f"Chưa có {job / 'script.json'}")
    if args.from_stage == "script" and not (args.topic or args.script) and (job / "script.json").exists():
        args.from_stage = "tts"  # chạy lại job có sẵn script

    stages = [args.only_stage] if args.only_stage else STAGES[STAGES.index(args.from_stage):]
    if args.script and "script" not in stages:
        stages = ["script"] + stages
    if args.category:
        T.require(args.category)
        cur = T.job_category(job)
        if cur and cur != args.category:
            raise SystemExit(f"Video này thuộc chủ đề '{cur}', không chạy với chủ đề '{args.category}'")
        T.set_job_category(job, args.category)
    else:
        args.category = T.job_category(job)
    if args.parent:
        jf = job / "job.json"
        jd = json.loads(jf.read_text(encoding="utf-8")) if jf.exists() else {}
        jd["parent"] = args.parent
        jf.write_text(json.dumps(jd, ensure_ascii=False, indent=2), encoding="utf-8")
    save_plan_info(job, args)
    cat = T.get(args.category)
    if cat and cat.get("lang") and not (job / "script.json").exists() and args.lang == ap.get_default("lang"):
        args.lang = cat["lang"]  # kênh tiếng Anh: video mới mặc định tiếng Anh
    os.environ["VIDAT_JOB"] = str(job)  # usage.py: chi phí ghi vào đúng video này
    _set_waiting_claude(job, None)  # chạy lại thì thôi "chờ lượt"; hết lượt nữa sẽ ghi lại
    log(f"Job: {job}" + (f"  |  chủ đề chính: {cat['name']}" if cat else "  |  chưa gắn chủ đề chính"))
    k = 0
    progress.start(job, stages)
    while k < len(stages):
        st = stages[k]
        log(f"== {st}")
        t0 = time.time()
        progress.begin(job, st, stages)
        try:
            with resource_lock(LOCK_OF.get(st)):
                FUNCS[st](job, args)
        except __import__("llm").ClaudeLimit as e:  # hết lượt Claude: dừng tại bước này, làm tiếp sau (kể cả sau khi tắt máy)
            mark_failed(job, st, e)
            _set_waiting_claude(job, st, e.msg, e.reset_at)
            progress.finish(job, "waiting_claude", e.msg)
            log(f"HẾT LƯỢT CLAUDE, CHỜ: video dừng ở bước '{st}', kết quả các bước trước và các cảnh đã dựng được giữ nguyên. "
                "Khi có lượt: tab Thư viện → Chạy lại từ bước đó (hoặc hàng đợi lần sau tự làm tiếp)." + (f" Dự kiến có lại: {e.reset_at}." if e.reset_at else ""))
            sys.exit(__import__("llm").EXIT_LIMIT)
        except BaseException as e:
            mark_failed(job, st, e)
            progress.finish(job, "failed", str(e))
            raise
        progress.end(job, st)
        __import__("usage").note(stage_seconds={st: time.time() - t0})
        k += 1
        if getattr(args, "_defer", False):  # chờ hình: chỉ làm tiếp các bước chỉ cần Claude rồi dừng
            args._defer = False
            stages = stages[:k] + [s for s in stages[k:] if s in DEFER_STAGES]
            args._waiting = True
            continue
        back = getattr(args, "_rerun_from", None)
        if back:  # một bước yêu cầu làm lại từ bước trước (vd lời đọc đổi sau kiểm tra quảng cáo)
            args._rerun_from = None
            stages = STAGES[STAGES.index(back):]
            k = 0
            progress.start(job, stages)
    mark_failed(job, None, None)
    if getattr(args, "_waiting", False):
        progress.finish(job, "waiting")
        log("CHỜ HÌNH: đã làm phần chỉ cần Claude, video sẽ được làm tiếp khi Flow dùng được "
            f"(hoặc bấm 'Làm ngay bằng đồ họa' trong Thư viện)")
        return
    _set_waiting(job, None)
    progress.finish(job, "done")
    log("XONG")
    if args.shorts_after and not args.only_stage and args.format == "long":
        log("== Cắt 3 Shorts dẫn về video này")
        extra = ["--tts", args.tts, "--vieneu-voice", args.vieneu_voice, "--style", args.style,
                 "--transition", args.transition] + (["--no-review"] if args.no_review else [])
        subprocess.run([sys.executable, "-u", str(Path(__file__).resolve().parent / "shorts_from_long.py"), args.slug,
                        "--count", "3", "--", *extra])


if __name__ == "__main__":
    main()
