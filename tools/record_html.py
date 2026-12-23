"""The whole record as ONE self-contained HTML file: every entry exactly as stored, a reader (search,
filters, every detail) and a fingerprint check that runs offline in any browser. No server, no internet,
no other files. Built with the site (site/data/ledger/tri-record.html) and kept as a dated copy each month.

The entries are embedded as the exact stored lines, so the file's check is the same check as on the
record itself; the build confirms the embedded lines match the ledger before writing the file."""
import html, os, re, json

ENTRY_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "site", "js", "entry.js")   # the plain names of every field, shared with ledger.html

SHA_JS = r"""
function sha256(str) {
  const K = [], H = []; let n = 2, c = 0;
  const frac = x => (x - Math.floor(x)) * 4294967296 | 0;
  while (c < 64) { let p = true; for (let i = 2; i * i <= n; i++) if (n % i === 0) { p = false; break; } if (p) { if (c < 8) H[c] = frac(Math.pow(n, 1/2)); K[c++] = frac(Math.pow(n, 1/3)); } n++; }
  const bytes = new TextEncoder().encode(str), l = bytes.length, words = [];
  for (let i = 0; i < l; i++) words[i >> 2] |= bytes[i] << (24 - (i % 4) * 8);
  words[l >> 2] |= 0x80 << (24 - (l % 4) * 8);
  const total = ((l + 8 >> 6) + 1) * 16; for (let i = words.length; i < total; i++) words[i] = words[i] | 0;
  words[total - 1] = l * 8; words[total - 2] = Math.floor(l * 8 / 4294967296);
  const r = (x, y) => x >>> y | x << (32 - y), h = H.slice(), w = [];
  for (let j = 0; j < total; j += 16) {
    let [a, b, cc, d, e, f, g, hh] = h;
    for (let i = 0; i < 64; i++) {
      w[i] = i < 16 ? words[j + i] | 0 : (r(w[i-2],17) ^ r(w[i-2],19) ^ w[i-2] >>> 10) + w[i-7] + (r(w[i-15],7) ^ r(w[i-15],18) ^ w[i-15] >>> 3) + w[i-16] | 0;
      const t1 = hh + (r(e,6) ^ r(e,11) ^ r(e,25)) + (e & f ^ ~e & g) + K[i] + w[i] | 0;
      const t2 = (r(a,2) ^ r(a,13) ^ r(a,22)) + (a & b ^ a & cc ^ b & cc) | 0;
      hh = g; g = f; f = e; e = d + t1 | 0; d = cc; cc = b; b = a; a = t1 + t2 | 0;
    }
    [a, b, cc, d, e, f, g, hh].forEach((v, i) => h[i] = h[i] + v | 0);
  }
  return h.map(v => (v >>> 0).toString(16).padStart(8, "0")).join("");
}
"""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>The Random Investor: the complete record, __AS_OF__</title>
<style>
:root{--sea:#0f4a40;--ink:#1d2b28;--ink2:#3f4843;--muted:#5d655f;--line:#e7dfcd;--paper:#faf6ee;--gold:#6d5a33}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui,-apple-system,"Segoe UI",Arial,sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 18px 60px}h1,h2{font-family:Georgia,"Times New Roman",serif;line-height:1.2}h1{font-size:34px;margin:.2em 0 .3em}h2{font-size:22px;margin:0 0 8px}
section{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:16px 0}
.note{color:var(--muted);font-size:14px}code{font:13px ui-monospace,Menlo,Consolas,monospace;background:#f1ece0;padding:1px 5px;border-radius:5px;word-break:break-all}
button{font:inherit;font-weight:700;padding:9px 18px;border-radius:22px;border:0;background:var(--sea);color:#fff;cursor:pointer}
.result{font-weight:700;min-height:1.4em}.ok{color:#1f6b4f}.bad{color:#a2412b}
.bar{display:flex;flex-wrap:wrap;gap:8px}.bar input,.bar select{font:inherit;font-size:15px;padding:8px 11px;border:1px solid #d9cfba;border-radius:10px;background:#fff;color:var(--ink)}.bar input{flex:1 1 220px}
ul.list{list-style:none;padding:0;margin:10px 0 0}
details.e{border:1px solid var(--line);border-radius:11px;margin:7px 0;background:#fff;overflow:hidden}
details.e>summary{list-style:none;display:grid;grid-template-columns:58px 108px 1fr;gap:10px;padding:9px 13px;cursor:pointer}details.e>summary::-webkit-details-marker{display:none}
details.e[open]>summary{background:var(--paper);border-bottom:1px solid var(--line)}
.seq{font:700 13px ui-monospace,Menlo,monospace;color:var(--gold)}.when{color:var(--muted);font-size:14px}.tag{font-size:12px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--gold);margin-right:8px}
table{width:100%;border-collapse:collapse}td{padding:6px 8px;border-bottom:1px solid #f0eadc;vertical-align:top;font-size:14px;overflow-wrap:anywhere}td:first-child{width:30%;overflow-wrap:normal;color:var(--muted);font-weight:700}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4efe4;padding:8px;border-radius:6px;font-size:13px;margin:0}
@media (max-width:360px){.fields td{display:block;width:auto!important}.fields td:first-child{border:0;padding-bottom:0}}
.fields{padding:8px 13px 12px}.fields dl.sub{margin:0}.fields dl.sub>div{padding:3px 0;border-bottom:1px solid #f3eddf}.fields dl.sub>div:last-child{border:0}.fields dt{display:inline;color:var(--muted)}.fields dt::after{content:": "}.fields dd{display:inline;margin:0;overflow-wrap:anywhere}.fields dd>dl.sub,.fields dd>ol{margin:2px 0 2px 14px}.rawl{margin-top:10px;font-size:14px}.rawl summary{cursor:pointer;color:var(--sea)}.more{margin-top:10px}.lnk{all:unset;cursor:pointer;color:#0f4a40;text-decoration:underline;font-size:14px}@media (max-width:760px){.lnk{padding:7px 0}summary{min-height:34px;align-content:center}}.lnk:focus-visible{outline:2px solid currentColor}.btn2{background:#fff;color:var(--sea);border:1px solid var(--sea)}
.kpis{display:flex;flex-wrap:wrap;gap:6px 22px;font-size:15px}.kpis b{color:var(--sea);font-size:18px}
@media (max-width:560px){details.e>summary{grid-template-columns:44px 1fr}details.e>summary .what{grid-column:1/-1}h1{font-size:28px}}
__FMT_CSS__</style></head><body><main>
<h1>The Random Investor: the complete record</h1>
<p>Every draw, purchase, verdict, decision and sale, exactly as stored, up to __AS_OF__. This one file is the whole record. It opens in any browser, with no internet and nothing else to download.</p>
__TEST__<section>
<div class="kpis"><span><b>__N__</b> entries</span><span>Newest fingerprint <code>__HEAD16__…</code></span></div>
<p><button id="check">Check every entry now</button></p>
<p id="res" class="result" role="status"></p>
<p class="note">Every entry carries a fingerprint (SHA-256, a public formula) worked out from its exact words, and each fingerprint includes the one before. The button works every fingerprint out again, right here, and confirms the chain is unbroken.</p>
<p class="note">That catches a careless edit. Someone determined could rework every fingerprint after the change, so the check below matters more: the newest fingerprint must match the one stamped into Bitcoin and the one printed on the site's verify page. A change anywhere earlier would alter it.</p>
</section>
<section><h2>Does this copy match the Bitcoin stamp?</h2>
<div id="stamp"></div>
</section>
<section>
<div class="bar"><input id="q" type="search" placeholder="Search: a ticker, a company, a word, a date…" aria-label="Search"><select id="type" aria-label="Kind of entry"></select><select id="yr" aria-label="Year"></select><select id="ord" aria-label="Order"><option value="new">Newest first</option><option value="old">Oldest first</option></select></div>
<p class="note" id="count"></p><p class="foldbar" style="text-align:right;margin:4px 0"><button type="button" class="lnk" data-x="1">Expand all shown</button> · <button type="button" class="lnk" data-x="0">Collapse all</button></p><ul class="list" id="list"></ul><p class="more"><button id="more" class="btn2" hidden>Show more</button></p>
</section>
<section><h2>How the record is kept</h2><div class="fmt">__FORMAT__</div>
<p class="note">This copy was checked against the record itself when it was made: __N__ entries, newest fingerprint <code>__HEAD__</code>.</p></section>
</main>
<script type="application/json" id="rows">__ROWS__</script>
<script type="application/json" id="meta">__META__</script>
<script>
__SHA__
__ENTRY__
const $ = s => document.querySelector(s), esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const LINES = JSON.parse($("#rows").textContent), META = JSON.parse($("#meta").textContent), ALL = LINES.map(l => JSON.parse(l));
const KIND = {universe: "Stock list fixed", draw_request: "Draw asked for", draw_void: "Draw cancelled", draw: "Company drawn", buy: "Bought", ai_verdict: "AI verdict", ai_no_consensus: "AIs couldn't agree", owner_decision: "My decision", review: "Warren–Charlie review", random_review: "Random yearly review", exit: "Sold", corporate: "Company event", dividend: "Dividend", split: "Stock split", ticker_change: "Ticker change", note: "Note", post_mortem: "Lesson learned", correction: "Correction", archive: "Monthly copy made", letter: "Letter", seal: "Year sealed", config_change: "Costs and rules"};
const CO = META.companies || {}, tick = id => (CO[id] || {}).ticker || id, num = n => Number(n || 0).toLocaleString("en-US"), day = TRI_ENTRY.day;
const r1 = s => s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : "";
const splitWords = r => { r = Number(r); const n = 1 / r, w = x => String(+x.toFixed(3)); return !(r > 0) ? "stock split" : r >= 1 ? `${w(r)}-for-1 split` : Math.abs(n - Math.round(n)) < 0.01 * n ? `1-for-${Math.round(n)} reverse split` : `${w(r)}-for-1 split`; };   // 0.04 -> "1-for-25 reverse split"
const WHY = {X1: "the original reasoning was wrong", X2: "the moat or the business economics wore away", X3: "management could no longer be trusted", X4: "the balance sheet put survival in doubt", RW1: "the yearly random draw said Sell", RW2: "the company was bought out for cash", RW3: "it merged into another company", RW4: "it was delisted or went bankrupt"};   // as RULE_WORDS in tools/ledger.py
// The same words as the company page: agreeing, the same verdict with some tests changed, or overriding the AI
const agreeWords = e => { if (e.accepts_ai) return ", agreeing with the AI";
  const v = ALL.filter(x => x.type === "ai_verdict" && x.id === e.id && x.seq < e.seq).pop();
  return !v ? "" : v.result !== e.decision ? ", overriding the AI" : ", the same verdict as the AI but a different call on at least one test"; };
// Settings entries: the one that starts the permanent record gets its own title; a rules version says which one
const START = e => e.type === "config_change" && /^The permanent record starts/.test(e.note || "");
const kindOf = e => START(e) ? "The record starts" : e.type === "config_change" && e.protocol ? "Research rules" : KIND[e.type] || e.type;
const cfgSays = e => START(e) ? "The permanent record starts here, with the costs and rules it is kept by."
  : e.protocol ? `Research rules version ${esc(e.protocol)} are used from here on` : "Costs and rules the record is kept by, from this date";
function says(e) {
  const t = e.id ? `<b>${esc(e.ticker || tick(e.id))}</b>` : "";
  return ({universe: () => `${num(e.count)} U.S.-listed stocks`, draw_request: () => `Random number to come from drand round ${esc(e.round)}`, draw_void: () => `Cancelled: ${esc(e.reason)}`,
    draw: () => `${t}, ${esc(e.name)}`, buy: () => `${t} at ${TRI_ENTRY.money(e.price)}`, ai_verdict: () => `${t}: ${r1(e.result)}`, ai_no_consensus: () => `${t}: the two AIs disagreed`,
    owner_decision: () => `${t}: ${r1(e.decision)}${agreeWords(e)}`, exit: () => `${t} sold, because ${esc(WHY[e.rule] || e.rule)}`, review: () => `${t}: ${e.result === "exit" ? `sold, because ${esc(WHY[e.rule] || e.rule)}` : "hold"}`,
    random_review: () => `${t}: ${r1(e.result)}`, dividend: () => `${t}: ${TRI_ENTRY.money(e.amount)} a share`, split: () => `${t}: ${esc(splitWords(e.ratio))}`, seal: () => `${esc(e.year)} closed for good`, config_change: () => cfgSays(e), archive: () => esc(e.file),
    correction: () => e.adds === "dividend" ? `${t}: late dividend of ${TRI_ENTRY.money(e.amount)} a share added, ex-dividend date ${esc(day(e.ex_date))}` : e.adds === "split" ? `${t}: late ${esc(splitWords(e.ratio))} added, counted from ${esc(day(e.ex_date))}` : `Corrects entry ${esc(e.target_seq)}: ${esc(TRI_ENTRY.dates(e.reason))}`, note: () => esc(e.text), post_mortem: () => `${t}: ${esc(e.lesson)}`, letter: () => `The ${esc(e.year)} letter`}[e.type] || (() => t))();
}
const types = {}; ALL.forEach(e => types[e.type] = (types[e.type] || 0) + 1);
$("#type").innerHTML = `<option value="">Every kind</option>` + Object.entries(types).sort((a, b) => b[1] - a[1]).map(([k, n]) => `<option value="${esc(k)}">${esc(KIND[k] || k)} (${num(n)})</option>`).join("");
$("#yr").innerHTML = `<option value="">Every year</option>` + [...new Set(ALL.map(e => String(e.date).slice(0, 4)))].sort().reverse().map(y => `<option>${y}</option>`).join("");
let shown = 100;
function render() {
  const q = $("#q").value.trim().toLowerCase(), ty = $("#type").value, yr = $("#yr").value;
  let rows = ALL.map((e, i) => [e, i]).filter(([e, i]) => (!ty || e.type === ty) && (!yr || String(e.date).startsWith(yr)) && (!q || (LINES[i] + " " + (KIND[e.type] || "") + " " + (e.id ? tick(e.id) + " " + ((CO[e.id] || {}).name || "") : "")).toLowerCase().includes(q)));
  if ($("#ord").value === "new") rows.reverse();
  $("#count").textContent = rows.length === ALL.length ? (rows.length === 1 ? "Showing the one entry." : `Showing all ${num(rows.length)} entries.`) : `${num(rows.length)} of ${num(ALL.length)} entries match.`;
  $("#list").innerHTML = rows.slice(0, shown).map(([e, i]) => `<li><details class="e"><summary><span class="seq">#${e.seq}</span><span class="when">${esc(day(e.date))}</span><span class="what"><span class="tag">${esc(kindOf(e))}</span>${says(e)}</span></summary>
    <div class="fields"><table>${TRI_ENTRY.rows(e)}</table>
    <details class="rawl"><summary>The line exactly as stored, for checking</summary><pre>${esc(LINES[i])}</pre></details></div></details></li>`).join("") || `<li class="note">Nothing matches.</li>`;
  $("#more").hidden = rows.length <= shown;
}
["q", "type", "yr", "ord"].forEach(id => $("#" + id).addEventListener(id === "q" ? "input" : "change", () => { shown = 100; render(); }));
$("#more").onclick = () => { shown += 100; render(); }; render();
document.querySelectorAll(".foldbar [data-x]").forEach(b => b.onclick = () => document.querySelectorAll("#list details.e").forEach(d => { d.open = b.dataset.x === "1"; }));
$("#check").onclick = () => {
  const r = $("#res"); r.className = "result"; r.textContent = "Checking…";
  setTimeout(() => {
    let prev = "0".repeat(64);
    for (let i = 0; i < LINES.length; i++) {
      const line = LINES[i], m = line.match(/"hash":"([0-9a-f]{64})"/), e = ALL[i];
      const body = line.replace(/,"hash":"[0-9a-f]{64}"/, "").replace(/"hash":"[0-9a-f]{64}",?/, "");
      if (!m || sha256(body) !== m[1]) { r.className = "result bad"; r.textContent = `Entry ${e.seq} no longer matches its own fingerprint, so it was changed after it was written.`; return; }
      if (e.prev !== prev || e.seq !== i) { r.className = "result bad"; r.textContent = `Entry ${e.seq} doesn't point to the entry before it, so something was removed or slipped in between.`; return; }
      prev = m[1];
    }
    r.className = "result ok"; r.textContent = `${LINES.length === 1 ? "The one entry checks" : `All ${num(LINES.length)} entries check`} out and the chain is unbroken. Newest fingerprint: ${prev.slice(0, 16)}…` + (prev === META.head ? "" : " (this differs from the fingerprint printed on the page, so the page text was altered)");
    stampCheck();
  }, 30);
};
function stampCheck() {
  const S = META.stamp, box = $("#stamp");
  if (!S) { box.innerHTML = `<p class="note">${META.mode === "live" ? "No entry had been stamped into Bitcoin yet when this copy was made." : META.unstamped} Compare this copy's newest fingerprint, <code>${esc(META.head)}</code>, with the one on the site's verify page.</p>`; return; }
  const e = ALL[S.seq], line = LINES[S.seq] || "", m = line.match(/"hash":"([0-9a-f]{64})"/);
  const same = !!(e && m && m[1] === S.hash);
  const ots = Uint8Array.from(atob(S.ots_b64), c => c.charCodeAt(0));
  const dig = Array.from(ots.slice(33, 65), b => b.toString(16).padStart(2, "0")).join("");
  const bound = ots[32] === 0x08 && dig === sha256(S.text) && S.text.includes("hash " + S.hash);
  const blob = (data, type) => URL.createObjectURL(new Blob([data], {type}));
  box.innerHTML = `<p class="result ${same && bound ? "ok" : "bad"}">${same && bound ? `Yes. Entry ${S.seq} in this copy has the fingerprint that was stamped.` : `No. Entry ${S.seq} in this copy does not have the fingerprint that was stamped, so this copy differs from the record as it stood.`}</p>
  <p class="note">Stamped: entry ${S.seq}, fingerprint <code>${esc(S.hash)}</code>. ${S.bitcoin ? "The stamp is confirmed in a Bitcoin block." : "The stamp was still waiting for its Bitcoin block when this copy was made; the proof on the verify page is updated once it is confirmed."}</p>
  <h3>How anyone can check the date</h3>
  ${S.bitcoin ? "" : `<p class="note">This stamp wasn't confirmed yet when this copy was made, so allow a few hours after that before trying it.</p>`}<p class="note">This part needs the internet: it uses opentimestamps.org, a website the author of this record has no hand in.</p>
  <ol><li><b>Save both files:</b> <a download="${esc(S.save_as || S.file)}.ots" href="${blob(ots, "application/octet-stream")}">the proof (.ots)</a> and <a download="${esc(S.save_as || S.file)}" href="${blob(S.text, "text/plain")}">the text file (.txt)</a>. They have the same name except for the ending.</li>
  <li><b>Open <a href="https://opentimestamps.org/" target="_blank" rel="noopener">opentimestamps.org</a></b> and find the box under “Stamp &amp; verify”.</li>
  <li><b>Put the proof in first</b>, the file ending in .ots. With the text file first, that website makes a new stamp dated today instead of checking this one.</li>
  <li><b>Then put the text file in the second box</b>, which appears by itself.</li>
  <li><b>Read the answer.</b> A good one says “SUCCESS!” and that a Bitcoin block “attests existence as of ${S.block_time ? esc(S.block_time.slice(0, 10)) + " GMT" : "” and a date, “GMT"}”. If even one letter of the file had changed, the answer would be “FAILURE! File does not match original!”</li>
  <li><b>See that it is this record.</b> The long code at the end of the text file is the fingerprint of entry ${S.seq}, shown above and on that entry in the list below.</li></ol>
  <p class="note">Entries after ${S.seq} are newer than the stamp; the next stamp covers them.</p>`;
}
stampCheck();
</script></body></html>
"""


FMT_CSS = r""".fmt h3{font-family:Georgia,"Times New Roman",serif;font-size:19px;margin:26px 0 6px}.fmt ul,.fmt ol{padding-left:22px;margin:8px 0}.fmt li{margin:6px 0}
.fmt>details{border:1px solid var(--line);border-radius:11px;margin:14px 0;overflow:hidden}.fmt>details>summary{padding:11px 14px;cursor:pointer;font-weight:700;color:var(--sea);background:var(--paper)}.fmt .body{padding:2px 16px 14px}
.fmt .wide{overflow-x:auto}.fmt th{text-align:left;padding:6px 8px;border-bottom:2px solid var(--line);font-size:14px}.fmt td{word-break:normal;overflow-wrap:break-word}.fmt td:first-child{width:auto;color:inherit;font-weight:400}.fmt code{word-break:normal;overflow-wrap:break-word}.fmt td:first-child code{white-space:nowrap}
.fmt pre{word-break:normal;overflow-wrap:anywhere;padding:12px 14px;line-height:1.5}.fmt pre code{background:none;padding:0;word-break:normal}
@media (max-width:560px){.fmt thead{display:none}.fmt tr{display:block;border-bottom:1px solid var(--line);padding:8px 0}.fmt td{display:block;border:0;padding:2px 0}.fmt td[data-h]:not(:first-child)::before{content:attr(data-h) ": ";color:var(--muted)}}
"""

FORMAT_PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · The Random Investor</title>
<style>
__CSS__
</style></head><body><main>
<p><a href="../../ledger.html">← The record, entry by entry</a></p>
<h1>__TITLE__</h1>
<section><div class="fmt">__BODY__</div></section>
</main></body></html>
"""


def format_html(text):
    """events/FORMAT.md as HTML: (title, body). It knows the few marks that file uses: headings, lists, tables, code,
    bold and `names`. The part under "## " goes into a fold named after it. A mark it doesn't know stops the build,
    so nobody is ever shown raw formatting."""
    def words(s):
        parts = re.split(r"`([^`]+)`", s)
        out = "".join("<code>" + html.escape(p, quote=False) + "</code>" if i % 2 else re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", html.escape(p, quote=False)) for i, p in enumerate(parts))
        left = re.sub(r"<code>.*?</code>", "", out)
        if re.search(r"[`*#|]|\]\(", left):
            raise ValueError(f"events/FORMAT.md: formatting the page can't show: {s[:80]!r}")
        return out
    title, body, folded = "", [], False
    blocks = re.findall(r"```\w*\n.*?\n```|(?:(?!```)[^\n]+(?:\n|$))+", text, re.S)
    for b in blocks:
        rows = b.strip("\n").split("\n")
        first = rows[0]
        if first.startswith("```"):
            body.append("<pre><code>" + html.escape("\n".join(rows[1:-1]), quote=False) + "</code></pre>")
        elif first.startswith("# "):
            title = words(first[2:])
        elif first.startswith("## "):
            body.append(("</div></details>" if folded else "") + f"<details><summary>{words(first[3:])}</summary><div class=\"body\">")
            folded = True
        elif first.startswith("### "):
            body.append(f"<h3>{words(first[4:])}</h3>")
        elif all(r.startswith("|") for r in rows):
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            heads = cells[0]
            body.append('<div class="wide"><table><thead><tr>' + "".join(f"<th>{words(c)}</th>" for c in heads) + "</tr></thead><tbody>"
                        + "".join("<tr>" + "".join(f'<td data-h="{html.escape(h)}">{words(c)}</td>' for h, c in zip(heads, r)) + "</tr>" for r in cells[2:]) + "</tbody></table></div>")
        elif all(r.startswith("- ") for r in rows):
            body.append("<ul>" + "".join(f"<li>{words(r[2:])}</li>" for r in rows) + "</ul>")
        elif all(re.match(r"\d+\. ", r) for r in rows):
            body.append("<ol>" + "".join("<li>" + words(r.split(". ", 1)[1]) + "</li>" for r in rows) + "</ol>")
        else:
            body.append("<p>" + words(" ".join(rows)) + "</p>")
    return title, "\n".join(body) + ("</div></details>" if folded else "")


def format_page(text):
    """The same words as a page of their own, linked from the site's record page."""
    title, body = format_html(text)
    css = re.search(r"<style>\n(.*?)__FMT_CSS__", PAGE, re.S)[1] + FMT_CSS
    fill = {"__TITLE__": title, "__CSS__": css, "__BODY__": body.replace("<details>", "<details open>")}
    return re.sub("|".join(fill), lambda m: fill[m[0]], FORMAT_PAGE)


def make(lines, head, as_of, mode, companies, format_text="", stamp=None):
    """lines: the stored lines, in chain order, exactly as in the log files. stamp: the newest
    OpenTimestamps-stamped head, dict(seq, hash, text, ots_b64, bitcoin, file), or None."""
    j = lambda o: json.dumps(o, ensure_ascii=False).replace("<", "\\u003c")   # no "</script" or "<!--" can end the data early
    meta = dict(head=head, as_of=as_of, mode=mode, companies=companies, events=len(lines), stamp=stamp)
    if mode != "live":   # said only while it is true: a copy of the permanent record never mentions the test
        meta["unstamped"] = "The test record is not stamped into Bitcoin. Stamps start with the real record."
    test = '<p class="note">This copy is of the test record, which will be cleared before the experiment officially starts.</p>\n' if mode == "staging" else ""
    fill = {"__TEST__": test, "__FMT_CSS__": FMT_CSS, "__FORMAT__": format_html(format_text)[1], "__SHA__": SHA_JS, "__ENTRY__": open(ENTRY_JS, encoding="utf-8").read(), "__ROWS__": j(lines), "__META__": j(meta), "__AS_OF__": html.escape(as_of), "__N__": f"{len(lines):,}",
            "__HEAD16__": head[:16] if head else "", "__HEAD__": head or ""}
    # One pass over the template only, so nothing inside an entry is ever touched by a later replacement.
    return re.sub("|".join(sorted(map(re.escape, fill), key=len, reverse=True)), lambda m: fill[m.group(0)], PAGE)
