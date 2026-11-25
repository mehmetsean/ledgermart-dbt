import { createRequire } from "node:module";
import path from "node:path";

const base = process.argv[2];
const pages = process.argv.slice(3);
const toolDir = process.env.BROWSER_CHECK_DIR;
if (!base || pages.length === 0 || !toolDir) {
  console.log("usage: BROWSER_CHECK_DIR=<dir> node site_check.mjs <base url> <page>...");
  process.exit(2);
}
const require = createRequire(path.join(toolDir, "package.json"));
const { chromium } = require("playwright");

const sizes = [
  { name: "desktop", width: 1366, height: 900 },
  { name: "phone", width: 375, height: 800 },
];
const origin = new URL(base).origin;
const shot = process.env.SITE_SHOT_DIR;
const browser = await chromium.launch();
let problems = 0;

for (const size of sizes) {
  for (const name of pages) {
    const context = await browser.newContext({ viewport: { width: size.width, height: size.height } });
    const page = await context.newPage();
    const errors = [];
    const outside = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("request", (req) => {
      const url = req.url();
      if (!url.startsWith(origin) && !url.startsWith("data:") && !url.startsWith("blob:")) outside.push(url);
    });
    await page.goto(base + name, { waitUntil: "networkidle", timeout: 120000 });
    const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    console.log(`${size.name} ${size.width}px ${name}: errors ${errors.length}, outside requests ${outside.length}, overflow ${wide ? "YES" : "no"}`);
    for (const e of errors) console.log(`  error: ${e}`);
    for (const u of outside) console.log(`  outside: ${u}`);
    if (shot && name === "index.html" && size.name === "desktop") {
      await page.screenshot({ path: path.join(shot, "site-home.png") });
    }
    if (shot && name === "walkthrough.html" && size.name === "phone") {
      await page.screenshot({ path: path.join(shot, "site-walkthrough-phone.png") });
    }
    problems += errors.length + outside.length + (wide ? 1 : 0);
    await context.close();
  }
}
await browser.close();
console.log(problems === 0 ? "RESULT: PASS" : `RESULT: ${problems} problems`);
process.exit(problems === 0 ? 0 : 1);
