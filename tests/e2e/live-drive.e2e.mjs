// Plays one complete daily drive and one practice play against a running server
// that uses the real API (no mock). Works against a local server or a deployment.
//
//   BASE_URL=http://localhost:3000 node tests/e2e/live-drive.e2e.mjs
//
// Answers are found by trying a list of well-known names per play, so the script
// does not need to know the day's questions. Screenshots go to tests/e2e/screenshots/.
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const SHOTS = join(dirname(fileURLToPath(import.meta.url)), "screenshots");
mkdirSync(SHOTS, { recursive: true });

const GUESSES = {
  player: ["Tom Brady", "Peyton Manning", "Aaron Rodgers", "Brett Favre", "Drew Brees"],
  team: ["Patriots", "Chiefs", "Cowboys"],
  coach: ["Bill Belichick", "Andy Reid", "Sean Payton"],
  college: ["Alabama", "Ohio State", "USC"],
};
// Optional overrides by play number, e.g. ANSWERS='{"1":"Lawrence Taylor"}'.
// VIEWPORTS=mobile (or desktop) limits the run to one browser size; default is both.
const ANSWERS = JSON.parse(process.env.ANSWERS ?? "{}");

let failures = 0;
function check(ok, label) {
  console.log(`${ok ? "ok  " : "FAIL"} ${label}`);
  if (!ok) failures++;
}

async function answer(page, query) {
  const box = page.getByRole("combobox");
  await box.fill(query);
  const option = page.getByRole("option").first();
  await option.waitFor({ timeout: 15000 });
  const picked = (await option.innerText()).replace(/\s+/g, " ");
  await option.click();
  await page.getByRole("button", { name: "Lock it in" }).click();
  await page.locator("#result-title").waitFor({ timeout: 20000 });
  return picked;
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
    const lower = prompt.toLowerCase();
    const type = lower.includes("name a team") ? "team" : lower.includes("head coach") ? "coach" : lower.includes("name a college") ? "college" : "player";
    const query = ANSWERS[String(i + 1)] ?? GUESSES[type][i % GUESSES[type].length];
    if (i === 0) await page.screenshot({ path: join(SHOTS, `${tag}-live-02-play.png`) });
    const picked = await answer(page, query);
    const title = (await page.locator("#result-title").textContent()).replace(/\s+/g, " ").trim();
    const yards = Number(title.match(/\+?(\d+)\s*yards?/i)?.[1] ?? 0);
    total += yards;
    console.log(`     play ${i + 1}: ${prompt}\n       picked "${picked}" -> ${title}`);
    check(/yard|Incomplete/i.test(title), `play ${i + 1} graded`);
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
  const pLower = pPrompt.toLowerCase();
  const pType = pLower.includes("name a team") ? "team" : pLower.includes("head coach") ? "coach" : pLower.includes("name a college") ? "college" : "player";
  const pPicked = await answer(page, GUESSES[pType][0]);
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
