const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const base = "http://127.0.0.1:" + Number(process.argv[2]);
async function test() {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(3500);
    const errors = [];
    page.on("pageerror", (err) => errors.push(String(err)));
    await page.route("**/*", (route) => {
      if (new URL(route.request().url()).origin === base)
        return route.continue();
      errors.push("external");
      return route.abort();
    });
    const click = (id) => page.locator(id).click();
    const wait = (id) => page.locator(id).waitFor();
    async function shot(name, w = 1280) {
      await page.setViewportSize({ width: w, height: 820 });
      if (process.env.SCREEN_DIR)
        await page.screenshot({
          path: process.env.SCREEN_DIR + "/" + name + ".png",
          fullPage: true,
        });
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    }
    await page.goto(base);
    await wait("#try");
    for (const w of [360, 390, 768, 960, 1440, 1280]) await shot("home" + w, w);
    await click("#rules");
    await click("#close");
    await click("#group");
    await shot("group");
    await click("#batch");
    await wait('[data-answer="room"]');
    await shot("question");
    await page.reload();
    await wait('[data-answer="time"]');
    await shot("question-mobile", 390);
    await click('[data-answer="time"]');
    await wait("#switch");
    assert.match(await page.locator("#yaml").inputValue(), /room: A/);
    await shot("resumed");
    await click("#cancel");
    await click("#dismiss");
    await wait("#auto");
    await click('[data-slot="orbit"]');
    await click("#auto");
    await shot("agent");
    await click("#assist");
    await wait("#switch");
    await click(".trace summary");
    await shot("repair");
    assert.match(await page.locator("#yaml").inputValue(), /room: A/);
    const download = page.waitForEvent("download");
    await click("#save");
    assert.equal((await download).suggestedFilename(), "moves.yaml");
    await page
      .locator("#yaml")
      .fill(
        (await page.locator("#yaml").inputValue()).replace("14:45", "14:30"),
      );
    assert(await page.locator("#assist").isDisabled());
    await click("#verify");
    await wait(".follow:not([open])");
    await click(".follow summary");
    await page.locator("#follow").fill("15分遅らせて");
    await click("#assist");
    await wait(".trace");
    assert.match(await page.locator("#yaml").inputValue(), /14:45/);
    await click("#cancel");
    await click("#dismiss");
    await wait("#manual");
    await click("#manual");
    await click("#try");
    await wait('[data-choice="1"]');
    await shot("conflict");
    await shot("small", 390);
    await shot("back");
    await click("#before");
    await wait('[data-slot="orbit"]:not(.bad)');
    await click("#after");
    await wait('[data-slot="orbit"].bad');
    const yaml = page.locator("#yaml");
    const initial = await yaml.inputValue();
    await yaml.fill(initial.replace("orbit", "ink"));
    await click("#verify");
    await wait("[role=alert]");
    assert(await page.locator('[data-choice="0"]').isDisabled());
    await yaml.fill(initial.replace("14:45", "14:30"));
    await click("#verify");
    await wait("#switch");
    await click("#rows summary");
    assert.deepEqual(
      await page.locator("#rows tbody tr td:nth-child(3)").allTextContents(),
      ["855", "870", "855"],
    );
    await shot("trial");
    await click("#rows summary");
    await yaml.fill(initial);
    await click("#verify");
    await wait('[data-choice="1"]');
    await click('[data-choice="1"]');
    await wait("#switch");
    await click("#switch");
    await click("#apply");
    await click("#confirm");
    await wait("#next");
    await page.reload();
    await wait("#next");
    assert.match(
      await page.locator('.A [data-slot="orbit"]').innerText(),
      /14:45/,
    );
    await click("#history");
    await wait("dialog > details:first-of-type");
    await click("#close");
    await click("#next");
    await click('[data-slot="wave"]');
    await click("#try");
    await wait("#apply");
    await click("#apply");
    await click("#confirm");
    await wait("#next");
    await click("#next");
    await page.setViewportSize({ width: 360, height: 780 });
    await click('[data-slot="orbit"]');
    await page.locator("#query").fill("C室へ移して");
    await click("#try");
    await wait(".red");
    assert.match(await page.locator(".red").innerText(), /収録設備/);
    await click("#cancel");
    await click("#dismiss");
    await wait("#try");
    await page.locator("#query").fill("C室の全枠を15分遅らせて");
    await click("#try");
    await wait("#switch");
    assert.equal(await page.locator(".diff").count(), 3);
    await click("#switch");
    await click("#apply");
    await click("#confirm");
    await wait("#next");
    await shot("mobile", 360);
    assert.deepEqual(errors, []);
    console.log("Chromium OK");
  } finally {
    await browser.close();
  }
}
test().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
