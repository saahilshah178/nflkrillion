// Plays one complete daily drive and one practice play against a running server
// that uses the real API (no mock). Works against a local server or a deployment.
//
//   BASE_URL=http://localhost:3000 node tests/e2e/live-drive.e2e.mjs
//
// Answers are typed and submitted with Enter, as a player does. The script finds a
// right answer the way the page checks one: each prompt carries a membership filter
// (PlayPrompt.accept, lib/accept.ts) and the universe files are public, so it types
// the best-known entity that passes the filter. Before that, on every play, it types
// a name that does not pass and checks that the box only shakes. Screenshots go to
// tests/e2e/screenshots/. It submits real answers, so they are counted like any player's.
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const SHOTS = join(dirname(fileURLToPath(import.meta.url)), "screenshots");
mkdirSync(SHOTS, { recursive: true });

const FILES = { player: "players", team: "teams", coach: "coaches", college: "colleges", season: "seasons", superbowl: "superbowls" };
// Optional overrides by play number, e.g. ANSWERS='{"1":"Lawrence Taylor"}'.
// VIEWPORTS=mobile (or desktop) limits the run to one browser size; default is both.
const ANSWERS = JSON.parse(process.env.ANSWERS ?? "{}");

let failures = 0;
function check(ok, label) {
  console.log(`${ok ? "ok  " : "FAIL"} ${label}`);
  if (!ok) failures++;
}

/** lib/accept.ts: FNV-1a over `${questionId}\n${entityId}`. */
function answerKey(questionId, entityId) {
  const text = `${questionId}\n${entityId}`;
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}
function acceptedKeys(accept) {
  const bytes = Buffer.from(accept, "base64");
  const keys = new Set();
  for (let i = 0; i + 4 <= bytes.length; i += 4) keys.add(bytes.readUInt32LE(i));
  return keys;
}

const universes = new Map();
async function universe(type) {
  if (!universes.has(type)) {
    const file = await (await fetch(`${BASE}/universe/${FILES[type]}.json`)).json();
    const fameAt = file.cols.indexOf("fame");
    const rows = file.rows.map((r) => ({ id: r[0], name: r[1], fame: r[fameAt] })).sort((a, b) => b.fame - a.fame);
    const counts = new Map();
    for (const r of rows) counts.set(r.name, (counts.get(r.name) ?? 0) + 1);
    universes.set(type, rows.filter((r) => counts.get(r.name) === 1)); // names that mean one entity
  }
  return universes.get(type);
}

/** The best-known name that fits the play, and the best-known one that does not. */
async function namesFor(play) {
  const keys = acceptedKeys(play.accept);
  const rows = await universe(play.entityType);
  const fits = (r) => keys.has(answerKey(play.id, r.id));
  return { right: rows.find(fits)?.name, wrong: rows.find((r) => !fits(r))?.name };
}

const input = (page) => page.getByRole("textbox", { name: "Your answer" });
const answerBox = (page) => page.getByTestId("answer-box");

/** Type `text`, press Enter, and wait until the box has reacted or the card has moved on. */
async function enter(page, text) {
  const before = Number(await answerBox(page).getAttribute("data-attempts"));
  if (text !== null) await input(page).fill(text);
  await input(page).press("Enter");
  await page.waitForFunction(
    (n) => {
      const box = document.querySelector('[data-testid="answer-box"]');
      return !box || Number(box.getAttribute("data-attempts")) > n;
    },
    before,
    { timeout: 30000 }, // the first answer of a type waits for its universe file
  );
  return (await answerBox(page).count()) ? answerBox(page).getAttribute("data-feedback") : "accepted";
}

/** One play: a name that does not fit only shakes the box; then the right answer is graded. */
async function playOne(page, play, label, override) {
  const { right, wrong } = await namesFor(play);
  if (wrong) {
    await input(page).fill(wrong);
    await page.waitForTimeout(400);
    const text = (await page.locator("main").innerText()).replace(/\s+/g, " ");
    check((await page.getByRole("option").count()) === 0 && !/applicable|not an answer|fit this/i.test(text), `${label}: typing "${wrong}" shows nothing about whether it fits`);
    check((await enter(page, null)) === "wrong", `${label}: Enter on "${wrong}" only shakes the box`);
    check((await page.locator("#result-title").count()) === 0, `${label}: the play is still open`);
  }
  const answer = override ?? right;
  if (!answer) throw new Error(`${label}: no answer found for ${play.id}`);
  let outcome = await enter(page, answer);
  if (outcome === "corrected") outcome = await enter(page, null); // a spelling fix asks for Enter again
  check(outcome === "accepted", `${label}: "${answer}" is accepted`);
  await page.locator("#result-title").waitFor({ timeout: 20000 });
  const title = (await page.locator("#result-title").textContent()).replace(/\s+/g, " ").trim();
  console.log(`     ${label}: ${play.prompt}\n       typed "${answer}" -> ${title}`);
  return Number(title.match(/\+?(\d+)\s*yards?/i)?.[1] ?? 0);
}

async function drive(page, tag) {
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const api = [];
  let daily = null;
  let practice = null;
  page.on("response", async (r) => {
    const path = new URL(r.url()).pathname;
    if (!path.startsWith("/api/")) return;
    api.push(`${r.status()} ${path}`);
    if (r.ok() && path === "/api/daily") daily = await r.json().catch(() => null);
    if (r.ok() && path === "/api/practice") practice = await r.json().catch(() => null);
  });

  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Start drive" }).waitFor({ timeout: 20000 });
  await page.screenshot({ path: join(SHOTS, `${tag}-live-01-landing.png`) });
  await page.getByRole("button", { name: "Start drive" }).click();

  let total = 0;
  for (let i = 0; i < 5; i++) {
    await page.locator("#play-prompt").waitFor();
    const prompt = (await page.locator("#play-prompt").textContent()).trim();
    const play = daily.plays[i];
    check(play.prompt === prompt, `play ${i + 1}: the page shows the play the API served`);
    if (i === 0) await page.screenshot({ path: join(SHOTS, `${tag}-live-02-play.png`) });
    const yards = await playOne(page, play, `play ${i + 1}`, ANSWERS[String(i + 1)]);
    total += yards;
    check(yards >= 1 && yards <= 20, `play ${i + 1} graded (${yards} yards)`);
    await page.screenshot({ path: join(SHOTS, `${tag}-live-03-result-${i + 1}.png`), fullPage: true });
    await page.getByRole("button", { name: i < 4 ? /Next play/ : "See the final drive" }).click();
  }

  await page.locator("#summary-title").waitFor({ timeout: 20000 });
  const text = await page.locator("main").innerText();
  check(text.includes(`${total}`), `summary shows the total (${total} yards)`);
  await page.screenshot({ path: join(SHOTS, `${tag}-live-04-summary.png`), fullPage: true });

  await page.reload({ waitUntil: "networkidle" });
  await page.locator("#summary-title").waitFor({ timeout: 20000 });
  check(true, "summary is restored after a reload");

  await page.goto(`${BASE}/practice`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Start practice" }).click();
  await page.locator("#play-prompt").waitFor();
  await playOne(page, practice.play, "practice");
  await page.screenshot({ path: join(SHOTS, `${tag}-live-05-practice.png`), fullPage: true });

  check(errors.length === 0, `no page errors${errors.length ? `: ${errors.join(" | ")}` : ""}`);
  const bad = api.filter((a) => !a.startsWith("2"));
  check(bad.length === 0, `all API calls succeeded${bad.length ? `: ${bad.join(", ")}` : ""}`);
}

const browser = await chromium.launch();
const sizes = { mobile: { width: 390, height: 844 }, desktop: { width: 1280, height: 800 } };
const wanted = (process.env.VIEWPORTS ?? "mobile,desktop").split(",").filter((v) => v in sizes);
for (const tag of wanted) {
  const viewport = sizes[tag];
  const context = await browser.newContext({ viewport, deviceScaleFactor: 2 });
  console.log(`== ${tag}`);
  await drive(await context.newPage(), tag);
  await context.close();
}
await browser.close();
console.log(failures ? `${failures} check(s) failed` : "all checks passed");
process.exit(failures ? 1 : 0);
