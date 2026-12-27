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
    await wait("#planGoal");
    for (const w of [360, 390, 768, 960, 1440, 1280]) await shot("home" + w, w);
    await page.setViewportSize({ width: 360, height: 740 });
    await page.locator("#jump").press("Enter");
    assert(await page.locator("aside:focus").count());
    await click("#backBoard");
    assert(await page.locator("main:focus").count());
    await page.setViewportSize({ width: 1280, height: 820 });
    await click("#manual");
    await page.locator("#query").fill("15分早めて");
    await click("#auto");
    await click("#manual");
    assert.equal(await page.locator("#query").inputValue(), "15分早めて");
    await page.locator("#query").fill("デザインシステムを30分遅らせて");
    await click("#rules");
    await click("#close");
    await click("#group");
    await shot("group");
    await click(".bounds summary");
    await page.check('[name="fixed"][value="orbit"]');
    await shot("bounds", 390);
    await page.uncheck('[name="fixed"][value="orbit"]');
    await page.setViewportSize({ width: 1280, height: 820 });
    await click("#batch");
    await wait('[data-answer="room"]');
    await shot("question");
    await page.reload();
    await wait('[data-answer="time"]');
    await shot("question-mobile", 390);
    await click('[data-answer="room"]');
    await wait("#switch");
    assert.match(await page.locator("#yaml").inputValue(), /14:30/);
    await wait("aside:focus");
    await shot("resumed");
    await click("#switch");
    await click("#apply");
    assert.match(
      await page.locator("dialog").innerText(),
      /版 2[\s\S]*会場維持[\s\S]*15分早い/,
    );
    await shot("confirmation");
    await click("#close");
    await click("#cancel");
    await click("#history");
    assert.match(await page.locator("dialog").textContent(), /15分早い/);
    await click("#close");
    await click("#cancel");
    await click("#dismiss");
    await wait("#auto");
    await click('[data-slot="orbit"]');
    await click("#auto");
    await shot("agent");
    await click("#chainMode");
    await shot("goal");
    await click("#triple");
    await page.selectOption("#nextLimit", "30");
    await click("#planGoal");
    await wait("[data-permit]");
    assert.match(
      await page.locator("[data-permit] strong").innerText(),
      /音をかたちにする/,
    );
    await shot("third");
    await page.reload();
    await click("[data-permit]");
    await wait("#switch");
    assert.equal(await page.locator(".diff").count(), 3);
    await shot("third-accepted");
    await click("#cancel");
    await click("#dismiss");
    await wait("#planGoal");
    await click("#triple");
    await page.selectOption("#nextLimit", "30");
    await page.selectOption("#thirdLimit", "15");
    await page.selectOption("#earlier", "30");
    await click(".ranking summary");
    await click('[data-ranking="変更枠を最小化"]');
    await click("#planGoal");
    await wait(".is-picked");
    assert.match(await page.inputValue("#yaml"), /14:30/);
    assert.match(await page.innerText(".deviation"), /30分早い/);
    await shot("ranked");
    await shot("ranked-mobile", 360);
    await click(".picked summary");
    await click('[data-rerank="start_gap"]');
    await page.waitForFunction(() =>
      document.querySelector(".is-picked")?.textContent.includes("15:00"),
    );
    assert.equal(await page.locator(".diff").count(), 3);
    await click("#cancel");
    await click("#dismiss");
    await wait("#planGoal");
    await click("#triple");
    await click("#planGoal");
    await click("[data-retime]");
    await wait("#switch");
    assert.equal(await page.locator(".diff").count(), 1);
    await click("#cancel");
    await click("#dismiss");
    await wait("#planGoal");
    await click("#planGoal");
    await wait('[data-permit="next"]');
    await shot("permission");
    await page.reload();
    await wait('[data-permit="next"]');
    await click(".compare summary");
    await click('[data-see="1"]');
    assert.match(await page.locator(".compare").innerText(), /15:45/);
    await shot("permission360", 360);
    await click('[data-see="0"]');
    assert.match(await page.locator(".compare").innerText(), /15:30/);
    await click('[data-permit="next"]');
    await wait("#switch");
    assert.match(await page.locator("#yaml").inputValue(), /15:45/);
    await shot("chain");
    await click("#cancel");
    await click("#dismiss");
    await wait("#chainMode");
    await click("#chainMode");
    await page.selectOption("#nextLimit", "15");
    await click("#planGoal");
    await wait("#switch");
    await click("#cancel");
    await click("#dismiss");
    await click("#auto");
    await page.uncheck("#rooms");
    await page.uncheck("#flex");
    await click("#assist");
    await wait('[data-permit="room"]');
    await click('[data-permit="room"]');
    await wait("#switch");
    await click("#cancel");
    await click("#dismiss");
    await wait("#assist");
    await page.check("#flex");
    await page.uncheck("#rooms");
    await click("#manual");
    await click("#auto");
    assert.equal(await page.isChecked("#rooms"), false);
    await page.check("#rooms");
    await click('[data-prompt*="相談"]');
    await click("#assist");
    await wait(".decision");
    await shot("decision");
    await page.reload();
    await wait(".decision");
    await shot("decision360", 360);
    await click('[data-answer="1"]');
    await wait(".answered");
    await shot("picked");
    const modify = async () => {
      const field = page.locator("#yaml");
      await field.fill(
        (await field.inputValue())
          .replace("room: B", "room: A")
          .replace("14:30", "14:45"),
      );
      await click("#verify");
      await wait('[data-answer="confirm"]');
      assert.doesNotMatch(await page.locator("aside").innerText(), /回答済み/);
    };
    await modify();
    await shot("changed");
    await click("#restore");
    await wait("#switch");
    assert.match(await page.locator("#yaml").inputValue(), /14:30/);
    await modify();
    await click('[data-answer="confirm"]');
    await wait("#switch");
    assert.match(await page.locator("#yaml").inputValue(), /14:45/);
    await click("#switch");
    await click("#apply");
    await shot("decision-review");
    assert.doesNotMatch(await page.locator("dialog").innerText(), /回答済み/);
    assert.match(await page.locator("dialog").innerText(), /手修正を確認済み/);
    await click("#close");
    await click("#cancel");
    await click("#cancel");
    await click("#dismiss");
    await click("#auto");
    await wait("#assist");
    await page.locator("#query").fill("30分遅らせて、時刻優先で別室も可");
    await click("#assist");
    await wait("#switch");
    await click(".trace summary");
    await shot("repair");
    await click(".locked summary");
    assert.match(
      await page.locator(".locked pre").innerText(),
      /intent:[\s\S]*delegation:/,
    );
    await shot("contract");
    await click(".locked summary");
    assert.match(await page.locator("#yaml").inputValue(), /room: A/);
    const download = page.waitForEvent("download");
    await click("#save");
    const file = await download;
    assert.equal(file.suggestedFilename(), "moves.yaml");
    const raw = require("node:fs").readFileSync(await file.path(), "utf8");
    assert.match(
      raw,
      /moves:[\s\S]*intent:[\s\S]*constraints:[\s\S]*delegation:/,
    );
    const importDoc = (doc) =>
      page.locator("#import").setInputFiles({
        name: "moves.yaml",
        mimeType: "text/yaml",
        buffer: Buffer.from(doc),
      });
    await importDoc(raw.replace("limit: 30", "limit: 60"));
    await wait("[role=alert]");
    assert.match(await page.locator("[role=alert]").innerText(), /委任条件/);
    await importDoc(raw.replace("14:45", "14:30"));
    await wait("#revert");
    await click("#revert");
    await page
      .locator("#yaml")
      .fill(
        (await page.locator("#yaml").inputValue()).replace("14:45", "14:30"),
      );
    assert(await page.locator("#assist").isDisabled());
    let resume;
    const hold = new Promise((resolve) => {
      resume = resolve;
    });
    await page.route(
      "**/desk",
      async (route) => {
        await hold;
        await route.continue();
      },
      { times: 1 },
    );
    await click("#verify");
    await wait("aside[inert]");
    await page.keyboard.type("xyz");
    assert.doesNotMatch(await page.locator("#yaml").inputValue(), /xyz/);
    resume();
    await wait(".follow:not([open])");
    await importDoc(raw);
    await wait("[role=alert]");
    assert.match(
      await page.locator("[role=alert]").innerText(),
      /版または委任条件/,
    );
    assert.match(await page.inputValue("#yaml"), /14:30/);
    await click(".follow summary");
    await page.locator("#follow").fill("15分遅らせて");
    await click("#assist");
    await wait("aside:not([inert]) .follow[open]");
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
    await wait('#yaml[aria-invalid="true"]');
    assert.match(await page.locator("#status").innerText(), /操作ID/);
    assert(await page.locator('[data-choice="0"]').isDisabled());
    await page.locator("#import").setInputFiles({
      name: "moves.yaml",
      mimeType: "text/yaml",
      buffer: Buffer.from(initial.replace("14:45", "14:30")),
    });
    await wait("#status .patch ins");
    await shot("working");
    await click("#revert");
    assert.equal(await yaml.inputValue(), initial);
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
