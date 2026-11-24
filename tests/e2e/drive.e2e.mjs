// End-to-end check of a full Go Long drive against the in-browser mock API.
//
//   NEXT_PUBLIC_MOCK_API=1 npm run dev          # or: build + start with the same env
//   node tests/e2e/drive.e2e.mjs                # BASE_URL defaults to http://localhost:3000
//
// Plays a complete daily drive at 390x844 and 1280x800 (correct answer, a name
// that does not fit the question: warned about and never submitted, delay of
// game via the ?clock= test hook, a knee, a failed-then-retried submission),
// checks the summary and the share text, checks that reloading cannot reset the
// play clock, runs a practice play in which the server refuses the first pick,
// and writes screenshots to tests/e2e/screenshots/.
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..");
const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const SHOTS = join(here, "screenshots");
const CLOCK = 5;
mkdirSync(SHOTS, { recursive: true });

const readJson = (p) => JSON.parse(readFileSync(join(root, p), "utf8"));
const bank = [0, 1].flatMap((n) => readJson(`data/fixtures/bank/shards/${n}.json`).questions);
const fileFor = { player: "players", team: "teams", coach: "coaches", college: "colleges", season: "seasons", superbowl: "superbowls" };
const universe = Object.fromEntries(
  Object.values(fileFor).map((f) => [f, readJson(`data/fixtures/universe/${f}.json`).rows]),
);
/** Seasons and Super Bowls are found by their exact number only. */
const exactSearch = (type) => type === "season" || type === "superbowl";

/** Names that appear once in a universe, so the suggestion is unambiguous. */
function uniqueNames(type) {
  const counts = new Map();
  for (const r of universe[fileFor[type]]) counts.set(r[1], (counts.get(r[1]) ?? 0) + 1);
  return new Map(universe[fileFor[type]].filter((r) => counts.get(r[1]) === 1).map((r) => [r[0], r[1]]));
}

function questionFor(prompt) {
  const q = bank.find((x) => x.prompt === prompt.trim());
  if (!q) throw new Error(`Prompt not in fixtures: ${prompt}`);
  return q;
}

function pickCorrect(q, which) {
  const names = uniqueNames(q.entityType);
  const ok = q.answers.filter(([id]) => names.has(id));
  const a = which === "rare" ? ok[ok.length - 1] : ok[0];
  return names.get(a[0]);
}

/** The best-known entity of the question's type that is not one of its answers. */
function pickWrong(q) {
  const accepted = new Set(q.answers.map((a) => a[0]));
  const names = uniqueNames(q.entityType);
  for (const [id, name] of names) if (!accepted.has(id) && (name.length > 6 || exactSearch(q.entityType))) return name;
  throw new Error("no wrong answer available");
}

const failures = [];
function check(cond, message) {
  if (cond) console.log(`  ok  ${message}`);
  else {
    console.log(`  FAIL ${message}`);
    failures.push(message);
  }
}

async function answerWith(page, name, tag) {
  const box = page.getByRole("combobox");
  await box.click();
  // Type a slightly mangled query to exercise fuzzy matching on longer names.
  const query = name.toLowerCase();
  await box.pressSequentially(query.slice(0, Math.min(query.length, 9)), { delay: 25 });
  const option = page.getByRole("option").filter({ hasText: name }).first();
  if (!(await option.isVisible().catch(() => false))) {
    await box.fill(query);
  }
  await option.waitFor({ timeout: 8000 });
  if (tag) await page.screenshot({ path: join(SHOTS, `${tag}-suggestions.png`) });
  await option.click();
  await page.getByRole("button", { name: "Lock it in" }).waitFor();
}

/**
 * Type a name that does not fit the question: it is not offered, the box says
 * why, and Enter submits nothing but makes the warning stick.
 */
async function tryNotApplicable(page, q, tag) {
  const name = pickWrong(q);
  const box = page.getByRole("combobox");
  await box.click();
  await box.fill(name);
  const inline = page.getByTestId("answer-not-applicable");
  await inline.waitFor({ timeout: 8000 });
  const inlineText = (await inline.innerText()).replace(/\s+/g, " ");
  check(inlineText.includes(name) && /applicable answer for this question/.test(inlineText), `"${name}" is flagged as not applicable while typing`);
  const exactOption = page.getByRole("option").filter({ has: page.getByText(name, { exact: true }) });
  check((await exactOption.count()) === 0, `"${name}" is not offered as a suggestion`);
  if (tag) await page.screenshot({ path: join(SHOTS, `${tag}-05-not-applicable.png`) });

  await box.press("Enter");
  const alert = page.getByTestId("answer-warning");
  await alert.waitFor({ timeout: 4000 });
  const alertText = (await alert.innerText()).replace(/\s+/g, " ");
  check((await alert.getAttribute("role")) === "alert" && alertText.includes(name), `Enter keeps the warning on screen: "${alertText}"`);
  await page.waitForTimeout(500);
  check((await page.getByRole("button", { name: "Lock it in" }).count()) === 0, "Enter on a name that does not fit selects nothing");
  check((await page.locator("#result-title").count()) === 0, "the play is still open after the warning");
  check((await page.getByRole("timer").count()) === 1, "the play clock is still running");
  if (tag) await page.screenshot({ path: join(SHOTS, `${tag}-05b-warning.png`) });

  // Typing again clears the warning.
  await box.fill("");
  check((await alert.count()) === 0, "the warning clears when the query changes");
}

async function waitForResult(page) {
  await page.locator("#result-title").waitFor({ timeout: 15000 });
  await page.waitForTimeout(1400); // let the count-up and the ball finish
}

async function runDrive(browser, viewport, tag) {
  console.log(`\n${tag} (${viewport.width}x${viewport.height})`);
  const context = await browser.newContext({ viewport, deviceScaleFactor: 1 });
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));

  await page.goto(`${BASE}/?clock=${CLOCK}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Start drive" }).waitFor();
  check(await page.getByText(/Game #\d+ ·/).isVisible(), "landing shows game number and date");
  check((await page.getByRole("timer").count()) === 0, "play clock not running before the snap");
  await page.screenshot({ path: join(SHOTS, `${tag}-01-landing.png`), fullPage: true });

  await page.getByRole("button", { name: "Start drive" }).click();
  const expected = [];
  const plan = ["rare", "blocked", "timeout", "knee", "common"];
  for (let i = 0; i < plan.length; i++) {
    const prompt = await page.locator("#play-prompt").textContent();
    const q = questionFor(prompt);
    check(await page.getByText(`Play ${i + 1} of 5`).first().isVisible(), `play ${i + 1}: indicator shown (${q.id})`);
    const action = plan[i];
    if (action === "rare" || action === "common" || action === "blocked") {
      if (action === "blocked") await tryNotApplicable(page, q, tag);
      const name = pickCorrect(q, action === "rare" ? "rare" : "common");
      await answerWith(page, name, i === 0 ? `${tag}-02-play1` : undefined);
      if (i === 0) await page.screenshot({ path: join(SHOTS, `${tag}-03-lock-in.png`) });
      if (action === "common") {
        // Simulate a dropped connection: the submission fails, then succeeds on retry.
        await page.evaluate(() => (window.__goLongMockFail = 1));
        await page.getByRole("button", { name: "Lock it in" }).click();
        await page.getByRole("button", { name: "Send again" }).waitFor({ timeout: 8000 });
        await page.screenshot({ path: join(SHOTS, `${tag}-07-retry.png`) });
        check(true, "failed submission shows a retry affordance");
        await page.getByRole("button", { name: "Send again" }).click();
      } else {
        await page.getByRole("button", { name: "Lock it in" }).click();
      }
      await waitForResult(page);
      const yardsText = await page.locator("#result-title").textContent();
      const yards = Number(/(\d+) yards/.exec(yardsText)?.[1]);
      check(yards >= 1 && yards <= 20, `play ${i + 1}: correct answer gains ${yards} yards`);
      check(await page.getByText(/of players said this/).isVisible(), `play ${i + 1}: rarity line shown`);
      check(await page.getByText(/(Based on [\d,]+ answers?)|(estimated from how well known)/).isVisible(), `play ${i + 1}: basis line shown`);
      expected.push(yards);
      if (i === 0) await page.screenshot({ path: join(SHOTS, `${tag}-04-result-correct.png`), fullPage: true });
    } else if (action === "timeout") {
      await page.getByRole("timer").waitFor();
      await page.waitForTimeout(1500);
      await page.screenshot({ path: join(SHOTS, `${tag}-06-clock-urgent.png`) });
      await page.locator("#result-title").waitFor({ timeout: (CLOCK + 10) * 1000 });
      await page.waitForTimeout(800);
      check((await page.locator("#result-title").textContent()).includes("Delay of Game"), "expired clock is Delay of Game");
      expected.push(0);
    } else if (action === "knee") {
      await page.getByRole("button", { name: "Take a knee" }).click();
      await page.getByRole("button", { name: /Tap again to take a knee/ }).click();
      await waitForResult(page);
      check((await page.locator("#result-title").textContent()).includes("Took a Knee"), "knee is Took a Knee");
      expected.push(0);
    }
    const next = page.getByRole("button", { name: i < 4 ? /Next play/ : "See the final drive" });
    await next.click();
  }

  await page.locator("#summary-title").waitFor();
  await page.waitForTimeout(1500);
  const total = expected.reduce((a, b) => a + b, 0);
  const pageText = await page.locator("main").innerText();
  check(pageText.includes(`${total}\nyds`) || pageText.includes(`${total}yds`) || pageText.includes(`${total} yds`), `summary total is ${total}`);
  check(/out-gained/.test(pageText) && /average yards today/.test(pageText), "summary shows beat % and day average");
  check(/Next game kicks off in/.test(pageText), "countdown to next game shown");
  await page.screenshot({ path: join(SHOTS, `${tag}-08-summary.png`), fullPage: true });

  await page.getByRole("button", { name: /Share result/ }).click();
  await page.getByText(/Copied to clipboard/).waitFor();
  const share = await page.evaluate(() => navigator.clipboard.readText());
  const lines = share.split("\n");
  console.log(share.replace(/^/gm, "      | "));
  check(/^Go Long #\d+$/.test(lines[0]), "share: name and game number");
  check(new RegExp(`^${total} yds · `).test(lines[1]), "share: total yards and result");
  check([...lines[2]].length === 5, "share: five emoji squares");
  check(lines[3] === new URL(BASE).origin, "share: site URL");
  check(!bank.some((q) => share.includes(q.prompt)), "share: no spoilers");

  await page.reload({ waitUntil: "networkidle" });
  await page.locator("#summary-title").waitFor();
  check(true, "returning the same day shows the summary");

  await page.goto(`${BASE}/stats`, { waitUntil: "networkidle" });
  await page.getByText("Drive results").waitFor();
  await page.screenshot({ path: join(SHOTS, `${tag}-09-stats.png`), fullPage: true });

  await page.goto(`${BASE}/how-to-play`, { waitUntil: "networkidle" });
  await page.screenshot({ path: join(SHOTS, `${tag}-10-how-to-play.png`), fullPage: true });

  await page.goto(`${BASE}/practice?clock=${CLOCK}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Start practice" }).click();
  await page.locator("#play-prompt").waitFor();
  const pq = questionFor(await page.locator("#play-prompt").textContent());
  // The server has the last word: it refuses the first pick (as it would a stale
  // tab or a miss of the search filter), the card reopens and says so.
  const refusedName = pickCorrect(pq, "common");
  await answerWith(page, refusedName);
  await page.evaluate(() => (window.__goLongMockRefuse = 1));
  await page.getByRole("button", { name: "Lock it in" }).click();
  const refusal = page.getByTestId("answer-warning");
  await refusal.waitFor({ timeout: 8000 });
  const refusalText = (await refusal.innerText()).replace(/\s+/g, " ");
  check(refusalText.includes(refusedName) && /not an applicable answer for this question\. Pick another\./.test(refusalText), `a refused answer reopens the card: "${refusalText}"`);
  check((await page.getByTestId("practice-plays").textContent()) === "0", "a refused answer is not counted as a play");
  check((await page.getByRole("combobox").inputValue()) === "", "the search box is empty and ready after a refusal");
  await page.screenshot({ path: join(SHOTS, `${tag}-11a-practice-refused.png`) });
  await answerWith(page, pickCorrect(pq, "rare"));
  await page.getByRole("button", { name: "Lock it in" }).click();
  await waitForResult(page);
  check((await page.getByTestId("practice-plays").textContent()) === "1", "practice tally counts the play");
  await page.screenshot({ path: join(SHOTS, `${tag}-11-practice.png`), fullPage: true });

  check(errors.length === 0, `no page errors${errors.length ? `: ${errors.join(" | ")}` : ""}`);
  await context.close();
}

/** All deep cuts: should end in the end zone. Screenshots the touchdown summary. */
async function runTouchdown(browser) {
  console.log("\ntouchdown drive (390x844)");
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Start drive" }).click();
  for (let i = 0; i < 5; i++) {
    const q = questionFor(await page.locator("#play-prompt").textContent());
    await answerWith(page, pickCorrect(q, "rare"));
    await page.getByRole("button", { name: "Lock it in" }).click();
    await waitForResult(page);
    await page.getByRole("button", { name: i < 4 ? /Next play/ : "See the final drive" }).click();
  }
  await page.locator("#summary-title").waitFor();
  await page.waitForTimeout(1800);
  const title = await page.locator("#summary-title").textContent();
  console.log(`      result: ${title}`);
  check(/Touchdown|Red Zone/.test(title), "five deep cuts reach the red zone or the end zone");
  await page.screenshot({ path: join(SHOTS, "mobile-12-touchdown.png"), fullPage: true });
  await context.close();
}

async function runClockPersistence(browser) {
  console.log("\nclock persistence (390x844)");
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  await page.goto(`${BASE}/?clock=8`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Start drive" }).click();
  await page.getByRole("timer").waitFor();
  await page.waitForTimeout(3000);
  await page.reload({ waitUntil: "networkidle" });
  const timer = page.getByRole("timer");
  await timer.waitFor({ timeout: 8000 });
  const left = Number((await timer.getAttribute("aria-label")).match(/(\d+)/)[1]);
  check(left <= 5, `reload resumes the running clock (${left}s left, not 8)`);
  await page.close();
  await new Promise((r) => setTimeout(r, 6000));
  const again = await context.newPage();
  await again.goto(`${BASE}/?clock=8`, { waitUntil: "networkidle" });
  await again.locator("#result-title").waitFor({ timeout: 10000 });
  check((await again.locator("#result-title").textContent()).includes("Delay of Game"), "reopening after expiry submits the timeout");
  await context.close();
}

const browser = await chromium.launch();
try {
  await runDrive(browser, { width: 390, height: 844 }, "mobile");
  await runDrive(browser, { width: 1280, height: 800 }, "desktop");
  await runTouchdown(browser);
  await runClockPersistence(browser);
} finally {
  await browser.close();
}
console.log(failures.length ? `\n${failures.length} check(s) failed` : "\nAll checks passed");
process.exit(failures.length ? 1 : 0);
