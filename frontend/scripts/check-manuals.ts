// Verifies that the role user manuals match the menu and the role contract (see src/lib/manualCheck.ts).
//   node scripts/check-manuals.ts
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { checkAllManuals } from "../src/lib/manualCheck.ts";

const dir = resolve(import.meta.dirname, "../../backend/app/features/help/manuals");
const { problems, pending } = checkAllManuals((name) => {
  const path = resolve(dir, name);
  return existsSync(path) ? readFileSync(path, "utf8") : null;
});

if (pending.length > 0) console.log(`manuals not written yet (PENDING_MANUALS): ${pending.join(", ")}`);
if (problems.length > 0) {
  console.error(`user manuals are out of step with the menu and permissions:\n  ${problems.join("\n  ")}`);
  process.exit(1);
}
console.log("user manuals are in step with the menu and permissions");
