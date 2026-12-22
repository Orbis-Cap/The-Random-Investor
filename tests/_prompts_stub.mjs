// Node tests use the public stand-in prompts (tests/fixtures/prompts/original), never the private ones (api/_prompts.js).
import fs from "node:fs";
const { PINS, _setPromptsForTest } = await import("../api/_prompts.js");
const dir = new URL("./fixtures/prompts/original/", import.meta.url);
_setPromptsForTest(Object.fromEntries(Object.keys(PINS).map(f => [f, fs.readFileSync(new URL(f, dir), "utf8")])));
