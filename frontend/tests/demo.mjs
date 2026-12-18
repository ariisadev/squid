import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { unzipSync } from "fflate";
import { readFile } from "node:fs/promises";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM,
  headless: true,
});
const page = await browser.newPage({
  baseURL: process.env.DEMO_URL || "http://127.0.0.1:5182",
});
const issues = [];
page.on("pageerror", (e) => issues.push(e.message));
page.on("request", (r) => {
  if (r.method() !== "GET" || r.url().includes("/api/"))
    issues.push(r.method() + r.url().slice(0, 100));
});
page.on("response", (r) => {
  if (r.status() >= 400) issues.push(r.status() + r.url().slice(0, 100));
});
page.setDefaultTimeout(15000);
async function layout() {
  for (const width of [320, 390, 800, 1024, 1440]) {
    await page.setViewportSize({ width, height: 840 });
    await page.evaluate(() => document.fonts.ready);
    const bad = await page
      .locator("main, nav a, main button, .demo-work, .demo-controls")
      .evaluateAll((nodes) =>
        nodes
          .filter(
            (n) =>
              n.getBoundingClientRect().right > innerWidth + 2 ||
              n.getBoundingClientRect().left < -2,
          )
          .map((n) => n.className),
      );
    assert.deepEqual(bad, [], width + " layout");
  }
}
try {
  await page.goto("/");
  await page
    .locator(".sq-sample img")
    .first()
    .evaluate((img) => img.decode());
  await layout();
  await page.getByText("Try Squid").first().click();
  await page.getByText("Try sample photos").waitFor();
  await layout();
  await page.getByText("Try sample photos").click();
  await page.getByText("1 of 2 kept").waitFor();
  await page.locator("canvas").waitFor();
  await layout();
  await page.keyboard.press("k");
  await page.getByText("Possible duplicate").waitFor();
  await page.keyboard.press("r");
  await page.getByText("Distinct frame").waitFor();
  await page.getByText("Monochrome").click();
  await page.locator("canvas").waitFor();
  const file = page.waitForEvent("download");
  await page.getByText(/Download ZIP/).click();
  const items = unzipSync(await readFile(await (await file).path()));
  assert.equal(Object.keys(items).length, 1);
  assert.equal(items["Squid-001.jpg"][0], 255);
  await page.getByText("New set").click();
  await page
    .locator("input[type=file]")
    .setInputFiles(
      fileURLToPath(new URL("../src/assets/alps.png", import.meta.url)),
    );
  await page.getByText("1 of 1 kept").waitFor();
  for (const path of ["/studio", "/present/faq", "/present/workflow"]) {
    await page.goto(path);
    await page.locator("h1").waitFor();
  }
  assert.deepEqual(issues, []);
  console.log(
    "Public demo passed including import, sample, decisions, ZIP, navigation and layout",
  );
} catch (e) {
  console.error((await page.locator("body").innerText()).slice(0, 400), issues);
  throw e;
} finally {
  await browser.close();
}
