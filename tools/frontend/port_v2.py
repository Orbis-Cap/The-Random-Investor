"""One-off port of the v2 single-file page into site/ (index.html, css, js).
Kept so the changes from v2 are reviewable."""
import re, sys
src, out = sys.argv[1], sys.argv[2]
s = open(src, encoding="utf-8").read()
def rep(old, new, n=1):
    global s
    c = s.count(old)
    assert c == n, (c, old[:80])
    s = s.replace(old, new)

# --- images become files
for k, f in {"__HERO__": "img/hero.webp", "__PORTRAIT__": "img/portrait.webp", "__IMG_CAL__": "img/calendar.webp",
             "__IMG_PORT__": "img/portfolios.webp", "__IMG_DISC__": "img/discussion.webp", "__IMG_ARCH__": "img/companies.webp"}.items():
    rep(k, f)
# --- ledger: built data instead of embedded JSON
s = re.sub(r'<script type="application/json" id="ledger">.*?</script>\s*', "", s, flags=re.S)
rep('const LEDGER = JSON.parse($("#ledger").textContent);', 'const LEDGER = window.TRI_DATA;')
s = re.sub(r"/\* Random reviews: every Random holding.*?const RANDOM_EXITS = computeRandomExits\(\);",
  '''/* Random yearly reviews come from the event log (built by tools/tri.py). */
const RANDOM_REVIEWS = {}, RANDOM_EXITS = {};
for (const p of LEDGER.picks) { RANDOM_REVIEWS[p.id] = p.randomReviews || []; const x = RANDOM_REVIEWS[p.id].find(r => r.result === "exit"); if (x) RANDOM_EXITS[p.id] = {...x, rule: "RW1"}; }''', s, flags=re.S)
s = s.replace("Coin flip: Sell.", "Random draw: Sell.").replace("Coin flip: Hold.", "Random draw: Hold.").replace("<b>Coin flip · ", "<b>Random draw · ")

# --- portfolio maths now comes from the engine
s = re.sub(r"function positions\(pf\) \{.*?\n\}\nfunction perf\(pf\) \{.*?\n\}\n", '''const PF = LEDGER.portfolios;
let LIVE = null; // live/snapshot.json, refreshed every 10 minutes when served over http(s)
function perf(pf) {
  const P = PF[pf];
  const pos = P.positions.map(x => {
    const p = PICKS.find(q => q.id === x.id) || {id: x.id, ticker: x.ticker, name: x.name, date: x.date};
    const q = !x.exit && LIVE?.quotes?.[x.ticker];
    const last = q ? q.p : x.last, value = q ? x.shares * q.p : x.value;
    return {...x, p, last, value, live: !!q, ret: x.invested ? (value + x.dividends) / x.invested - 1 : null};
  });
  const value = P.cash + pos.filter(x => !x.exit).reduce((s, x) => s + x.value, 0);
  const live = pos.some(x => x.live);
  return {...P, pos, value: live ? value : P.value, ret: P.deposits ? (live ? value : P.value) / P.deposits - 1 : null, dep: P.deposits, live};
}
''', s, count=1, flags=re.S)
assert "const PF = LEDGER.portfolios" in s

# --- chart: add the equal-weight line (RSP) and cash in the tooltip
rep('const C_PF = "#00806a", C_BM = "#b07a2a";', 'const C_PF = "#00806a", C_BM = "#b07a2a", C_EW = "#5a64a8";')
rep('const ymax = Math.max(...rows.flatMap(r => [r.v, r.b])) * 1.08;', 'const ymax = Math.max(...rows.flatMap(r => [r.v, r.b, r.r || 0])) * 1.08;')
rep('''    <path d="${path("b")}" fill="none" stroke="${C_BM}" stroke-width="2" stroke-dasharray="6 4"/>''',
    '''    <path d="${path("r")}" fill="none" stroke="${C_EW}" stroke-width="2" stroke-dasharray="2 4"/>
    <path d="${path("b")}" fill="none" stroke="${C_BM}" stroke-width="2" stroke-dasharray="6 4"/>''')
rep('<text x="${X(dnum(L.d)) + 10}" y="${ly2 + 4 - sep}" class="lbl">S&amp;P 500 TR</text>', '<text x="${X(dnum(L.d)) + 10}" y="${ly2 + 4 - sep}" class="lbl">S&amp;P 500</text>')
rep('<span><i class="sw dash" style="border-color:${C_BM}"></i>Same $1,000s in the S&amp;P 500 TR</span>',
    '<span><i class="sw dash" style="border-color:${C_BM}"></i>Same dollars in the S&amp;P 500 (SPY)</span><span><i class="sw dash" style="border-color:${C_EW};border-top-style:dotted"></i>Equal-weight S&amp;P (RSP)</span>')
rep('''<span><i class="sw dash" style="border-color:${C_BM}"></i>S&amp;P 500 TR ${fmtUSD(best.b)} (${pctFmt(best.b / best.dep - 1)})</span><span class="note">Capital in ${fmtUSD(best.dep)}</span>''',
    '''<span><i class="sw dash" style="border-color:${C_BM}"></i>S&amp;P 500 ${fmtUSD(best.b)} (${pctFmt(best.b / best.dep - 1)})</span><span><i class="sw dash" style="border-color:${C_EW}"></i>Equal-weight ${fmtUSD(best.r)} (${pctFmt(best.r / best.dep - 1)})</span><span class="note">Cash ${fmtUSD(best.cash)} · capital in ${fmtUSD(best.dep)}</span>''')
rep('aria-label="${esc(pfName)} value compared with the S&P 500 total return on the same dates"', 'aria-label="${esc(pfName)} value compared with the same dollars in the S&P 500 and the equal-weight S&P 500"')

# --- portfolios page: KPIs, holdings with Cash line and costs
s = re.sub(r'  \$\("#pfKpis"\)\.innerHTML = `.*?`;\n', '''  const T = P.totals;
  $("#pfKpis").innerHTML = `
    <div class="kpi"><b>${fmtUSD(P.value)}</b><span>${P.live ? "Live value · " + esc(LIVE.label) : "Value on " + esc(shortDate(AS_OF))} · ${fmtUSD(P.dep).replace(".00","")} in</span></div>
    <div class="kpi"><b>${pctFmt(P.ret)}</b><span>Total return</span></div>
    <div class="kpi"><b>${pctFmt(P.bret)}</b><span>S&amp;P 500, same dollars and dates</span></div>
    <div class="kpi ${diff >= 0 ? "up" : "down"}"><b>${ppFmt(diff)}</b><span>${diff >= 0 ? "Ahead of" : "Behind"} the S&amp;P 500</span></div>
    <div class="kpi"><b>${pctFmt(P.rret)}</b><span>Equal-weight S&amp;P (RSP)</span></div>
    <div class="kpi"><b>${held}${exited ? ` <small>+ ${exited} closed</small>` : ""}</b><span>Positions held</span></div>
    <div class="kpi"><b>${fmtUSD(P.cash)}</b><span>Cash (${pctFmt(P.cash / P.value).replace("+","")} of value)</span></div>
    <div class="kpi"><b>${pctFmt(P.mdd)}</b><span>Maximum drawdown</span></div>`;
''', s, count=1, flags=re.S)
s = re.sub(r'  \$\("#chartCap"\)\.textContent = `.*?`;\n', '''  $("#chartCap").textContent = `Every new position brings $1,000 of fresh money, and the same dollars buy the S&P 500 and the equal-weight S&P on the same day; the benchmarks are never sold. Steps up mark new money. Costs paid so far: ${fmtUSD(T.fees)}. Dividends received: ${fmtUSD(T.dividends)}. T-bill interest on Cash: ${fmtUSD(T.interest)}. ${IS_SAMPLE ? "All prices and index values here are fictional samples, not market data." : ""}`;
''', s, count=1, flags=re.S)
s = re.sub(r'  \$\("#posTable"\)\.innerHTML = P\.pos\.slice\(\)\.reverse\(\)\.map\(x => \{.*?\n  \}\)\.join\(""\) \|\| `<tr><td colspan="9" class="note">No positions recorded yet\.</td></tr>`;\n',
'''  $("#posTable").innerHTML = P.pos.slice().reverse().map(x => {
    const d = x.ret - x.bret, rule = x.exit?.rule;
    const status = x.exit ? `<span class="chip fail">${String(rule).startsWith("RW") ? "Closed" : "Exited"} ${esc(shortDate(x.exit.date))}</span><div class="note">${esc(rule)} · ${esc(RULE_NAMES[rule] || "")}</div>` : `<span class="chip pass">Held</span>${x.lots.length > 1 ? `<div class="note">${x.lots.length - 1} top-up${x.lots.length > 2 ? "s" : ""}</div>` : ""}`;
    return `<tr data-open="${esc(x.p.id)}" tabindex="0"><td><b>${esc(x.ticker)}</b></td><td>${esc(x.name)}</td><td>${esc(shortDate(x.date))}</td>
      <td class="num">${fmtUSD(x.entry)}</td><td class="num">${fmtUSD(x.last)}${x.live ? ' <span class="live-dot" title="Live price">live</span>' : ""}</td><td class="num">${fmtUSD(x.invested)}</td><td class="num">${fmtUSD(x.value)}</td><td class="num">${pctFmt(x.ret)}</td><td class="num">${pctFmt(x.bret)}</td>
      <td class="num ${d >= 0 ? "pos" : "neg"}">${ppFmt(d)}</td><td class="num">${fmtUSD(x.fees)}</td><td>${status}</td></tr>`;
  }).join("") + `<tr class="cash-row"><td><b>CASH</b></td><td>Sale proceeds, dividends and interest, earning the 3-month T-bill rate</td><td></td><td></td><td></td><td></td><td class="num">${fmtUSD(P.cash)}</td><td></td><td></td><td></td><td></td><td><span class="chip">${pctFmt(P.cash / P.value).replace("+","")}</span></td></tr>
    <tr class="total-row"><td><b>TOTAL</b></td><td>Capital in ${fmtUSD(P.dep)}</td><td></td><td></td><td></td><td></td><td class="num"><b>${fmtUSD(P.value)}</b></td><td class="num"><b>${pctFmt(P.ret)}</b></td><td class="num">${pctFmt(P.bret)}</td><td class="num ${diff >= 0 ? "pos" : "neg"}">${ppFmt(diff)}</td><td class="num">${fmtUSD(T.fees)}</td><td></td></tr>`;
  $("#costNote").innerHTML = `Costs paid: spread ${fmtUSD(T.spread)}, SEC Section 31 fee ${fmtUSD(T.sec)}, FINRA TAF ${fmtUSD(T.taf)}, commission $0.00, taxes $0.00. Returns include dividends. <a href="data/trades-${pfSel}.csv" download>Trades CSV</a> · <a href="data/values-${pfSel}.csv" download>Daily values CSV</a> · <a href="data/ledger.jsonl" download>Full ledger (JSONL)</a>`;
''', s, count=1, flags=re.S)
assert 'id="costNote"' not in s
rep('<thead><tr><th>Ticker</th><th>Company</th><th>Entered</th><th class="num">Entry</th><th class="num">Latest / exit</th><th class="num">Return</th><th class="num">S&amp;P same period</th><th class="num">Difference</th><th>Status</th></tr></thead>\n        <tbody id="posTable"></tbody>\n      </table></div>',
    '<thead><tr><th>Ticker</th><th>Company</th><th>Entered</th><th class="num">Entry</th><th class="num">Latest / exit</th><th class="num">Invested</th><th class="num">Value</th><th class="num">Return</th><th class="num">S&amp;P same period</th><th class="num">Difference</th><th class="num">Costs</th><th>Status</th></tr></thead>\n        <tbody id="posTable"></tbody>\n      </table></div>\n      <p class="note" id="costNote" style="margin-top:12px"></p>')
rep('$("#pfSubRandom").textContent = `${R.pos.length} positions', '$("#pfSubRandom").textContent = `${R.pos.filter(x => !x.exit).length} held')
rep('$("#pfSubWc").textContent = `${WC.pos.length} positions', '$("#pfSubWc").textContent = `${WC.pos.filter(x => !x.exit).length} held')
rep('RW2:"cash takeover", RW4:"delisting or bankruptcy"}', 'RW2:"cash takeover", RW3:"stock merger", RW4:"delisting or bankruptcy"}')
rep('<p>Every position starts as a virtual $1,000 at the recorded entry price, measured against the same $1,000 in the S&amp;P 500 (total return) on the same dates.</p>',
    '<p>Every new position starts as a virtual $1,000. The same dollars go into the S&amp;P 500 on the same day, dividends included, and are never sold.</p>')
rep('PF_META = {\n  random: {title:"The Random Portfolio", desc:"Every draw is entered. Each holding is reviewed once a year, like Warren–Charlie holdings, but an unweighted random draw decides Hold or Sell, whatever the holding’s size or result. Takeovers, delistings and bankruptcies also close positions."},',
    'PF_META = {\n  random: {title:"The Random Portfolio", desc:"Every draw is bought at the next close. Once a year an unweighted random draw decides Hold or Sell for each holding, whatever its size or result. Sale proceeds and dividends wait in Cash, earning the T-bill rate."},')
rep('Each is looked at again when a new annual report or material news arrives, and sold only under their exit rules X1 to X4."}',
    'Each is looked at again when a new annual report or material news arrives. A business that still passes, at a price that still passes Test 7, gets topped up from Cash. Sales happen only under their exit rules X1 to X4."}')

# --- rules text that the approved mechanics changed
rep('<li><b>E3</b> Price is judged at the recorded entry price, and it needs a margin of safety below a conservative estimate of value.</li>',
    '<li><b>E3</b> Price is judged at the close on the day the decision is made, and it needs a margin of safety below a conservative estimate of value. Test 7 is re-run at that price before buying.</li>')
rep('<li>Buffett sometimes sold to fund a better idea. Here every pick gets fresh virtual money, so that situation never arises.</li>',
    '<li>Buffett sometimes sold to fund a better idea. Here every pick gets fresh virtual money, so that situation never arises.</li>\n            <li>Adding to a holding is theirs too: Berkshire kept buying businesses it already owned when they still passed and the price was right. Here that happens at each review, from Cash, largest margin of safety first.</li>')
rep('''          <ul>
            <li>A Warren–Charlie position starts on the selection date, at the same price as the Random Portfolio, so research time can’t add hindsight.</li>
            <li>Each company gets one chance. A Fail is never reversed later at a better price.</li>
            <li>A Warren–Charlie exit is recorded at the closing price on the review date. The proceeds stay as cash earning nothing.</li>
          </ul>''', '''          <ul>
            <li>Each new pick brings $1,000 of fresh virtual money. Fractional shares are allowed.</li>
            <li>The Random Portfolio buys at the next close after the draw. The Warren–Charlie Portfolio buys at the close on the day I record the decision, after re-running Test 7 at that price.</li>
            <li>A company drawn again gets a new $1,000 lot in the Random Portfolio and a fresh Warren–Charlie review.</li>
            <li>Each portfolio shows its Cash. Sale proceeds and dividends go there and earn the 3-month T-bill rate, as Berkshire’s cash does.</li>
            <li>Costs follow real life: $0 commission, a half-spread on every trade by company size (0.02% to 0.50%), the SEC Section 31 fee and the FINRA trading activity fee on sales. Taxes are left out.</li>
            <li>Takeovers, mergers, spin-offs, delistings and bankruptcies follow RW2 to RW4 in both portfolios.</li>
          </ul>''')
rep('<li>Dividends are reinvested and splits adjusted. Each price records its source and the date it was retrieved.</li>',
    '<li>Dividends are paid into Cash, not reinvested automatically, the way Berkshire collects them. Splits adjust share counts. Each price records its source and the date it was retrieved.</li>')
rep('<li>Each pick adds $1,000 to the portfolio and $1,000 to its S&amp;P 500 total-return comparison on the same date.</li>',
    '<li>Each $1,000 of new money also buys the S&amp;P 500 (SPY) and the equal-weight S&amp;P 500 (RSP) on the same date, dividends included.</li>')

# --- responsive canvas: fill the whole screen at any aspect ratio
s = re.sub(r"/\* Fit the fixed canvas to the screen \*/\nfunction fitStage\(\) \{.*?\n\}\naddEventListener\(\"resize\", fitStage\); fitStage\(\);",
'''/* Responsive canvas: the stage always fills the screen. Layout units grow with
   the screen's own shape (no fixed ratio, no bars); the scale s keeps type fluid. */
function fitStage() {
  const W = innerWidth, H = innerHeight, portrait = W / H < 0.95 || W < 760;
  document.documentElement.classList.toggle("portrait", portrait);
  const minW = portrait ? 400 : 1280, minH = portrait ? 700 : 760;
  const s = Math.min(W / minW, H / minH);
  const st = $("#stage"); st.style.width = W / s + "px"; st.style.height = H / s + "px";
  st.style.transform = `scale(${s})`;
  document.documentElement.style.setProperty("--s", s.toFixed(4));
  if (fitStage.p !== portrait) { fitStage.p = portrait; renderPortfolios(); }
  updateChrome();
}
addEventListener("resize", fitStage); fitStage();''', s, count=1, flags=re.S)
assert "minW = portrait ? 400" in s

# --- view controls: show background, panel opacity, expand-to-focus panels, live prices
rep('''  <button type="button" id="upBtn" aria-label="Scroll up">↑</button>''', '''  <button type="button" id="viewBtn" aria-pressed="false" aria-label="Show the background only" title="Show the background (V)"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg></button>
  <label class="op" title="Panel opacity"><span class="sr">Panel opacity</span><input type="range" id="opRange" min="35" max="100" step="5" value="100" aria-label="Panel opacity"></label>
  <button type="button" id="upBtn" aria-label="Scroll up">↑</button>''')
rep('window.TRI = {sha256, draw, buildUniverse}; // exposed for verification / testing', '''window.TRI = {sha256, draw, buildUniverse, data: LEDGER}; // exposed for verification / testing

/* ---------------- View controls (TODO 1.17, 1.18) ---------------- */
const root = document.documentElement, store = (k, v) => { try { v === undefined ? 0 : localStorage.setItem(k, v); return localStorage.getItem(k); } catch { return null; } };
function setBgOnly(on) {
  root.classList.toggle("bg-only", on); $("#viewBtn").setAttribute("aria-pressed", on);
  $("#viewBtn").setAttribute("aria-label", on ? "Show the panels again" : "Show the background only"); store("tri.bgOnly", on ? "1" : "0");
}
function setOpacity(v) { root.style.setProperty("--ui-a", (v / 100).toFixed(2)); $("#opRange").value = v; store("tri.opacity", v); }
$("#viewBtn").addEventListener("click", () => setBgOnly(!root.classList.contains("bg-only")));
$("#opRange").addEventListener("input", e => setOpacity(+e.target.value));
setOpacity(+(store("tri.opacity") || 100)); setBgOnly(store("tri.bgOnly") === "1");
// Expand-to-focus: any panel that scrolls can open to (almost) the full screen.
$$(".glass").forEach(g => {
  if (!g.matches(".scroller") && !g.querySelector(".scroller, .table-wrap")) return;
  const b = document.createElement("button"); b.type = "button"; b.className = "expand"; b.setAttribute("aria-label", "Expand this panel"); b.title = "Expand (F) · Esc to close";
  b.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';
  b.addEventListener("click", () => toggleFocus(g)); g.prepend(b);
});
let focused = null;
function toggleFocus(g) {
  if (focused && focused !== g) toggleFocus(focused);
  const on = !g.classList.contains("focused"); g.classList.toggle("focused", on); focused = on ? g : null;
  root.classList.toggle("has-focus", on);
  const b = g.querySelector(".expand"); b.setAttribute("aria-label", on ? "Shrink this panel" : "Expand this panel");
  b.innerHTML = on ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7"/></svg>' : '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';
  if (current === "portfolios") renderPortfolios();
}
// Scrollable areas take keyboard focus, so arrow keys, Page Up/Down and Space scroll them.
$$(".scroller, .table-wrap").forEach(el => { if (!el.hasAttribute("tabindex")) el.tabIndex = 0; });
document.addEventListener("keydown", e => {
  if (e.target.closest("input, textarea, select, dialog")) return;
  if (e.key === "Escape" && focused) { toggleFocus(focused); e.preventDefault(); }
  else if (e.key.toLowerCase() === "v" && !e.metaKey && !e.ctrlKey) setBgOnly(!root.classList.contains("bg-only"));
  else if (e.key.toLowerCase() === "f" && !e.metaKey && !e.ctrlKey) { const g = (document.activeElement?.closest(".glass")) || $$(".panel:not([hidden]) .glass").find(x => x.querySelector(".expand")); if (g?.querySelector(".expand")) toggleFocus(g); }
});
$$(".nav [role=tab], .nav button").forEach(b => b.addEventListener("click", () => { if (focused) toggleFocus(focused); }));

/* ---------------- Live prices (TODO 4.11–4.14) ---------------- */
async function loadLive() {
  if (location.protocol === "file:") return;
  try {
    const r = await fetch("live/snapshot.json", {cache: "no-store"}); if (!r.ok) return;
    const j = await r.json(); if (!j.quotes || !Object.keys(j.quotes).length) return;
    const t = new Date(j.asOf); LIVE = {...j, label: t.toLocaleTimeString("en-US", {hour: "numeric", minute: "2-digit", timeZoneName: "short"})};
    renderPortfolios();
  } catch {}
}
loadLive(); setInterval(loadLive, 10 * 60 * 1000);
// Reload the built data at least every 15 minutes so new entries and exits appear without a manual refresh.
setInterval(() => { if (!document.hidden && !document.querySelector("dialog[open]") && !focused) location.reload(); }, 15 * 60 * 1000);''')

# --- CSS additions
rep("--glass:rgba(250,246,238,.9);", "--ui-a:1; --glass:rgba(250,246,238,calc(.9 * var(--ui-a)));")
css_add = '''
/* ==== v3: view controls, focus panels, easier scrolling ==== */
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
.dock .op{display:flex;align-items:center}
.dock .op input{width:84px;accent-color:var(--gold-soft);cursor:pointer}
.dock button[aria-pressed=true]{background:var(--gold-soft);color:var(--ink);border-color:var(--gold-soft)}
.bg-only .tab-inner,.bg-only .hero-copy,.bg-only .principles,.bg-only .home-section,.bg-only .preview-badge,.bg-only .tab-bg::after,.bg-only .hero::before{opacity:0!important;pointer-events:none!important;transition:opacity .35s}
.bg-only .tab-bg img,.bg-only .hero-img img{filter:none}
.tab-inner,.hero-copy,.principles{transition:opacity .35s}
.glass{position:relative}
.glass .expand{position:absolute;top:10px;right:10px;z-index:5;width:34px;height:34px;border-radius:50%;border:1px solid var(--glass-line);background:rgba(255,255,255,.75);color:var(--ink);display:grid;place-items:center;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.12)}
.glass .expand:hover,.glass .expand:focus-visible{background:#fff}
.glass.focused{position:fixed!important;inset:calc(var(--nav-h) + 10px) 16px 16px 16px;z-index:80;max-height:none!important;height:auto!important;width:auto!important;margin:0!important;display:flex;flex-direction:column;--glass:rgba(250,246,238,.97);background:var(--glass);box-shadow:0 30px 90px rgba(0,0,0,.45)}
.glass.focused.scroller,.glass.focused .scroller,.glass.focused .pane{flex:1 1 auto;max-height:none!important;min-height:0}
.has-focus .dock{z-index:90}
.scroller,.table-wrap{scrollbar-width:auto;scroll-behavior:smooth}
.scroller::-webkit-scrollbar,.table-wrap::-webkit-scrollbar{width:14px;height:14px}
.scroller::-webkit-scrollbar-thumb,.table-wrap::-webkit-scrollbar-thumb{background:rgba(15,74,64,.45);border-radius:10px;border:3px solid transparent;background-clip:padding-box}
.scroller:focus-visible,.table-wrap:focus-visible{outline:2px solid var(--gold-soft);outline-offset:2px}
.cash-row td{background:rgba(15,74,64,.06);font-style:italic}
.total-row td{border-top:2px solid rgba(15,74,64,.35)}
.live-dot{font:900 9px var(--sans);letter-spacing:.1em;text-transform:uppercase;color:#fff;background:#c0392b;border-radius:8px;padding:1px 5px;vertical-align:middle}
.portrait .dock .op input{width:60px}
.portrait .glass.focused{inset:calc(var(--nav-h) + 6px) 6px 6px 6px}
@media (forced-colors:active){.glass .expand{border:1px solid ButtonText}}
'''
rep("</style>", css_add + "</style>")
# no letterbox backdrop needed any more
rep('#stage{position:fixed;left:0;top:0;width:1600px;height:900px;transform-origin:0 0;container-type:size;overflow:hidden;z-index:1;background:var(--sea-deep);box-shadow:0 0 80px rgba(0,0,0,.5)}',
    '#stage{position:fixed;left:0;top:0;width:100vw;height:100vh;transform-origin:0 0;container-type:size;overflow:hidden;z-index:1;background:var(--sea-deep)}')

# --- split into files
css = re.search(r"<style>(.*?)</style>", s, re.S).group(1)
js = re.search(r"<script>\n(.*?)</script>", s, re.S).group(1)
s = s.replace("<style>" + css + "</style>", '<link rel="stylesheet" href="css/site.css">')
s = s.replace("<script>\n" + js + "</script>", '<script src="data/site.js"></script>\n<script src="js/app.js"></script>')
s = s.replace('<meta name="theme-color" content="#0f3f37">', '<meta name="theme-color" content="#0f3f37">\n<link rel="alternate" type="application/rss+xml" title="TRI updates" href="feed.xml">\n<link rel="preload" as="image" href="img/hero.webp">')
open(out + "/index.html", "w", encoding="utf-8").write(s)
open(out + "/css/site.css", "w", encoding="utf-8").write(css.strip() + "\n")
open(out + "/js/app.js", "w", encoding="utf-8").write(js)
print("ok", len(s), len(css), len(js))
