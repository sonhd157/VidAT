/**
 * VidAT · probe.mjs — chạy thử một cảnh HTML và báo lỗi JS thật (trang không sẵn sàng, ném lỗi khi vẽ ở vài thời điểm).
 * Dùng: node core/render/probe.mjs <file.html> <duration>   -> in một dòng JSON {ready, errors[]}
 * Chặn mọi yêu cầu ra ngoài localhost như render-video/readcheck.
 */
import { launchHeadlessBrowser, resolveTargetUrl } from "./browser.mjs";
import { startStaticServer, REPO_ROOT } from "./server.mjs";

const [target, durArg] = process.argv.slice(2);
const dur = Number(durArg) || 8;
const errors = new Set();
let ready = false;
let browser = null;
let srv = null;
try {
  const resolved = resolveTargetUrl(target, "", REPO_ROOT);
  srv = await startStaticServer({ rootDir: REPO_ROOT, extraMount: resolved.extraMount });
  browser = await launchHeadlessBrowser();
  const context = await browser.newContext({ viewport: { width: 540, height: 960 } });
  await context.route("**/*", (r) =>
    /^https?:\/\/(127\.0\.0\.1|localhost)[:/]/.test(r.request().url()) ? r.continue() : r.abort(),
  );
  const page = await context.newPage();
  page.on("pageerror", (e) => errors.add(String(e.message).slice(0, 220)));
  page.on("console", (m) => {
    if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.add(`console: ${m.text().slice(0, 200)}`);
  });
  await page.goto(`${srv.baseUrl}${resolved.urlPath}?aspect=${encodeURIComponent(process.argv[4] || "9:16")}&capture=1`, { waitUntil: "load", timeout: 20000 });
  await page.waitForTimeout(1200);
  ready = await page.evaluate(() => window.READY === true);
  if (ready) {
    for (const t of [0.2, dur * 0.25, dur * 0.5, dur * 0.75, Math.max(0, dur - 0.05)]) {
      try {
        await page.evaluate((x) => window.seekTo(x), t);
      } catch (e) {
        errors.add(`t=${t.toFixed(1)}s: ${String(e.message).split("\n")[0].slice(0, 200)}`);
      }
    }
  }
} catch (e) {
  errors.add(String(e.message).split("\n")[0].slice(0, 220));
} finally {
  if (browser) await browser.close().catch(() => {});
  if (srv) await srv.close().catch(() => {});
}
console.log(JSON.stringify({ ready, errors: [...errors].slice(0, 5) }));
