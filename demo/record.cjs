// Records the running app to frames, then ffmpeg makes a silent 1080p video.
// Usage: start the app, then: node demo/record.cjs [url]   (needs Playwright and ffmpeg)
const { chromium } = require(process.env.PLAYWRIGHT_DIR || "playwright");
const { spawnSync } = require("child_process");
const fs = require("fs"), os = require("os"), path = require("path");
const URL = process.argv[2] || "http://127.0.0.1:8000";
const OUT = path.join(__dirname, "demo_raw.mp4"), LENGTH = 118;

const card = (inner) => `<div style="max-width:980px;padding:0 60px">${inner}</div>`;
const INTRO = card(`<div style="display:flex;gap:22px;align-items:center"><img src="logo.svg" width="84"><b style="font-size:66px;letter-spacing:-.03em">HonestOdds</b></div>
<p style="font-size:29px;margin:18px 0 44px;color:#c6d3e3">The goal calculator that checks its own odds</p>
<p class="late" style="font-size:25px;line-height:1.5">Tuition is due in three years. A calculator says you are 87% safe.<br>Was a number like that ever right?</p>`);
const OUTRO = card(`<b style="font-size:46px;letter-spacing:-.02em">What to remember</b>
<p style="font-size:25px;line-height:1.6;margin:22px 0 34px">Past US data only. It cannot foresee a crash.<br>The learned models did not beat the textbook one overall.<br>For learning only. Not investment advice.</p>
<p style="font-size:29px;color:#ffab80;margin:0">Built by Palash Jakhotia</p>`);

(async () => {
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 810 }, deviceScaleFactor: 4 / 3, colorScheme: "light" })).newPage();
  const problems = [];
  page.on("console", (m) => ["error", "warning"].includes(m.type()) && problems.push(m.text()));
  page.on("pageerror", (e) => problems.push(e.message));
  await page.goto(URL);
  await page.waitForFunction(() => document.body.dataset.ready);
  await page.evaluate(async () => {  // warm the model cache so nothing waits on camera
    for (const scenario of ["none", "volatility", "rates", "stale", "corrupt"])
      await fetch("/api/odds", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ as_of: "1999-12", years: 3, pot: 24000, goal: 22000, mix: 0.6, limit: 0.1, scenario }) });
  });
  await page.evaluate((intro) => {
    const s = document.createElement("style");
    s.textContent = `#card{pointer-events:none;position:fixed;inset:0;z-index:50;background:#12263f;color:#fff;display:flex;align-items:center;justify-content:center;transition:opacity .7s}
      .late{opacity:0;transition:opacity .8s}.late.on{opacity:1}#cur{position:fixed;z-index:60;width:24px;height:24px;margin:-3px 0 0 -4px;pointer-events:none;opacity:0}`;
    const c = document.createElement("div"); c.id = "card"; c.innerHTML = intro;
    const p = document.createElement("div"); p.id = "cur";
    p.innerHTML = '<svg viewBox="0 0 24 24" width="24"><path d="M4 3l6 17 2.500-7 7-2.500z" fill="#12263f" stroke="#fff" stroke-width="1.500"/></svg>';
    document.head.append(s); document.body.append(c, p);
    addEventListener("mousemove", (e) => { p.style.left = e.clientX + "px"; p.style.top = e.clientY + "px"; }, true);
  }, INTRO);
  await page.waitForTimeout(400);

  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "frames-")), frames = [];
  const cdp = await page.context().newCDPSession(page);
  cdp.on("Page.screencastFrame", (f) => {
    const file = path.join(dir, String(frames.length).padStart(5, "0") + ".jpg");
    fs.writeFileSync(file, Buffer.from(f.data, "base64"));
    frames.push([file, f.metadata.timestamp]);
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  });
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 94, maxWidth: 1920, maxHeight: 1080, everyNthFrame: 1 });
  const t0 = Date.now();
  const at = async (s) => { const ms = s * 1000 - (Date.now() - t0); if (ms > 0) await page.waitForTimeout(ms); };
  let pos = [1100, 700];
  const go = async (x, y, ms = 650) => {
    const n = Math.round(ms / 25), [a, b] = pos;
    for (let i = 1; i <= n; i++) {
      const k = i / n, e = k * k * (3 - 2 * k);
      await page.mouse.move(a + (x - a) * e, b + (y - b) * e);
      await page.waitForTimeout(16);
    }
    pos = [x, y];
  };
  const click = async (sel) => {
    const b = await page.locator(sel).boundingBox();
    await go(b.x + b.width / 2, b.y + b.height / 2);
    await page.mouse.click(...pos);
  };
  const slide = async (value) => {
    const b = await page.locator("#mix").boundingBox(), now = +(await page.locator("#mix").inputValue());
    const x = (v) => b.x + 8 + (b.width - 16) * v / 100, y = b.y + b.height / 2;
    await go(x(now), y); await page.mouse.down(); await go(x(value), y, 1300); await page.mouse.up();
  };
  const scroll = (y) => page.evaluate((top) => scrollTo({ top, behavior: "smooth" }), y);
  const expect = async (cls) => {  // a recording that missed a click is worthless, so stop
    await page.waitForTimeout(900);
    if (!(await page.locator("#badge." + cls).count())) throw new Error("expected status " + cls);
  };
  const cursor = (v) => page.evaluate((o) => (document.getElementById("cur").style.opacity = o), v);

  // 0:00 intro
  await at(4.5); await page.evaluate(() => document.querySelector(".late").classList.add("on"));
  await at(14.3); await page.evaluate(() => (document.getElementById("card").style.opacity = 0));
  // 0:15 baseline workflow
  await at(15.2); await cursor(1);
  await at(18); await click("#jump button[data-v='1999-12']");
  if ((await page.locator("#asof").inputValue()) !== "1999-12") throw new Error("month button missed");
  await at(26); await slide(100);
  await at(31); await slide(60);
  await at(35); await scroll(500);
  await at(36.5); await go(1150, 330);
  // 0:45 stress
  await at(45); await scroll(0);
  await at(46.5); await click("#stress button[data-v='volatility']"); await expect("held_back");
  await at(60); await click("#stress button[data-v='rates']");
  await at(68); await click("#stress button[data-v='stale']");
  await at(76); await click("#stress button[data-v='corrupt']"); await expect("no_number");
  // 1:25 evidence
  await at(84.3); await click("#stress button[data-v='none']");
  await at(85); await click("nav button[data-tab='record']");
  await go(560, 470);
  const y = (sel) => page.evaluate((s) => document.querySelector(s).getBoundingClientRect().top + scrollY - 90, sel);
  await at(94); await scroll(await y("#costs"));
  await at(96); await go(640, 420);
  // 1:45 outro
  await at(104.4); await cursor(0);
  await page.evaluate((o) => { const c = document.getElementById("card"); c.innerHTML = o; c.style.opacity = 1; }, OUTRO);
  await at(LENGTH);
  await cdp.send("Page.stopScreencast");
  await browser.close();

  const list = frames.map(([f, t], i) => `file '${f}'\nduration ${Math.max(0.001, (i + 1 < frames.length ? frames[i + 1][1] : frames[0][1] + LENGTH) - t).toFixed(4)}`);
  fs.writeFileSync(path.join(dir, "list.txt"), list.join("\n") + `\nfile '${frames.at(-1)[0]}'\n`);
  const r = spawnSync("ffmpeg", ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", path.join(dir, "list.txt"), "-an", "-vf",
    "scale=1920:1080:flags=lanczos,fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-t", String(LENGTH), "-movflags", "+faststart", OUT], { stdio: "inherit" });
  fs.rmSync(dir, { recursive: true });
  console.log(`${frames.length} frames, browser problems: ${problems.length ? problems.join(" | ") : "none"}, ffmpeg exit ${r.status}`);
  process.exit(r.status || (problems.length ? 1 : 0));
})().catch((e) => { console.error(e); process.exit(1); });
