// Plays one complete daily drive and one practice play against a running server
// that uses the real API (no mock). Works against a local server or a deployment.
//
//   BASE_URL=http://localhost:3000 node tests/e2e/live-drive.e2e.mjs
//
// Answers are found by trying a list of well-known names per play until the search box
// offers one (it only offers answers that fit the question), so the script does not need
// to know the day's questions. Screenshots go to tests/e2e/screenshots/.
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const SHOTS = join(dirname(fileURLToPath(import.meta.url)), "screenshots");
mkdirSync(SHOTS, { recursive: true });

const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => String(a + i));
// Tried in order. Short prefixes come last: they match many names, so some answer usually fits.
const GUESSES = {
  player: ["Tom Brady", "Peyton Manning", "Aaron Rodgers", "Brett Favre", "Drew Brees", "Patrick Mahomes", "Adrian Peterson",
    "Randy Moss", "Larry Fitzgerald", "Smith", "Johnson", "Williams", "Jones", "Brown", "Jo", "Ma", "Da", "Ch", "Ja", "Mi", "Br", "An", "Ke", "Ro"],
  team: ["Patriots", "Chiefs", "Cowboys", "Packers", "Steelers", "49ers", "Eagles", "Giants", "Broncos", "Ravens", "Seahawks", "Rams",
    "Bears", "Saints", "Colts", "Dolphins", "Raiders", "Bills", "Vikings", "Commanders", "Buccaneers", "Falcons", "Panthers", "Cardinals",
    "Chargers", "Titans", "Bengals", "Browns", "Jets", "Lions", "Jaguars", "Texans"],
  coach: ["Bill Belichick", "Andy Reid", "Sean Payton", "Mike Tomlin", "Pete Carroll", "John Harbaugh", "Mike", "John", "Jim", "Bill", "Jo", "Ma", "Da", "Ro"],
  college: ["Alabama", "Ohio State", "USC", "LSU", "Georgia", "Michigan", "Notre Dame", "Oklahoma", "Florida", "Miami", "Texas", "Clemson",
    "State", "Ca", "Te", "Mi", "No"],
  season: range(1999, 2026).reverse().concat(range(1966, 1998).reverse()),
  superbowl: range(1, 60).reverse(),
};
function typeOf(prompt) {
  const p = prompt.toLowerCase();
  if (/name a (franchise|team)/.test(p)) return "team";
  if (p.includes("head coach")) return "coach";
  if (p.includes("name a college")) return "college";
  if (/name a (season|year)/.test(p)) return "season";
  if (p.includes("name a super bowl")) return "superbowl";
  return "player";
}
// Optional overrides by play number, e.g. ANSWERS='{"1":"Lawrence Taylor"}'.
// VIEWPORTS=mobile (or desktop) limits the run to one browser size; default is both.
const ANSWERS = JSON.parse(process.env.ANSWERS ?? "{}");

let failures = 0;
function check(ok, label) {
  console.log(`${ok ? "ok  " : "FAIL"} ${label}`);
  if (!ok) failures++;
}

/** Try each query until the box offers an answer that fits, then lock in the first one offered. */
async function answer(page, queries) {
  const box = page.getByRole("combobox");
  const option = page.getByRole("option").first();
  // The universe may still be loading on the first query: give that one longer.
  let wait = 15000;
  for (const query of queries) {
    await box.fill(query);
    // Either an option appears, or the box says nothing fits / nothing matches.
    const settled = page.getByRole("option").first().or(page.getByTestId("answer-not-applicable")).or(page.getByText(/^No .+ match/));
    await settled.first().waitFor({ timeout: wait }).catch(() => {});
    wait = 4000;
    if (await option.isVisible().catch(() => false)) {
      const picked = (await option.innerText()).replace(/\s+/g, " ");
      await option.click();
      await page.getByRole("button", { name: "Lock it in" }).click();
      await page.locator("#result-title").waitFor({ timeout: 20000 });
      return picked;
    }
  }
  throw new Error(`none of ${queries.length} guesses fits this question`);
}

async function drive(page, tag) {
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const api = [];
  page.on("response", (r) => {
    if (r.url().includes("/api/")) api.push(`${r.status()} ${new URL(r.url()).pathname}`);
  });

  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Start drive" }).waitFor({ timeout: 20000 });
  await page.screenshot({ path: join(SHOTS, `${tag}-live-01-landing.png`) });
  await page.getByRole("button", { name: "Start drive" }).click();

  let total = 0;
  for (let i = 0; i < 5; i++) {
    await page.locator("#play-prompt").waitFor();
    const prompt = (await page.locator("#play-prompt").textContent()).trim();
    const type = typeOf(prompt);
    const queries = ANSWERS[String(i + 1)] ? [ANSWERS[String(i + 1)]] : GUESSES[type];
    if (i === 0) await page.screenshot({ path: join(SHOTS, `${tag}-live-02-play.png`) });
    const picked = await answer(page, queries);
    const title = (await page.locator("#result-title").textContent()).replace(/\s+/g, " ").trim();
    const yards = Number(title.match(/\+?(\d+)\s*yards?/i)?.[1] ?? 0);
    total += yards;
    console.log(`     play ${i + 1}: ${prompt}\n       picked "${picked}" -> ${title}`);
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
  const pPrompt = (await page.locator("#play-prompt").textContent()).trim();
  const pPicked = await answer(page, GUESSES[typeOf(pPrompt)]);
  console.log(`     practice: ${pPrompt}\n       picked "${pPicked}" -> ${(await page.locator("#result-title").textContent()).replace(/\s+/g, " ").trim()}`);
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
