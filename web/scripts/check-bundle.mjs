#!/usr/bin/env node
/**
 * Bundle budget gate: fails if any built asset exceeds its gzip budget.
 * Run after `npm run build` — checks dist/assets/*.js and *.css.
 */
import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const DIST = fileURLToPath(new URL("../dist/assets/", import.meta.url));

// Budgets in gzip bytes. JS covers the whole app incl. the lazy chat chunk;
// CSS is Tailwind output.
const BUDGETS = [
  { ext: ".js", maxGzip: 160 * 1024, label: "JavaScript" },
  { ext: ".css", maxGzip: 30 * 1024, label: "CSS" },
];

const files = readdirSync(DIST).filter((f) => f.endsWith(".js") || f.endsWith(".css"));
if (files.length === 0) {
  console.error("check-bundle: no built assets found — run `npm run build` first.");
  process.exit(1);
}

let failed = false;
for (const file of files) {
  const path = join(DIST, file);
  const raw = readFileSync(path);
  const gzip = gzipSync(raw).length;
  const budget = BUDGETS.find((b) => file.endsWith(b.ext));
  const max = budget?.maxGzip ?? Infinity;
  const ok = gzip <= max;
  if (!ok) failed = true;
  console.log(
    `${ok ? "PASS" : "FAIL"} ${file}: ${(gzip / 1024).toFixed(1)} kB gzip ` +
      `(budget ${(max / 1024).toFixed(0)} kB)`,
  );
}

if (failed) {
  console.error("\nBundle budget exceeded — split code or raise the budget deliberately.");
  process.exit(1);
}
console.log("\nBundle budget OK.");
