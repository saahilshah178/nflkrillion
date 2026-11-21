// Copies the entity universe into public/ so the browser can load it for answer search.
// Uses the generated data when it exists, otherwise the committed fixtures.
// Runs automatically before `npm run dev` and `npm run build`.
import { cpSync, existsSync, mkdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const generated = join(root, "data", "universe");
const source = existsSync(join(generated, "players.json")) ? generated : join(root, "data", "fixtures", "universe");
const dest = join(root, "public", "universe");

rmSync(dest, { recursive: true, force: true });
mkdirSync(dest, { recursive: true });
cpSync(source, dest, { recursive: true });
console.log(`universe: ${source} -> ${dest}`);
