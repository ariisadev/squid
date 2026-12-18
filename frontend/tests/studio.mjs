import { chromium } from "playwright-core";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM,
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1366, height: 840 } });

const ui = "http://127.0.0.1:5173";
const calls = [];
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("response", (r) => {
  if (r.status() >= 400) console.log("HTTP", r.status(), r.url());
});
page.setDefaultTimeout(15000);
const btn = (name) => page.getByRole("button", { name, exact: true });

const layout = async (label) => {
  let issues = [];
  for (const width of [320, 390, 768, 1366]) {
    await page.setViewportSize({ width, height: 840 });
    const info = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      ...Array.from(document.querySelectorAll(".meta,.bar,.steps,.tabs"))
        .filter((el) => el.offsetWidth && el.scrollWidth > el.clientWidth + 4)
        .map(
          (el) => el.className + ":" + el.scrollWidth + ">" + el.clientWidth,
        ),
    ]);
    if (info[0] > width || info.length > 1) issues.push([width, ...info]);
  }
  assert.deepEqual(issues, [], label);
};
try {
  await page.goto(ui);
  await page.getByText("New Shoot", { exact: true }).click();
  await page.getByPlaceholder("Untitled shoot").fill("Review · local sample");
  const buffer = readFileSync(process.env.SAMPLE_PNG);
  await page.locator("input[type=file]").setInputFiles(
    ["first.png", "second.png"].map((name) => ({
      name,
      mimeType: "image/png",
      buffer,
    })),
  );
  await page.getByText("Continue to analysis").click();
  await page.getByText("Analyze 2 photos").waitFor();
  await layout("analysis");
  await page.locator("select[name=mode]").selectOption("assisted");
  await page.locator("select[name=style]").selectOption("cinematic");
  await btn("Start analysis").click();
  await page.getByText("Analysis complete").waitFor();
  await layout("cull");
  console.log("Culling", await page.locator(".tabs").innerText());
  page.on("request", (r) =>
    calls.push(r.method() + " " + new URL(r.url()).pathname),
  );
  const rail = (s) => page.locator('.rail a[href*="/' + s + '"]').click();
  const strip = page.locator(".strip a");
  const activePhoto = (index) =>
    page.locator(`.strip a:nth-child(${index})[aria-current=true]`).waitFor();
  await strip.first().click();
  await activePhoto(1);
  await btn("Keep").click();
  await activePhoto(2);
  await page.keyboard.press("r");
  await activePhoto(1);
  await page.locator('.strip a:nth-child(2) [aria-label="Rejected"]').waitFor();
  await btn("Preview").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Reject" }).click();
  await dialog.getByText("second.png").waitFor();
  await page.keyboard.press("k");
  await dialog.getByText("first.png").waitFor();
  await btn("Close").click();
  await rail("edit");
  await activePhoto(1);
  await btn("Keep").click();
  await activePhoto(2);
  await btn("Keep").click();
  await activePhoto(1);
  console.log("Review, fullscreen and editor auto-advance passed");
  await layout("editor");
  const slider = page.getByLabel("exposure", { exact: true });
  await page.getByText("Saved", { exact: true }).waitFor();
  const pixels = () =>
    page.locator("img[alt=After]").evaluate(async (img) => {
      await img.decode();
      const c = document.createElement("canvas");
      c.width = 32;
      c.height = 32;
      let ctx = c.getContext("2d");
      ctx.drawImage(img, 0, 0, 32, 32);
      return ctx.getImageData(0, 0, 32, 32).data.reduce((a, b) => a + b, 0);
    });
  const baseline = await pixels();
  await slider.press("End");
  await page.getByText("Unsaved draft", { exact: true }).waitFor();
  assert.notEqual(baseline, await pixels());
  const count = calls.length;
  await strip.first().press("ArrowRight");
  await page.locator(".strip a:nth-child(2)[aria-current=true]").waitFor();
  assert.notEqual(await slider.inputValue(), "2");
  await strip.first().click();
  await page.locator(".strip a:first-child[aria-current=true]").waitFor();
  assert.equal(await slider.inputValue(), "2");
  assert.equal(
    calls
      .slice(count)
      .filter(
        (s) =>
          s.startsWith("GET") && /\/(health|projects|photos|jobs)$/.test(s),
      ).length,
    0,
  );
  await page.keyboard.press("Control+z");
  assert.notEqual(await slider.inputValue(), "2");
  await page.keyboard.press("Control+Shift+z");
  assert.equal(await slider.inputValue(), "2");
  await btn("Reset").click();
  await page.keyboard.down("b");
  await page
    .locator(".tools button[aria-pressed=true]")
    .filter({ hasText: "Before" })
    .waitFor();
  await page.keyboard.up("b");
  await btn("100%").click();
  await page.waitForFunction(
    (width) => document.querySelector("img[alt=After]")?.naturalWidth === width,
    buffer.readUInt32BE(16),
  );
  const viewport = page.locator(".magnified");
  const bounds = await viewport.boundingBox();
  await page.mouse.move(bounds.x + 300, bounds.y + 150);
  await page.mouse.down();
  await page.mouse.move(bounds.x + 100, bounds.y + 150, { steps: 6 });
  await page.mouse.up();
  assert.ok(await viewport.evaluate((el) => el.scrollLeft > 0));
  await btn("Fit").click();
  await page.locator(".assistant > summary").click();
  const ask = async (instruction) => {
    await page.getByLabel("Instruction", { exact: true }).fill(instruction);
    await page.locator(".assistant input[type=checkbox]").last().check();
    await btn("Preview instruction").click();
    await page.getByText("Unsaved draft", { exact: true }).waitFor();
  };
  await ask("Warm the shadows");
  assert.notEqual(baseline, await pixels());
  await btn("Apply").click();
  await page.getByText("Edits saved.").waitFor();
  await page.locator(".assistant input[type=checkbox]").first().check();
  await ask("Reduce highlights across selection");
  await btn("Apply set").click();
  await page.getByText("Grade applied to 2 photos.").waitFor();
  await rail("cull");
  await page.locator(".review").waitFor();
  await rail("edit");
  assert.equal(
    await page.getByLabel("highlights", { exact: true }).inputValue(),
    "-0.4",
  );
  console.log(
    "Draft pixels, filmstrip, undo, redo, reset, full zoom, assisted save, batch, navigation passed",
  );
  await rail("export");
  await page.getByText(/Export full-resolution/).click();
  await page.locator("button.download").first().waitFor();
  await page.locator("[name=duration]").selectOption("15");
  await page.locator("[name=fps]").selectOption("24");
  await page.locator("[name=title]").fill("Squid Linz");
  await page
    .locator("[name=music]")
    .setInputFiles(process.env.SQUID_DATA + "/tone.wav");
  await page.getByText(/Render aftermovie/).click();
  await page.locator("button.download").nth(1).waitFor({ timeout: 135000 });
  const download = page.waitForEvent("download");
  await page
    .locator("button.download")
    .filter({ hasText: "Download ZIP" })
    .click();
  assert.equal((await download).suggestedFilename(), "Squid.zip");
  console.log("ZIP & VIDEO", await page.locator(".delivery").innerText());
  await rail("edit");
  const previous = await page
    .locator(".strip a[aria-current=true]")
    .getAttribute("title");
  await btn("Reject").click();
  await page
    .locator(".strip a[aria-current=false] [aria-label=Rejected]")
    .waitFor();
  assert.notEqual(
    await page.locator(".strip a[aria-current=true]").getAttribute("title"),
    previous,
  );
  await rail("export");
  await page.getByText("Previous snapshots").waitFor();
  assert.equal(
    await page.getByText("Current selection and saved edits").count(),
    0,
  );
  assert.deepEqual(errors, []);
} catch (e) {
  console.log((await page.locator("body").innerText()).slice(0, 1600), errors);
  throw e;
} finally {
  await browser.close();
}
