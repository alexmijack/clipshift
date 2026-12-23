// Checks that every locale has the same keys as en.ts and that the code only uses
// keys that exist.  Run: node scripts/check-i18n.mjs
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { mixed } from "./lang-mix.mjs";

const root = fileURLToPath(new URL("../src/", import.meta.url));
const PLURAL = /_(zero|one|two|few|many|other)$/;
const keysOf = (file) =>
  new Set([...readFileSync(join(root, "i18n/locales", file), "utf8").matchAll(/^\s*"([^"]+)":/gm)].map((m) =>
    m[1].replace(PLURAL, ""),
  ));

const en = keysOf("en.ts");
let bad = 0;

// 1.2.98: every UI language (i18n/index.tsx UI_LANGUAGES, 12 with Polish) has its file, and no file
// exists for a language the app doesn't offer.
const ui = [...readFileSync(join(root, "i18n/index.tsx"), "utf8")
  .split("export const UI_LANGUAGES")[1].split("];")[0].matchAll(/code:\s*"([a-z-]+)"/g)].map((m) => m[1]);
const files = readdirSync(join(root, "i18n/locales")).filter((f) => f.endsWith(".ts")).map((f) => f.slice(0, -3));
const noFile = ui.filter((c) => !files.includes(c));
const noLang = files.filter((c) => !ui.includes(c));
if (ui.length < 12 || noFile.length || noLang.length) {
  bad++;
  console.log(`languages: ${ui.length} in UI_LANGUAGES | without a file: ${noFile.join(", ") || "-"} | file without a language: ${noLang.join(", ") || "-"}`);
}

// Values: a sentence left in English, and {placeholders} the English text doesn't have (they would show raw).
const PLURAL_RE = /_(zero|one|two|few|many|other)$/;
const valuesOf = (file) => {
  const m = new Map();
  for (const x of readFileSync(join(root, "i18n/locales", file), "utf8").matchAll(/^\s*"([^"]+)":\s*("(?:[^"\\]|\\.)*")/gm)) {
    m.set(x[1], JSON.parse(x[2]));
  }
  return m;
};
// the same in English on purpose: game terms, file types, examples, official names
const SAME_OK = [/^reason\.lol_/, /^tl\.multi_/, /^new\.drop_types$/, /^easy\.link_placeholder$/,
  /^settings\.glossary_placeholder$/, /^pub\.verify\.oauth_body$/, /^pub\.cat\.1$/, /^share\.sum_day_(one|other)$/];
const enValues = valuesOf("en.ts");
const placeholders = (text) => new Set([...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]));
const enPh = new Map();
for (const [k, v] of enValues) {
  const base = k.replace(PLURAL_RE, "");
  enPh.set(base, new Set([...(enPh.get(base) || []), ...placeholders(v)]));
}
for (const f of files.filter((c) => c !== "en").map((c) => `${c}.ts`)) {
  const vals = valuesOf(f);
  const english = [];
  const unknown = [];
  for (const [k, v] of vals) {
    const e = enValues.get(k);
    if (e != null && v === e && /[a-z]{3,}.*\s+[a-z]{3,}/i.test(e) && !SAME_OK.some((r) => r.test(k))) english.push(k);
    const known = enPh.get(k.replace(PLURAL_RE, "")) || new Set();
    const extra = [...placeholders(v)].filter((p) => !known.has(p));
    if (extra.length) unknown.push(`${k} {${extra.join("}, {")}}`);
  }
  if (english.length || unknown.length) {
    bad++;
    if (english.length) console.log(`${f}: still in English: ${english.join(", ")}`);
    if (unknown.length) console.log(`${f}: placeholders English doesn't have: ${unknown.join("; ")}`);
  }
}

for (const f of readdirSync(join(root, "i18n/locales"))) {
  if (f === "en.ts") continue;
  const ks = keysOf(f);
  const missing = [...en].filter((k) => !ks.has(k));
  const extra = [...ks].filter((k) => !en.has(k));
  if (missing.length || extra.length) {
    bad++;
    console.log(`${f}: missing ${missing.join(", ") || "-"} | extra ${extra.join(", ") || "-"}`);
  }
}

// 1.2.105: every text in its own language and writing system (lang-mix.mjs)
const repo = fileURLToPath(new URL("../../", import.meta.url));
// another language on purpose
const MIX_OK = [/^words\.syntax$/, /^swear\.why\.dotless$/]; // they explain the Turkish dotless letter
const wrong = [];
const look = (where, lang, text) => {
  const why = mixed(lang, text);
  if (why.length) wrong.push(`${where}: ${why.join("; ")} | ${String(text).replace(/\s+/g, " ").slice(0, 90)}`);
};
let looked = 0;
for (const c of files) {
  for (const [k, v] of valuesOf(`${c}.ts`)) {
    if (MIX_OK.some((r) => r.test(k))) continue;
    looked++;
    look(`${c}.ts ${k}`, c, v);
  }
}
const site = join(repo, "docs/sitegen/i18n");
const deep = (o, path, fn) => {
  if (typeof o === "string") fn(path, o);
  else if (o && typeof o === "object") for (const [k, v] of Object.entries(o)) deep(v, path ? `${path}.${k}` : k, fn);
};
for (const f of readdirSync(site).filter((x) => x.endsWith(".json")))
  deep(JSON.parse(readFileSync(join(site, f), "utf8")), "", (path, v) => {
    looked++;
    look(`website ${f} ${path}`, f.slice(0, -5), v);
  });
for (const c of files) {
  const f = join(repo, c === "en" ? "README.md" : `README.${c}.md`);
  // code blocks, links and pictures (with their addresses) are the same in every language
  const text = readFileSync(f, "utf8").replace(/```[\s\S]*?```/g, " ").replace(/\]\([^)]*\)/g, "] ");
  for (const line of text.split(/\r?\n/)) {
    looked++;
    look(`README ${c}`, c, line);
  }
}
// the newest release notes (older ones are history)
const notes = readFileSync(join(repo, "CHANGELOG.md"), "utf8").split(/^## \[/m)[1] ?? "";
for (const part of notes.split(/<!-- lang:/).slice(1)) {
  const c = part.slice(0, part.indexOf(" "));
  for (const line of part.slice(part.indexOf("-->") + 3).replace(/<\/?(details|summary)>/g, " ").split(/\r?\n/)) {
    looked++;
    look(`CHANGELOG ${c}`, c, line);
  }
}
// notices written in the Python code: {"en": "...", "ja": "..."}
const py = (d) => readdirSync(d).flatMap((n) => {
  const p = join(d, n);
  return statSync(p).isDirectory() ? (n === "__pycache__" ? [] : py(p)) : n.endsWith(".py") ? [p] : [];
});
for (const f of py(join(repo, "backend/sharkyclips"))) {
  for (const m of readFileSync(f, "utf8").matchAll(/"([a-z]{2})":\s*"((?:[^"\\\n]|\\.)*)"/g)) {
    if (!files.includes(m[1])) continue;
    looked++;
    look(`${f.slice(repo.length).replace(/\\/g, "/")} ${m[1]}`, m[1], m[2]);
  }
}
if (wrong.length) {
  bad++;
  console.log(`not in its own language (${wrong.length}):\n  ${wrong.join("\n  ")}`);
}

const srcFiles = [];
const walk = (d) => {
  for (const n of readdirSync(d)) {
    const p = join(d, n);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.tsx?$/.test(n) && !p.includes("locales")) srcFiles.push(p);
  }
};
walk(root);
const used = new Set();
for (const f of srcFiles) for (const m of readFileSync(f, "utf8").matchAll(/\bt\("([a-z_]+\.[a-z_.]+)"/g)) used.add(m[1]);
const undef = [...used].filter((k) => !en.has(k));
if (undef.length) {
  bad++;
  console.log("used but not defined:", undef.join(", "));
}
console.log(bad ? "i18n check FAILED" : `i18n OK: ${ui.length} languages, ${en.size} keys, ${used.size} used literally, ${looked} texts in their own language`);
process.exit(bad ? 1 : 0);
