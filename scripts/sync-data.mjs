// Copies the entity universe into public/ so the browser can load it for answer search.
// Uses the generated data when it exists, otherwise the committed fixtures. A universe
// file the generated data does not have (an entity type no generated question uses yet)
// is taken from the fixtures, so every entity type can be searched.
// Runs automatically before `npm run dev` and `npm run build`.
import { cpSync, existsSync, mkdirSync, readdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const generated = join(root, "data", "universe");
const fixtures = join(root, "data", "fixtures", "universe");
const source = existsSync(join(generated, "players.json")) ? generated : fixtures;
const dest = join(root, "public", "universe");

rmSync(dest, { recursive: true, force: true });
mkdirSync(dest, { recursive: true });
cpSync(source, dest, { recursive: true });
console.log(`universe: ${source} -> ${dest}`);
if (source !== fixtures) {
  for (const file of readdirSync(fixtures).filter((f) => f.endsWith(".json") && !existsSync(join(dest, f)))) {
    cpSync(join(fixtures, file), join(dest, file));
    console.log(`universe: ${file} is not generated yet, using ${join(fixtures, file)}`);
  }
}
