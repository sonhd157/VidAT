"""Điều khiển Google Flow (flow.google.com) bằng một Chrome riêng, thao tác như người dùng.

- Đăng nhập: `python flow_client.py login` mở Chrome THƯỜNG (không tự động hóa) với profile riêng
  `.flow-profile`; bạn tự đăng nhập Google rồi đóng cửa sổ. Profile chứa cookie Google: đừng chia sẻ.
- Tự động: Playwright mở lại đúng profile đó, gõ prompt, bấm tạo, chờ xong, tải file.
- Không giả token, không lách chống bot. Gặp CAPTCHA / trang đăng nhập -> dừng và báo (FlowNeedsUser).
- Mỗi lần tạo đọc số credit Flow hiển thị; vượt ngân sách -> không bấm tạo (FlowBudgetError).
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROFILE = ROOT / ".flow-profile"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
FLOW_URL = "https://flow.google.com/"
TILE_IMG = "img[alt=\"Tile displaying a user's image\"]"
TILE_VID = "img[alt='Generated video thumbnail']"


class FlowError(RuntimeError):
    pass


class FlowNeedsUser(FlowError):
    """Cần người dùng: chưa đăng nhập, CAPTCHA, hoặc giao diện Flow đổi."""


class FlowQuotaError(FlowError):
    """Flow báo hết lượt (usage limit): dừng gọi Flow cho tới khi hết hạn chế, không tính credit."""


class FlowBudgetError(FlowError):
    pass


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [flow] {msg}", flush=True)


def login() -> None:
    PROFILE.mkdir(exist_ok=True)
    log("Mở Chrome riêng. Hãy đăng nhập Google trong cửa sổ này, mở được Flow thì ĐÓNG cửa sổ.")
    subprocess.run([str(CHROME), f"--user-data-dir={PROFILE}", "--no-first-run", FLOW_URL])
    log("Đã đóng Chrome. Kiểm tra: python flow_client.py check")


class FlowSession:
    def __init__(self, headless: bool = False, max_credits_per_item: int = 30, aspect: str = "9:16",
                 video_model: str = "Veo 3.1 - Lite", budget: int | None = None):
        self.headless = headless
        self.max_credits = max_credits_per_item
        self.aspect = aspect  # "9:16" (Shorts) hoặc "16:9" (video dài)
        self.video_model = video_model  # Veo 3.1 - Lite: 10 credit/clip 8s; Omni 1.2 Flash: 24 credit
        self.budget = budget  # tổng credit tối đa cho cả phiên (None = không giới hạn tổng)
        self.spent = 0
        self.last_title = ""

    # ------------------------------------------------------------ lifecycle
    def __enter__(self):
        from playwright.sync_api import sync_playwright

        if not PROFILE.exists():
            raise FlowNeedsUser("Chưa có profile Flow. Chạy: python flow_client.py login")
        self._pw = sync_playwright().start()
        self.ctx = self._pw.chromium.launch_persistent_context(
            str(PROFILE), channel="chrome", headless=self.headless, accept_downloads=True,
            viewport={"width": 1400, "height": 1000})
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.set_default_timeout(30_000)
        return self

    def __exit__(self, *exc):
        try:
            self.ctx.close()
        finally:
            self._pw.stop()

    # ------------------------------------------------------------ helpers
    def _guard(self):
        url = self.page.url
        if "accounts.google.com" in url:
            raise FlowNeedsUser("Phiên Google đã hết. Chạy lại: python flow_client.py login")
        # Flow luôn có khung reCAPTCHA ẨN; chỉ dừng khi khung thử thách hiện ra thật (đủ lớn, nhìn thấy)
        visible_challenge = self.page.evaluate(
            "() => [...document.querySelectorAll('iframe')].some(f => /recaptcha/i.test(f.src||'') && /challenge/i.test(f.title||'')"
            " && f.getBoundingClientRect().width > 200 && f.getBoundingClientRect().height > 200"
            " && getComputedStyle(f).visibility !== 'hidden')")
        if visible_challenge:
            raise FlowNeedsUser("Google đang hiện CAPTCHA. Tool dừng, không tự giải. Mở Flow bằng tay để xử lý.")

    def new_project(self) -> str:
        self.page.goto(FLOW_URL, wait_until="domcontentloaded")
        self.page.wait_for_timeout(2500)
        self._guard()
        btn = self.page.get_by_role("button", name=re.compile("New project", re.I))
        if not btn.count():
            # trang chủ mới: tab "Projects" mới có nút New project
            tab = self.page.get_by_text("Projects", exact=True)
            if tab.count():
                tab.first.click()
                self.page.wait_for_timeout(2500)
        if not btn.count():
            # trang giới thiệu -> vào app
            create = self.page.get_by_role("button", name=re.compile("Create with Google Flow", re.I))
            if create.count():
                create.first.click()
                self.page.wait_for_timeout(3000)
                self._guard()
        btn = self.page.get_by_role("button", name=re.compile("New project", re.I))
        if not btn.count():
            raise FlowNeedsUser(f"Không thấy nút New project (url={self.page.url}). Có thể chưa đăng nhập hoặc giao diện đổi.")
        btn.first.click()
        self.page.wait_for_url(re.compile(r"/project/"), timeout=30_000, wait_until="commit")
        self.page.get_by_role("textbox", name=re.compile("What do you want to create", re.I)).wait_for()
        self.project_url = self.page.url
        log(f"Dự án mới: {self.project_url}")
        return self.project_url

    def open_project(self, url: str) -> None:
        self.project_url = url
        self.back_to_project()

    def back_to_project(self) -> None:
        """Về màn hình chính của dự án (sau lỗi hoặc sau khi mở chi tiết clip)."""
        self.page.keyboard.press("Escape")
        self.page.goto(self.project_url, wait_until="commit")
        self.page.get_by_role("textbox", name=re.compile("What do you want to create", re.I)).wait_for(timeout=45_000)
        self.page.wait_for_timeout(1500)
        self._guard()

    def _settings(self, mode: str, aspect: str | None = None) -> int:
        """Như _settings_once, thử lại một lần (lần mở bảng thiết lập đầu tiên của dự án mới đôi khi chưa sẵn sàng)."""
        try:
            return self._settings_once(mode, aspect)
        except FlowBudgetError:
            raise
        except Exception as e:  # noqa: BLE001
            log(f"  thiết lập lỗi ({str(e).splitlines()[0][:80]}), thử lại")
            self.page.keyboard.press("Escape")
            self.page.wait_for_timeout(1500)
            return self._settings_once(mode, aspect)

    def _settings_once(self, mode: str, aspect: str | None = None) -> int:
        """Chọn chế độ (Image/Video), khung hình, model video, x1; trả về số credit Flow báo cho lần tạo."""
        aspect = aspect or self.aspect
        p = self.page
        p.get_by_role("button", name=re.compile("Settings trigger", re.I)).click()
        p.wait_for_timeout(600)
        p.get_by_role("radio", name=re.compile(rf"\b{mode}\b", re.I)).first.click()
        p.wait_for_timeout(500)
        if mode == "Video" and self.video_model:
            fam = p.get_by_role("button", name=re.compile("Select model family", re.I))
            if fam.count() and self.video_model not in fam.first.inner_text():
                fam.first.click()
                p.wait_for_timeout(600)
                p.get_by_text(self.video_model, exact=True).last.click()
                p.wait_for_timeout(600)
            r720 = p.get_by_role("radio", name=re.compile("720p"))
            if r720.count():
                r720.first.click()
        ratio = p.get_by_role("radio", name=aspect)
        if ratio.count():
            ratio.first.click()
        else:  # chế độ ảnh: dropdown "Aspect ratio: ..."
            dd = p.get_by_role("button", name=re.compile(r"Aspect ratio", re.I))
            if dd.count() and aspect not in (dd.first.get_attribute("aria-label") or dd.first.inner_text()):
                dd.first.click()
                p.get_by_text(aspect, exact=True).first.click()
                p.wait_for_timeout(400)
        x1 = p.get_by_role("radio", name="x1")
        if x1.count():
            x1.first.click()
        p.wait_for_timeout(400)
        credits_txt = p.get_by_role("link", name=re.compile(r"\d+\s+credits?", re.I)).first.inner_text()
        credits = int(re.search(r"\d+", credits_txt).group())
        if self.budget is not None and self.spent + credits > self.budget:
            p.keyboard.press("Escape")
            raise FlowBudgetError(f"Hết ngân sách: đã dùng {self.spent}, lần này {credits} > tổng {self.budget}")
        p.keyboard.press("Escape")
        p.wait_for_timeout(300)
        return credits

    def _tile_srcs(self, sel: str) -> list[str]:
        return self.page.eval_on_selector_all(sel, "els => els.map(e => e.currentSrc || e.src)")

    def _busy(self) -> bool:
        # tile đang chạy hiện "NN%" hoặc "Queued"
        return bool(self.page.evaluate(
            "() => [...document.querySelectorAll('main *')].some(e => e.children.length===0 && /^(\\d{1,3}%|Queued)$/.test((e.textContent||'').trim()))"))

    def _submit(self, prompt: str) -> None:
        box = self.page.get_by_role("textbox", name=re.compile("What do you want to create", re.I))
        box.click()
        box.fill(prompt)
        self.page.get_by_role("button", name=re.compile("Start generation", re.I)).click()

    def _wait_new(self, sel: str, before: list[str], timeout_s: int) -> str:
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            self._guard()
            err = self.page.get_by_text(re.compile(r"(couldn.t generate|failed|policy|try again)", re.I))
            now = self._tile_srcs(sel)
            new = [s for s in now if s.split("=")[0] not in {b.split("=")[0] for b in before}]
            if new and not self._busy():
                return new[0]
            if err.count() and not self._busy() and not new:
                body = self.page.locator("body").inner_text()
                if re.search(r"usage limit|reached your (daily )?limit", body, re.I):
                    raise FlowQuotaError("Flow báo đã hết lượt tạo (usage limit), không bị trừ credit. Thử lại sau vài giờ "
                                         "hoặc ngày mai.")
                raise FlowError(f"Flow báo lỗi: {err.first.inner_text()[:160]}")
            self.page.wait_for_timeout(3000)
        raise FlowError(f"Quá {timeout_s}s chưa xong")

    def rename_project(self, name: str) -> None:
        p = self.page
        p.get_by_role("button", name=re.compile("More options for the project", re.I)).click()
        p.wait_for_timeout(800)
        p.get_by_role("menuitem", name=re.compile("Rename", re.I)).first.click()
        p.wait_for_timeout(800)
        box = p.locator("input:focus, [contenteditable=true]:focus").first
        if not box.count():
            box = p.get_by_role("textbox").first
        box.fill(name)
        p.keyboard.press("Enter")
        p.wait_for_timeout(1500)
        log(f"Đổi tên dự án: {name}")

    def attach_refs(self, project_name: str, titles: list[str]) -> int:
        """Gắn ảnh tham chiếu (lấy từ dự án Flow khác, không tải file lên) vào ô prompt. Trả số ảnh gắn được."""
        p = self.page
        n = 0
        for title in titles:
            p.get_by_role("button", name=re.compile("Add ingredients", re.I)).first.click()
            p.wait_for_timeout(1500)
            p.get_by_role("combobox", name=re.compile("Select project", re.I)).click()
            p.wait_for_timeout(1000)
            opt = p.get_by_role("option", name=project_name, exact=True)
            if not opt.count():
                p.keyboard.press("Escape")
                raise FlowError(f"Không thấy dự án nhân vật '{project_name}' trong Flow")
            opt.first.click()
            p.wait_for_timeout(3500)
            row = p.get_by_text(title[:40], exact=False)
            if not row.count():  # danh sách dài: tìm theo tên
                search = p.get_by_placeholder(re.compile("Search assets", re.I))
                if search.count():
                    search.first.fill(title[:30])
                    p.wait_for_timeout(2500)
                    row = p.get_by_text(title[:40], exact=False)
            if not row.count():
                p.keyboard.press("Escape")
                p.wait_for_timeout(600)
                log(f"  không thấy ảnh nhân vật '{title[:40]}' trong dự án nhân vật")
                continue
            row.first.click()
            p.wait_for_timeout(1000)
            p.get_by_role("button", name=re.compile("Add to prompt", re.I)).click()
            p.wait_for_timeout(1500)
            n += 1
        return n

    def newest_title(self, project_name: str | None = None) -> str:
        """Tên ảnh mới nhất của dự án (đọc trong bảng 'Add ingredients', sắp xếp Recent)."""
        p = self.page
        p.get_by_role("button", name=re.compile("Add ingredients", re.I)).first.click()
        p.wait_for_timeout(1500)
        try:
            if project_name:
                p.get_by_role("combobox", name=re.compile("Select project", re.I)).click()
                p.wait_for_timeout(800)
                p.get_by_role("option", name=project_name, exact=True).first.click()
            p.wait_for_timeout(3500)
            t = p.evaluate("""() => {
                const rows = [...document.querySelectorAll('*')].filter(e => e.offsetParent && e.querySelector('img')
                    && /\\n(Image)$/.test((e.innerText || '').trim()) && (e.innerText || '').trim().split('\\n').length === 2);
                return rows.length ? rows[0].innerText.trim().split('\\n')[0] : '';
            }""")
        finally:
            p.keyboard.press("Escape")
            p.wait_for_timeout(600)
        return (t or "").strip()

    def _title_of(self, src: str) -> str:
        """Tên Flow tự đặt cho ảnh vừa tạo (alt 'Preview of ...' của ô ảnh) để sau này tìm lại trong bảng chọn."""
        alt = self.page.evaluate(
            "s => { const k = s.split('=')[0]; const i = [...document.images].find(x => (x.currentSrc||x.src||'')"
            ".startsWith(k) && x.alt && !/^Tile/.test(x.alt)); return i ? i.alt : ''; }", src) or ""
        return re.sub(r"^Preview of\s+", "", alt).rstrip("…").strip()

    # ------------------------------------------------------------ public
    def make_image(self, prompt: str, out: Path, refs: list[str] | None = None, ref_project: str | None = None) -> Path:
        credits = self._settings("Image")
        if credits > self.max_credits:
            raise FlowBudgetError(f"Ảnh tốn {credits} credit > giới hạn {self.max_credits}")
        if refs and ref_project:
            try:
                got = self.attach_refs(ref_project, refs)
                log(f"  gắn {got}/{len(refs)} ảnh nhân vật tham chiếu")
            except Exception as e:  # noqa: BLE001
                log(f"  không gắn được ảnh nhân vật ({str(e).splitlines()[0][:100]}), tạo ảnh không tham chiếu")
                self.back_to_project()
                self._settings("Image")
        before = self._tile_srcs(TILE_IMG)
        log(f"Tạo ảnh ({credits} credit) -> {out.name}")
        self._submit(prompt)
        self.spent += credits
        src = self._wait_new(TILE_IMG, before, timeout_s=240)
        self.last_title = self._title_of(src).rstrip("…").strip()
        # =s1920-rj: JPEG cạnh dài 1920 (1080x1920 dọc / 1920x1080 ngang)
        r = self.ctx.request.get(src.split("=")[0] + "=s1920-rj")
        if not r.ok or len(r.body()) < 10_000:
            raise FlowError(f"Tải ảnh lỗi: HTTP {r.status}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(r.body())
        log(f"  đã lưu {out} ({len(r.body()) // 1024} KB)")
        return out

    def make_video(self, prompt: str, out: Path) -> Path:
        credits = self._settings("Video")
        if credits > self.max_credits:
            raise FlowBudgetError(f"Video tốn {credits} credit > giới hạn {self.max_credits}")
        before = self._tile_srcs(TILE_VID)
        log(f"Tạo video ({credits} credit) -> {out.name}")
        self._submit(prompt)
        src = self._wait_new(TILE_VID, before, timeout_s=600)  # Flow báo "Failed" thì không trừ credit
        self.spent += credits
        # clip đã tạo (đã tốn credit): thử tải tối đa 3 lần, KHÔNG tạo lại
        last = None
        for attempt in range(3):
            try:
                return self.download_video(out, src)
            except Exception as e:  # noqa: BLE001
                last = e
                log(f"  tải clip lỗi (lần {attempt + 1}): {str(e).splitlines()[0]}")
                self.back_to_project()
        raise FlowError(f"Clip đã tạo nhưng không tải được ({last}). Lấy lại không tốn credit: "
                        f"python flow_client.py fetch-video {self.project_url} {out}")

    def download_video(self, out: Path, src: str | None = None) -> Path:
        """Mở chi tiết clip (mới nhất nếu không chỉ định) và tải bản gốc 720p qua nút Download media."""
        tiles = self.page.locator(f"{TILE_VID}[src^='{src.split('=')[0]}']" if src else TILE_VID)
        tiles.first.wait_for(timeout=45_000)
        tiles.first.dblclick()
        self.page.wait_for_url(re.compile(r"/edit/"), timeout=30_000, wait_until="commit")
        self.page.wait_for_timeout(2000)
        self.page.get_by_role("button", name="Download media").first.click()
        with self.page.expect_download(timeout=180_000) as dl:
            self.page.get_by_role("menuitem", name=re.compile("Original size", re.I)).first.click()
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        dl.value.save_as(str(tmp))
        if tmp.stat().st_size < 100_000:
            tmp.unlink(missing_ok=True)
            raise FlowError("File clip tải về quá nhỏ")
        tmp.replace(out)
        log(f"  đã lưu {out} ({out.stat().st_size // 1024} KB)")
        self.back_to_project()
        return out

    def snapshot(self, out: Path) -> Path | None:
        """Chụp màn hình Flow lúc lỗi (lưu trong job, chỉ trên máy bạn) để biết giao diện đổi ở đâu."""
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(out))
            return out
        except Exception:  # noqa: BLE001
            return None

    def credits_left(self) -> int | None:
        """Số credit Flow còn lại (đọc ở menu tài khoản)."""
        try:
            self.page.get_by_role("button", name=re.compile("Account details", re.I)).first.click()
            self.page.wait_for_timeout(1500)
            m = re.search(r"([\d,.]+)\s+Google Flow credits", self.page.evaluate("() => document.body.innerText"))
            self.page.keyboard.press("Escape")
            return int(re.sub(r"\D", "", m.group(1))) if m else None
        except Exception:  # noqa: BLE001
            return None
        finally:
            # menu tài khoản đôi khi không đóng hẳn và che nút thiết lập -> tải lại dự án cho sạch
            if getattr(self, "project_url", None):
                try:
                    self.back_to_project()
                except Exception:  # noqa: BLE001
                    pass

    def check(self) -> None:
        self.page.goto(FLOW_URL, wait_until="domcontentloaded")
        self.page.wait_for_timeout(3000)
        self._guard()
        ok = self.page.get_by_role("button", name=re.compile("New project|Create with Google Flow", re.I)).count()
        acct = self.page.get_by_role("button", name=re.compile("Google Account", re.I)).count()
        log(f"url={self.page.url} | nút tạo dự án: {bool(ok)} | đã đăng nhập: {bool(acct)}")
        if not acct:
            raise FlowNeedsUser("Chưa đăng nhập. Chạy: python flow_client.py login")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "login":
        login()
    elif cmd == "fetch-video" and len(sys.argv) == 4:
        with FlowSession() as s:
            s.open_project(sys.argv[2])
            s.download_video(Path(sys.argv[3]))
    elif cmd == "check":
        with FlowSession() as s:
            s.check()
    else:
        print("Dùng: python flow_client.py login | check | fetch-video <project_url> <out.mp4>")
