// Every script a browser or Vercel runs must at least be valid code, and no file may keep the marks of an unfinished merge.
// Nothing else in the tests loads the page's own script, so a slip there would have gone live as a blank page.
import { execFileSync } from "node:child_process";
import { readFileSync, readdirSync } from "node:fs";
import assert from "node:assert/strict";
const list = (d, rx) => readdirSync(d).filter(f => rx.test(f)).map(f => d + "/" + f);
const scripts = [...list("site/js", /\.js$/), ...list("api", /\.js$/), "site/config.js"], pages = [...list("site", /\.html$/), ...list("site/css", /\.css$/), "private/admin.html", "vercel.json"];
for (const f of scripts) execFileSync(process.execPath, ["--check", f], { stdio: "pipe" });
for (const f of pages.filter(f => f.endsWith(".html"))) for (const m of readFileSync(f, "utf8").matchAll(/<script(?![^>]*\b(?:src|type="application)[^>]*)[^>]*>([\s\S]*?)<\/script>/g)) {
  try { new Function(`return async () => {${m[1].replace(/\bimport\s*\(/g, "Promise.resolve(")}\n}`); } catch (e) { assert.fail(`${f}: a script on this page isn't valid code: ${e.message}`); }
}
for (const f of [...scripts, ...pages]) assert.doesNotMatch(readFileSync(f, "utf8"), /^(<<<<<<<|>>>>>>>) /m, f + " still has merge marks");
console.log(`scripts: ${scripts.length} files and the scripts in ${pages.length} pages are valid`);
