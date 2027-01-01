#!/usr/bin/env node
"use strict";

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const MOD = process.platform === "darwin" ? "Meta" : "Control";
const END_KEY = process.platform === "darwin" ? "Meta+ArrowDown" : "Control+End";

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i];
    if (k.startsWith("--")) {
      const key = k.slice(2);
      const val = argv[i + 1] && !argv[i + 1].startsWith("--") ? argv[++i] : "true";
      args[key] = val;
    }
  }
  return args;
}

async function checkRisk(page) {
  const url = page.url();
  if (
    url.includes("/i/premium_sign_up") ||
    url.includes("/account/access") ||
    url.includes("/i/flow/login")
  ) {
    throw new Error(`Blocked or redirected to unexpected URL: ${url}`);
  }
}

async function openEditor(page, draftUrl) {
  if (draftUrl) {
    await page.goto(draftUrl, { waitUntil: "domcontentloaded", timeout: 40000 });
    await page.waitForSelector('textarea[placeholder="Add a title"]', { timeout: 25000 });
    await page.waitForTimeout(1500);
    return;
  }
  await page.goto("https://x.com/compose/articles", {
    waitUntil: "domcontentloaded",
    timeout: 40000,
  });
  await page.waitForTimeout(3500);
  await checkRisk(page);
  const createBtn = page
    .locator('button[aria-label="create"], [data-testid="empty_state_button_text"]')
    .first();
  await createBtn.waitFor({ state: "visible", timeout: 20000 });
  await createBtn.click();
  await page.waitForURL(/\/compose\/articles\/edit\//, { timeout: 25000 });
  await page.waitForSelector('textarea[placeholder="Add a title"]', { timeout: 20000 });
  await page.waitForTimeout(1500);
}

async function pasteSegmentIntoComposer(page, htmlStr, plainStr) {
  const composer = page.locator('div[data-testid="composer"][role="textbox"]').first();
  await composer.click();
  await page.waitForTimeout(300);

  const beforeLen = await composer.evaluate((el) => (el.innerText || "").trim().length);
  if (beforeLen > 0) {
    await page.keyboard.press(END_KEY);
    await page.waitForTimeout(200);
  }

  // Method A: ClipboardItem(text/html + text/plain) + Cmd/Ctrl+V
  try {
    await page.evaluate(
      async ({ html, plain }) => {
        const item = new ClipboardItem({
          "text/html": new Blob([html], { type: "text/html" }),
          "text/plain": new Blob([plain], { type: "text/plain" }),
        });
        await navigator.clipboard.write([item]);
      },
      { html: htmlStr, plain: plainStr }
    );
    await page.keyboard.press(`${MOD}+v`);
    await page.waitForTimeout(1800);
  } catch (e) {
    console.log("Method A clipboard write error:", e.message);
  }

  let afterLen = await composer.evaluate((el) => (el.innerText || "").trim().length);
  if (afterLen - beforeLen >= Math.floor(plainStr.length * 0.45)) {
    console.log(`Method A (${MOD}+v) succeeded, added chars:`, afterLen - beforeLen);
    return;
  }

  // Method B: synthetic ClipboardEvent('paste')
  console.log("Method A added only", afterLen - beforeLen, "chars; trying Method B synthetic paste...");
  if (afterLen > beforeLen && beforeLen === 0) {
    await page.keyboard.press(`${MOD}+a`);
    await page.keyboard.press("Backspace");
    await page.waitForTimeout(300);
  }
  await page.evaluate(
    ({ html, plain }) => {
      const el = document.querySelector('div[data-testid="composer"][role="textbox"]');
      el.focus();
      const dt = new DataTransfer();
      dt.setData("text/html", html);
      dt.setData("text/plain", plain);
      const ev = new ClipboardEvent("paste", {
        bubbles: true,
        cancelable: true,
        clipboardData: dt,
      });
      el.dispatchEvent(ev);
    },
    { html: htmlStr, plain: plainStr }
  );
  await page.waitForTimeout(1800);

  afterLen = await composer.evaluate((el) => (el.innerText || "").trim().length);
  if (afterLen - beforeLen >= Math.floor(plainStr.length * 0.45)) {
    console.log("Method B (synthetic paste) succeeded, added chars:", afterLen - beforeLen);
    return;
  }

  // Method C: chunked insertText fallback
  console.log("Method B added only", afterLen - beforeLen, "chars; falling back to insertText...");
  if (afterLen > beforeLen && beforeLen === 0) {
    await page.keyboard.press(`${MOD}+a`);
    await page.keyboard.press("Backspace");
    await page.waitForTimeout(300);
  }
  const lines = plainStr.split("\n");
  for (let i = 0; i < lines.length; i++) {
    if (lines[i]) await page.keyboard.insertText(lines[i]);
    if (i < lines.length - 1) await page.keyboard.press("Enter");
  }
  await page.waitForTimeout(1000);
}

async function uploadCover(page, coverPath) {
  console.log("Uploading cover:", coverPath);
  const fileInput = page.locator('input[type="file"][data-testid="fileInput"]').first();
  await fileInput.setInputFiles(coverPath);
  await page.waitForTimeout(3000);
  const applyBtn = page
    .locator('[data-testid="applyButton"], div[role="dialog"] button:has-text("Apply")')
    .first();
  if ((await applyBtn.count()) && (await applyBtn.isVisible())) {
    console.log("Clicking Apply on cover dialog...");
    await applyBtn.click();
    await page.waitForTimeout(4000);
  }
}

async function insertInlineImage(page, imgPath) {
  console.log("Inserting inline image:", imgPath);
  const insertBtn = page.locator('button[aria-label="Add Media"]').first();
  if (!(await insertBtn.count()) || !(await insertBtn.isVisible())) {
    console.log("Insert button not visible");
    return false;
  }
  await insertBtn.click();
  await page.waitForTimeout(800);

  const mediaItem = page.locator('[role="menuitem"]:has-text("Media")').first();
  if (!(await mediaItem.count())) {
    await page.keyboard.press("Escape").catch(() => {});
    return false;
  }
  await mediaItem.click();
  const dlgFile = page.locator('[role="dialog"] input[type="file"]').first();
  await dlgFile.waitFor({ state: "attached", timeout: 8000 });
  await dlgFile.setInputFiles(imgPath);

  await page.waitForTimeout(1500);
  const deadline = Date.now() + 60000;
  while (Date.now() < deadline) {
    const busy = await page.evaluate(() => {
      const hasCancel = [...document.querySelectorAll("button")].some((b) =>
        (b.innerText || "").includes("Cancel upload")
      );
      const hasMask = !!document.querySelector('[data-testid="mask"]');
      const hasDlg = !!document.querySelector('[role="dialog"]');
      return hasCancel || hasMask || hasDlg;
    });
    if (!busy) break;
    await page.waitForTimeout(1000);
  }
  await page.waitForTimeout(1500);
  console.log("Inline image upload finished");
  return true;
}

async function fillArticleContent(page, art, { skipCover = false } = {}) {
  if (art.cover_image && !skipCover) {
    await uploadCover(page, art.cover_image);
  }

  const titleInput = page.locator('textarea[placeholder="Add a title"]').first();
  await titleInput.click();
  await titleInput.fill(art.title);
  await page.waitForTimeout(500);

  const markers = Object.keys(art.inline_images || {});
  if (markers.length === 0) {
    await pasteSegmentIntoComposer(page, art.html, art.plain_text);
    return;
  }

  let remHtml = art.html;
  let remPlain = art.plain_text;
  for (const marker of markers) {
    const htmlTag = `<p>${marker}</p>`;
    const hIdx = remHtml.indexOf(htmlTag);
    const pIdx = remPlain.indexOf(marker);
    const segHtml = hIdx >= 0 ? remHtml.slice(0, hIdx) : remHtml;
    const segPlain = pIdx >= 0 ? remPlain.slice(0, pIdx) : remPlain;
    if (segPlain.trim()) {
      await pasteSegmentIntoComposer(page, segHtml, segPlain);
      await page.keyboard.press("Enter");
    }
    const ok = await insertInlineImage(page, art.inline_images[marker]);
    if (!ok && art.blog_url) {
      await pasteSegmentIntoComposer(
        page,
        `<p><em>（图片见原博客：<a href="${art.blog_url}">${art.blog_url}</a>）</em></p>`,
        `（图片见原博客：${art.blog_url}）`
      );
    }
    remHtml = hIdx >= 0 ? remHtml.slice(hIdx + htmlTag.length) : "";
    remPlain = pIdx >= 0 ? remPlain.slice(pIdx + marker.length) : "";
  }
  if (remPlain.trim()) {
    await pasteSegmentIntoComposer(page, remHtml, remPlain);
  }
}

async function probeAccess(page) {
  await page.goto("https://x.com/compose/articles", {
    waitUntil: "domcontentloaded",
    timeout: 40000,
  });
  await page.waitForTimeout(5000);
  await checkRisk(page);
  const info = await page.evaluate(() => {
    const text = (document.body ? document.body.innerText : "").slice(0, 1500);
    const hasWrite = !!document.querySelector(
      '[data-testid="empty_state_button_text"], button[aria-label="create"]'
    );
    const hasArticlesLink = !!document.querySelector('a[href="/compose/articles"]');
    const acctBtn = document.querySelector('[data-testid="SideNav_AccountSwitcher_Button"]');
    const account = acctBtn ? (acctBtn.innerText || "").replace(/\s+/g, " ").trim() : "";
    return { url: location.href, account, hasWrite, hasArticlesLink, text };
  });
  console.log(JSON.stringify(info, null, 2));
  if (!info.hasWrite) {
    throw new Error("X Articles write button not found (account may lack Basic/Premium Articles access)");
  }
}

async function listPublished(page, outDir) {
  await page.goto("https://x.com/compose/articles", {
    waitUntil: "domcontentloaded",
    timeout: 40000,
  });
  await page.waitForTimeout(3500);
  await checkRisk(page);
  const pubTab = page.locator('a[role="tab"]:has-text("Published")').first();
  await pubTab.click();
  await page.waitForTimeout(3500);
  await page.screenshot({ path: path.join(outDir, "published_list.png"), fullPage: false });
  const items = await page.evaluate(() => {
    const main = document.querySelector("main") || document.body;
    const links = [...main.querySelectorAll('a[href*="/compose/articles/edit/"]')].map((a) => ({
      href: a.getAttribute("href"),
      text: (a.innerText || "").trim(),
    }));
    return links;
  });
  console.log(JSON.stringify(items, null, 2));
  return items;
}

async function runSingleArticle(page, articles, outDir, idx, mode, draftUrl, refill) {
  const art = articles.find((a) => a.index === idx);
  if (!art) throw new Error(`Article index ${idx} not found`);

  console.log(`\n=== [${idx}] ${art.slug} ===`);
  await openEditor(page, draftUrl);
  const composer = page.locator('div[data-testid="composer"][role="textbox"]').first();
  const existingTitle = await page
    .locator('textarea[placeholder="Add a title"]')
    .first()
    .inputValue()
    .catch(() => "");
  const existingBodyLen = await composer
    .evaluate((el) => (el.innerText || "").trim().length)
    .catch(() => 0);

  if (!draftUrl || existingBodyLen < Math.floor(art.plain_text.length * 0.5) || !existingTitle.trim() || refill) {
    if (refill && existingBodyLen > 0) {
      await composer.click();
      await page.keyboard.press(`${MOD}+a`);
      await page.keyboard.press("Backspace");
      await page.waitForTimeout(500);
    }
    const hasCoverAlready = await page.evaluate(() =>
      [...document.querySelectorAll('img[src*="pbs.twimg.com/media"]')].some(
        (img) => !img.closest('[data-testid="composer"]')
      )
    );
    await fillArticleContent(page, art, { skipCover: hasCoverAlready });
  } else {
    console.log("Draft already populated, len=", existingBodyLen);
  }

  await page.waitForTimeout(4000);
  const bodyText = await composer.evaluate((el) => (el.innerText || "").trim());
  const pubBtn = page.locator('button:has-text("Publish")').first();
  const pubDisabled = await pubBtn.isDisabled();
  console.log("DRAFT_URL:", page.url());
  console.log("BODY_LEN:", bodyText.length, "EXPECTED_MIN:", Math.floor(art.plain_text.length * 0.65));
  console.log("PUBLISH_DISABLED:", pubDisabled);

  if (bodyText.length < Math.floor(art.plain_text.length * 0.65)) {
    await page.screenshot({ path: path.join(outDir, `article${idx}_short_err.png`), fullPage: false });
    throw new Error(`Body too short (${bodyText.length} < ${Math.floor(art.plain_text.length * 0.65)})`);
  }

  if (mode === "preview") {
    const shot = path.join(outDir, `article${idx}_preview.png`);
    await page.screenshot({ path: shot, fullPage: false });
    console.log("PREVIEW_SCREENSHOT:", shot);
    return page.url();
  }

  if (pubDisabled) {
    throw new Error("Publish button is disabled");
  }
  await page.screenshot({ path: path.join(outDir, `article${idx}_before_publish.png`), fullPage: false });
  await pubBtn.click();
  await page.waitForTimeout(2500);

  const confirmBtn = page
    .locator(
      '[role="dialog"] button:has-text("Publish"), [data-testid="sheetDialog"] button:has-text("Publish"), [role="dialog"] button:has-text("Confirm")'
    )
    .last();
  await confirmBtn.waitFor({ state: "visible", timeout: 10000 });
  await confirmBtn.click();
  await page.waitForTimeout(8000);

  const publishedUrl = page.url();
  console.log(`PUBLISHED [${idx}] URL:`, publishedUrl);
  await page.screenshot({ path: path.join(outDir, `article${idx}_after_publish.png`), fullPage: false });

  const maybeLater = page.locator('button:has-text("Maybe Later")').first();
  if ((await maybeLater.count()) && (await maybeLater.isVisible().catch(() => false))) {
    await maybeLater.click().catch(() => {});
    await page.waitForTimeout(500);
  }
  return publishedUrl;
}

(async () => {
  const args = parseArgs(process.argv);
  const mode = args.mode || "probe";
  const outDir = path.resolve(args["out-dir"] || "/tmp/blog-to-x");
  fs.mkdirSync(outDir, { recursive: true });
  const articlesPath = path.resolve(args.articles || path.join(outDir, "articles.json"));
  const headless = args.headless !== "false";
  const channel = args.channel || "chrome";

  const rawStdin = fs.readFileSync(0, "utf8");
  const authData = JSON.parse(rawStdin);

  const launchOpts = {
    channel,
    headless,
    args: ["--disable-blink-features=AutomationControlled"],
  };
  if (args.proxy) launchOpts.proxy = { server: args.proxy };

  const browser = await chromium.launch(launchOpts);
  const ctxOpts = {
    storageState: authData.state,
    viewport: { width: 1440, height: 900 },
    permissions: ["clipboard-read", "clipboard-write"],
  };
  if (args["use-remote-ua"] === "true" && authData.ua) ctxOpts.userAgent = authData.ua;

  const ctx = await browser.newContext(ctxOpts);
  const page = await ctx.newPage();

  try {
    if (mode === "probe") {
      await probeAccess(page);
      return;
    }
    if (mode === "list-published") {
      await listPublished(page, outDir);
      return;
    }

    const articles = JSON.parse(fs.readFileSync(articlesPath, "utf8"));
    if (mode === "publish-batch") {
      const indices = (args.indices || articles.map((a) => a.index).join(","))
        .split(",")
        .map((s) => parseInt(s.trim(), 10));
      const delaySec = parseInt(args.delay || "30", 10);
      const results = [];
      for (let i = 0; i < indices.length; i++) {
        const idx = indices[i];
        const url = await runSingleArticle(page, articles, outDir, idx, "publish", null, false);
        results.push({ index: idx, url });
        if (i < indices.length - 1) {
          console.log(`Waiting ${delaySec}s before next article...`);
          await page.waitForTimeout(delaySec * 1000);
        }
      }
      console.log("BATCH_RESULTS:", JSON.stringify(results));
      return;
    }

    const idx = parseInt(args.index || "1", 10);
    await runSingleArticle(
      page,
      articles,
      outDir,
      idx,
      mode,
      args["draft-url"] || null,
      args.refill === "true"
    );
  } finally {
    await browser.close();
  }
})();
