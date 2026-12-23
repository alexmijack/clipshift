// 1.2.94: the browser checks that share one fixture server, run in a random order, several rounds.
// Every check sets up its own state and puts it back (fixture-state.mjs), so every order must pass.
//
//   node frontend/scripts/run-shuffled.mjs <app-url> <project-id> [rounds=3] [seed]
//   SHUFFLE_CHECKS=preview,axe,browsers,manual,personalize   (the default set)
//
// Prints the order of every round and its seed (re-run one order with the same seed). Exit 1 when any
// check failed in any round.
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const [base, pid, roundsArg, seedArg] = process.argv.slice(2);
if (!base || !pid) {
  console.error("usage: node run-shuffled.mjs <app-url> <project-id> [rounds] [seed]");
  process.exit(2);
}
const rounds = Number(roundsArg || 3);
let seed = Number(seedArg || Date.now() % 100000);
const rand = () => {
  // mulberry32: the same seed gives the same orders
  seed = (seed + 0x6d2b79f5) | 0;
  let t = seed;
  t = Math.imul(t ^ (t >>> 15), t | 1);
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};

const CHECKS = {
  preview: ["preview-check.mjs", [base, pid], {}],
  axe: ["axe-check.mjs", [base, pid], { AXE_PRESETS: process.env.AXE_PRESETS || "classic" }],
  browsers: ["browser-check.mjs", [base, pid], { BROWSERS: process.env.BROWSERS || "chromium" }],
  manual: ["manual-clip-check.mjs", [base, pid], {}],
  personalize: ["personalize-check.mjs", [base], {}],
};
const names = (process.env.SHUFFLE_CHECKS || Object.keys(CHECKS).join(",")).split(",").map((s) => s.trim()).filter(Boolean);
for (const n of names) if (!CHECKS[n]) throw new Error(`unknown check ${n}`);

const firstSeed = seed;
const failed = [];
for (let r = 1; r <= rounds; r++) {
  const order = [...names];
  for (let i = order.length - 1; i > 0; i--) {
    const j = Math.floor(rand() * (i + 1));
    [order[i], order[j]] = [order[j], order[i]];
  }
  console.log(`\n=== round ${r}/${rounds} (seed ${firstSeed}): ${order.join(" -> ")}`);
  for (const n of order) {
    const [file, args, env] = CHECKS[n];
    const t0 = Date.now();
    const res = spawnSync(process.execPath, [join(here, file), ...args], {
      env: { ...process.env, ...env },
      encoding: "utf8",
      timeout: 15 * 60 * 1000,
      cwd: join(here, ".."),
    });
    const ok = res.status === 0;
    const tail = `${res.stdout || ""}${res.stderr || ""}`.trim().split(/\r?\n/).slice(-6).join("\n    ");
    console.log(`  ${ok ? "ok  " : "FAIL"} ${n} (${((Date.now() - t0) / 1000).toFixed(0)} s)${ok ? "" : `\n    ${tail}`}`);
    if (!ok) failed.push(`round ${r} ${n} (after ${order.slice(0, order.indexOf(n)).join(", ") || "nothing"})`);
  }
}
if (failed.length) {
  console.log(`\nORDER-DEPENDENT OR FAILING CHECKS (seed ${firstSeed}):\n- ${failed.join("\n- ")}`);
  process.exit(1);
}
console.log(`\nAll ${rounds} shuffled rounds passed (seed ${firstSeed}).`);
