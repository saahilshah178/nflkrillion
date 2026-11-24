// End-to-end check of a full Go Long drive against the in-browser mock API.
//
//   NEXT_PUBLIC_MOCK_API=1 npm run dev          # or: build + start with the same env
//   node tests/e2e/drive.e2e.mjs                # BASE_URL defaults to http://localhost:3000
//
// Plays a complete daily drive at 390x844 and 1280x800 (a misspelled answer that is
// corrected and then accepted; a name that does not fit the question: nothing is
// said while it is typed, Enter shakes the box and submits nothing; text that names
// nobody; delay of game via the ?clock= test hook; a knee; a failed-then-retried
// submission), checks the summary and the share text, checks that reloading cannot
// reset the play clock, runs a practice play in which the server refuses the first
// answer, and writes screenshots to tests/e2e/screenshots/.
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
/** Seasons and Super Bowls are named by their exact number only. */
const exactSearch = (type) => type === "season" || type === "superbowl";

/** Names that appear once in a universe, so typing one means one entity. */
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

const input = (page) => page.getByRole("textbox", { name: "Your answer" });
const answerBox = (page) => page.getByTestId("answer-box");

/** Type `text` and submit it (Enter, or the button); resolves once the box has reacted or the card has moved on. */
async function enter(page, text, { viaButton = false } = {}) {
  const before = Number(await answerBox(page).getAttribute("data-attempts"));
  if (text !== null) await input(page).fill(text);
  if (viaButton) await page.getByRole("button", { name: "Submit answer" }).click();
  else await input(page).press("Enter");
  await page.waitForFunction(
    (n) => {
      const box = document.querySelector('[data-testid="answer-box"]');
      return !box || Number(box.getAttribute("data-attempts")) > n;
    },
    before,
    { timeout: 15000 },
  );
}
const feedback = async (page) => ((await answerBox(page).count()) ? answerBox(page).getAttribute("data-feedback") : "accepted");

/** Swap two letters in the last word: a typo the box should fix. Null when the name is too short to mangle. */
function misspell(name) {
  const words = name.split(" ");
  const last = words[words.length - 1];
  if (!/^[A-Za-z]{6,}$/.test(last)) return null;
  words[words.length - 1] = last.slice(0, 2) + last[3] + last[2] + last.slice(4);
  return words.join(" ");
}

/** Answer with `name`. With `typo`, type it misspelled first: the box corrects it and Enter again submits. */
async function answerWith(page, name, { typo = false, tag, viaButton = false } = {}) {
  await input(page).click();
  const mangled = typo ? misspell(name) : null;
  if (mangled) {
    await input(page).pressSequentially(mangled, { delay: 15 });
    check((await page.getByRole("option").count()) === 0 && (await page.getByRole("listbox").count()) === 0, "nothing is suggested while typing");
    if (tag) await page.screenshot({ path: join(SHOTS, `${tag}-typing.png`) });
    await enter(page, null);
    check((await feedback(page)) === "corrected", `"${mangled}" is corrected instead of judged`);
    check((await input(page).inputValue()) === name, `the box now reads "${name}"`);
    check((await page.locator("#result-title").count()) === 0, "a correction does not submit by itself");
    if (tag) await page.screenshot({ path: join(SHOTS, `${tag}-corrected.png`) });
    await enter(page, null, { viaButton });
  } else {
    await enter(page, name, { viaButton });
  }
}

/**
 * A name that does not fit the question: nothing says so while it is typed; Enter
 * shakes the box and submits nothing. Then text that names nobody.
 */
async function tryNotApplicable(page, q, tag) {
  const name = pickWrong(q);
  await input(page).click();
  await input(page).pressSequentially(name, { delay: 10 });
  await page.waitForTimeout(600);
  const quiet = async () => (await page.locator("main").innerText()).replace(/\s+/g, " ");
  check((await feedback(page)) === "" && !/applicable|fit this|not an answer/i.test(await quiet()), `typing "${name}" shows nothing about whether it fits`);
  check((await page.getByRole("option").count()) === 0, "no suggestions are offered");
  if (tag) await page.screenshot({ path: join(SHOTS, `${tag}-05-typed.png`) });

  await enter(page, null);
  check((await feedback(page)) === "wrong", `Enter on "${name}" is refused (the box shakes)`);
  check((await input(page).getAttribute("aria-invalid")) === "true", "the box is marked invalid");
  check((await input(page).inputValue()) === name, "the text stays in the box");
  check((await page.locator("#result-title").count()) === 0, "the play is still open");
  check((await page.getByRole("timer").count()) === 1, "the play clock is still running");
  if (tag) await page.screenshot({ path: join(SHOTS, `${tag}-05b-shake.png`) });

  // Typing again clears the mark.
  await input(page).fill("");
  check((await feedback(page)) === "", "the mark clears when the text changes");

  // Text that names nothing at all: a shake and a hint to check the spelling, no verdict.
  await enter(page, exactSearch(q.entityType) ? "7" : "Zzyzx Qwerty");
  check((await feedback(page)) === "unknown", "unknown text is not judged, the box asks to check it");
  await input(page).fill("");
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
  check(/own 20\./.test((await page.getByRole("img", { name: /Football field/ }).first().getAttribute("aria-label")) ?? ""), "the drive starts on the own 20");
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
      if (action === "common") {
        // Simulate a dropped connection: the submission fails, then succeeds on retry.
        await page.evaluate(() => (window.__goLongMockFail = 1));
        await answerWith(page, name, { viaButton: true });
        await page.getByRole("button", { name: "Send again" }).waitFor({ timeout: 8000 });
        await page.screenshot({ path: join(SHOTS, `${tag}-07-retry.png`) });
        check(true, "failed submission shows a retry affordance");
        await page.getByRole("button", { name: "Send again" }).click();
      } else {
        await answerWith(page, name, { typo: i === 0, tag: i === 0 ? `${tag}-02-play1` : undefined });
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
  // The server has the last word: it refuses the first answer (as it would a stale
  // tab or a miss of the accept filter), and the card reopens with the box shaking.
  const refusedName = pickCorrect(pq, "common");
  await page.evaluate(() => (window.__goLongMockRefuse = 1));
  await input(page).fill(refusedName);
  await input(page).press("Enter");
  await page.getByText("Locked in").waitFor({ state: "detached", timeout: 8000 }).catch(() => {});
  await answerBox(page).waitFor({ timeout: 8000 });
  check((await input(page).inputValue()) === refusedName, "a refused answer reopens the card with the text back in the box");
  check((await page.locator("#result-title").count()) === 0, "a refused answer is not a result");
  check((await page.getByTestId("practice-plays").textContent()) === "0", "a refused answer is not counted as a play");
  await page.screenshot({ path: join(SHOTS, `${tag}-11a-practice-refused.png`) });
  await answerWith(page, pickCorrect(pq, "rare"));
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
    await waitForResult(page);
    await page.getByRole("button", { name: i < 4 ? /Next play/ : "See the final drive" }).click();
  }
  await page.locator("#summary-title").waitFor();
  await page.waitForTimeout(1800);
  const title = await page.locator("#summary-title").textContent();
  console.log(`      result: ${title}`);
  check(/Touchdown/.test(title), "five deep cuts are a touchdown (80 yards or more from the own 20)");
  const caption = (await page.locator("main").innerText()).replace(/\s+/g, " ");
  check(/Ball on End zone/.test(caption), "the ball is in the end zone");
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
