"""Hàng đợi sản xuất: chạy lần lượt nhiều video (ví dụ qua đêm), mỗi video một job riêng.

Nguồn chủ đề:
  - file .txt: mỗi dòng một chủ đề (dòng bắt đầu bằng # bị bỏ qua)
  - báo cáo ngách/phân tích: --from-report analysis/<thư mục> --pick 1,3,5 (số thứ tự ý tưởng trong report.md)

  - lịch nội dung đã duyệt: --from-plan (lấy các mục sắp đến ngày đăng, xem planner.py)

Ví dụ:
  python batch.py topics.txt --category song-khoe-song-an -- --format long --minutes 8
  python batch.py --from-report analysis/niche-... --pick 1,2,4 --category song-khoe-song-an -- --format long
  python batch.py --from-plan --category song-khoe-song-an --max 2 --log-auto     # Task Scheduler chạy mỗi đêm

Mọi tham số sau dấu -- được chuyển nguyên cho pipeline.py. Video lỗi được ghi lại, hàng đợi chạy tiếp video sau.
Không đăng gì trừ khi bạn tự thêm --upload youtube (mặc định riêng tư).

Vận hành tin cậy (ops.py):
  - trước khi chạy: kiểm tra Docker (tự mở Docker Desktop), Claude, ổ trống, đăng nhập Flow; sao lưu cấu hình
  - Flow cần đăng nhập/hết lượt: video làm trước phần chỉ cần Claude rồi CHỜ HÌNH; lần chạy sau (Flow ổn) làm tiếp
    từ bước Ảnh/clip Flow, video có khung đăng sớm nhất trước. Sát giờ đăng (< 48 giờ) hoặc chờ quá 3 ngày: dựng
    bằng đồ họa chuyển động (motion.py). Thêm -- --flow-limit motion để không bao giờ chờ.
  - video lỗi: chạy lại một lần từ đúng bước hỏng; báo về điện thoại khi xong/lỗi (nếu đã cấu hình ops.json)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
import progress  # noqa: E402
from storage import JOBS  # noqa: E402
PY = sys.executable


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def idea_args(idea: dict) -> list[str]:
    """Ý tưởng từ báo cáo ngách có sẵn định dạng/độ dài -> tham số pipeline tương ứng."""
    f = str(idea.get("format", "")).lower()
    if f.startswith("long"):
        try:
            m = max(1.0, min(12.0, float(idea.get("minutes") or 8)))
        except (TypeError, ValueError):
            m = 8.0
        return ["--format", "long", "--minutes", f"{m:g}"]
    return ["--format", "short"] if f.startswith("short") else []


def topics_from_report(folder: Path, picks: list[int]) -> list[tuple[str, list[str]]]:
    ideas = json.loads((folder / "analysis.json").read_text(encoding="utf-8")).get("ideas", [])
    out = []
    for n in picks:
        i = ideas[n - 1] if 1 <= n <= len(ideas) else {}
        name = i.get("topic") or i.get("title")
        if name:
            out.append((name, idea_args(i)))
        else:
            log(f"Bỏ qua ý tưởng #{n}: không có trong báo cáo ({len(ideas)} ý tưởng)")
    return out


def wait_until(hhmm: str) -> None:
    from datetime import timedelta

    h, m = (int(x) for x in hhmm.split(":"))
    now = datetime.now()
    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if at <= now:
        at += timedelta(days=1)
    log(f"Hẹn bắt đầu lúc {at:%H:%M %d/%m}, chờ {int((at - now).total_seconds() // 60)} phút...")
    time.sleep((at - now).total_seconds())


def job_state(slug: str) -> dict:
    f = JOBS / slug / "job.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


OUT = {"env": {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}}  # --log-auto thêm stdout/stderr -> file nhật ký


def _set_current(slug: str | None) -> None:
    """Ghi video đang làm vào khóa hàng đợi để bước dọn dự án không đụng tới nó."""
    lock = JOBS / ".batch.json"
    try:
        if not lock.exists():
            return
        d = json.loads(lock.read_text(encoding="utf-8"))
        d["current"] = slug
        lock.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError):
        pass


def housekeeping(category: str | None) -> None:
    """Dọn dự án theo quy tắc 8 ngày và kiểm tra mốc tối ưu 48 giờ / 7 ngày của video đã đăng."""
    try:
        import cleanup

        log("Dọn dự án (video đã đăng từ 8 ngày, file trung gian, video làm dở bỏ dở):")
        cleanup.run(apply=True, log=lambda m: log("  " + m))
    except Exception as e:  # noqa: BLE001
        log(f"Dọn dự án lỗi (bỏ qua): {e}")
    try:
        import optimize

        optimize.run(category, log=lambda m: log("  " + m))
    except Exception as e:  # noqa: BLE001
        log(f"Kiểm tra tối ưu sau đăng lỗi (bỏ qua): {e}")


def _drop_opts(args: list[str], names: tuple[str, ...]) -> list[str]:
    """Bỏ các tham số có giá trị (vd --format long): video làm tiếp giữ định dạng của chính nó."""
    out, skip = [], False
    for x in args:
        if skip:
            skip = False
        elif x in names:
            skip = True
        else:
            out.append(x)
    return out


LIMIT_HIT = False  # pipeline thoát mã 77: hết lượt Claude -> dừng cả hàng đợi (video còn lại cũng không chạy được)


def waiting_jobs(category: str) -> list[str]:
    """Video đang chờ (hình Flow hoặc lượt Claude) của kênh, khung đăng đã định sớm nhất trước (chưa có khung thì theo ngày bắt đầu chờ)."""
    import topics as T

    rows = []
    for d in JOBS.iterdir() if JOBS.exists() else []:
        st = job_state(d.name) if d.is_dir() else {}
        w = st.get("waiting_media") or st.get("waiting_claude")
        if w and T.job_category(d) == category:
            rows.append(((st.get("plan") or {}).get("slot") or "9999", w.get("since", ""), d.name))
    return [r[2] for r in sorted(rows)]


def run_one(t: str, slug: str, category: str, args: list[str]) -> bool:
    r = subprocess.run([PY, "-u", str(ROOT / "pipeline.py"), t, "--slug", slug, "--category", category, *args], cwd=ROOT,
                       **OUT)
    if r.returncode == 0:
        return True
    if r.returncode == 77:
        global LIMIT_HIT
        LIMIT_HIT = True
        return False
    err = job_state(slug).get("last_error") or {}
    st = err.get("stage")
    if not st:
        return False
    log(f"Lỗi ở bước '{st}': {err.get('msg', '')[:160]}. Thử lại một lần từ bước này sau 2 phút...")
    time.sleep(120)
    import ops

    if st in ("check", "render") and not ops.start_docker(log=log):
        log("Docker không lên được, bỏ qua lần thử lại")
        return False
    r = subprocess.run([PY, "-u", str(ROOT / "pipeline.py"), "--slug", slug, "--category", category,
                        "--from-stage", st, *args], cwd=ROOT, **OUT)
    return r.returncode == 0


def _limit_stop(category: str, st: dict, slug: str) -> None:
    import ops

    w = st.get("waiting_claude") or {}
    log(f"HẾT LƯỢT CLAUDE: dừng hàng đợi. Video '{slug}' dừng ở bước '{w.get('stage', '?')}', đang CHỜ LƯỢT (không mất gì); "
        "lần chạy hàng đợi sau (hoặc bấm Chạy lại ở tab Thư viện) sẽ làm tiếp từ đúng bước đó."
        + (f" Dự kiến có lại: {w['reset_at']}." if w.get("reset_at") else ""))
    ops.notify("Hết lượt Claude, chờ", f"Video {slug[:50]} dừng ở bước {w.get('stage', '?')}. Hàng đợi dừng, lần chạy sau làm tiếp."
               + (f" Có lại khoảng {w['reset_at']}." if w.get("reset_at") else ""), "warn")


def main() -> None:
    try:
        _main()
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001
        import ops

        ops.notify("Hàng đợi dừng vì lỗi", f"{type(e).__name__}: {str(e)[:200]}", "error")
        raise


def _main() -> None:
    argv = sys.argv[1:]
    extra: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description="Hàng đợi sản xuất nhiều video")
    ap.add_argument("file", nargs="?", help="file .txt, mỗi dòng một chủ đề")
    ap.add_argument("--from-report", help="thư mục báo cáo trong analysis/")
    ap.add_argument("--pick", default="", help="số thứ tự ý tưởng, vd 1,3,5")
    ap.add_argument("--category", required=True, help="id chủ đề chính (kênh)")
    ap.add_argument("--pause", type=int, default=60, help="nghỉ giữa hai video (giây), tránh dồn dập lên Flow")
    ap.add_argument("--allow-similar", action="store_true", help="vẫn làm chủ đề gần giống video đã có")
    ap.add_argument("--start-at", help="giờ bắt đầu HH:MM (vd 23:00) - chạy qua đêm")
    ap.add_argument("--topics-json", help="file JSON [{topic, args:[...]}] (giao diện dùng)")
    ap.add_argument("--from-plan", action="store_true", help="lấy các mục đến hạn trong lịch nội dung đã duyệt")
    ap.add_argument("--ahead", type=int, default=4, help="--from-plan: làm các video đăng trong N ngày tới (+2 ngày duyệt)")
    ap.add_argument("--max", type=int, default=2, help="--from-plan: tối đa số video mỗi lần chạy")
    ap.add_argument("--log-auto", action="store_true",
                    help="ghi nhật ký vào jobs/batch-*.log và giữ khóa hàng đợi (dùng khi Task Scheduler chạy ngầm)")
    ap.add_argument("--item", help="chỉ làm đúng mục này trong lịch nội dung (nút Làm ngay; không cần duyệt kế hoạch)")
    a = ap.parse_args(argv)
    if a.from_plan and a.category:  # số đặt ở tab Lịch nội dung thắng --max (lịch Windows bật từ trước ghi sẵn --max 2)
        import ops

        a.max = ops.night_max(a.category, a.max)
    if a.log_auto:
        lock = JOBS / ".batch.json"
        if lock.exists():
            try:
                pid = json.loads(lock.read_text(encoding="utf-8")).get("pid", 0)
                if progress.alive(int(pid)):
                    sys.exit("Đang có hàng đợi khác chạy")
            except (ValueError, OSError):
                pass
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        logf = (JOBS / f"batch-{stamp}.log").open("a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = logf
        OUT.update(stdout=logf, stderr=subprocess.STDOUT)
        lock.write_text(json.dumps({"pid": os.getpid(), "log": Path(logf.name).name, "count": a.max,
                                    "category": a.category, "started": stamp, "auto": True}), encoding="utf-8")
        import atexit

        atexit.register(lambda: lock.unlink(missing_ok=True))
    plan_ids: dict[str, str] = {}
    if a.from_plan:  # chạy theo lịch (thường là qua đêm): việc nhà trước khi sản xuất
        housekeeping(a.category)

    if a.item:
        import planner

        items = [i for i in planner.load(a.category).get("items", []) if i["id"] == a.item]
        if not items:
            sys.exit(f"Không thấy mục '{a.item}' trong lịch nội dung")
        topics = [(i["topic"], planner.item_args(i)) for i in items]
        plan_ids = {i["topic"]: i["id"] for i in items}
        a.allow_similar = True  # người dùng tự chọn làm, giao diện đã cảnh báo trùng
    elif a.from_plan:
        import planner

        items = planner.due(a.category, a.ahead)[:a.max]
        if not items:
            log("Lịch nội dung: không có video nào đến hạn (hoặc kế hoạch chưa duyệt).")
            if not waiting_jobs(a.category):
                return
        topics = [(i["topic"], planner.item_args(i)) for i in items]
        plan_ids = {i["topic"]: i["id"] for i in items}
    elif a.topics_json:
        topics = [(x["topic"], x.get("args", [])) for x in json.loads(Path(a.topics_json).read_text(encoding="utf-8"))]
    elif a.from_report:
        topics = topics_from_report(Path(a.from_report), [int(x) for x in a.pick.split(",") if x.strip().isdigit()])
    elif a.file:
        topics = [(l.strip(), []) for l in Path(a.file).read_text(encoding="utf-8").splitlines()
                  if l.strip() and not l.strip().startswith("#")]
    else:
        ap.error("cần file chủ đề, --from-report hoặc --topics-json")
    if not topics and not waiting_jobs(a.category):
        sys.exit("Không có chủ đề nào để chạy.")

    if a.start_at:
        wait_until(a.start_at)
    sys.path.insert(0, str(ROOT))
    import ops
    import topics as T
    from pipeline import slugify

    log("Kiểm tra môi trường trước khi chạy...")
    channel_flow = T.media_switches(T.get(a.category))["flow"]  # kênh tắt Flow thì khỏi kiểm tra/báo đăng nhập
    checks = ops.health(a.category, flow=channel_flow and "--no-flow" not in extra, need_upload="--upload" in extra, fix=True, log=log)
    for c in checks:
        log(f"  {c['level']:5} {c['name']}: {c['msg']}")
    bad = ops.blocking(checks)
    if bad:
        ops.notify("Hàng đợi KHÔNG chạy", "; ".join(f"{c['name']}: {c['msg']}" for c in bad), "error")
        sys.exit("Môi trường chưa sẵn sàng: " + "; ".join(c["name"] for c in bad))
    flow_off = "--no-flow" in extra or "--flow-limit" in extra and extra[extra.index("--flow-limit") + 1:][:1] == ["motion"]
    if channel_flow and "--no-flow" not in extra and not ops.flow_ok(checks):
        extra.append("--defer-media")
        ops.notify("Flow cần đăng nhập lại", "Hàng đợi vẫn chạy: video mới làm trước phần kịch bản/giọng rồi CHỜ HÌNH "
                   "(sát giờ đăng thì dựng bằng đồ họa). Đăng nhập Flow ở tab Cài đặt, lần chạy sau sẽ làm tiếp.", "warn")
    try:
        log(f"Đã sao lưu cấu hình: {ops.backup().name}")
    except Exception as e:  # noqa: BLE001
        log(f"  sao lưu lỗi (bỏ qua): {e}")
    ops.notify("Hàng đợi bắt đầu", f"{len(topics)} video, kênh {a.category}", "info")

    if (T.get(a.category) or {}).get("youtube"):
        import analytics

        if analytics.stale(a.category):
            log("Cập nhật bài học từ số liệu kênh trước khi sản xuất...")
            try:
                analytics.learn(a.category)
            except BaseException as e:  # noqa: BLE001  (không có số liệu/không kết nối được: vẫn sản xuất)
                log(f"  bỏ qua bước học số liệu: {e}")
        import growth

        if growth.stale(a.category):
            log("Cập nhật tiến độ kiếm tiền (mỗi tuần)...")
            try:
                growth.fetch(a.category, log=lambda m: log("  " + m.strip()))
            except BaseException as e:  # noqa: BLE001
                log(f"  bỏ qua cập nhật tiến độ: {e}")
    import weekly

    if weekly.stale():
        log("Làm báo cáo tuần cho các kênh...")
        try:
            weekly.build(log=lambda m: log("  " + m.strip()))
        except BaseException as e:  # noqa: BLE001
            log(f"  bỏ qua báo cáo tuần: {e}")
    import links

    if links.stale(a.category):
        log("Cập nhật lượt bấm link tiếp thị (mỗi tuần)...")
        try:
            links.refresh(a.category, log=lambda m: log("  " + m.strip()))
        except BaseException as e:  # noqa: BLE001
            log(f"  bỏ qua lượt bấm link: {e}")
    results = []
    # video đang chờ hình: làm tiếp trước (tính vào --max khi chạy theo lịch)
    from pipeline import media_urgent

    resumed = 0
    for slug in [] if a.item else waiting_jobs(a.category):
        if a.from_plan and resumed >= a.max:
            break
        st0 = job_state(slug)
        wc = st0.get("waiting_claude")
        why = None if wc else media_urgent(JOBS / slug)
        if "--defer-media" in extra and not why and not wc:
            log(f"Chờ hình tiếp: {slug} (Flow chưa dùng được)")
            continue
        log(f"=== Làm tiếp video chờ " + (f"lượt Claude (từ bước {wc.get('stage')}): " if wc else "hình: ") + slug
            + (f" ({why}, dựng bằng đồ họa)" if why and "--defer-media" in extra else ""))
        t0 = time.time()
        _set_current(slug)
        ok = run_one("", slug, a.category, ["--from-stage", (wc or {}).get("stage") or "media",
                                            *_drop_opts(extra, ("--format", "--minutes"))])
        _set_current(None)
        if LIMIT_HIT:
            _limit_stop(a.category, job_state(slug), slug)
            break
        st = job_state(slug)
        item = (st.get("plan") or {}).get("item")
        waiting = bool(st.get("waiting_media"))
        if item:
            import planner

            planner.mark(a.category, item, "waiting" if waiting else "made" if ok else "failed", slug)
        results.append({"topic": slug, "slug": slug, "ok": ok, "waiting": waiting, "resumed": True,
                        "minutes": round((time.time() - t0) / 60, 1)})
        log(("CHỜ HÌNH" if waiting else "XONG" if ok else "LỖI") + f" sau {results[-1]['minutes']} phút")
        resumed += 1
        fi = (st.get("flow_issue") or {}).get("kind")
        if fi in ("needs_user", "quota") and "--defer-media" not in extra and not flow_off:
            extra.append("--defer-media")
    if a.from_plan and resumed:
        topics = topics[:max(0, a.max - resumed)]
        if not topics:
            log("Đã dùng hết lượt --max cho video chờ hình; video mới để lần sau.")
    log(f"Hàng đợi {len(topics)} video, kênh '{a.category}', tham số thêm: {' '.join(extra) or '(mặc định)'}")
    import dedupe

    for i, (t, own) in enumerate(topics, 1):
        log(f"=== [{i}/{len(topics)}] {t}")
        near = dedupe.similar_titles(t, a.category)
        if near and not a.allow_similar:
            log(f"BỎ QUA: gần giống video đã có '{near[0][1][:60]}' ({near[0][2]:.0%}). Dùng --allow-similar nếu vẫn muốn làm.")
            results.append({"topic": t, "ok": False, "skipped": "trùng", "similar": near[0][0], "minutes": 0})
            if t in plan_ids:
                import planner

                planner.mark(a.category, plan_ids[t], "skipped")
            continue
        gb = ops.free_gb(ROOT)
        if gb < ops.MIN_FREE_GB:
            ops.notify("Hàng đợi dừng: ổ đầy", f"Còn {gb:.1f} GB. Đã làm {i - 1}/{len(topics)} video.", "error")
            log(f"DỪNG: ổ chỉ còn {gb:.1f} GB")
            break
        if not ops.docker_ok():
            ops.start_docker(log=log)
        t0 = time.time()
        own = [] if "--format" in extra else own  # tham số chung sau -- được ưu tiên
        slug = slugify(t)
        if t in plan_ids:
            import planner

            planner.mark(a.category, plan_ids[t], "queued", slug)
        _set_current(slug)
        ok = run_one(t, slug, a.category, [*own, *extra])
        _set_current(None)
        st = job_state(slug)
        if LIMIT_HIT:
            if t in plan_ids:
                planner.mark(a.category, plan_ids[t], "waiting", slug)
            results.append({"topic": t, "slug": slug, "ok": False, "limit": True,
                            "minutes": round((time.time() - t0) / 60, 1)})
            _limit_stop(a.category, st, slug)
            break
        waiting = ok and bool(st.get("waiting_media"))
        if t in plan_ids:
            planner.mark(a.category, plan_ids[t], "waiting" if waiting else "made" if ok else "failed", slug)
        results.append({"topic": t, "slug": slug, "ok": ok, "waiting": waiting, "minutes": round((time.time() - t0) / 60, 1),
                        "error": (st.get("last_error") or {}).get("msg") if not ok else None})
        log(("CHỜ HÌNH" if waiting else "XONG" if ok else "LỖI") + f" sau {results[-1]['minutes']} phút")
        if not ok:
            ops.notify(f"Video lỗi: {t[:60]}", f"Bước {(st.get('last_error') or {}).get('stage', '?')}: "
                       f"{(results[-1]['error'] or '')[:160]}", "error")
        fi = (st.get("flow_issue") or {}).get("kind")
        if fi in ("needs_user", "quota") and "--defer-media" not in extra and not flow_off:
            extra.append("--defer-media")
            ops.notify("Flow " + ("cần đăng nhập/CAPTCHA" if fi == "needs_user" else "hết lượt hôm nay"),
                       "Các video còn lại làm trước phần kịch bản/giọng rồi chờ hình; lần chạy sau làm tiếp "
                       "(sát giờ đăng thì dựng bằng đồ họa).", "warn")
        if i < len(topics):
            time.sleep(a.pause)
    out = JOBS / f"batch-{datetime.now():%Y%m%d-%H%M}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    n_ok = sum(r["ok"] and not r.get("waiting") for r in results)
    n_wait = sum(bool(r.get("waiting")) for r in results)
    log(f"Hết hàng đợi: {n_ok}/{len(results)} thành công" + (f", {n_wait} chờ hình" if n_wait else "") + f" -> {out.name}")
    ops.notify("Hàng đợi xong", f"{n_ok}/{len(results)} video thành công"
               + (f", {n_wait} video chờ hình Flow (lần chạy sau làm tiếp)" if n_wait else "") + ". Mở tab Duyệt để xem.",
               "ok" if n_ok == len(results) else "warn")
    log("Việc của bạn: mở tab Duyệt, xem từng video, tích checklist rồi bấm Duyệt (tự xếp lịch đăng).")


if __name__ == "__main__":
    main()
