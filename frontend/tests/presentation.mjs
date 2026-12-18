import { chromium } from "playwright-core";
import assert from "node:assert/strict";

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM,
  headless: true,
});
const page = await browser.newPage({ baseURL: "http://127.0.0.1:5173" });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.setDefaultTimeout(5000);
async function checkComparison() {
  const slider = page.getByRole("slider", {
    name: "Compare original and sample look",
  });
  const images = page.locator(".sq-photo img");
  assert.equal(await images.count(), 2);
  await images.evaluateAll((nodes) =>
    Promise.all(nodes.map((img) => img.decode())),
  );
  await page.getByRole("button", { name: "Vibrant" }).click();
  await page.locator(".sq-tags").getByText("Vibrant").waitFor();
  await slider.scrollIntoViewIfNeeded();
  const box = await slider.boundingBox();
  assert.ok(box.width > 200 && box.height > 150);
  const y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width * 0.39, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.75, y, { steps: 6 });
  await page.mouse.up();
  const split = Number(await slider.inputValue());
  assert.ok(split > 70 && split < 80, "Drag should move the comparison");
  const edit = await images.last().evaluate((img) => ({
    clip: img.style.clipPath,
    filter: img.style.filter,
  }));
  assert.ok(
    edit.clip.includes(split + "%") && edit.filter.includes("saturate"),
  );
  await slider.press("ArrowLeft");
  assert.equal(Number(await slider.inputValue()), split - 1);
}
async function checkPage(name) {
  await page.getByRole("heading", { level: 1 }).waitFor();
  assert.equal(await page.title(), "Squid · " + name);
  assert.equal(await page.locator("nav .sq-open").getAttribute("href"), "/");
  for (const width of [320, 390, 540, 768, 820, 1090, 1440]) {
    await page.setViewportSize({ width, height: 840 });
    await page.evaluate(() => document.fonts.ready);
    const overflow = await page
      .locator("nav a,main section, h1, footer a, .sq-frame img")
      .evaluateAll((nodes) =>
        nodes
          .filter(
            (n) =>
              n.getBoundingClientRect().right > innerWidth + 1 ||
              n.getBoundingClientRect().left < -1 ||
              n.scrollWidth > n.clientWidth + 2,
          )
          .map((n) => n.outerHTML.slice(0, 75)),
      );
    assert.deepEqual(overflow, [], name + " " + width);
    const links = await page
      .locator("nav a")
      .evaluateAll((nodes) => nodes.map((n) => n.getBoundingClientRect().y));
    assert.equal(links[1], links[2], "Menu alignment " + width);
    if (name !== "FAQ" && (width === 390 || width === 1440)) {
      await checkComparison();
    }
  }
  console.log(name, "passed");
}
try {
  await page.goto("/present/");
  await checkPage("Event photography");
  for (const [name, ratio] of [
    ["Vertical", 9 / 16],
    ["Square", 1],
    ["Landscape", 16 / 9],
  ]) {
    await page.getByRole("button", { name: new RegExp(name) }).click();
    const box = await page.locator(".sq-frame img").boundingBox();
    assert.ok(
      Math.abs(box.width / box.height - ratio) < 0.01,
      JSON.stringify(box),
    );
  }
  await page.getByText("How it works").click();
  await checkPage("Workflow");
  await page.getByRole("navigation").getByText("FAQ").click();
  await checkPage("FAQ");
  await page.locator("summary").first().click();
  await page.locator("details[open] p").waitFor();
  await page.getByRole("link", { name: "Squid home" }).click();
  await page.locator(".sq-sample").waitFor();
  for (const slug of ["workflow", "faq"]) {
    await page.goto("/present/#" + slug);
    await page.waitForURL("**/present/" + slug);
    await page.reload();
    await page.locator('nav [aria-current="page"]').waitFor();
  }
  assert.deepEqual(errors, []);
  console.log("Preview, FAQ, navigation, bookmarks and reload passed");
} finally {
  await browser.close();
}
