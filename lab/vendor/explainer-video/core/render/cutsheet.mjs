/**
 * VidAT · cutsheet.mjs — chụp nhiều khung của trang cutaway trong MỘT lần mở trình duyệt.
 * Dùng: node core/render/cutsheet.mjs <file.html> <thư mục ra> <aspect> <"shot:t,shot:t,...">
 * In một dòng JSON {ready, errors[], info, texts[], files[]}. Chặn mọi yêu cầu ra ngoài localhost.
 */
import fs from "node:fs";
import path from "node:path";
import { launchHeadlessBrowser, resolveTargetUrl } from "./browser.mjs";
import { startStaticServer, REPO_ROOT } from "./server.mjs";

const [target, outDir, aspect = "16:9", list = "0:0"] = process.argv.slice(2);
const errors = new Set(), files = [], texts = [];
let ready = false, info = null, warns = [], browser = null, srv = null;
try {
  const resolved = resolveTargetUrl(target, "", REPO_ROOT);
  srv = await startStaticServer({ rootDir: REPO_ROOT, extraMount: resolved.extraMount });
  browser = await launchHeadlessBrowser();
  const [width, height] = aspect === "9:16" ? [1080, 1920] : [1920, 1080];
  const context = await browser.newContext({ viewport: { width, height } });
  await context.route("**/*", (r) => (/^https?:\/\/(127\.0\.0\.1|localhost)[:/]/.test(r.request().url()) ? r.continue() : r.abort()));
  const page = await context.newPage();
  page.on("pageerror", (e) => { errors.add(String(e.message).slice(0, 300)); page.evaluate(() => { window.BOOT_ERROR = true; }).catch(() => {}); });
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.add(`console: ${m.text().slice(0, 300)}`); });
  await page.goto(`${srv.baseUrl}${resolved.urlPath}?aspect=${encodeURIComponent(aspect)}&capture=1`, { waitUntil: "load", timeout: 30000 });
  await page.waitForFunction(() => window.READY === true || window.BOOT_ERROR, null, { timeout: 25000 }).catch(() => {});
  ready = await page.evaluate(() => window.READY === true);
  if (ready) {
    info = await page.evaluate(() => window.CUT_INFO || null);
    fs.mkdirSync(outDir, { recursive: true });
    for (const [n, item] of list.split(",").entries()) {
      const [shot, t] = item.split(":").map(Number);
      try {
        const rc = await page.evaluate(([s, x]) => { window.SHOT = s; return window.__EXPLAINER_READCHECK__(x); }, [shot, t]);
        texts.push({ shot, t, texts: rc.texts.map((q) => q.text) });
        const f = path.join(outDir, `f${String(n).padStart(2, "0")}.jpg`);
        fs.writeFileSync(f, await page.screenshot({ type: "jpeg", quality: 90 }));
        files.push(f);
      } catch (e) {
        errors.add(`cảnh ${shot} t=${t}: ${String(e.message).split("\n")[0].slice(0, 250)}`);
      }
    }
    warns = await page.evaluate(() => window.CUT_WARN || []);
  }
} catch (e) {
  errors.add(String(e.message).split("\n")[0].slice(0, 300));
} finally {
  if (browser) await browser.close().catch(() => {});
  if (srv) await srv.close().catch(() => {});
}
console.log(JSON.stringify({ ready, warns, errors: [...errors].slice(0, 6), info, texts, files }));
