// Freezes the daily schedule into <bank>/daily-overrides.json so already-played
// days stay exactly as served when the question bank is rebuilt.
//
//   npm run daily:freeze                       # epoch .. tomorrow, with the current bank
//   npm run daily:freeze -- --through 2027-01-31 --out /tmp/daily-overrides.json
//
// Run it against the bank that is currently live, then put the output file into
// data/bank/ of the new build. Existing overrides are kept.
import { writeFileSync } from "node:fs";
import path from "node:path";
import { dataPaths, getDailyOverrides, getManifest } from "../src/lib/bank";
import { createDailyScheduler } from "../src/lib/daily";
import { addDays, dateForDayIndex, dayIndexFor, isStrictDate, todayGameDate } from "../src/lib/dates";

function arg(name: string): string | undefined {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : undefined;
}

async function main() {
  const through = arg("through") ?? addDays(todayGameDate(), 1);
  if (!isStrictDate(through)) throw new Error(`--through must be YYYY-MM-DD, got ${through}`);
  const out = arg("out") ?? path.join(dataPaths().bankDir, "daily-overrides.json");
  const [manifest, existing] = await Promise.all([getManifest(), getDailyOverrides()]);
  const scheduler = createDailyScheduler(manifest.entries, existing);
  const frozen: Record<string, string[]> = { ...existing } as Record<string, string[]>;
  for (let d = 0; d <= dayIndexFor(through); d++) frozen[dateForDayIndex(d)] = [...scheduler.picksForDay(d)];
  const sorted = Object.fromEntries(Object.entries(frozen).sort(([a], [b]) => a.localeCompare(b)));
  writeFileSync(out, `${JSON.stringify(sorted, null, 1)}\n`);
  console.log(`froze ${dayIndexFor(through) + 1} days (bank ${manifest.version}) -> ${out}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
