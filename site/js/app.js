(() => {
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const toast = msg => { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 2200); };

/* ---------------- Data ---------------- */
const LEDGER = window.TRI_DATA;
const PICKS = LEDGER.picks.slice().sort((a, b) => a.date.localeCompare(b.date));
const IS_SAMPLE = !!LEDGER.meta?.sample;
const MODE = LEDGER.meta?.mode || (IS_SAMPLE ? "sample" : "live");
const ABOUT = {
  sample: ["Preview · sample data", `<p><b>Sample only:</b> every company, price and portfolio value here is a fictional example. None of it is a real pick, decision or price.</p><p><b>Working:</b> every tab, the calendar, the archive, company records, both portfolios with cash, costs, dividends and benchmarks, the Pass/Fail numbers and the verify page.</p>`],
  staging: ["Test run · record will be reset", `<p><b>This is a test run.</b> The draws, prices and decisions shown are real data, but the record is a rehearsal: it will be cleared before the experiment officially starts, and nothing here is final.</p><p>On launch day the permanent, timestamped record begins from zero. Until then, entries can be reset while the site is finished.</p>`],
  live: [null, ""]
}[MODE];
if (MODE === "live") $$(".preview-badge, .sample-flag").forEach(el => el.remove());
else { $("#previewBadge span").textContent = ABOUT[0];
  if (MODE === "staging") $("#previewBadge")?.remove(); /* no test-run badge by the logo; the record stays a resettable test until Go live */ $$(".sample-flag").forEach(el => el.textContent = MODE === "staging" ? "Test run" : "Sample numbers"); }
$("#aboutBody").innerHTML = ABOUT[1] + `<p class="note">Nothing on this site is investment advice. All portfolios are virtual.</p>`;
const CRITERIA = [
  ["understand","Understandability","Can I explain how the company makes money in plain language?"],
  ["moat","Durable advantage","Is there a moat that is likely to persist?"],
  ["economics","Business economics","Are returns on capital, margins and cash generation attractive and consistent?"],
  ["management","Management","Does management behave like a sensible owner with shareholders’ money?"],
  ["balance","Balance sheet","Can the business survive difficult periods without friendly capital markets?"],
  ["predict","Predictability","Can I make a conservative assessment of its future economics?"],
  ["valuation","Valuation","Is the price below a conservative estimate of intrinsic value, with a margin of safety?"]
];
const DECISION = {pass:"Pass", fail:"Fail", pending:"Pending"};   // pending: drawn, my decision still to come
const chip = d => `<span class="chip ${esc(d)}">${esc(DECISION[d] || d)}</span>`;
/* How the owner's final decision compares with the AI verdict (built by tools/tri.py). */
const AGREE = {agreed: ["Agreed with the AI", "Same overall verdict and the same call on every test."],
  tests_differ: ["Same verdict, different tests", "Same overall verdict, but I changed the AI's call on at least one test."],
  overridden: ["Overrode the AI", "My overall verdict differs from the AI's. Mine is final."],
  awaiting: ["Awaiting my decision", "The AI has given its verdict; I have not recorded mine yet. Nothing is bought until I do."],
  owner_only: ["My call, no AI verdict", "Decided without an AI verdict on record."]};
const flag = a => a && AGREE[a] ? `<span class="chip flag ${esc(a)}" title="${esc(AGREE[a][1])}">${esc(AGREE[a][0])}</span>` : "";
const fmtUSD = n => n == null ? "—" : n.toLocaleString("en-US", {style:"currency", currency:"USD"});
// A price per share keeps four decimals under a dollar, where cents would hide it ($0.127)
const fmtPrice = n => n > 0 && n < 1 ? "$" + String(+n.toFixed(4)).padEnd(4, "0") : fmtUSD(n);
const andList = l => l.length > 1 ? l.slice(0, -1).join(", ") + " and " + l.at(-1) : l[0] || "";
const parseISO = s => { const [y,m,d] = s.split("-").map(Number); return new Date(y, m-1, d); };
const iso = d => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
const longDate = d => d.toLocaleDateString("en-US", {weekday:"long", day:"numeric", month:"long", year:"numeric"});
const shortDate = s => parseISO(s).toLocaleDateString("en-US", {day:"numeric", month:"short", year:"numeric"});
const plainDates = s => String(s ?? "").replace(/\b\d{4}-\d\d-\d\d\b/g, shortDate);   // "2026-12-21 close" -> "Dec 21, 2026 close"

/* Lists that grow every year fold by year: the newest year opens, older years stay folded, and
   "Expand all · Collapse all" opens or folds them all at once. */
function byYear(items, dateOf) {
  const m = new Map();
  items.forEach(x => { const y = String(dateOf(x) || "").slice(0, 4) || "Undated"; m.has(y) || m.set(y, []); m.get(y).push(x); });
  return [...m.entries()].sort((a, b) => b[0].localeCompare(a[0]));
}
function foldBar(n) { return n > 1 ? `<div class="fold-bar"><button type="button" class="linkish" data-fold="open">Expand all</button><span aria-hidden="true"> · </span><button type="button" class="linkish" data-fold="close">Collapse all</button></div>` : ""; }
// On phones each table row becomes a small card; every figure carries its column name (see .portrait table.cards)
function labelCells(root) {
  root.querySelectorAll("table.cards").forEach(t => {
    const h = [...t.querySelectorAll("thead th")].map(th => th.textContent);
    t.querySelectorAll("tbody tr").forEach(tr => [...tr.children].forEach((td, i) => { if (td.tagName === "TD") td.dataset.label = td.colSpan > 1 ? "" : h[i] || ""; }));
  });
}
function foldYears(items, dateOf, inner, count) {
  const g = byYear(items, dateOf);
  return `<div class="fold-scope">${foldBar(g.length)}${g.map(([y, xs], i) => `<details class="fold"${i === 0 ? " open" : ""}><summary><b>${esc(y)}</b> <span class="note">${count(xs.length)}</span></summary>${inner(xs)}</details>`).join("")}</div>`;
}
let foldLoading = false;   // Expand all waits once for older years' files, then opens everything
const plural = (w, ws) => n => `${n} ${n === 1 ? w : ws}`;
document.addEventListener("click", e => {
  const b = e.target.closest("[data-fold]"); if (b) {
    const box = b.closest(".fold-scope") || b.closest(".pane, .dlg-body, section") || document, open = b.dataset.fold === "open";
    const later = open ? [...box.querySelectorAll("[data-load-year]")].map(t => t.dataset.loadYear) : [];
    if (later.length && !foldLoading) { foldLoading = true; Promise.allSettled(later.map(loadYear)).then(() => { renderPortfolios(); $("#posFold [data-fold=open]")?.click(); foldLoading = false; }); return; }
    box.querySelectorAll("details.fold, details.yr, details.letter, details.co-d").forEach(d => { d.open = open; });
    box.querySelectorAll("tr.pos-row").forEach(r => setPos(r, open));
    box.querySelectorAll("tbody.tfold").forEach(t => setTfold(t, open));
    return;
  }
  const g = e.target.closest("tbody.tfold .grp-btn"); if (g) {
    const t = g.closest("tbody"), y = t.dataset.loadYear;
    if (y && g.getAttribute("aria-expanded") !== "true") {   // that year's closed positions come from its own file
      g.querySelector(".note")?.insertAdjacentHTML("beforeend", " · loading…");
      loadYear(y).then(() => { renderPortfolios(); const n = $(`#posTbl tbody[data-year="${y}"]`); if (n) setTfold(n, true); },
                       () => { const n = g.querySelector(".note"); if (n) n.textContent = "Couldn't load this year. Try again."; });
    } else setTfold(t, g.getAttribute("aria-expanded") !== "true");
  }
  const t = e.target.closest(".pos-tg"); if (t) { e.stopImmediatePropagation(); setPos(t.closest("tr"), t.getAttribute("aria-expanded") !== "true"); }
});
function setPos(r, open) { r.querySelector(".pos-tg").setAttribute("aria-expanded", open); r.nextElementSibling.hidden = !open; }
function setTfold(t, open) { t.classList.toggle("shut", !open); t.querySelector(".grp-btn")?.setAttribute("aria-expanded", open); }
function yearOptions(items, dateOf, opt) {
  const g = byYear(items, dateOf);
  return g.length > 1 ? g.map(([y, xs]) => `<optgroup label="${esc(y)}">${xs.map(opt).join("")}</optgroup>`).join("") : items.map(opt).join("");
}
/* Random yearly reviews come from the event log (built by tools/tri.py). */
const RANDOM_REVIEWS = {}, RANDOM_EXITS = {};
for (const p of LEDGER.picks) { RANDOM_REVIEWS[p.id] = p.randomReviews || []; const x = RANDOM_REVIEWS[p.id].find(r => r.result === "exit"); if (x) RANDOM_EXITS[p.id] = {...x, rule: "RW1"}; }
// Where a company stands in each portfolio. A Pass alone isn't a purchase (Test 7 is run again at the buying price), and
// a deal can close a holding without any yearly draw, so this reads the holdings themselves, not the verdict.
const inPortfolios = p => {
  const deal = (p.corporate || []).find(c => c.exit), x = RANDOM_EXITS[p.id] || deal;
  const rnd = p.held?.random || !x ? "Random" : `Random (${RANDOM_EXITS[p.id] ? "sold" : "closed"} ${esc(shortDate(x.date))})`;
  if (p.held?.wc) return rnd + " + Warren–Charlie";
  if (p.in_wc) return rnd + ` · Warren–Charlie (closed${p.exit ? " " + esc(shortDate(p.exit.date)) : ""})`;
  return rnd + (p.decision === "pass" ? " · Warren–Charlie: not bought" : " only");
};
const EVENTS = p => [...(p.reviews || []), ...(p.corporate || []).map(c => ({...c, result: c.exit ? "exit" : "hold"})),
  ...(RANDOM_REVIEWS[p.id] || []).map(r => ({date: r.date, type: "Random yearly review", result: r.result, rule: "RW1", note: r.result === "exit" ? `Random draw: Sell. The Random Portfolio position closed at ${fmtPrice(r.price)}.` : "Random draw: Hold. The Random Portfolio keeps the position for another year."}))];
const REVIEWS_BY_DATE = PICKS.flatMap(p => EVENTS(p).map(r => ({p, r}))).reduce((m, x) => ((m[x.r.date] ||= []).push(x), m), {});
// Every draw, repeats too: chance can pick a company again. A repeat is the same company with that draw's own date, price
// and decision.
const DRAWS = PICKS.flatMap(p => { const all = [p, ...(p.redraws || [])]; return all.map((d, i) => i || all.length > 1 ? {...p, ...d, ticker: p.ticker, decision: (i ? d.decision : p.first_decision) || p.decision, nth: i + 1, of: all.length} : p); }).sort((a, b) => a.date.localeCompare(b.date));
const byDate = DRAWS.reduce((m, p) => ((m[p.date] ||= []).push(p), m), {});
const nthDraw = p => p.of > 1 ? ` <span class="note">draw ${p.nth} of ${p.of}</span>` : "";
/* Older years (tools/tri.py split_years): companies no longer held keep a short entry here, and positions closed in
   those years sit in data/years/YYYY.js. A year's file loads the first time one of its companies, or its closed
   positions, are opened. A script tag, not fetch, so a saved copy of the site still works without a server. */
const YEARS_SPLIT = new Set(LEDGER.meta?.years_split || []), YEARS_LOADING = {};
function loadYear(y) {
  y = String(y);
  if (!YEARS_SPLIT.has(y)) return Promise.resolve(false);
  return YEARS_LOADING[y] ||= new Promise((ok, bad) => {
    const s = document.createElement("script");
    s.src = `data/years/${y}.js`;
    s.onload = () => { const d = (window.TRI_YEARS || {})[y]; if (!d) { delete YEARS_LOADING[y]; return bad(new Error("no data for " + y)); } mergeYear(y, d); ok(true); };
    s.onerror = () => { delete YEARS_LOADING[y]; s.remove(); bad(new Error("couldn't load " + y)); };
    document.head.appendChild(s);
  });
}
function mergeYear(y, d) {
  for (const full of d.picks || []) {
    const p = PICKS.find(x => x.id === full.id); if (!p) continue;
    Object.assign(p, full); delete p.stub; RANDOM_REVIEWS[p.id] = p.randomReviews || [];
  }
  for (const k of ["random", "wc"]) { const P = LEDGER.portfolios[k]; P.positions.push(...((d.positions || {})[k] || [])); if (P.older) delete P.older[y]; }
  YEARS_SPLIT.delete(y);
}
const olderCount = P => Object.entries(P.older || {}).filter(([y]) => YEARS_SPLIT.has(y)).reduce((s, [, n]) => s + n, 0);

/* ---------------- Tabs + routing ---------------- */
const TABS = ["experiment","calendar","portfolios","discussion","companies"];
let current = null;
function show(tab, {push = true, focus = false} = {}) {
  if (!TABS.includes(tab)) tab = "experiment";
  if (tab === current) { if (tab === "experiment" && !sheet.hidden) closeSheet(); return; }
  current = tab;
  $$(".nav [role=tab]").forEach(b => { const on = b.dataset.tab === tab; b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
  $$(".panel").forEach(p => {
    const on = p.id === tab;
    p.hidden = !on;
    if (on) { p.scrollTop = 0; p.classList.remove("entering"); void p.offsetWidth; p.classList.add("entering"); p.querySelectorAll(".hero-img img, .tab-bg img").forEach(i => i.loading = "eager"); }
  });
  if (tab !== "experiment") $("#story").hidden = true;
  const bgi = $("#" + tab).querySelector(".tab-bg img, .hero-img img"); if (bgi) $("#backdrop").style.backgroundImage = `url("${bgi.src.replace(".webp", "-m.webp")}")`;
  if (push && location.hash !== "#" + tab) history.pushState(null, "", "#" + tab);
  tabTitle();
  if (focus) $("#" + tab).focus({preventScroll:true});
  if (tab === "experiment") fitHero();
  updateChrome();
}
function tabTitle() { document.title = (current === "experiment" ? "" : $(`#tab-${current}`).textContent + " · ") + "The Random Investor"; }
$$(".nav [role=tab]").forEach(b => b.addEventListener("click", () => show(b.dataset.tab)));
$(".nav").addEventListener("keydown", e => {
  const i = TABS.indexOf(current); let n = null;
  if (e.key === "ArrowRight") n = (i + 1) % TABS.length;
  if (e.key === "ArrowLeft") n = (i - 1 + TABS.length) % TABS.length;
  if (e.key === "Home") n = 0; if (e.key === "End") n = TABS.length - 1;
  if (n !== null) { e.preventDefault(); show(TABS[n]); $(`#tab-${TABS[n]}`).focus(); }
});
$(".brand").addEventListener("click", e => { e.preventDefault(); show("experiment"); });
$$("[data-goto]").forEach(b => b.addEventListener("click", () => show(b.dataset.goto)));
$$("[data-scroll]").forEach(a => a.addEventListener("click", e => { e.preventDefault(); $("#" + a.dataset.scroll).scrollIntoView({behavior:"smooth"}); }));
addEventListener("popstate", () => route());
function route() {
  document.documentElement.classList.remove("deep");
  let h = location.hash.slice(1);
  try { h = decodeURIComponent(h); } catch { /* a mangled link still opens the site */ }
  if (!h.startsWith("co/")) $$("dialog[open]").forEach(d => d.close());   // the Back button leaves an open record too
  if (h.startsWith("co/")) { if (!current || current === "experiment") show("companies", {push: false}); openCompany(h.slice(3)); }
  else show(h || "experiment", {push: false});
}

/* ---------------- Scroll dock + nav background ---------------- */
const sheet = $("#story"), root = document.documentElement;
const panel = () => {
  if (!current) return null;
  if (current === "experiment") {
    if (!sheet.hidden) return sheet.querySelector(".scroller");
    const hero = $(".hero");   // a very low phone screen scrolls the home page; otherwise the arrow opens the story
    return root.classList.contains("portrait") && hero.scrollHeight > hero.clientHeight + 4 ? hero : null;
  }
  const pnl = $("#" + current);
  if (root.classList.contains("portrait")) return pnl;   // phones: the whole tab scrolls as one page
  return pnl.querySelector(".pane:not([hidden])") || pnl.querySelector("[data-main]") || pnl.querySelector(".scroller");
};
function openSheet() {
  if (current !== "experiment") show("experiment");
  if (root.classList.contains("bg-only")) setBgOnly(false); // opening a panel always brings the panels back
  sheet.hidden = false;
  const sc = sheet.querySelector(".scroller"); sc.style.scrollBehavior = "auto"; sc.scrollTop = 0; sc.style.scrollBehavior = "";
  updateChrome();
  sheetFrom = document.activeElement; sheet.focus({preventScroll: true});
}
let sheetFrom = null;   // what opened the sheet: the keyboard goes back there
function closeSheet() { sheet.hidden = true; updateChrome(); if (sheetFrom?.isConnected) sheetFrom.focus({preventScroll: true}); sheetFrom = null; }
sheet.addEventListener("keydown", e => {   // Tab goes round inside the sheet, not into the page behind it
  if (e.key !== "Tab") return;
  const all = $$("a[href], button:not([disabled]), summary, [tabindex='0']", sheet).filter(x => x.offsetParent), i = all.indexOf(document.activeElement);
  if (e.shiftKey ? i <= 0 : i === all.length - 1) { e.preventDefault(); all.at(e.shiftKey ? -1 : 0).focus(); }
});
$$("[data-sheet]").forEach(b => b.addEventListener("click", e => { e.preventDefault(); openSheet(); }));
$("[data-close-sheet]").addEventListener("click", closeSheet);
addEventListener("keydown", e => {
  if (e.key !== "Escape" || document.querySelector("dialog[open]")) return;
  if (root.classList.contains("bg-only")) { setBgOnly(false); e.preventDefault(); e.stopImmediatePropagation(); return; } // Esc first leaves background-only view
  if (focused) return; // an expanded panel closes first (handled below)
  if (!sheet.hidden) closeSheet();
}, true);
$$(".seg [data-pane]").forEach(b => b.addEventListener("click", () => {
  const box = b.closest(".glass");
  $$(".seg [data-pane]", box).forEach(x => x.setAttribute("aria-pressed", x === b));
  $$("[data-pane-body]", box).forEach(x => x.hidden = x.dataset.paneBody !== b.dataset.pane);
  updateChrome();
}));
function updateChrome() {
  const p = panel();
  if (root.classList.contains("bg-only")) { $("#upBtn").disabled = $("#downBtn").disabled = true; return; }
  if (!p) { $("#dockBar").style.width = "0%"; $("#upBtn").disabled = true; $("#downBtn").disabled = current !== "experiment"; return; }
  const max = p.scrollHeight - p.clientHeight;
  $("#dockBar").style.width = (max > 0 ? p.scrollTop / max * 100 : 100) + "%";
  $("#upBtn").disabled = p.scrollTop <= 4;
  $("#downBtn").disabled = p.scrollTop >= max - 4;
}
document.addEventListener("scroll", updateChrome, {capture:true, passive:true});
addEventListener("resize", updateChrome);
const step = () => Math.max(200, (panel()?.clientHeight || 400) * .8);
$("#upBtn").addEventListener("click", () => panel()?.scrollBy({top:-step(), behavior:"smooth"}));
$("#downBtn").addEventListener("click", () => { const p = panel(); if (!p) return openSheet(); p.scrollBy({top:step(), behavior:"smooth"}); });

/* ---------------- Dialogs ---------------- */
function openDialog(d) { if (!d.open) d.showModal(); }
$$("dialog").forEach(d => {
  d.addEventListener("click", e => { if (e.target === d || e.target.closest("[data-close]")) d.close(); });
});
$("#previewBadge")?.addEventListener("click", () => openDialog($("#aboutDialog")));

/* ---------------- Experiment: criteria ---------------- */
$("#criteriaList").innerHTML = CRITERIA.map(([, t, q], i) => `<div class="criterion"><b><span>${i+1}</span>${esc(t)}</b><p>${esc(q)}</p></div>`).join("");

/* ---------------- Calendar ---------------- */
const today = new Date(); today.setHours(0,0,0,0);
// From the first day on the record (or the first sample pick) to the end of next year.
const START = (LEDGER.meta && LEDGER.meta.start) || (PICKS[0] && PICKS[0].date) || iso(today);
const minDate = (() => { const s = parseISO(START), p0 = PICKS[0] ? parseISO(PICKS[0].date) : s; return new Date(Math.min(s, p0, today)); })();
const maxDate = new Date(today.getFullYear() + 1, 11, 31);
// Open on the most recent pick if there is one, otherwise today.
const lastPick = DRAWS.length ? parseISO(DRAWS[DRAWS.length - 1].date) : today;
let selected = lastPick > today ? today : lastPick;
if (selected < minDate) selected = today;
let vy = selected.getFullYear(), vm = selected.getMonth();
const picker = $("#datePicker");
picker.min = iso(minDate); picker.max = iso(maxDate);
$("#rangeNote").textContent = `The record starts on ${shortDate(iso(minDate))}. ` + (IS_SAMPLE ? "The entries are fictional samples." : "");

// Tickers sit in one row at the foot of every date cell, in the same place each time. A day with several picks shows the
// first ticker and "+N" for the rest (on a phone, where one ticker barely fits, "N picks"); the day's panel lists them all.
function dayChips(recs, evs) {
  const chips = recs.map(r => `<span class="tk ${r.decision}">${esc(r.ticker)}</span>`);
  if (evs.length) chips.push(`<span class="tk rev">${evs.length > 1 ? `${evs.length}<span class="ev-w"> events</span>` : evs[0].r.result === "exit" ? "Exit" : "Review"}</span>`);
  const n = recs.length + evs.length;
  if (!n) return "";
  if (chips.length === 1) return `<span class="tks">${chips[0]}</span>`;
  return `<span class="tks multi">${chips[0]}<span class="tk more">+${n - 1}</span><span class="tk more ph">${n}<span class="ev-w"> ${evs.length ? "on record" : "picks"}</span></span></span>`;
}
function renderCalendar(focusSel = false) {
  const g = $("#calGrid");
  const first = new Date(vy, vm, 1), days = new Date(vy, vm + 1, 0).getDate();
  $("#monthLabel").textContent = first.toLocaleDateString("en-US", {month:"long", year:"numeric"});
  $("#prevMonth").disabled = new Date(vy, vm, 0) < minDate;
  $("#nextMonth").disabled = new Date(vy, vm + 1, 1) > maxDate;
  const blank = `<div role="gridcell"></div>`, cells = Array(first.getDay()).fill(blank);
  let h = `<div role="row">${["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"].map(d => `<div class="dow" role="columnheader" aria-label="${d}">${d.slice(0, 3)}</div>`).join("")}</div>`;
  const selKey = iso(selected), tKey = iso(today);
  for (let n = 1; n <= days; n++) {
    const d = new Date(vy, vm, n), k = iso(d), recs = byDate[k] || [], wk = d.getDay() % 6 === 0;
    const out = d < minDate || d > maxDate;
    const cls = ["day", wk && "weekend", recs.length && "has", k === tKey && "today", k === selKey && "selected", out && "out"].filter(Boolean).join(" ");
    const label = `${longDate(d)}${recs.length ? ", " + recs.map(r => r.ticker + " " + DECISION[r.decision]).join(", ") : ", no pick"}`;
    cells.push(`<button type="button" class="${cls}" data-d="${k}" role="gridcell" aria-label="${esc(label)}" aria-selected="${k === selKey}" tabindex="${k === selKey ? 0 : -1}" ${out ? "disabled" : ""}><span class="dn">${n}</span>${dayChips(recs, REVIEWS_BY_DATE[k] || [])}</button>`);
  }
  while (cells.length % 7) cells.push(blank);
  for (let i = 0; i < cells.length; i += 7) h += `<div role="row">${cells.slice(i, i + 7).join("")}</div>`;
  g.innerHTML = h;
  picker.value = selKey;
  renderEntry();
  if (focusSel) g.querySelector(".day.selected")?.focus();
}
function renderEntry() {
  const k = iso(selected), recs = byDate[k] || [], wk = selected.getDay() % 6 === 0, future = selected > today;
  let h = `<div class="eyebrow">${k === iso(today) ? "Today" : future ? "Coming up" : "On the record"}</div><h3>${esc(longDate(selected))}</h3>`;
  if (recs.length) {
    h += recs.map(r => `<div class="entry-item"><div class="row"><span class="tick">${esc(r.ticker)}</span>${chip(r.decision)}</div>
      <div style="font-weight:700;margin-top:4px">${esc(r.name)}${nthDraw(r)}</div>
      <dl><dt>Sector</dt><dd>${esc(r.sector)}</dd><dt>Entry price</dt><dd>${r.entry?.price ? `${fmtPrice(r.entry.price)} <span class="note">(${esc(r.entry.source)})</span>` : `<span class="note">Bought at the first market close after the draw; that close isn't in yet.</span>`}</dd><dt>Portfolios</dt><dd>${inPortfolios(r)}</dd></dl>
      <button class="btn btn-plain btn-small" type="button" data-open="${esc(r.id)}">Company record →</button></div>`).join("");
  }
  const evs = REVIEWS_BY_DATE[k] || [];
  h += evs.map(({p, r}) => `<div class="entry-item"><div class="row"><span class="tick">${esc(p.ticker)}</span><span class="chip ${r.result}">${r.result === "exit" ? "Exit" : "Hold"}</span></div><div style="font-weight:700;margin-top:4px">${esc(r.type)}</div><p class="note" style="margin:6px 0 10px">${esc(r.note)}</p><button class="btn btn-plain btn-small" type="button" data-open="${esc(p.id)}">Company record →</button></div>`).join("");
  if (!recs.length && !evs.length) {
    h += `<div class="entry-empty">${future ? "I haven’t drawn a pick for this date yet." : wk ? "No company was drawn on this date. U.S. markets are closed on weekends, so a weekend draw is bought at the next trading day’s close." : "I added no company to the ledger on this date."}</div>`;
  }
  const inMonth = DRAWS.filter(p => { const d = parseISO(p.date); return d.getFullYear() === vy && d.getMonth() === vm; });
  h += `<div class="month-list"><h4>${inMonth.length} pick${inMonth.length === 1 ? "" : "s"} this month</h4>${inMonth.map(p => `<button type="button" data-jump="${p.date}"><span><b>${esc(p.ticker)}</b> · ${esc(shortDate(p.date))}</span>${chip(p.decision)}</button>`).join("") || `<p class="note">I recorded nothing this month.</p>`}</div>`;
  const recent = PICKS.flatMap(p => (p.history || []).map(h => ({p, h}))).sort((a, b) => b.h.date.localeCompare(a.h.date)).slice(0, 8);
  h += `<div class="month-list"><h4>Latest in the ledger</h4>${recent.map(({p, h: e}) => `<button type="button" data-jump="${e.date}"><span><b>${esc(p.ticker)}</b> · ${esc(plainDates(e.event))}</span><span class="note" style="white-space:nowrap;margin-left:10px">${esc(shortDate(e.date))}</span></button>`).join("") || `<p class="note">Nothing yet. The first draw starts it.</p>`}</div>`;
  const pane = $("#entry"), grow = pane.querySelector(".expand"); pane.innerHTML = h; if (grow) pane.prepend(grow);   // keep the expand button
}
function selectDate(d, focus = false) {
  if (d < minDate) d = new Date(minDate); if (d > maxDate) d = new Date(maxDate);
  selected = d; vy = d.getFullYear(); vm = d.getMonth(); renderCalendar(focus);
}
function shiftMonth(delta) { const d = new Date(vy, vm + delta, 1); vy = d.getFullYear(); vm = d.getMonth(); renderCalendar(); }
$("#prevMonth").addEventListener("click", () => shiftMonth(-1));
$("#nextMonth").addEventListener("click", () => shiftMonth(1));
$("#todayBtn").addEventListener("click", () => selectDate(new Date(today)));
picker.addEventListener("change", () => { if (picker.value) selectDate(parseISO(picker.value)); });
$("#calGrid").addEventListener("click", e => { const b = e.target.closest(".day"); if (b) selectDate(parseISO(b.dataset.d), true); });
$("#calGrid").addEventListener("keydown", e => {
  const m = {ArrowLeft:-1, ArrowRight:1, ArrowUp:-7, ArrowDown:7}[e.key];
  if (m == null && e.key !== "PageUp" && e.key !== "PageDown") return;
  e.preventDefault();
  const d = new Date(selected);
  if (m != null) d.setDate(d.getDate() + m);
  else { const n = d.getDate(); d.setDate(1); d.setMonth(d.getMonth() + (e.key === "PageUp" ? -1 : 1)); d.setDate(Math.min(n, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate())); }   // Mar 31 -> Feb 28, not Mar 3
  selectDate(d, true);
});
$("#entry").addEventListener("click", e => {
  const j = e.target.closest("[data-jump]"); if (j) selectDate(parseISO(j.dataset.jump));
});
renderCalendar();

/* ---------------- Portfolios: one at a time, vs S&P 500 TR ---------------- */
const BENCH = LEDGER.benchmark || {levels:{}};
const AS_OF = LEDGER.meta?.asOf || iso(today);
const dnum = s => parseISO(s).getTime();
// Linear interpolation over dated points; null before the first point.
function seriesAt(points, t) {
  let prev = null, next = null;
  for (const [d, v] of points) { if (d <= t) prev = [d, v]; else { next = [d, v]; break; } }
  if (!prev) return null;
  if (!next) return prev[1];
  const f = (dnum(t) - dnum(prev[0])) / (dnum(next[0]) - dnum(prev[0]));
  return prev[1] + (next[1] - prev[1]) * f;
}
const signed = (v, unit) => { const t = Math.abs(v * 100).toFixed(1); return (t === "0.0" ? "" : v > 0 ? "+" : "−") + t + unit; };   // never "−0.0%"
const pctFmt = v => v == null || !isFinite(v) ? "—" : signed(v, "%");
const ppFmt = v => v == null || !isFinite(v) ? "—" : signed(v, " points");
// Each rule's reason in plain words: visitors read these, never the codes. Same list as RULE_WORDS in tools/ledger.py.
const RULE_NAMES = {X1:"the original reasoning was wrong", X2:"the moat or the business economics wore away", X3:"management could no longer be trusted", X4:"the balance sheet put survival in doubt",
  RW1:"the yearly random draw said Sell", RW2:"the company was bought out for cash", RW3:"it merged into another company", RW4:"it was delisted or went bankrupt"};
const upFirst = s => s ? s[0].toUpperCase() + s.slice(1) : "";
const soldWhy = rule => RULE_NAMES[rule] ? `<p class="note">Why: ${esc(RULE_NAMES[rule])}.</p>` : "";

const PF = LEDGER.portfolios;
let LIVE = null, liveFails = 0, asked = false; // /api/live, asked every 5 minutes when served over http(s)
const FRESH = 20 * 60e3;   // "live" is a trade of the last 20 minutes: the free whole-market feed runs 15 minutes late, plus our own 5
/* The newest trade of a holding, if it is newer than the close on the record, as a price per share the record counts.
   On the morning of a share split the new price meets the old share count until the nightly update records the split,
   so a 2-for-1 split would show as a halving. /api/live looks up any split since the record's close for a holding more
   than 15% from that close: a split found turns the price back into the record's shares (a 2-for-1 split doubles it);
   none found means a real move, shown as it is. A holding it could not check stays at its close, with a note
   (jumped), until the record catches up. Outside the main session a few shares can change hands at a freak price, so
   a trade more than 40% away waits for the main session too. */
const FAR = Math.log(1.15);
const splitNow = x => LIVE?.splits?.[x.ticker]?.ratio > 0 && LIVE.splits[x.ticker].date > x.priced ? LIVE.splits[x.ticker] : null;
const jumped = x => {
  const q = !x.exit && LIVE?.quotes?.[x.ticker];
  if (!(q?.t && q.p > 0 && x.priced && x.last > 0 && TRI_HOURS.afterClose(q.t * 1000, x.priced))) return false;
  const sp = splitNow(x), m = Math.abs(Math.log(q.p * (sp ? sp.ratio : 1) / x.last));
  if (!TRI_HOURS.session(q.t * 1000).main && m > Math.log(1.4)) return true;   // a freak trade outside the main session
  return !sp && m > FAR && !(LIVE.checked || []).includes(x.ticker);            // far away, and no answer on a split
};
function newTrade(x) {
  const q = !x.exit && LIVE?.quotes?.[x.ticker];
  if (!q || !q.t || !x.priced || !TRI_HOURS.afterClose(q.t * 1000, x.priced)) return null;
  if (jumped(x)) return null;
  const sp = splitNow(x), p = sp ? q.p * sp.ratio : q.p;
  const now = TRI_HOURS.session().open && Date.now() - q.t * 1000 <= FRESH;
  // The exchanges repeat the official close in the evening, stamped 7 or 8 PM: the same price is still the closing price
  return now || TRI_HOURS.openedSince(x.priced, q.t * 1000) || Math.abs(p - x.last) >= 0.00005 ? {p, t: q.t * 1000, now, split: sp} : null;
}
const tradeTime = t => { const d = TRI_HOURS.ny(t), h = d.toLocaleTimeString("en-US", {hour: "numeric", minute: "2-digit"}).replace(" ", "\u00a0") + "\u00a0ET"; return iso(d) === iso(TRI_HOURS.ny(Date.now())) ? h : `${d.toLocaleDateString("en-US", {weekday: "short"})} ${h}`; };
/* How far SPY and RSP have moved since the close on the record, or null when values and returns stay at that close. A
   value, its return and the S&P 500 beside it must be from the same time. Overnight only a few holdings trade while SPY
   moves on, so all of them move together only once a main session has started and nearly all the money held has a newer
   price too. A jump of more than 40% is more likely a split the record doesn't have yet. */
function indexMoves() {
  if (!LIVE) return null;
  if (LIVE.moves !== undefined) return LIVE.moves;
  const {lastClose: close, benchClose: at} = LEDGER.meta || {}, q = LIVE.quotes, f = {};
  LIVE.moves = null;
  if (!close || !TRI_HOURS.openedSince(close)) return null;
  for (const t of ["SPY", "RSP"]) {
    if (!(at?.[t] > 0) || !(q[t]?.p > 0) || !TRI_HOURS.afterClose(q[t].t * 1000, close)) return null;
    f[t] = q[t].p / at[t];
    if (f[t] > 1.4 || f[t] < 1 / 1.4) return null;
  }
  const held = Object.values(PF).flatMap(P => P.positions.filter(x => !x.exit)), sum = xs => xs.reduce((s, x) => s + x.value, 0);
  return LIVE.moves = sum(held.filter(newTrade)) >= 0.9 * sum(held) ? f : null;
}
function perf(pf) {
  const P = PF[pf], move = indexMoves(), by = (r, t) => r == null || !move ? r : (1 + r) * move[t] - 1;
  const pos = P.positions.map(x => {
    const p = PICKS.find(q => q.id === x.id) || {id: x.id, ticker: x.ticker, name: x.name, date: x.date};
    const q = newTrade(x);
    const last = q && move ? q.p : x.last, value = q && move ? x.shares * q.p : x.value;
    return {...x, p, last, value, newest: q?.p, split: q?.split, live: !!q?.now, traded: q?.t, ret: x.invested ? (value + x.dividends) / x.invested - 1 : null, bret: q ? by(x.bret, "SPY") : x.bret};
  });
  const value = P.cash + pos.filter(x => !x.exit).reduce((s, x) => s + x.value, 0);
  const moved = pos.filter(x => x.traded), held = pos.filter(x => !x.exit), live = held.length > 0 && held.every(x => x.live);
  // Return per unit (built by the engine); newer trades move it by the same factor as the value
  const ret = P.ret == null ? null : move && moved.length && P.value ? (1 + P.ret) * value / P.value - 1 : P.ret;
  const ann = move && P.ann != null && P.years > 0 ? Math.pow(1 + ret, 1 / P.years) - 1 : P.ann;
  return {...P, pos, value: move && moved.length ? value : P.value, ret, ann, bret: by(P.bret, "SPY"), rret: by(P.rret, "RSP"), atClose: !move, dep: P.deposits, live, traded: moved.length ? Math.max(...moved.map(x => x.traded)) : 0};
}

const C_PF = "#00806a", C_BM = "#b07a2a", C_EW = "#5a64a8";
// Chart view, kept when switching portfolios: "pct" = return per unit (the default), "gain" = gain or loss in dollars
// (value minus the money put in, so new money doesn't make the lines jump). No value-in-dollars view: it steps up with
// every new position and can't be compared. Range: the last month, 3 months, year, 5 years, or all.
const CH = {mode: "pct", range: "all"};   // compared on returns: holdings and money put in differ, so % per unit leads
const RANGES = [["1m", "1M", 31], ["3m", "3M", 92], ["1y", "1Y", 366], ["5y", "5Y", 1827], ["all", "All", Infinity]];
function niceTicks(lo, hi, n = 5) {
  const span = hi - lo || Math.abs(hi) || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map(x => x * mag).find(x => span / x <= n) || 10 * mag;
  const a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, out = [];
  for (let v = a; v <= b + step / 2; v += step) out.push(+v.toFixed(10));
  return out;
}
// On a computer the chart takes the height its panel has left, so its dates never fall below the edge.
let chartOver = 130;   // what else is in the chart's box: buttons and figures, measured after each drawing
const chartRoom = el => { const pane = el.closest(".pane"); return pane.clientHeight - (el.getBoundingClientRect().top - pane.getBoundingClientRect().top) / (stageScale() || 1) - pane.scrollTop - 4; };
const stageScale = () => +getComputedStyle(document.documentElement).getPropertyValue("--s") || 1;
const chartH = el => el.closest(".pane").clientHeight ? Math.round(Math.min(340, Math.max(170, chartRoom(el) - chartOver))) : 260;
function drawChart(el, rowsAll, pfName, again = false) {
  rowsAll = (rowsAll || []).filter(r => r.dep > 0);
  if (rowsAll.length < 2) { el.innerHTML = `<div class="empty">${rowsAll.length ? "The chart starts once a second closing price is recorded." : "Nothing bought yet, so there is nothing to chart."}</div>`; return; }
  const DAY = 864e5, lastT = dnum(rowsAll[rowsAll.length - 1].d), spanDays = (lastT - dnum(rowsAll[0].d)) / DAY;
  const avail = RANGES.filter(([k, , d]) => k === "all" || spanDays > d * 1.15);
  if (!avail.some(([k]) => k === CH.range)) CH.range = "all";
  const days = RANGES.find(([k]) => k === CH.range)[2];
  let rows = rowsAll.filter(r => lastT - dnum(r.d) <= days * DAY);
  if (rows.length < 2) rows = rowsAll.slice(-2);
  const pct = CH.mode !== "gain", P = document.documentElement.classList.contains("portrait");
  // Return per unit: new money buys units at that day's value, so it never moves the line. Rebased to the period's first day.
  const UK = {v: "u", b: "ub", r: "ur"}, unit = (r, k) => r[UK[k]] ?? r[k] / r.dep, base = rows[0];
  // Over the whole record the units start at 1, so the chart ends on the same figures as the boxes above it (first-day costs included).
  const from = k => CH.range === "all" && base[UK[k]] != null ? 1 : unit(base, k);
  const val = (r, k) => pct ? unit(r, k) / from(k) - 1 : r[k] - r.dep;
  const SER = [["v", "Portfolio", C_PF, "", 2.75], ["b", "S&P 500", C_BM, "", 2], ["r", "Equal-weight S&P", C_EW, "1 4", 2]].filter(([k]) => rows.every(r => r[k] != null));
  const hasB = SER.some(([k]) => k === "b");
  // Phones get the whole width for the lines; the figures sit in the readout above, not beside the lines.
  // Computers: drawn at its real size, so its words never shrink with it; short screens get a lower chart.
  const W = P ? 360 : Math.max(560, el.clientWidth - 30 || 900), H = P ? 250 : chartH(el), m = P ? {l:42, r:12, t:12, b:26} : {l:58, r:168, t:14, b:30};
  const xs = rows.map(r => dnum(r.d)), x0 = xs[0], x1 = xs[xs.length - 1];
  const vals = rows.flatMap(r => SER.map(([k]) => val(r, k))).concat([0]);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = Math.max((hi - lo) * 0.08, pct ? 0.005 : Math.max(5, rows[rows.length - 1].dep * 0.002));
  const ticks = niceTicks(lo - pad, hi + pad, P ? 4 : 5); lo = ticks[0]; hi = ticks[ticks.length - 1];
  const X = t => m.l + (t - x0) / (x1 - x0 || 1) * (W - m.l - m.r), Y = v => H - m.b - (v - lo) / (hi - lo || 1) * (H - m.t - m.b);
  const money = v => "$" + (Math.abs(v) >= 1e6 ? +(Math.abs(v) / 1e6).toFixed(2) + "M" : Math.abs(v) >= 1e4 ? +(Math.abs(v) / 1e3).toFixed(1) + "k" : Math.round(Math.abs(v)).toLocaleString());
  const step = ticks[1] - ticks[0];
  const pctAx = v => v === 0 ? "0%" : (v > 0 ? "+" : "−") + +(Math.abs(v) * 100).toFixed(step < 0.01 ? 1 : 0) + "%";
  const fmtY = v => pct ? pctAx(v) : v === 0 ? "$0" : (v > 0 ? "+" : "−") + money(v);
  const fmtV = v => pct ? pctFmt(v) : (v >= 0 ? "+" : "−") + money(v);
  const gapFmt = v => pct ? ppFmt(v) : (v >= 0 ? "+" : "−") + money(v);
  const grid = ticks.map(v => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" class="gl${v === 0 ? " zero" : ""}"/><text x="${m.l - 8}" y="${Y(v) + 4}" text-anchor="end" class="ax${v === 0 ? " ax0" : ""}">${fmtY(v)}</text>`).join("");
  // Time ticks that suit the span: days, months or years
  const span = (x1 - x0) / DAY, xt = [];
  if (span <= 75) { const stepD = Math.max(1, Math.ceil(span / (P ? 4 : 7))); for (let t = x0; t <= x1; t += stepD * DAY) xt.push([t, new Date(t).toLocaleDateString("en-US", {month: "short", day: "numeric"})]); }
  else if (span <= 3 * 365) { const d = new Date(x0); d.setDate(1); d.setMonth(d.getMonth() + 1); const ms = []; for (; d.getTime() <= x1; d.setMonth(d.getMonth() + 1)) ms.push(new Date(d)); const ev = Math.ceil(ms.length / (P ? 4 : 7)); ms.filter((_, i) => i % ev === 0).forEach(d => xt.push([d.getTime(), d.toLocaleDateString("en-US", d.getMonth() === 0 || span > 400 ? {month: "short", year: "numeric"} : {month: "short"})])); }
  else { const ys = []; for (let y = new Date(x0).getFullYear() + 1; new Date(y, 0, 1).getTime() <= x1; y++) ys.push(y); const ev = Math.ceil(ys.length / (P ? 4 : 8)); ys.filter((_, i) => i % ev === 0).forEach(y => xt.push([new Date(y, 0, 1).getTime(), String(y)])); }
  const xtH = xt.filter(([t]) => X(t) > m.l + 14 && X(t) < W - m.r - 14).map(([t, l]) => `<line x1="${X(t)}" x2="${X(t)}" y1="${H - m.b}" y2="${H - m.b + 4}" class="tk"/><text x="${X(t)}" y="${H - 8}" text-anchor="middle" class="ax">${l}</text>`).join("");
  // Smooth lines that never overshoot a real close (monotone curve, as d3's curveMonotoneX)
  const curve = pts => {
    if (pts.length < 3) return pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
    const n = pts.length, t = new Array(n), sgn = v => v < 0 ? -1 : 1;
    for (let i = 1; i < n - 1; i++) {
      const h0 = pts[i][0] - pts[i - 1][0], h1 = pts[i + 1][0] - pts[i][0], s0 = (pts[i][1] - pts[i - 1][1]) / (h0 || 1e-9), s1 = (pts[i + 1][1] - pts[i][1]) / (h1 || 1e-9), p = (s0 * h1 + s1 * h0) / (h0 + h1 || 1e-9);
      t[i] = (sgn(s0) + sgn(s1)) * Math.min(Math.abs(s0), Math.abs(s1), 0.5 * Math.abs(p)) || 0;
    }
    const end = (a, b, ti) => { const h = b[0] - a[0]; return h ? (3 * (b[1] - a[1]) / h - ti) / 2 : ti; };
    t[0] = end(pts[0], pts[1], t[1]); t[n - 1] = end(pts[n - 2], pts[n - 1], t[n - 2]);
    let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
    for (let i = 0; i < n - 1; i++) { const [xa, ya] = pts[i], [xb, yb] = pts[i + 1], h = (xb - xa) / 3; d += `C${(xa + h).toFixed(1)},${(ya + t[i] * h).toFixed(1)} ${(xb - h).toFixed(1)},${(yb - t[i + 1] * h).toFixed(1)} ${xb.toFixed(1)},${yb.toFixed(1)}`; }
    return d;
  };
  const pts = k => rows.map(r => [X(dnum(r.d)), Y(val(r, k))]);
  const path = k => curve(pts(k));
  // Shade the gap between the portfolio and the S&P 500: green where the portfolio is ahead, red where it is behind
  let shade = "";
  if (hasB && SER[0][0] === "v") {
    const pv = path("v"), pb = pts("b"), back = curve(pb.slice().reverse()).replace(/^M[^C L]+/, ""), id = "g" + Math.random().toString(36).slice(2, 7);
    const lastB = pb[pb.length - 1], firstB = pb[0], sb = path("b");
    shade = `<defs><clipPath id="${id}a"><path d="${sb}L${lastB[0]},${m.t}L${firstB[0]},${m.t}Z"/></clipPath><clipPath id="${id}b"><path d="${sb}L${lastB[0]},${H - m.b}L${firstB[0]},${H - m.b}Z"/></clipPath></defs>
      <path d="${pv}L${lastB[0].toFixed(1)},${lastB[1].toFixed(1)}${back}Z" class="gap-up" clip-path="url(#${id}a)"/><path d="${pv}L${lastB[0].toFixed(1)},${lastB[1].toFixed(1)}${back}Z" class="gap-dn" clip-path="url(#${id}b)"/>`;
  }
  const L = rows[rows.length - 1], lx = X(dnum(L.d));
  const lines = SER.slice().reverse().map(([k, , c, dash, w]) => `<path d="${path(k)}" fill="none" stroke="${c}" stroke-width="${w}"${dash ? ` stroke-dasharray="${dash}"` : ""} stroke-linejoin="round" stroke-linecap="round"/>`).join("");
  // Desktop: each line's figure at its end, pushed apart so labels never overlap. Phones: end dots only.
  let ends = SER.map(([k, , c]) => `<circle cx="${lx}" cy="${Y(val(L, k))}" r="${k === "v" ? 4.5 : 3.5}" fill="${c}" stroke="#fff" stroke-width="2"/>`).join("");
  if (!P) {
    const gapL = hasB ? val(L, "v") - val(L, "b") : null;
    const labs = SER.map(([k, n, c]) => ({k, n, c, y: Y(val(L, k)), t: fmtV(val(L, k)), sub: k === "v" && gapL != null ? `${gapFmt(Math.abs(gapL)).replace(/^[+−]/, "")} ${gapL >= 0 ? "ahead of" : "behind"} the S&P` : ""})).sort((a, b) => a.y - b.y);
    labs.forEach((l, i) => { l.h = l.sub ? 44 : 32; l.ly = i ? Math.max(l.y, labs[i - 1].ly + labs[i - 1].h) : Math.max(l.y, m.t + 10); });
    const over = labs[labs.length - 1].ly + labs[labs.length - 1].h - 20 - (H - m.b); if (over > 0) labs.forEach(l => l.ly -= over);
    ends += labs.map(l => `${Math.abs(l.ly - l.y) > 3 ? `<path d="M${lx + 6},${l.y}L${lx + 14},${l.ly - 4}" stroke="${l.c}" stroke-width="1" fill="none"/>` : ""}<text x="${lx + 18}" y="${l.ly}" class="lbv${l.k === "v" ? " lbv-pf" : ""}">${esc(l.t)}</text><text x="${lx + 18}" y="${l.ly + 14}" class="lbl">${esc(l.n)}</text>${l.sub ? `<text x="${lx + 18}" y="${l.ly + 28}" class="lbs ${gapL >= 0 ? "up" : "down"}">${esc(l.sub)}</text>` : ""}`).join("");
  }
  const ctl = (k, label, on, kind) => `<button type="button" class="${on ? "on" : ""}" data-${kind}="${k}" aria-pressed="${on}">${label}</button>`;
  // The readout above the chart names each line (it is the legend) and shows the figures for the day under the pointer or finger; the latest day otherwise.
  const readout = r => {
    const g = hasB ? val(r, "v") - val(r, "b") : null;
    return `<span class="ro-d">${esc(r === L ? (LEDGER.meta?.lastClose ? "At the last close, " + shortDate(LEDGER.meta.lastClose) : "Latest, " + shortDate(r.d)) : shortDate(r.d))}</span>` + SER.map(([k, n, c, dash]) => `<span class="ro-i"><i class="sw${dash ? " dot" : ""}" style="${dash ? "border-color" : "background"}:${c}"></i>${esc(n)} <b>${fmtV(val(r, k))}</b></span>`).join("")
      + (g != null ? `<span class="ro-i ro-gap ${g >= 0 ? "up" : "down"}">${g >= 0 ? "Ahead of" : "Behind"} the S&amp;P by <b>${gapFmt(Math.abs(g)).replace(/^[+−]/, "")}</b></span>` : "")
      + `<span class="ro-n">Value ${fmtUSD(r.v)} · money put in ${fmtUSD(r.dep)} · cash ${fmtUSD(r.cash)}</span>`;
  };
  const rangeTxt = CH.range === "all" ? "since the first purchase" : "over the period shown";
  el.innerHTML = `<div class="chart-ctl"><div class="seg" role="group" aria-label="Show">${ctl("pct", "Return %", pct, "mode")}${ctl("gain", "Gain in $", !pct, "mode")}</div>
    ${avail.length > 1 ? `<div class="seg" role="group" aria-label="Period">${avail.map(([k, l]) => ctl(k, l, k === CH.range, "range")).join("")}</div>` : ""}</div>
  <div class="readout" aria-live="off">${readout(L)}</div>
  <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(pfName)}: ${pct ? "return per unit" : "gain or loss on the money put in"} ${rangeTxt}, compared with the same dollars in the S&P 500 and the equal-weight S&P 500. Now: ${SER.map(([k, n]) => esc(n) + " " + esc(fmtV(val(L, k)))).join(", ")}.">
    ${grid}${shade}${xtH}${lines}${ends}
    <line class="xh" y1="${m.t}" y2="${H - m.b}" x1="-10" x2="-10"/><g class="xdots">${SER.map(([k, , c]) => `<circle r="4" cx="-10" cy="-10" fill="${c}" stroke="#fff" stroke-width="2" data-k="${k}"/>`).join("")}</g>
    <rect x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="transparent" class="hit"/>
  </svg>`;
  if (!P && el.clientWidth) {   // drawn once more if the room was guessed wrong
    chartOver = el.offsetHeight - el.querySelector("svg").getBoundingClientRect().height / stageScale();
    if (!again && Math.abs(chartH(el) - H) > 3) return drawChart(el, rowsAll, pfName, true);
  }
  el.querySelectorAll("[data-mode]").forEach(b => b.onclick = () => { CH.mode = b.dataset.mode; drawChart(el, rowsAll, pfName); });
  el.querySelectorAll("[data-range]").forEach(b => b.onclick = () => { CH.range = b.dataset.range; drawChart(el, rowsAll, pfName); });
  const svg = el.querySelector("svg"), ro = el.querySelector(".readout"), xh = el.querySelector(".xh"), dots = el.querySelectorAll(".xdots circle");
  const move = e => {
    const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W;
    let best = rows[0]; rows.forEach(row => { if (Math.abs(X(dnum(row.d)) - px) < Math.abs(X(dnum(best.d)) - px)) best = row; });
    const bx = X(dnum(best.d)); xh.setAttribute("x1", bx); xh.setAttribute("x2", bx);
    dots.forEach(c => { c.setAttribute("cx", bx); c.setAttribute("cy", Y(val(best, c.dataset.k))); });
    ro.innerHTML = readout(best); ro.classList.toggle("past", best !== L);
  };
  const leave = () => { xh.setAttribute("x1", -10); xh.setAttribute("x2", -10); dots.forEach(c => { c.setAttribute("cx", -10); c.setAttribute("cy", -10); }); ro.innerHTML = readout(L); ro.classList.remove("past"); };
  const hit = svg.querySelector(".hit");
  hit.addEventListener("pointermove", move); hit.addEventListener("pointerdown", move); hit.addEventListener("pointerleave", e => { if (e.pointerType === "mouse") leave(); });
  svg.addEventListener("keydown", e => { if (e.key === "Escape") leave(); });
}

let pfSel = "random", chartW = 0, paneH = 0;
const chartFit = new ResizeObserver(() => {   // the tab opened or the window changed: draw the chart again at its new size
  const box = $("#pfChart"), w = Math.round(box.clientWidth), h = root.classList.contains("portrait") ? 0 : box.closest(".pane").clientHeight;
  if (!w) { chartW = 0; return; }   // hidden: whatever is drawn meanwhile has the wrong size
  if (Math.abs(w - chartW) < 2 && Math.abs(h - paneH) < 2) return;
  chartW = w; paneH = h; const P = perf(pfSel); if (P.pos.length) drawChart(box, P.rows, PF_META[pfSel].title);
});
chartFit.observe($("#pfChart")); chartFit.observe($("#pfChart").closest(".pane"));
const PF_META = {
  random: {title:"The Random Portfolio", desc:"Every draw is bought at the first market close after it, paid from Cash first. Once a year an unweighted random draw decides Hold or Sell for each holding, whatever its size or result. Sale proceeds and dividends wait in Cash, earning the T-bill rate, until the next pick spends them."},
  wc: {title:"The Warren–Charlie Portfolio", desc:"Only companies that pass all seven of Buffett and Munger’s tests are entered. Each is looked at again when a new annual report or material news arrives. A business that still passes, at a price that still passes Test 7, gets topped up from Cash. Sales happen only for one of their four reasons, listed under Rules; a falling price is never one."}
};
/* The one line of news on the home page: the latest pick and how both portfolios stand */
function heroNow(R, WC) {
  const el = $("#heroNow"), p = DRAWS[DRAWS.length - 1];
  el.hidden = !p; if (!p) return;
  const result = p.decision === "pending" ? "waiting for my decision" : p.decision === "pass" ? "Pass" : "Fail";
  // Each portfolio is set against the S&P 500 from its own first purchase, the same figures as on Portfolios
  const now = [["Random", R], ["Warren–Charlie", WC]].filter(([, x]) => x.ret != null && x.bret != null && x.rows.length)
    .map(([n, x]) => `<br>${n} since ${esc(shortDate(x.rows[0].d))}: <b>${pctFmt(x.ret)}</b>, S&amp;P 500 ${pctFmt(x.bret)}`).join("");
  el.innerHTML = `${LEDGER.meta?.mode === "staging" ? "Test run. " : ""}Latest pick: <button type="button" class="linkish" data-open="${esc(p.id)}">${esc(p.name.length > 26 ? p.ticker : p.name)}</button>, ${result}.${now}`;
  fitHero();
}
function renderPortfolios() {
  const R = perf("random"), WC = perf("wc");
  const sub = P => P.pos.length || olderCount(P) ? `${P.pos.filter(x => !x.exit).length} held · ${pctFmt(P.ret)}, S&P 500 ${pctFmt(P.bret)}` : "Nothing bought yet";
  $("#pfSubRandom").textContent = sub(R);
  // Both from the same day: the later of the two first purchases, so neither gets credit for days the other wasn't invested
  const invested = P => (P.rows || []).filter(r => r.dep > 0 && r.u > 0);
  const common = [R, WC].every(P => invested(P).length) ? [R, WC].map(P => invested(P)[0].d).sort().pop() : null;
  const since = (P, ret, u) => { const h = invested(P), s = common && h.find(r => r.d >= common); return ret == null || !s ? null : s === h[0] ? ret : (1 + ret) / s[u] - 1; };
  const rJ = since(R, R.ret, "u"), wJ = since(WC, WC.ret, "u"), sJ = since(WC, WC.bret, "ub"), jvc = rJ != null && wJ != null ? wJ - rJ : null;
  // Under three years a lead says little: that is the shortest test Buffett himself accepted for an investor
  const early = common && (dnum(AS_OF) - dnum(common)) / 864e5 < 3 * 365.25, best = Math.max(rJ, wJ), worst = Math.min(rJ, wJ);
  // Nor does a lead from a handful of companies: below about ten holdings one company's luck decides it (Evans and
  // Archer, 1968, found most of a single stock's own risk gone only by ten to fifteen)
  const firms = P => new Set(P.pos.map(x => x.id)).size + olderCount(P), few = Math.min(firms(R), firms(WC));
  const versus = sJ == null ? "" : `The S&amp;P 500 made ${pctFmt(sJ)}, ${best < sJ ? "more than both" : worst > sJ ? "less than both" : `less than ${wJ > rJ ? "Warren–Charlie" : "Random"} and more than ${wJ > rJ ? "Random" : "Warren–Charlie"}`}. `;
  const verdict = early ? "It is too early to call: under three years, a lead is mostly luck." : few < 10 ? `It is too early to call: with ${few === 1 ? "one company" : `${few} companies`} in ${firms(WC) <= firms(R) ? "Warren–Charlie" : "Random"} so far, a lead is mostly one company's luck.` : Math.abs(jvc) < 0.0005 ? "So far, judgment and chance are level." : jvc > 0 ? "So far, judgment is ahead of chance." : "So far, chance is ahead of judgment.";
  $("#jvc").innerHTML = jvc == null ? "" : `<b>Judgment vs Chance: ${ppFmt(jvc)}</b> · since ${esc(shortDate(common))}, when both were invested: Warren–Charlie ${pctFmt(wJ)} against Random ${pctFmt(rJ)}. ${versus}${verdict}`;
  $("#pfSubWc").textContent = sub(WC);
  heroNow(R, WC);
  $$(".pf-switch [role=tab]").forEach(b => { const on = b.dataset.pf === pfSel; b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
  $("#pfPanel").setAttribute("aria-labelledby", "pf-" + pfSel);
  const P = pfSel === "random" ? R : WC, meta = PF_META[pfSel];
  orderRules();
  $("#pfTitle").textContent = meta.title; $("#pfDesc").textContent = meta.desc;
  const held = P.pos.filter(x => !x.exit).length, exited = P.pos.length - held + olderCount(P), diff = P.ret != null && P.bret != null ? P.ret - P.bret : NaN;
  const T = P.totals, closeWords = w => LEDGER.meta?.lastClose ? `${w} at the ${esc(shortDate(LEDGER.meta.lastClose))} close` : `${w} on ${esc(shortDate(AS_OF))}`;
  // Day one: one plain sentence, not a wall of dashes
  const empty = !P.pos.length && !olderCount(P);
  $$("#pfChart, #pfKpis, #chartCap, #liveState, .pf-panel .table-wrap, #costNote").forEach(e => { e.hidden = empty; });
  $("#pfPanel").classList.toggle("pf-empty", empty);
  $("#pfLead").innerHTML = empty ? `<b>${PICKS.length ? "Nothing bought yet." : "Nothing drawn yet."}</b> ${pfSel === "random" ? "The first company chance picks is bought here at the first market close after its draw." : "The first company that passes all seven tests is bought here at the first market close after my decision."} From then on this page shows the return, the S&amp;P 500 beside it and every holding.`
    : `<b class="big">${pctFmt(P.ret)}</b> <span>return since the first purchase${P.ann != null ? `, or ${pctFmt(P.ann)} a year` : ""}. The S&amp;P 500 made ${pctFmt(P.bret)} over the same time${!P.traded ? "" : P.atClose ? `, both at the ${esc(shortDate(LEDGER.meta.lastClose))} close` : ", both at the latest prices"}, so the portfolio is <b class="${diff >= 0 ? "up" : "down"}">${signed(Math.abs(diff), " points").replace("+", "")} ${diff >= 0 ? "ahead" : "behind"}</b>.</span>`;
  $("#posFold").innerHTML = "";
  if (empty) { if (!$("#holdEmpty")) $("#posFold").insertAdjacentHTML("beforebegin", '<p class="pf-lead" id="holdEmpty"></p>'); $("#holdEmpty").innerHTML = $("#pfLead").innerHTML; $("#holdEmpty").hidden = false; return; }
  if ($("#holdEmpty")) $("#holdEmpty").hidden = true;
  $("#pfKpis").innerHTML = `
    <div class="kpi"><b>${fmtUSD(P.value)}</b><span>${P.atClose ? closeWords("Value") : P.live ? "Live value, " + esc(tradeTime(P.traded)) : P.traded ? "Value at the last prices, " + esc(tradeTime(P.traded)) : closeWords("Value")} · ${fmtUSD(P.dep).replace(/\.\d\d$/, "")} put in</span></div>
    <div class="kpi"><b>${pctFmt(P.rret)}</b><span>The S&amp;P 500 with every company counted equally (RSP)</span></div>
    <div class="kpi"><b>${held}${exited ? ` <small>+ ${exited} closed</small>` : ""}</b><span>Positions held</span></div>
    <div class="kpi"><b>${fmtUSD(P.cash)}</b><span>${P.value > 0 ? `Cash (${pctFmt(P.cash / P.value).replace("+","")} of value)` : "Cash"}</span></div>
    <div class="kpi"><b>${P.value > 0 ? pctFmt(P.mdd) : "—"}</b><span>Largest fall from a high</span></div>`;
  drawChart($("#pfChart"), P.rows, meta.title);
  if (!$("#liveState")) $("#pfKpis").insertAdjacentHTML("afterend", '<p class="note live-state" id="liveState"></p>');
  $("#chartCap").textContent = `The portfolios are compared on returns, not size, because they hold different companies and different amounts. Return is worked out per unit, like a fund's price: new money buys units at that day's value, so it never moves the line. Each new position is $1,000, paid from Cash first; only money that Cash can't cover is new, and exactly that new money buys the S&P 500 and the equal-weight S&P on the same day, never sold. Divided simply by all the money ever put in, the gain is ${pctFmt(P.gain)} (S&P ${pctFmt(P.bgain)}); that figure is lower or higher because much of the money arrived later and had less time to work. The two portfolios have slightly different S&P 500 figures because their money went in on different days. The shading shows the gap to the S&P 500: green where the portfolio is ahead, red where it is behind. Gain in $ is the value minus the money put in, for the portfolio and for the same dollars in each index. Costs paid so far: ${fmtUSD(T.fees)}. Dividends received: ${fmtUSD(T.dividends)}. T-bill interest on Cash: ${fmtUSD(T.interest)}. ${IS_SAMPLE ? "All prices and index values here are fictional samples, not market data." : ""}`;
  let firstPos = true;
  const px = fmtPrice;
  // What a split or a deal did to the one purchase of a holding, in shares, because the two prices are for different shares
  const shareChange = x => {
    const l = x.lots[0]; if (x.exit || x.lots.length !== 1 || !x.entry || !x.shares || !l.shares || Math.abs(x.avg_cost / x.entry - 1) <= 0.02) return "";
    if (l.of) return `Bought as ${l.of}, which became these shares`;
    const r = l.shares / x.shares, n = r >= 1 ? r : 1 / r, s = Math.abs(n - Math.round(n)) < 0.01 * n ? Math.round(n).toLocaleString("en-US") : n.toLocaleString("en-US", {maximumFractionDigits: 2});
    return Math.abs(r - 1) < 0.001 ? "Part of this cost has moved to a company it split off" : r > 1 ? `Since then, every ${s} old shares became 1` : `Since then, each share became ${s}`;
  };
  const posMore = x => `<tr class="pos-more"${firstPos ? "" : " hidden"}><td colspan="12"><div class="pos-detail">
    <b>${esc(x.ticker)}</b>: ${x.lots.map(l => l.kind === "spinoff" ? `received in a spin-off, with ${fmtUSD(l.amount)} of the cost of the shares bought ${esc(shortDate(l.date))}` : `${l.kind === "entry" ? "bought" : "topped up"} ${l.of ? "as " + esc(l.of) + " on " : ""}${esc(shortDate(l.date))}, ${fmtUSD(l.amount)} at ${px(l.price)} a share (${Number(l.shares).toLocaleString("en-US", {maximumFractionDigits: 4})} shares)`).join("; ")}.
    ${x.exit?.rolled_into ? `Became shares of ${esc(P.pos.find(y => y.id === x.exit.rolled_into)?.ticker || "the buyer")} on ${esc(shortDate(x.exit.date))}` : x.exit ? `${String(x.exit.rule).startsWith("RW") && x.exit.rule !== "RW1" ? "Closed" : "Sold"} ${esc(shortDate(x.exit.date))}${x.exit.price ? ` at ${fmtUSD(x.exit.price)}` : ""}, because ${esc(RULE_NAMES[x.exit.rule] || "")}.` : `${shareChange(x) ? shareChange(x) + `, so the cost is ${fmtUSD(x.avg_cost)} for each share held now.` : `Average cost ${px(x.avg_cost)} a share.`}`}
    Dividends ${fmtUSD(x.dividends)} · costs ${fmtUSD(x.fees)} · <button type="button" class="linkish" data-open="${esc(x.p.id)}">Open the company's record</button></div></td></tr>`;
  const newest = LEDGER.meta?.lastClose, stale = x => !x.exit && x.priced && newest && x.priced < newest;   // priced from an older close than the newest market close
  const liveDot = x => `<span class="live-dot" title="Traded at ${esc(tradeTime(x.traded))}">live</span>`;
  const posRow = x => {
    const d = x.ret - x.bret, rule = x.exit?.rule;
    const added = x.lots.filter(l => l.kind === "topup" || l.kind === "redraw").length;
    // After a split or a deal the price paid and today's price are for different shares: say what the cost is per share now
    const adj = shareChange(x) ? `<div class="note">${esc(shareChange(x))}</div>` : "";
    const status = x.exit ? `<span class="chip fail">${String(rule).startsWith("RW") ? "Closed" : "Exited"} ${esc(shortDate(x.exit.date))}</span><div class="note">${esc(upFirst(RULE_NAMES[rule]))}</div>` : `<span class="chip pass">Held</span>${added ? `<div class="note">${added} top-up${added > 1 ? "s" : ""}</div>` : ""}`;
    const more = posMore(x), open = firstPos; firstPos = false;
    return `<tr class="pos-row" data-open="${esc(x.p.id)}" tabindex="0"><td><button type="button" class="pos-tg" aria-expanded="${open}" aria-label="Show or hide ${esc(x.ticker)}'s purchases"></button><b>${esc(x.ticker)}</b></td><td>${esc(x.name)}${adj}</td><td>${esc(shortDate(x.date))}</td>
      <td class="num">${px(x.entry)}</td><td class="num"><span class="px-now">${px(x.last)}${x.split ? `<div class="note">counted per share as held before the ${x.split.ratio >= 1 ? `${+x.split.ratio.toFixed(3)}-for-1` : `1-for-${+(1 / x.split.ratio).toFixed(3)}`} split of ${esc(shortDate(x.split.date))}, which tonight&#39;s update records</div>` : ""}${x.traded && P.atClose ? `<div class="note">closing price</div><div class="note">${x.live ? `${px(x.newest)} ${liveDot(x)}` : `last live price ${px(x.newest)}, ${esc(tradeTime(x.traded))}`}</div>` : x.live ? " " + liveDot(x) : x.traded ? `<div class="note">last live price, ${esc(tradeTime(x.traded))}</div>` : stale(x) ? `<div class="note">close of ${esc(shortDate(x.priced))}</div>` : jumped(x) ? '<div class="note">closing price: the newest price is far from it, which can mean a share split, so tonight&#39;s update checks it first</div>' : !x.exit && P.traded ? '<div class="note">closing price</div>' : ""}</span></td><td class="num">${fmtUSD(x.invested)}</td><td class="num">${fmtUSD(x.value)}</td><td class="num">${pctFmt(x.ret)}</td><td class="num">${pctFmt(x.bret)}</td>
      <td class="num ${d >= 0 ? "pos" : "neg"}">${ppFmt(d)}</td><td class="num">${fmtUSD(x.fees)}</td><td>${status}</td></tr>${more}`;
  };
  const groups = byYear(P.pos.slice().reverse(), x => x.date), tbl = $("#posTbl");
  for (const y of Object.keys(P.older || {})) if (YEARS_SPLIT.has(y) && !groups.some(([g]) => g === y)) groups.push([y, []]);
  groups.sort((a, b) => b[0].localeCompare(a[0]));
  tbl.querySelectorAll("tbody").forEach(t => t.remove());
  $("#posFold").innerHTML = foldBar(P.pos.length + olderCount(P));
  tbl.insertAdjacentHTML("beforeend", groups.map(([y, xs], i) => { const later = YEARS_SPLIT.has(y) ? (P.older || {})[y] || 0 : 0, n = xs.length + later;
    return `<tbody class="tfold${i ? " shut" : ""}" data-year="${esc(y)}"${later ? ` data-load-year="${esc(y)}"` : ""}><tr class="grp"><th colspan="12"><button type="button" class="grp-btn" aria-expanded="${!i}"><b>${esc(y)}</b> <span class="note">${n} position${n === 1 ? "" : "s"} entered · ${xs.filter(x => !x.exit).length} still held</span></button></th></tr>${xs.map(posRow).join("")}</tbody>`; }).join("")
    + `<tbody id="posTable"><tr class="cash-row"><td><b>CASH</b></td><td>Sale proceeds, dividends and interest, earning the 3-month T-bill rate</td><td></td><td></td><td></td><td></td><td class="num">${fmtUSD(P.cash)}</td><td></td><td></td><td></td><td></td><td><span class="chip">${pctFmt(P.cash / P.value).replace("+","")}</span></td></tr>
    <tr class="total-row"><td><b>TOTAL</b></td><td>Capital in ${fmtUSD(P.dep)}</td><td></td><td></td><td></td><td></td><td class="num"><b>${fmtUSD(P.value)}</b></td><td class="num"><b>${pctFmt(P.ret)}</b></td><td class="num">${pctFmt(P.bret)}</td><td class="num ${diff >= 0 ? "pos" : "neg"}">${ppFmt(diff)}</td><td class="num">${fmtUSD(T.fees)}</td><td></td></tr></tbody>`);
  labelCells(tbl.parentNode);
  const nStale = P.pos.filter(stale).length;
  $("#costNote").innerHTML = (nStale ? `${nStale} holding${nStale === 1 ? " is" : "s are"} valued at an older close than ${esc(shortDate(newest))}, the newest one; each shows its date. ` : "") + `Costs paid: spread ${fmtUSD(T.spread)}, SEC fee on sales ${fmtUSD(T.sec)}, FINRA fee on sales ${fmtUSD(T.taf)}, commission $0.00, taxes $0.00. Returns include dividends. <a href="data/trades-${pfSel}.csv" download>Trades CSV</a> · <a href="data/values-${pfSel}.csv" download>Daily values CSV</a> · <a href="data/ledger.jsonl" download>The full record</a>`;
  filterPositions();
  liveLine();
}
/* Search in Holdings. Closed positions of older years load first, so a company sold long ago is found too. */
let posFailed = false;
function filterPositions() {
  const words = $("#posSearch").value.toLowerCase().split(/\s+/).filter(Boolean), out = $("#posFound"), on = words.length > 0;
  $("#posFold").hidden = on;
  $("#posTable").classList.toggle("pos-out", on);   // Cash and the total aren't companies
  if (!on) { out.textContent = ""; return; }
  let n = 0, held = 0;
  $$("#posTbl tbody.tfold").forEach(t => {
    let any = false;
    t.querySelectorAll("tr.pos-row").forEach(r => {
      const text = (r.cells[0].textContent + " " + r.cells[1].firstChild.textContent).toLowerCase(), hit = words.every(w => text.includes(w));
      r.classList.toggle("pos-out", !hit); r.nextElementSibling.classList.toggle("pos-out", !hit);
      if (hit) { any = true; n++; if (r.querySelector(".chip.pass")) held++; }
    });
    t.classList.toggle("pos-out", !any);
    if (any) setTfold(t, true);
  });
  const waiting = $$("#posTbl [data-load-year]").length > 0;
  out.textContent = waiting && !posFailed ? "Searching the closed positions too…"
    : (n ? `${n} found: ${held} held, ${n - held} closed.` : "No company in this portfolio matches.") + (waiting ? " Some older years couldn’t be loaded, so they weren’t searched." : "");
}
$("#posSearch").addEventListener("input", () => {
  const later = $$("#posTbl [data-load-year]").map(t => t.dataset.loadYear);
  if (!$("#posSearch").value.trim()) { renderPortfolios(); return; }   // back to the list as it was
  filterPositions();
  if (later.length) { posFailed = false; Promise.allSettled(later.map(loadYear)).then(rs => { posFailed = rs.some(r => r.status === "rejected"); renderPortfolios(); }); }
});
function orderRules() {   // the rules of the portfolio on show come first, then the shared ones
  const g = $("#rules .rule-grid"), rank = c => [pfSel, "both", pfSel === "random" ? "wc" : "random", "last"].indexOf(c.dataset.for);
  [...g.children].map((c, i) => [rank(c), i, c]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).forEach(x => g.append(x[2]));
}
$(".pf-switch").addEventListener("click", e => { const b = e.target.closest("[data-pf]"); if (b) { pfSel = b.dataset.pf; renderPortfolios(); } });
$(".pf-switch").addEventListener("keydown", e => { if (["ArrowLeft","ArrowRight"].includes(e.key)) { pfSel = pfSel === "random" ? "wc" : "random"; renderPortfolios(); $("#pf-" + pfSel).focus(); } });
renderPortfolios();

/* ---------------- Discussion threads ---------------- */
const CCOUNT = {};   // live counts from /api/comments?counts=1
let ccKnown = false;   // no number is shown until they arrive
const ccWord = k => `${k} comment${k === 1 ? "" : "s"}`;
function drawThreads() {
  const n = id => CCOUNT[id] ?? (ccKnown ? 0 : null);
  const open = new Set([...$$("#threads details.fold")].filter(d => d.open).map(d => d.dataset.y));
  const btn = ([id, a, b]) => `<button type="button" class="thread linkish" data-thread="${esc(id)}"><span><b>${esc(a)}</b> · ${esc(b)}</span><span class="note">${n(id) === null ? "" : ccWord(n(id))}</span></button>`;
  const g = byYear(PICKS.slice().reverse(), p => p.date);
  $("#threads").innerHTML = `<h4 class="sub-h" style="margin-bottom:6px">Threads</h4>` + btn(["general", "General", "Anything about the experiment"]) +
    `<div class="fold-scope">${foldBar(g.length)}${g.map(([y, ps], i) => `<details class="fold" data-y="${esc(y)}"${(open.size ? open.has(y) : i === 0) ? " open" : ""}><summary><b>${esc(y)}</b> <span class="note">${ps.length} compan${ps.length === 1 ? "y" : "ies"}</span></summary>${ps.map(p => btn([p.id, p.ticker, p.name])).join("")}</details>`).join("")}</div>`;
}
drawThreads();
$("#threads").addEventListener("click", e => { const t = e.target.closest("[data-thread]"); if (t && window.TRI_discuss) TRI_discuss(t.dataset.thread); });

/* ---------------- Comments (self-hosted, AI-moderated: api/comments.js) ---------------- */
(function comments() {
  $("#thread").innerHTML = `<option value="general">General</option>` + yearOptions(PICKS.slice().reverse(), p => p.date, p => `<option value="${esc(p.id)}">${esc(p.ticker)} · ${esc(p.name)}</option>`);
  $("#cRules").innerHTML = $("#houseRules").innerHTML;   // on phones the side panel sits below every comment
  let opened = performance.now(), live = false, cur = "general", votes = {};
  const store = (k, d) => { try { return JSON.parse(localStorage.getItem(k) || "") ?? d; } catch { return d; } };
  const mine = store("tri-votes", {});   // which way this browser voted, so the button shows it
  const told = store("tri-reports", {});   // what this browser has reported
  const nameKept = () => { try { return localStorage.getItem("tri-name") || ""; } catch { return ""; } };
  const thumb = up => `<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" ${up ? "" : 'style="transform:rotate(180deg)"'}><path fill="currentColor" d="M2 21h4V9H2v12zm20-11a2 2 0 0 0-2-2h-6.3l1-4.6v-.3c0-.4-.2-.8-.4-1.1L13.2 1 6.6 7.6C6.2 8 6 8.5 6 9v10a2 2 0 0 0 2 2h9c.8 0 1.5-.5 1.8-1.2l3-7.1c.1-.2.2-.5.2-.7v-2z"/></svg>`;
  const item = (c, kids = "") => {
    const t = votes[c.id] || {u: 0, d: 0}, my = mine[c.id] || 0;
    const btn = (v, n, lab) => live ? `<button type="button" class="c-vote" data-v="${v}" aria-pressed="${my === v}" aria-label="${lab}, ${n} so far">${thumb(v === 1)}<span>${n}</span></button>`
      : `<span class="c-vote off" aria-label="${lab}: ${n}">${thumb(v === 1)}<span>${n}</span></span>`;
    return `<article class="c-item${c.parent ? " c-reply" : ""}" data-cid="${esc(c.id)}"><div class="c-meta"><b>${esc(c.name)}</b> · ${esc(shortDate(String(c.at).slice(0, 10)))}</div><p>${esc(c.body)}</p>
      <div class="c-acts">${btn(1, t.u, "Thumbs up")}${btn(-1, t.d, "Thumbs down")}${live && !c.parent ? `<button type="button" class="c-rbtn linkish" data-reply="${esc(c.id)}">Reply</button>` : ""}${live ? `<button type="button" class="c-rbtn linkish" data-report ${told[c.id] ? `aria-disabled="true" aria-label="Reported: the comment by ${esc(c.name)}">Reported` : `aria-label="Report the comment by ${esc(c.name)}">Report`}</button>` : ""}<span class="c-note" role="status"></span></div>${kids}</article>`;
  };
  const draw = list => {
    if (!list) { $("#cList").innerHTML = `<p class="note">${failed ? "The comments couldn't be loaded just now." : "Loading the comments…"}</p>`; return; }
    // Unfinished replies survive a redraw
    const drafts = [...$$("#cList .c-rform")].filter(f => f.elements.body.value.trim()).map(f => [f.closest(".c-item").dataset.cid, f]);
    const top = list.filter(c => !c.parent || !list.some(x => x.id === c.parent)).reverse();   // newest first, right under the box
    const kids = id => list.filter(c => c.parent === id);
    const one = c => { const k = kids(c.id); return item(c, k.length ? `<div class="c-replies">${k.map(x => item(x)).join("")}</div>` : ""); };
    // Folds by the comment's year, the newest open; a redraw leaves the folds as they were
    const was = new Map([...$$("#cList details.fold")].map(d => [d.dataset.y, d.open])), g = byYear(top, c => String(c.at));
    $("#cList").innerHTML = list.length ? `<div class="fold-scope">${foldBar(g.length)}${g.map(([y, cs], i) => `<details class="fold" data-y="${esc(y)}"${(was.get(String(y)) ?? i === 0) ? " open" : ""}><summary><b>${esc(y)}</b> <span class="note">${ccWord(cs.reduce((n, c) => n + 1 + kids(c.id).length, 0))}</span></summary><div class="c-list">${cs.map(one).join("")}</div></details>`).join("")}</div>`
      : `<p class="note">No comments here yet. The floor is open.</p>`;
    drafts.forEach(([id, f]) => $(`#cList [data-cid="${CSS.escape(id)}"] > .c-acts`)?.after(f));
    CCOUNT[cur] = list.length; drawThreads();
  };
  let shown = null, failed = false;   // null until the thread has been read
  const sent = {};   // comments posted from this page: shown at once, even while a cached copy of the thread is served
  const withSent = (thread, list) => list.concat((sent[thread] || []).filter(c => !list.some(x => x.id === c.id)));
  const load = async thread => {
    // Read again after a post: what is on the page stays there meanwhile, with its folds and unfinished replies
    if (thread === cur && shown) shown = withSent(thread, shown); else { votes = {}; shown = null; }
    cur = thread; failed = false; draw(shown);
    try {
      const r = await fetch("/api/comments?thread=" + encodeURIComponent(thread));
      const j = r.ok ? await r.json() : {};
      if (thread !== cur) return;
      if (j.comments && !j.note) { votes = j.votes || {}; shown = withSent(thread, j.comments); }   // a note means the storage couldn't be read
      else failed = true;
    } catch { if (thread !== cur) return; failed = true; }   // offline copy, or no connection
    draw(shown);
  };
  fetch("/api/comments?status=1").then(r => r.ok ? r.json() : {}).then(j => {
    if (!j.enabled) return;
    live = true; $("#discOff").hidden = true; $("#cForm").hidden = false; opened = performance.now(); draw(shown);
    fetch("/api/comments?counts=1").then(r => r.ok ? r.json() : {}).then(k => { if (!k.counts || k.note) return; Object.assign(CCOUNT, k.counts); ccKnown = true; if (shown) CCOUNT[cur] = Math.max(CCOUNT[cur] || 0, shown.length); drawThreads(); }).catch(() => {});
  }).catch(() => {});
  const send = async (payload, msg, done) => {
    try {
      const r = await fetch("/api/comments", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
      const j = await r.json().catch(() => ({}));
      if (j.status === "posted") { if (j.comment) (sent[payload.thread] ||= []).push(j.comment); msg("Posted."); done(); if (payload.thread === cur) load(cur); }
      else if (j.status === "held") { msg(j.message || "Thanks. It's waiting for me to read."); done(); }
      else msg(j.error || "Something went wrong. It usually clears in a minute.");
    } catch { msg("The comment box couldn't be reached. It usually clears in a minute."); }
  };
  $("#cForm").addEventListener("submit", async e => {
    e.preventDefault();
    const msg = t => { $("#cMsg").textContent = t; };
    $("#cPost").disabled = true; msg("Posting…");
    try { localStorage.setItem("tri-name", $("#cName").value.trim()); } catch {}
    await send({thread: cur, name: $("#cName").value, body: $("#cBody").value, website: $("#cSite").value, spent: Math.round(performance.now() - opened)}, msg, () => { $("#cBody").value = ""; });
    $("#cPost").disabled = false; opened = performance.now() - 5000;
  });
  // Thumbs up / down: one per comment per person; a second press on the same thumb takes it back
  $("#cList").addEventListener("click", async e => {
    const b = e.target.closest(".c-vote[data-v]"), rb = e.target.closest("[data-reply]"), cancel = e.target.closest("[data-cancel]"), rp = e.target.closest("[data-report]");
    if (cancel) { cancel.closest("form").remove(); return; }
    if (rb) {
      const art = rb.closest(".c-item");
      if (art.querySelector(":scope > .c-rform")) { art.querySelector(":scope > .c-rform textarea").focus(); return; }
      const f = document.createElement("form"); f.className = "c-rform"; f.dataset.opened = performance.now(); f.setAttribute("aria-label", "Reply");
      f.innerHTML = `<input class="field" name="name" placeholder="Name" maxlength="40" autocomplete="nickname" required aria-label="Name" value="${esc(nameKept() || $("#cName").value || "")}">
        <textarea class="field" name="body" placeholder="A reply, with a source if there is one…" maxlength="2000" required aria-label="Reply"></textarea>
        <div class="hp" aria-hidden="true"><label>Website <input name="website" tabindex="-1" autocomplete="off"></label></div>
        <div><button class="btn btn-primary btn-small">Post reply</button> <button type="button" class="linkish" data-cancel>Cancel</button> <span class="note" role="status"></span></div>`;
      art.querySelector(":scope > .c-acts").after(f); f.querySelector("textarea").focus();
      f.addEventListener("submit", async ev => {
        ev.preventDefault();
        const m = t => { f.querySelector("[role=status]").textContent = t; }, go = f.querySelector("button");
        go.disabled = true; m("Posting…");
        try { localStorage.setItem("tri-name", f.elements.name.value.trim()); } catch {}
        await send({thread: cur, parent: art.dataset.cid, name: f.elements.name.value, body: f.elements.body.value, website: f.elements.website.value, spent: Math.round(performance.now() - Number(f.dataset.opened))},
          m, () => { f.elements.body.value = ""; });
        go.disabled = false;
      });
      return;
    }
    if (rp) {   // flags the comment for me; it stays on the page until I have read it. Never disabled, so the keyboard keeps its place
      if (rp.getAttribute("aria-disabled") === "true") return;
      const id = rp.closest(".c-item").dataset.cid, say = (t, ok) => { const n = $(`#cList [data-cid="${CSS.escape(id)}"] > .c-acts .c-note`); if (n) { n.textContent = t; n.classList.toggle("ok", Boolean(ok)); } };
      rp.setAttribute("aria-disabled", "true"); say("");
      try {
        const r = await fetch("/api/comments", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({action: "report", thread: cur, id})});
        const j = await r.json().catch(() => ({}));
        if (j.status === "reported") {
          told[id] = 1; try { localStorage.setItem("tri-reports", JSON.stringify(told)); } catch {}
          const now = $(`#cList [data-cid="${CSS.escape(id)}"] > .c-acts [data-report]`); if (now) { now.setAttribute("aria-disabled", "true"); now.setAttribute("aria-label", now.getAttribute("aria-label").replace(/^Report /, "Reported: ")); now.textContent = "Reported"; }
          say(j.message || "", true);
        } else { rp.setAttribute("aria-disabled", "false"); say(j.error || "The report didn't go through."); }
      } catch { rp.setAttribute("aria-disabled", "false"); say("The report didn't go through. It usually clears in a minute."); }
      return;
    }
    if (!b) return;
    const art = b.closest(".c-item"), id = art.dataset.cid, val = Number(b.dataset.v), v = (mine[id] || 0) === val ? 0 : val;
    const note = art.querySelector(":scope > .c-acts .c-note"); note.textContent = ""; note.classList.remove("ok");
    art.querySelectorAll(":scope > .c-acts .c-vote").forEach(x => x.disabled = true);
    try {
      const r = await fetch("/api/comments", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({action: "vote", thread: cur, id, v})});
      const j = await r.json().catch(() => ({}));
      if (j.status === "voted") {
        votes[id] = {u: j.u, d: j.d}; if (v) mine[id] = v; else delete mine[id];
        try { localStorage.setItem("tri-votes", JSON.stringify(mine)); } catch {}
        draw(shown);
        $(`#cList [data-cid="${CSS.escape(id)}"] > .c-acts .c-vote[data-v="${b.dataset.v}"]`)?.focus({preventScroll: true});   // the redraw replaced the button
      } else note.textContent = j.error || "The vote didn't go through.";
    } catch { note.textContent = "The vote didn't go through. It usually clears in a minute."; }
    art.querySelectorAll(":scope > .c-acts .c-vote").forEach(x => x.disabled = false);
  });
  $("#thread").addEventListener("change", e => load(e.target.value));
  window.TRI_discuss = id => { if ($("#coDialog").open) $("#coDialog").close(); show("discussion"); $("#thread").value = id; load(id); $("#thread").focus(); };
  if (!$("#cName").value) $("#cName").value = nameKept();
  load("general");
})();

/* ---------------- Companies archive ---------------- */
const FILTERS = [["all","All"],["pass","Pass"],["fail","Fail"],["pending","Pending"]];
let filter = "all";
$("#filters").innerHTML = FILTERS.map(([k, t]) => `<button type="button" data-f="${k}" aria-pressed="${k === filter}">${t} <span class="note" style="color:inherit;opacity:.7">${k === "all" ? PICKS.length : PICKS.filter(p => p.decision === k).length}</span></button>`).join("");
$("#filters").addEventListener("click", e => { const b = e.target.closest("[data-f]"); if (!b) return; filter = b.dataset.f; $$("#filters button").forEach(x => x.setAttribute("aria-pressed", x === b)); renderArchive(); });
$("#search").addEventListener("input", renderArchive);
/* ---------------- Pass/Fail numbers, mistakes, letters ---------------- */
function renderStats() {
  const S = LEDGER.stats; if (!S) return;
  const T = Object.fromEntries(CRITERIA);
  const bar = (p, f) => { const n = p + f || 1; return `<span class="sbar" role="img" aria-label="${p} pass, ${f} fail"><i class="sp" style="width:${p / n * 100}%"></i><i class="sf" style="width:${f / n * 100}%"></i></span>`; };
  const pct = (a, b) => b ? Math.round(a / b * 100) + "%" : "—";
  $("#statsPane").innerHTML = `
    <div class="kpis kpis-4">
      <div class="kpi"><b>${S.decided}</b><span>Companies judged${PICKS.length > S.decided ? `, of ${PICKS.length} drawn. ${PICKS.length - S.decided} still wait for my decision` : ""}</span></div>
      <div class="kpi"><b>${pct(S.passes, S.decided)}</b><span>Passed all seven tests (${S.passes})</span></div>
      <div class="kpi"><b>${S.overrides} of ${S.with_ai ?? S.decisions}</b><span>Decisions where I changed the AI's verdict or a test</span></div>
      <div class="kpi"><b>${S.got_away.length} vs ${S.rejects?.trailed_10 ?? 0}</b><span>Rejects that then beat the S&amp;P by 10+ points, against those that trailed it by as much</span></div>
    </div>
    <h4 class="sub-h">Each test: how often it passes</h4>
    <table class="stats cards"><thead><tr><th>Test</th><th class="num">Pass</th><th class="num">Fail</th><th></th><th class="num">The only test failed</th><th class="num">AI runs agreed</th></tr></thead><tbody>
    ${Object.entries(S.by_test).map(([k, v]) => `<tr><td>${esc(T[k] || k)}</td><td class="num">${v.pass}</td><td class="num">${v.fail}</td><td>${bar(v.pass, v.fail)}</td><td class="num">${(S.alone || {})[k] ?? 0}</td><td class="num">${S.agreement[k] != null ? Math.round(S.agreement[k] * 100) + "%" : "—"}</td></tr>`).join("")}
    </tbody></table>
    <p class="note">“The only test failed” counts the turned-down companies that failed this test and passed the other six, so it shows which tests turn companies away on their own. “AI runs agreed” is the share of verdicts where every independent run gave the same answer: low numbers show where judgement does the most work.</p>
    <h4 class="sub-h">The AI and me</h4>
    <div class="flag-row">${["agreed", "tests_differ", "overridden", "awaiting"].map(k => `<div>${flag(k)}<b>${(S.flags || {})[k] || 0}</b></div>`).join("")}</div>
    <p class="note">My decision is final. The AI's verdict is advice, recorded beside mine so anyone can see where we differed and how it turned out.</p>
    <h4 class="sub-h">Where I differed from the AI</h4>
    ${S.override_list.length ? foldYears(S.override_list.slice().sort((a, b) => b.date.localeCompare(a.date)), o => o.date, xs => `<table class="stats cards"><thead><tr><th>Date</th><th>Company</th><th>AI said</th><th>I decided</th><th>Tests changed</th><th class="num">Since, vs S&amp;P</th></tr></thead><tbody>${xs.map(o => `<tr><td>${esc(shortDate(o.date))}</td><td><button class="linkish" data-open="${esc(o.id)}">${esc(o.ticker)}</button><br>${flag(o.flag)}</td><td>${esc(DECISION[o.ai] || o.ai || "—")}</td><td>${esc(DECISION[o.owner] || o.owner)}</td><td>${o.tests.map(k => esc(T[k] || k)).join(", ") || "Overall only"}</td><td class="num">${ppFmt(o.later)}</td></tr><tr><td></td><td colspan="5" class="note">${esc(o.reason)}${o.commentary ? "<br>" + esc(o.commentary) : ""}</td></tr>`).join("")}</tbody></table>`, plural("decision", "decisions")) : `<p class="note">None so far. Every decision that differs from the AI's, overall or on a single test, will be listed here with its reason and how it turned out.</p>`}
    <h4 class="sub-h">By sector</h4>
    <table class="stats cards"><thead><tr><th>Sector</th><th class="num">Pass</th><th class="num">Fail</th><th></th></tr></thead><tbody>
    ${Object.entries(S.sectors).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${v.pass}</td><td class="num">${v.fail}</td><td>${bar(v.pass, v.fail)}</td></tr>`).join("")}
    </tbody></table>
    ${S.rejects && S.rejects.beat + S.rejects.trailed ? `<h4 class="sub-h">The ones that got away, and the ones that didn’t</h4><p class="note">Of the companies I turned down, ${S.rejects.trailed} then did worse than the S&amp;P 500 (${S.rejects.trailed_10} of them by more than 10 points) and ${S.rejects.beat} did better (${S.got_away.length} by more than 10 points).</p>` : ""}
    ${S.got_away.length ? `<p class="note">These beat it by more than 10 points. Buffett and Munger’s rules don’t promise to catch every winner, only to avoid the big losers.</p>${foldYears(S.got_away, g => (PICKS.find(p => p.id === g.id) || {}).date, xs => `<ul class="plain">${xs.map(g => `<li><button class="linkish" data-open="${esc(g.id)}">${esc(g.ticker)}</button> failed on ${g.failed.map(k => esc(T[k] || k)).join(", ")}, then returned ${pctFmt(g.ret)} against the S&amp;P’s ${pctFmt(g.bret)}.</li>`).join("")}</ul>`, plural("company", "companies"))}` : ""}
    ${IS_SAMPLE ? '<p class="note">Fictional sample data.</p>' : ""}`;
  labelCells($("#statsPane"));
  const fixes = cs => (cs || []).map(c => `<p class="note"><b>Put right on ${esc(shortDate(c.date))}:</b> ${esc(c.text)}</p>`).join("");
  const paras = t => String(t || "").split(/\n\s*\n/).map(x => x.trim()).filter(Boolean).map(x => `<p>${esc(x).replace(/\n/g, "<br>")}</p>`).join("");
  const mistake = m => `<div class="review"><div class="row"><b><button class="linkish" data-open="${esc(m.open || m.id)}">${esc(m.ticker)}</button> · ${esc(shortDate(m.date))}</b><span class="chip ${m.notes.length ? "hold" : "exit"}">${m.notes.length ? "Post-mortem" : "Post-mortem due"}</span></div>
    ${m.text ? `<p>${esc(m.text)}${m.notes.length ? "" : " Post-mortem still to be written."}</p>` : ""}${m.notes.map((n, i) => `${i ? `<p class="note">Added on ${esc(shortDate(n.date))}:</p>` : ""}<p><b>Lesson:</b> ${esc(n.lesson)}</p>${paras(n.text)}${n.drafted_with_ai ? '<p class="note">(drafted with AI help)</p>' : ""}${fixes(n.corrections)}`).join("")}</div>`;
  $("#mistPane").innerHTML = `<p class="note" style="margin-bottom:12px">This lists every sale the Warren–Charlie Portfolio chose to make, the winners too. A sale that made money can still have been a mistake, and one that lost money can still have been right, so each gets the reason, the result and a short post-mortem once I write it.</p>` +
    (S.mistakes.length ? foldYears(S.mistakes.slice().sort((a, b) => b.date.localeCompare(a.date)), m => m.date, xs => xs.map(mistake).join(""), plural("sale", "sales")) : `<p class="note">The Warren–Charlie Portfolio hasn't chosen to sell anything yet. Its first sale will be listed here.</p>`);
  const L = LEDGER.letters || [];
  $("#lettersPane").innerHTML = L.length ? foldBar(L.length) + L.map(l => `<details class="letter"${l === L[0] ? " open" : ""}><summary><b>${esc(l.title)}</b>${l.draft ? ' <span class="chip">Draft</span>' : ""}</summary><div class="letter-body">${mdLite(l.text.replace(/^\s*# .*\n+/, ""))}${(l.corrections || []).map(c => `<p class="note"><b>Put right on ${esc(shortDate(c.date))}:</b> ${esc(c.text)}</p>`).join("")}</div></details>`).join("") : `<p class="note">The first annual letter arrives after the first full year.</p>`;
}
function mdLite(t) {
  return esc(t).split(/\n{2,}/).map(b => /^#+ /.test(b) ? `<h4 class="sub-h">${b.replace(/^#+ /, "")}</h4>` : /^- /m.test(b) ? `<ul class="plain">${b.split(/\n/).map(l => `<li>${l.replace(/^- /, "")}</li>`).join("")}</ul>` : `<p>${b.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, " ")}</p>`).join("");
}
renderStats();

/* Long lists: grouped by year, a year's rows render only when it is opened,
   and long years render 120 rows at a time as the list scrolls. */
const YEARS_OPEN = new Set();
let ioArchive = null;
function archiveList() {
  const q = $("#search").value.trim().toLowerCase(), st = $("#fStatus").value, pf = $("#fPf").value, ag = $("#fAgree").value;
  return PICKS.slice().reverse().filter(p => (filter === "all" || p.decision === filter)
    && (ag === "all" || p.agreement === ag)
    && (!q || [p.ticker, p.name, p.sector, ...(p.old_tickers || [])].join(" ").toLowerCase().includes(q))
    && (st === "all" || (st === "held") === !!(p.held?.random || p.held?.wc))
    && (pf === "all" || (pf === "random" ? true : p.in_wc)));
}
// Each company folds on its own: the newest is open, the rest folded, and the summary line opens it.
const coBody = p => {
  const crit = CRITERIA.filter(([k]) => p.criteria?.[k]), awaiting = p.agreement === "awaiting";
  const wc = !p.in_wc ? "not bought" : p.held?.wc ? "held" : "exited";
  // The one line on each test is the AI's, so where I decided otherwise it says so and gives my reason instead of leaving
  // the AI's praise beside my Fail
  const said = k => { const [r, line] = p.criteria[k], ai = p.ai?.tests?.[k]; if (!ai || ai === r) return line || "";
    return `The AI said ${ai === "pass" ? "Pass" : "Fail"}. My reason: ${(p.owner?.test_notes || {})[k] || p.owner?.reason || "not written down"}`; };
  return `<div class="co-more">
    ${p.now ? `<p class="note"><b>${esc(p.now.line)}</b></p>` : ""}<p class="note">Drawn ${esc(andList([p, ...(p.redraws || [])].map(d => shortDate(d.date))))}${p.entry?.price ? ` · bought for the Random Portfolio at ${fmtPrice(p.entry.price)} (${esc(plainDates(p.entry.asOf))})` : ""} · Random Portfolio: ${p.held?.random ? "held" : "sold"} · Warren–Charlie: ${wc}</p>
    ${crit.length ? `<p class="co-th">${awaiting ? "The seven tests, as the AI answered them (my decision is still to come)" : "The seven tests"}</p><ul class="co-tests">${crit.map(([k, t]) => { return `<li>${chip(p.criteria[k][0])}<span><b>${esc(t)}.</b> ${esc(said(k))}</span></li>`; }).join("")}</ul>` : `<p class="note">No verdict yet.</p>`}
    <p class="co-acts"><button type="button" class="btn btn-primary btn-small" data-open="${esc(p.id)}">Open the full record</button>${window.TRI_discuss ? `<button type="button" class="linkish" data-discuss="${esc(p.id)}">Discuss ${esc(p.ticker)}</button>` : ""}</p></div>`;
};
const coRow = (p, open) => `<details class="co-d"${open ? " open" : ""}><summary class="co" data-month="${p.date.slice(0, 7)}"><span class="tick">${esc(p.ticker)}</span><span><span class="nm">${esc(p.name)}</span><br><span class="sub">${esc(p.sector)} · ${esc(p.exchange)}${p.old_tickers?.length ? " · was " + p.old_tickers.map(esc).join(", ") : ""}</span></span><span class="dt">${esc(shortDate(p.date))}</span><span class="chips">${chip(p.decision)}${flag(p.agreement)}${p.test_entry ? '<span class="chip">Test entry</span>' : ""}</span></summary>${coBody(p)}</details>`;
function fillYear(det, rows) {
  const box = det.querySelector(".yr-rows"); let n = box.childElementCount;
  if (YEARS_SPLIT.has(det.dataset.year)) {   // an older year: its companies' test lines come from its own file first
    if (!n) box.innerHTML = '<p class="note yr-wait">Loading this year…</p>';
    loadYear(det.dataset.year).then(() => { box.innerHTML = ""; fillYear(det, rows); }, () => { box.innerHTML = '<p class="note">Couldn’t load this year. Close and open it to try again.</p>'; });
    return;
  }
  box.insertAdjacentHTML("beforeend", rows.slice(n, n + 120).map((p, i) => coRow(p, n + i === 0 && det === $("#coList details.yr"))).join(""));
  n = box.childElementCount;
  det.querySelector(".yr-more").hidden = n >= rows.length;
}
function renderArchive() {
  const list = archiveList(), q = $("#search").value.trim();
  $("#coCount").textContent = `${list.length} of ${PICKS.length} companies` + (IS_SAMPLE ? " · fictional samples" : "");
  if (!list.length) { $("#coList").innerHTML = `<div class="empty">${PICKS.length ? `No companies in the record match${q ? ` “${esc(q)}”` : " this filter"}.` : "No company has been drawn yet. The first draw adds one here, and every one after it stays."}</div>`; $("#scrubWrap").hidden = true; return; }
  const byYear = list.reduce((m, p) => ((m[p.date.slice(0, 4)] ||= []).push(p), m), {});
  const years = Object.keys(byYear).sort().reverse();
  if (!YEARS_OPEN.size || q) { YEARS_OPEN.clear(); YEARS_OPEN.add(years[0]); if (q) years.forEach(y => YEARS_OPEN.add(y)); }
  $("#coList").innerHTML = foldBar(list.length) + years.map(y => `<details class="yr" data-year="${y}"${YEARS_OPEN.has(y) ? " open" : ""}><summary><b>${y}</b> <span class="note">${byYear[y].length} compan${byYear[y].length === 1 ? "y" : "ies"} · ${byYear[y].filter(p => p.decision === "pass").length} passed</span></summary><div class="yr-rows co-list"></div><div class="yr-more" hidden></div></details>`).join("");
  ioArchive?.disconnect();
  ioArchive = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { const d = e.target.closest("details"); fillYear(d, byYear[d.dataset.year]); } }), {root: root.classList.contains("portrait") ? null : $("#coList"), rootMargin: "400px"});
  $$("#coList details.yr").forEach(d => {
    const go = () => { if (d.open && !d.querySelector(".yr-rows").childElementCount) fillYear(d, byYear[d.dataset.year]); };
    d.addEventListener("toggle", () => { d.open ? YEARS_OPEN.add(d.dataset.year) : YEARS_OPEN.delete(d.dataset.year); go(); });
    ioArchive.observe(d.querySelector(".yr-more")); go();
  });
  // Timeline scrubber: one stop per month that has a company
  const months = [...new Set(list.map(p => p.date.slice(0, 7)))].sort();
  const sc = $("#scrub"); $("#scrubWrap").hidden = months.length < 2;
  sc.max = months.length - 1; sc.value = months.length - 1;
  const monthName = m => new Date(m + "-15T12:00:00").toLocaleDateString("en-US", {month: "short", year: "numeric"});
  $("#scrubOut").textContent = monthName(months.at(-1));
  sc.oninput = () => {
    const m = months[sc.value]; $("#scrubOut").textContent = monthName(m);
    const d = $(`#coList details[data-year="${m.slice(0, 4)}"]`); if (!d) return;
    if (!d.open) d.open = true;
    const y = m.slice(0, 4);   // an older year's companies come from its own file: jump once they are in
    if (YEARS_SPLIT.has(y)) { loadYear(y).then(() => { if (months[sc.value] === m) setTimeout(sc.oninput); }, () => {}); return; }
    if (!d.querySelector(".co")) { d.querySelector(".yr-rows").innerHTML = ""; fillYear(d, byYear[y]); }
    let row; while (!(row = [...d.querySelectorAll(".co")].find(r => r.dataset.month <= m)) && !d.querySelector(".yr-more").hidden) fillYear(d, byYear[d.dataset.year]);
    (row || d).scrollIntoView({block: "start", behavior: "smooth"});
  };
}
$("#fStatus").addEventListener("change", renderArchive); $("#fPf").addEventListener("change", renderArchive); $("#fAgree").addEventListener("change", renderArchive);
renderArchive();

/* ---------------- Company record dialog ---------------- */
/* How chance picked it: the request time, when it reached the record (GitHub's own push log), and
   when the drand round it named was published. The first two must come before the third. */
function drawHtml(p, n = 0, of = 1) {
  const sd = p.seed; if (!sd || !sd.round) return "";
  const t = p.timing || {}, tm = x => x ? new Date(x).toLocaleString("en-US", {dateStyle: "medium", timeStyle: "medium"}) : "not shown";
  return `<details class="src-d draw-proof"><summary><span class="src-h">How chance picked it${of > 1 ? `, draw ${n} of ${of} (${esc(shortDate(p.date))})` : ""}</span></summary>
    ${t.requested_at ? `<ul class="long"><li><b>Asked for.</b> ${esc(tm(t.requested_at))}</li><li><b>On the record.</b> ${esc(tm(t.request_on_record_at))}, by GitHub's own clock</li><li><b>Random number published.</b> ${esc(tm(t.round_published_at))}, number ${esc(sd.round)} from drand, a public service run by independent organisations</li></ul>
    <p class="note">The request was on the record before the number existed, so nobody could know the company when it was asked for.</p>` : ""}
    <p><b>The sum.</b> The random number was scrambled together with the date and the stock list's fingerprint, using SHA-256, a public formula. The result, divided by ${Number(sd.n).toLocaleString("en-US")} stocks, left a remainder of ${Number(sd.index).toLocaleString("en-US")}. Counting from zero down the A-to-Z list, that is ${esc(p.ticker)}.</p>
    <dl class="proof"><dt>The random number</dt><dd>${esc(sd.randomness)}</dd><dt>Result of the sum</dt><dd>${esc(sd.digest)}</dd></dl></details>`;
}
function openCompany(id, as_is = false) {
  const p = PICKS.find(x => x.id === id);
  if (!p) {   // shares received in a merger or spin-off: their story is on the page of the company they came from
    const x = Object.values(PF).flatMap(q => q.positions).find(q => q.id === id && q.from);
    if (x) return openCompany(x.from);
    $("#coDialog").classList.remove("wide");
    $("#coEyebrow").textContent = "Not on the record"; $("#coTitle").textContent = "Company not found";
    $("#coBody").innerHTML = `<p>No company on the record has the address “${esc(id)}”. The link may be mistyped, or the company hasn't been drawn. Every company drawn so far is in the list behind this box.</p><p style="margin-top:14px"><button type="button" class="btn btn-primary btn-small" data-close>See the companies</button></p>`;
    history.replaceState(null, "", "#companies");
    openDialog($("#coDialog"));
    return;
  }
  if (p.stub && !as_is) { loadYear(p.date.slice(0, 4)).then(() => openCompany(id), () => openCompany(id, true)); return; }
  $("#coDialog").classList.remove("wide");
  // Opened from a page: its own step, so Back returns to that page exactly as it was. From one company to another: the same step.
  const at = "#co/" + encodeURIComponent(id);
  if (location.hash !== at) history[$("#coDialog").open ? "replaceState" : "pushState"]($("#coDialog").open ? history.state : {fromPage: true}, "", at);
  document.title = `${p.ticker} · ${p.name} · The Random Investor`;
  $("#coEyebrow").textContent = `${p.ticker} · ${p.exchange}${IS_SAMPLE ? " · sample record" : ""}`;
  $("#coTitle").textContent = p.name;
  const crit = verdictBlock(p);
  $("#coBody").innerHTML = `
    ${p.now ? `<p class="now-line">${esc(p.now.line)}</p>` : ""}
    <div class="facts">
      <div><span>${p.redraws?.length ? "First drawn" : "Selected"}</span><b>${esc(shortDate(p.date))}</b></div>
      <div><span>Entry price</span><b>${fmtPrice(p.entry?.price)}</b></div>
      <div><span>Price source</span><b>${esc(p.entry?.source)} · ${esc(plainDates(p.entry?.asOf))}</b></div>
      ${(p.redraws || []).map((d, i) => `<div><span>Drawn again</span><b>${esc(shortDate(d.date))}</b></div><div><span>Entry price, draw ${i + 2}</span><b>${d.entry?.price ? `${fmtPrice(d.entry.price)} · ${esc(d.entry.source)} · ${esc(plainDates(d.entry.asOf))}` : "waiting for the first close after the draw"}</b></div>`).join("")}
      <div><span>Decision</span><b>${chip(p.decision)}</b></div>
      <div><span>Portfolios</span><b>${inPortfolios(p)}</b></div>
    </div>
    ${mergedAi(p) || p.owner ? `<nav class="t-jump" aria-label="Go to a test"><span>Go to:</span>${CRITERIA.map(([k, t]) => { const A = mergedAi(p), ai = A?.tests?.[k] || (p.criteria?.[k] || [])[0];
      /* the newest call: a review made after my decision, and Valuation (the price formula's), show the AI's, never an older test of mine (critic 151) */
      const r = A?.kind === "review" || k === "valuation" ? ai || p.owner?.tests?.[k] : p.owner?.tests?.[k] || ai; return `<button type="button" data-totest="${k}" class="${esc(r || "")}">${esc(t)}${r ? `<span class="sr-only">, ${r === "pass" ? "Pass" : "Fail"}</span>` : ""}</button>`; }).join("")}</nav>` : ""}
    ${crit}${botReviewBlock(p)}
    ${[p, ...(p.redraws || [])].map((d, i, all) => drawHtml({...d, ticker: d.ticker || p.ticker}, i + 1, all.length)).join("")}
    ${(RANDOM_REVIEWS[p.id] || []).length ? `<h4 class="sub-h">Random Portfolio yearly reviews</h4><div style="margin:10px 0 22px">${foldYears(RANDOM_REVIEWS[p.id].slice().reverse(), x => x.date, xs => xs.map(x => `<div class="review"><div class="row"><b>Random draw · ${esc(shortDate(x.date))}</b><span class="chip ${x.result}">${x.result === "exit" ? "Sell" : "Hold"}</span></div>${x.result === "exit" ? "Sold at " + fmtPrice(x.price) + " at the close." : "Kept for another year."}${x.digest ? `<details class="src-d"><summary><span class="src-h">How chance decided</span></summary><p class="note">That day's public random number was joined with the company's number and the date, then scrambled with SHA-256, a public formula. The result ends in “${esc(x.digest.slice(-1))}”, an ${parseInt(x.digest.slice(-1), 16) % 2 ? "odd digit, which means Sell" : "even digit, which means Hold"}. Letters count too: a is 10, b is 11, up to f, which is 15.</p><dl class="proof"><dt>What was scrambled</dt><dd>${esc(x.seed)}</dd><dt>Result</dt><dd>${esc(x.digest)}</dd></dl></details>` : ""}</div>`).join(""), plural("review", "reviews"))}</div>` : ""}
    ${(p.corporate || []).length ? `<h4 class="sub-h">Deals, splits and spin-offs</h4><div style="margin:10px 0 22px">${p.corporate.map(r => `<div class="review"><div class="row"><b>${esc(r.type)} · ${esc(shortDate(r.date))}</b><span class="chip ${r.exit ? "exit" : "hold"}">${r.exit ? "Position closed" : "No change"}</span></div>${esc(r.note)}</div>`).join("")}</div>` : ""}
    ${(p.received || []).map(c => `<h4 class="sub-h">${esc(c.name)} (${esc(c.ticker)}), received for these shares</h4><div style="margin:10px 0 22px">${c.events.length ? c.events.slice().reverse().map(r => `<div class="review"><div class="row"><b>${esc(r.type)} · ${esc(shortDate(r.date))}</b><span class="chip ${r.result}">${r.result === "exit" ? "Closed" : "Hold"}</span></div>${esc(r.note)}</div>`).join("") : `<p class="note">Nothing has happened to it since.</p>`}</div>`).join("")}
    ${p.decision === "pass" ? `<h4 class="sub-h">Reviews</h4><div style="margin:10px 0 22px">${(p.reviews || []).length ? foldYears(p.reviews.slice().reverse(), r => r.date, xs => xs.map(r => `<div class="review"><div class="row"><b>${esc(r.type)} · ${esc(shortDate(r.date))}</b><span class="chip ${r.result}">${r.result === "exit" ? "Sold" : "Hold"}</span></div>${r.result === "exit" ? soldWhy(r.rule) : ""}${esc(r.note)}</div>`).join(""), plural("review", "reviews")) : `<p class="note">${p.held?.wc ? "No review yet. The next annual report brings the first one." : p.in_wc ? "It left the portfolio before its first review." : "Not held by the Warren–Charlie Portfolio, so there is nothing to review."}</p>`}</div>` : ""}
    <h4 class="sub-h">Record history (append-only)</h4>
    ${foldYears((p.history || []).slice().reverse(), h => h.date, xs => `<ol class="log">${xs.map(h => `<li><time>${esc(shortDate(h.date))}</time>${esc(plainDates(h.event))}</li>`).join("")}</ol>`, plural("entry", "entries"))}
    <p class="note" style="margin-top:14px">Nothing here is ever rubbed out. When I change my mind, the change gets its own dated entry. <a href="${p.page ? `company/${esc(p.page)}.html` : `#co/${encodeURIComponent(p.id)}`}">Link to this record</a>${window.TRI_discuss ? ` · <button class="linkish" onclick="TRI_discuss('${esc(p.id)}')">Discuss this company</button>` : ""}</p>`;
  openDialog($("#coDialog"));
  const MA = mergedAi(p);
  if (MA?.research) loadResearch(MA.research, r => fillResearch(p, r));
  if (p.ai && p.ai_review?.research) loadResearch(p.ai_review.research, r => fillBotReview(r));
}
/* The bots' newest review of a company already held or decided (protocol section 3): each test with
   Warren Bot, Munger Bot, Abacus Bot and Review Bot side by side. Advice only. */
/* A company I decided before any AI verdict existed: the bots' later review IS its AI side, shown once, in the
   verdict section, and not a second time below it. */
// Which AI did each part, the same way for every AI (protocol 4e): "Warren Bot (Nemotron 3 Ultra), Munger Bot (...)"
const doneNote = list => list?.length ? ` The AI behind each part: ${esc(list.map(x => `${x.part} (${andList([...new Set((x.by || []).map(TRI_ENTRY.model))])})`).join(", "))}.` : "";
// A review judges the business only (price is never a reason to sell, protocol section 3): it says Keep or Sell, never Pass
const reviewChip = r => r === "pass" ? '<span class="chip pass">Keep</span>' : r === "fail" ? '<span class="chip fail">Sell</span>' : '<span class="chip wait">Not run</span>';
// Critic 130: the page counts only the bots whose answer is in the verdict, and names any that gave none
const NUM_WORD = ["no", "one", "two", "three", "four", "five"], ALL_BOTS = ["Warren Bot", "Munger Bot", "Abacus Bot", "Review Bot"];
const cap = t => t.charAt(0).toUpperCase() + t.slice(1);
const botsWho = list => !Array.isArray(list) ? "the bots" : list.length === ALL_BOTS.length ? "the four bots" : `${NUM_WORD[list.length] || list.length} bot${list.length === 1 ? "" : "s"} (${esc(andList(list))}; ${esc(andList(ALL_BOTS.filter(b => !list.includes(b))))} gave no answer)`;
const botsAbout = list => { const say = {"Warren Bot": "Warren Bot thinks like Warren Buffett", "Munger Bot": "Munger Bot like Charlie Munger", "Abacus Bot": "Abacus Bot is purely mechanical"},
  lens = (Array.isArray(list) ? list : ALL_BOTS).filter(b => say[b]), parts = lens.map(b => say[b]);
  if (lens[0] && lens[0] !== "Warren Bot") parts[0] = parts[0].replace(" like ", " thinks like ");
  if ((Array.isArray(list) ? list : ALL_BOTS).includes("Review Bot")) parts.push(`Review Bot checks the other ${lens.length === 1 ? "bot" : NUM_WORD[lens.length]}`);
  return parts.length ? `: ${andList(parts)}` : ""; };
const mergedAi = p => p.ai || (p.owner && p.ai_review ? {...p.ai_review, kind: "review"} : null);
function botReviewBlock(p) {
  const V = p.ai_review; if (!V || mergedAi(p) === V || !p.ai) return "";
  const rows = CRITERIA.map(([k, t]) =>
    `<article class="vs-row" data-k="${k}"><header class="vs-top"><div class="vs-name"><h5>${esc(t)}</h5></div></header><div class="vs-runs"><p class="note">Loading…</p></div></article>`).join("");
  return `<section class="verdict bot-review"><h4 class="sub-h">The bots' latest review</h4>
    <p class="note">On ${esc(shortDate(V.date))} ${botsWho(V.bots)} looked at this company again with its newest filings${botsAbout(V.bots)}. Their overall call: ${reviewChip(V.result)}${V.result === "pass" && V.tests?.valuation === "fail" ? ": the business still passes, but the price is too high to buy more today" : ""}. It is advice; my decisions are the ones that count.${V.old_rules ? ` This review used an earlier version of my research rules (${esc(V.old_rules.version)}; today's is ${esc(V.old_rules.now)}), so a heading may rest on a rule that has since changed. It will be researched again under today's rules.` : ""}${V.calibrated === false ? " The bots are still being tested on past companies." : ""}${doneNote(V.done_by)}</p>
    <div class="vs">${rows}</div></section>`;
}
function fillBotReview(r) {
  const box = $("#coBody .bot-review"); if (!box) return;
  for (const [k, t] of Object.entries(r.tests || {})) {
    const runs = box.querySelector(`.vs-row[data-k="${k}"] .vs-runs`); if (!runs) continue;
    runs.innerHTML = scriptWorking(t) + ((t.bots || []).length ? botsHtml(t.bots, t.review_bot, t.numbers, t.by_script) : votesHtml(t.votes || []));
  }
}
/* The AI's verdict and the owner's decision side by side. The owner's decision is final; the AI's
   full reasoning and commentary load from data/research/ when the record opens. */
function verdictBlock(p) {
  const O = p.owner, A = mergedAi(p);
  const TN0 = Object.fromEntries(CRITERIA), ST = p.stalemates || [];
  const stalemateHtml = ST.length ? `<p class="note">${ST.map(s => `On ${esc(shortDate(s.date))} the two AIs couldn't agree on ${(s.disputed || []).map(k => esc(TN0[k] || k)).join(", ")}, even after ${s.rounds === 1 ? "one round" : s.rounds === 2 ? "two rounds" : s.rounds + " rounds"} of questions, so no AI verdict was posted.${s.set_aside ? ` An earlier AI verdict of ${esc(shortDate(s.set_aside.date))} (${s.set_aside.result === "pass" ? "Pass" : "Fail"}) was set aside${s.rerun_reason ? ` when the research was run again, because ${esc(s.rerun_reason.replace(/^[A-Z]/, c => c.toLowerCase()).replace(/\.$/, ""))}` : ""}.` : ""}${doneNote(s.done_by)}`).join(" ")}</p>` : "";
  const Q = (LEDGER.research_queue || []).find(q => q.id === p.id);   // its research stopped before a verdict, and is waiting for another try
  const waiting = Q && /still running/.test(Q.why || "") ? "The AI research has started and is still running. The verdict will appear here once it is done." : !Q ? "No research yet. When it comes, the AI's verdict and mine will sit here side by side."
    : `The AI research was started but couldn't be finished${Q.stopped ? `${(Q.tries || []).length ? `, even after ${Q.tries.length} more tries` : ""}. I will start it again myself.` : `, because ${Q.cause === "filings" ? "the company's filings couldn't be read in full" : Q.cause === "setup" ? "of a problem on the site's side, which I'm fixing" : Q.cause === "ai" ? "the free AI services had reached their limit for the day" : "the run stopped before the end"}. ${Q.next_try ? `It will be tried again on ${shortDate(Q.next_try.slice(0, 10))}.` : "Another try has started today."}`} The verdict will appear here once it is done.`;
  if (!A && !O) return `<h4 class="sub-h">The verdict</h4>${stalemateHtml || `<p class="note" style="margin-bottom:22px">${esc(waiting)}</p>`}`;
  const notes = O?.test_notes || {}, aiHelp = O?.drafted_with_ai || {};
  const helped = f => aiHelp[f] ? ' <span class="note">(drafted with AI help)</span>' : "";
  const RV = A?.kind === "review" ? A : null;
  const mini = (who, r) => `<span class="vs-v"><small>${who}</small>${r ? chip(r) : `<span class="chip wait">${!O ? "Waiting" : who.startsWith("AI") ? "Not run" : "No call"}</span>`}</span>`;
  const rows = CRITERIA.map(([k, t]) => {
    // "I changed it" only where I decided after seeing the AI's call; a review made after my decision can't have been changed by me
    const ai = A?.tests?.[k], mine = O ? (O.tests?.[k] || (RV ? null : ai)) : null, diff = !RV && O && ai && mine && ai !== mine;
    const one = (p.criteria?.[k] || [])[1] || "";
    return `<article class="vs-row${diff ? " diff" : ""}" data-k="${k}">
      <header class="vs-top"><div class="vs-name"><h5>${esc(t)}</h5><span class="vs-tag" hidden></span></div>
        <div class="vs-calls">${mini("AI", ai)}${mini("Me", mine)}${diff ? '<span class="vs-changed">I changed it</span>' : ""}</div></header>
      <div class="vs-plain">${one ? `<p>${diff ? "<b>The AI:</b> " : ""}${esc(one)}</p>` : ""}</div>
      ${A?.revised?.[k] ? `<p class="vs-note">Corrected after a second AI questioned it (it was ${A.revised[k] === "pass" ? "Pass" : "Fail"}).</p>` : ""}
      ${A?.review?.disputed?.includes(k) ? `<p class="vs-note">A second AI still disagrees with this call. The first AI's call stands; my call is the one that counts.</p>` : ""}
      ${notes[k] ? `<p class="vs-note"><b>My note:</b> ${esc(notes[k])}${helped(k)}</p>` : ""}
      <div class="vs-runs" hidden></div>
      <details class="vs-why" hidden><summary>The long version</summary><div class="vs-text"></div></details>
      <footer class="vs-srcs" hidden></footer>
    </article>`;
  }).join("");
  // "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free" -> "Nemotron 3 Ultra"
  const niceModel = TRI_ENTRY.model;
  const models = A ? [...new Set(String(A.model || "").split(",").map(niceModel).filter(Boolean))] : [];
  // A verdict made under older research rules says so, since one of its headings may rest on a rule that has since changed
  const oldRules = R => R?.old_rules ? ` This research used an earlier version of my research rules (${esc(R.old_rules.version)}; today's is ${esc(R.old_rules.now)}). Some rules have changed since, so a heading may rest on a rule that no longer applies. It will be researched again under today's rules.` : "";
  const head = `<div class="verdict-head">
    <div class="vh-calls">${RV ? `<span class="vs-v"><small>AI's latest review</small>${reviewChip(A?.result)}</span>` : mini("AI's verdict", A?.result)}${mini("My verdict (final)", O?.decision)}${RV ? "" : flag(p.agreement)}</div>
    <button type="button" class="vh-expand" aria-pressed="false" title="Give this section the whole screen">⤢ Bigger</button></div>
    <p class="note">${A && !RV ? `The AI judged on ${esc(shortDate(A.date))}. ` : ""}${O ? `I decided on ${esc(shortDate(O.date))}${!A || RV ? ", before any AI verdict was made" : ""}. ` : "Nothing is bought until I decide. "}${A && !RV ? oldRules(A) : ""}${RV ? `${cap(botsWho(RV.bots))} reviewed it on ${esc(shortDate(RV.date))} with its newest filings; their calls and full review are below. It is advice; my decision is the one that counts. ` : ""}${p.agreement === "overridden" ? "I overruled the AI, and mine is the one that counts." : ""}</p>`;
  const runs = String(A?.model || "").split(",").filter(Boolean).length, still = A?.calibrated === false ? ", still being tested on past companies" : "";
  const foot = A && A.model !== "sample" && models.length ? `<p class="note vs-foot">${A.done_by?.length ? `${doneNote(A.done_by)}${still ? ` ${models.length > 1 ? "These models are" : "This model is"} still being tested on past companies.` : ""}` : models.length > 1
    ? `Judged by ${esc(andList(models))}${still}.`
    : runs > 1 ? `All ${["", "", "two", "three"][runs] || runs} answers came from one AI model, ${esc(models[0])}${still}.` : `Judged by ${esc(models[0])}${still}.`}</p>` : "";
  // A verdict I asked for by hand says so, with every answer I got, so a favourable one can't be picked quietly
  const ord = ["1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th", "10th"];
  const ak = A?.asked, times = n => ["once", "twice", "three times"][n - 1] || n + " times";
  const askedHtml = A?.source === "chatbot" ? `<p class="note vs-foot">${A.pasted ? "I asked another chatbot for this verdict myself and pasted in its answer." : ""}${ak?.count
    ? `${A.pasted ? " Before that, I" : "I"} asked the AI for a full verdict ${times(ak.count)}: ${ak.results.map((r, i) => `<span class="run ${r === "pass" ? "pass" : "fail"}">${ord[i] || i + 1 + "th"} ${r === "pass" ? "Pass" : r === "fail" ? "Fail" : "Unreadable"}</span>`).join(" ")}${ak.chosen ? ` The ${ord[ak.chosen - 1] || ak.chosen + "th"} is the one shown here.` : ""}` : ""}</p>` : "";
  const TN = Object.fromEntries(CRITERIA), R = A?.review, rn = n => n === 1 ? "one round" : n === 2 ? "two rounds" : n + " rounds";
  const reviewHtml = R ? `<p class="note vs-foot">Before it was posted, a second AI (${esc([...new Set((R.reviewers || [R.reviewer]).map(m => niceModel(m || "")))].join(" and "))}) checked this verdict against the same evidence and rules${R.outcome === "agreed"
    ? (R.objections ? `, raised ${R.objections} question${R.objections > 1 ? "s" : ""} over ${rn(R.rounds)}, and then agreed.` : " and agreed.")
    : `. After ${rn(R.rounds)} of questions it still disagrees on ${R.disputed.map(k => esc(TN[k] || k)).join(", ")}.`}${R.changed?.length ? ` ${R.changed.length > 1 ? "Those questions corrected" : "Its questions corrected"} ${R.changed.map(k => esc(TN[k] || k)).join(", ")}.` : ""}</p>` : "";
  const lc = t => esc(String(t).replace(/^[A-Z]/, c => c.toLowerCase()).replace(/\.$/, ""));
  const replacedHtml = A?.replaced?.length ? `<p class="note vs-foot">${A.replaced.map(v => `An earlier AI verdict of ${esc(shortDate(v.date))} said <span class="run ${v.result === "pass" ? "pass" : "fail"}">${v.result === "pass" ? "Pass" : "Fail"}</span>${v.why ? ` and was replaced before I decided, because ${lc(v.why)}` : " and was replaced before I decided"}.`).join(" ")}</p>` : "";
  const changed = p.agreement === "overridden" || p.agreement === "tests_differ";
  const mineText = O ? `${O.commentary ? `<p>${esc(O.commentary)}${helped("commentary")}</p>` : ""}${changed ? `<p><b>Why I changed it:</b> ${esc(O.reason)}${helped("reason")}</p>` : ""}${!O.commentary && !changed ? `<p class="note">${A && !RV ? "Nothing to add. The AI got it right." : "I decided this one myself, before any AI verdict was made."}</p>` : ""}` : `<p class="note">Still thinking. Their rules say there is no hurry.</p>`;
  return `<section class="verdict"><h4 class="sub-h">The verdict: the AI and me</h4>${head}
    <div class="comment ai-comment"><h5>What the AI thinks</h5>${stalemateHtml}<div class="ai-sum">${A?.research ? '<p class="note">Loading…</p>' : A ? '<p class="note">Only the one-line notes below were kept for this verdict.</p>' : '<p class="note">No AI verdict was made for this company.</p>'}</div></div>
    <div class="comment my-comment"><h5>What I think</h5>${mineText}</div>
    <div class="vs">${rows}</div>${foot}${reviewHtml}${askedHtml}${replacedHtml}</section>`;
}
function loadResearch(name, cb) {
  const R = window.TRI_RESEARCH ||= {};
  if (R[name]) return cb(R[name]);
  const s = document.createElement("script"); s.src = "data/research/" + encodeURIComponent(name);
  s.onload = () => R[name] && cb(R[name]);
  s.onerror = () => { const b = $("#coBody .ai-sum"); if (b) b.innerHTML = '<p class="note">The full reasoning could not be loaded.</p>'; };
  document.head.appendChild(s);
}
/* Each run's answer as a coloured chip: "The AI was asked three times: 1st Fail · 2nd Fail · 3rd Fail". */
function votesHtml(votes) {
  if (!votes?.length) return "";
  const ord = ["1st", "2nd", "3rd", "4th", "5th"], n = ["once", "twice", "three times", "four times", "five times"][votes.length - 1] || votes.length + " times";
  return `<span class="vs-runs-h">The AI was asked ${n}:</span> ` + votes.map((v, i) => `<span class="run ${v === "fail" ? "fail" : "pass"}">${ord[i]} ${v === "fail" ? "Fail" : "Pass"}</span>`).join("");
}
/* Protocol 0e: each bot's own call and one-liner, then what the Review Bot made of it. */
const BOT_ABOUT = {"Warren Bot": "thinks like Warren Buffett", "Munger Bot": "thinks like Charlie Munger", "Abacus Bot": "purely mechanical: numbers, rules, base rates", "Review Bot": "checks the other bots against the evidence and the rules"};
/* Every source is kept, grouped by document: one line per document, with each place in it and its pages
   ("Annual report for 2025: Business, p. 3, 4; Management's discussion, p. 26 to 28"). */
function srcItems(list) {
  const docs = new Map();
  for (const x of list || []) {
    const key = (x.url || "") + "|" + (x.label || "");
    if (!docs.has(key)) docs.set(key, { url: x.url, label: x.label, places: new Map() });
    // one entry per section of the document; what was read there ("sales for 2024 and 2025") is listed once under it
    // a place written with its own page ("Related Transactions, p. 22") gives that page to the page list, so it is said once
    const pl = docs.get(key).places, full = String(x.where || "").trim(), pm = full.match(/,?\s*pp?\.\s*([\d,\s\u2013-]+)$/),
      raw = pm ? full.slice(0, pm.index).trim() : full, cut = raw.indexOf(": "),
      w = cut > 0 ? raw.slice(0, cut) : raw, what = cut > 0 ? raw.slice(cut + 2) : "";
    if (!pl.has(w)) pl.set(w, { pages: new Set(), what: [] });
    const e = pl.get(w);
    if (pm) for (const n of pm[1].match(/\d+/g) || []) e.pages.add(n);
    for (const part of what.split(/;\s*/)) if (part && !e.what.includes(part)) e.what.push(part);
    for (const p of (x.pages && x.pages.length ? x.pages : x.page ? [x.page] : [])) e.pages.add(String(p));
  }
  const pages = s => { const n = [...s].map(Number).filter(Number.isFinite).sort((a, b) => a - b), out = [];
    for (let i = 0; i < n.length; i++) { let j = i; while (j + 1 < n.length && n[j + 1] === n[j] + 1) j++;
      out.push(j - i >= 2 ? `${n[i]} to ${n[j]}` : j > i ? `${n[i]}, ${n[j]}` : `${n[i]}`); i = j; }
    const other = [...s].filter(p => !Number.isFinite(Number(p)));
    return [...out, ...other].map(esc).join(", "); };
  // a document with a link first; "worked out by TRI" (no link, no place) last, as a plain line with nothing after it
  return [...docs.values()].sort((a, b) => !a.url - !b.url).map(d => { for (const [w, e] of d.places) if (!w && !e.what.length && !e.pages.size) d.places.delete(w); return d; }).map(d => `${d.url ? `<a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.label)}</a>` : esc(d.label)}`
    + ([...d.places].length ? ": " + [...d.places].map(([w, e]) => (w ? esc(w) : "") + (e.what.length ? ` (${e.what.map(esc).join("; ")})` : "")
      + (e.pages.size ? `${w || e.what.length ? ", " : ""}p. ${pages(e.pages)}` : "")).filter(Boolean).join("; ") : ""));
}
const srcFold = list => { const it = srcItems(list); return it.length ? `<details class="src-d"><summary><span class="src-h">${it.length > 1 ? "Sources" : "Source"}</span> <span class="src-n">(${it.length} ${it.length > 1 ? "documents" : "document"})</span></summary><ol>${it.map(x => `<li>${x}</li>`).join("")}</ol></details>` : ""; };
// A point the fact check found at odds with the figures, the company's own account or another bot is left out, and the box says so.
const WAITS = "A point here is waiting for its fact check, so it isn&#39;t shown yet.", WRONG = "A point here was left out because it did not match the company&#39;s figures or filings.";
const heldNote = b => b.held === "unchecked" ? '<p class="note">This write-up is waiting for its fact check against the company&#39;s figures, so it isn&#39;t shown yet.</p>'
  : b.held === "waiting" ? `<p class="note">${WAITS}</p>` : b.held === "both" ? `<p class="note">${WRONG} ${WAITS.replace("A point", "Another")}</p>`
  : b.held ? `<p class="note">${WRONG}</p>` : "";
const noMd = t => String(t || "").replace(/\*\*|__/g, "");   // a model's markdown bold never shows as asterisks
const longList = L => (L || []).length ? `<ul class="long">${L.map(x => `<li><b>${esc(noMd(x.point).replace(/[\s.:;,]*$/, "."))}</b> ${esc(noMd(x.detail))}</li>`).join("")}</ul>` : "";
// A formatted block (the format pass): a short lead line, then bullets. Raw blocks of text never reach the page.
const fmtBlock = f => !f ? "" : `${f.lead ? `<p class="fmt-lead">${esc(noMd(f.lead))}</p>` : ""}${(f.points || []).length ? `<ul class="long">${f.points.map(x => `<li>${x.point ? `<b>${esc(noMd(x.point).replace(/[\s.:;,]*$/, "."))}</b> ` : ""}${esc(noMd(x.detail))}</li>`).join("")}</ul>` : ""}`;
const gapLine = M => (M || []).length ? `<p class="missing"><b>What the filings didn't show:</b> ${M.map(esc).join(" · ")}</p>` : "";
/* The numbers behind a heading: the company against its competitors, the same table every bot read. */
function numbersHtml(rows) {
  if (!(rows || []).length) return "";
  const ok = r => r.context ? '<span class="note">context</span>' : r.met === true ? '<span class="run pass">Yes</span>' : r.met === false ? '<span class="run fail">No</span>' : '<span class="note">not judged</span>';
  return `<details class="nums"><summary>The numbers behind it <span class="src-n">(${rows.length})</span></summary><div class="nums-wrap"><table class="nums-t"><thead><tr><th>Measure</th><th>The company</th><th>Competitors' median</th><th>Competitors' best quarter</th><th>The rule</th><th>Meets the rule</th></tr></thead><tbody>${
    rows.map(r => `<tr><td>${esc(r.name)}</td><td data-label="The company">${esc(r.value)}</td><td data-label="Competitors' median">${r.peer_median ? esc(r.peer_median) : "–"}</td><td data-label="Competitors' best quarter">${r.peer_top ? esc(r.peer_top) : "–"}</td><td data-label="The rule">${r.rule ? esc(r.rule) : "–"}</td><td data-label="Meets the rule">${ok(r)}</td></tr>`).join("")}</tbody></table></div><p class="note">Worked out from the company's and its competitors' annual reports filed with the SEC. Competitors are companies in the same industry with sales between a quarter and four times the company's. The best quarter is the top quarter where a higher figure is better, and the bottom quarter where a lower one is.</p></details>`;
}
/* Protocol 0e: each bot's full view under each heading: verdict and plain words, the long version,
   what the filings didn't show and numbered sources; then the Review Bot's own review and every question it asked. */
// Valuation is the script's price test (research rules, section 2, Test 7): its working step by step, then each bot's own view of it
const scriptWorking = t => t.by_script && (t.script_working || []).length ? `<p class="note">This heading is decided by my script from the price, not by the bots, so every bot shows the same call. Each bot gives its own view of it below.</p><details class="vs-why"><summary>How the script worked it out</summary><ul class="long">${t.script_working.map(x => `<li>${esc(x)}</li>`).join("")}</ul></details>` : "";
function botsHtml(bots, rb, numbers, byScript) {
  const call = r => `<span class="run ${r === "fail" ? "fail" : "pass"}">${r === "fail" ? "Fail" : "Pass"}</span>`;
  const plain = t => { if (!t) return ""; const [first, ...rest] = t.split(/(?<=[.?])\s+/); return `<p class="bot-plain"><b>${verdictWord(first)}</b> ${esc(rest.join(" "))}</p>`; };
  // Until the plain long version is written (busy free models), the format editor's plain retelling of the bot's working is
  // shown; a raw working never is. With neither, the box says the long version is on its way.
  const working = b => b.working_f ? `<p class="note">The full long version is still being written; this is a short plain-words summary of the bot's reasoning.</p>${fmtBlock(b.working_f)}`
    : b.long_pending ? `<p class="note">The long version for this heading hasn&#39;t been written yet.</p>` : "";
  // The long version box is never empty: the plain bullets, else the plain summary or a note, then what the filings didn't show
  const long = b => (b.long || []).length ? longList(b.long) : working(b);
  const body = b => `${plain(b.plain)}${heldNote(b)}${long(b) || (b.missing || []).length ? `<details class="vs-why"><summary>The long version</summary><div class="vs-text">${long(b)}${gapLine(b.missing)}</div></details>` : ""}${srcFold(b.sources)}`;
  const one = b => `<div class="bot"><div class="bot-head"><span class="bot-n" title="${esc(BOT_ABOUT[b.bot] || "")}">${esc(b.bot)}</span> <small class="note">${esc(BOT_ABOUT[b.bot] || "")}</small> ${call(b.result)}</div>${b.plain ? "" : b.one_liner ? `<p class="bot-t">${esc(b.one_liner)}</p>` : ""}${body(b)}</div>`;
  let rv = "";
  if (rb) {
    const status = byScript ? "Its view of the script's price test." : rb.disputed ? "Still disagrees with this call after the questions ran out." :
      rb.changed ? `Questioned it${rb.questions > 1 ? ` (${rb.questions} questions)` : ""}, and the call was corrected before it agreed.` :
      rb.questions ? `Asked ${rb.questions > 1 ? rb.questions + " questions" : "a question"}, was satisfied by the answer${rb.questions > 1 ? "s" : ""}, and agreed.` : `Checked the other ${bots.length === 1 ? "bot" : NUM_WORD[bots.length] || bots.length} and agreed.`;
    const ex = (rb.exchange || []).length ? `<details class="vs-why"><summary>Every question it asked, and the answers</summary><ol class="rb-ex">${rb.exchange.map(e => `<li><p class="rb-round">${e.final ? "Final look" : "Round " + esc(e.round)}</p>${e.pending ? '<p class="note">Part of this round hasn&#39;t been put into plain words yet.</p>' : ""}${(e.questions_f || []).map(q => `<div class="rb-q"><p class="rb-l">Question</p>${fmtBlock(q)}</div>`).join("")}${(e.answers || []).map(a => `<div class="rb-a"><p class="rb-l">Answer${a.accepted ? " (accepted, call corrected)" : ""}</p>${fmtBlock(a.reply_f)}</div>`).join("")}</li>`).join("")}</ol></details>` : "";
    const own = rb.plain && (rb.long || []).length ? body(rb) : rb.assessment_f ? `<details class="vs-why" open><summary>Its review</summary><div class="vs-text">${fmtBlock(rb.assessment_f)}</div></details>${srcFold(rb.sources)}`
      : rb.assessment_pending ? '<p class="note">Its full review hasn&#39;t been put into plain words yet.</p>' : "";
    rv = `<div class="bot review"><div class="bot-head"><span class="bot-n" title="${esc(BOT_ABOUT["Review Bot"])}">Review Bot</span> <small class="note">${esc(BOT_ABOUT["Review Bot"])}</small></div><p class="bot-t">${status}</p>${own}${ex}</div>`;
  }
  return `${numbersHtml(numbers)}<div class="bots">${bots.map(one).join("")}${rv}</div>`;
}
const verdictWord = txt => esc(txt).replace(/^(Fail|Pass)\b/, (m) => `<span class="vword ${m.toLowerCase()}">${m}</span>`);
function fillResearch(p, r) {
  const box = $("#coBody"); if (!box || !box.querySelector(".vs")) return;
  const PS = r.plain_summary;
  const plainSum = !PS ? "" : typeof PS === "string" ? `<p>${esc(PS)}</p>` :
    !PS.headline && !(PS.points || []).length ? '<p class="note">No overall summary was kept for this review. Each bot’s view is under its heading below.</p>' :
    `<p class="ai-head">${esc(PS.headline)}</p><ul class="ai-points">${(PS.points || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul>${PS.closer ? `<p class="ai-closer">${esc(PS.closer)}</p>` : ""}`;
  const allSrc = [], srcKey = x => [x.url, x.where, x.page].join("|");
  for (const t of Object.values(r.tests || {})) for (const x of t.sources || []) if (!allSrc.some(y => srcKey(y) === srcKey(x))) allSrc.push(x);
  // Every source keeps its own footnote: the link, the place in the document, and the page(s). Nothing merged or dropped.
  // Every source is kept, one line per document with each place and page in it (srcItems)
  const allItems = srcItems(allSrc);
  box.querySelector(".ai-sum").innerHTML = (r.old_figures ? `<p class="note old-figs">${esc(r.old_figures)}</p>` : "")
    + (plainSum || '<p class="note">The plain-words write-up is on its way.</p>')
    + (allItems.length ? `<details class="src-d"><summary><span class="src-h">Where the facts come from</span> <span class="src-n">(${allItems.length} ${allItems.length > 1 ? "documents" : "document"})</span></summary><ol class="src">${allItems.map(x => `<li>${x}</li>`).join("")}</ol></details>` : "");
  for (const [k, t] of Object.entries(r.tests || {})) {
    const row = box.querySelector(`.vs-row[data-k="${k}"]`); if (!row) continue;
    if (t.tag) { const tg = row.querySelector(".vs-tag"); tg.hidden = false; tg.textContent = t.tag; }
    if (t.plain) {
      const [first, ...rest] = t.plain.split(/(?<=[.?])\s+/);   // the verdict word in bold
      row.querySelector(".vs-plain").innerHTML = `<p><b>${verdictWord(first)}</b> ${esc(rest.join(" "))}</p>`;
    }
    if (t.held) row.querySelector(".vs-plain").insertAdjacentHTML("beforeend", heldNote(t));
    const runs = row.querySelector(".vs-runs");
    if ((t.bots || []).length) { runs.hidden = false; runs.innerHTML = scriptWorking(t) + botsHtml(t.bots, t.review_bot, t.numbers, t.by_script); }
    else if ((t.votes || []).length) { runs.hidden = false; runs.innerHTML = votesHtml(t.votes); }
    // Only the checked plain bullets reach a visitor. The AI's raw working stays in the downloadable record.
    const long = (t.long || []).length ? `<ul class="long">${t.long.map(x => `<li><b>${esc(String(x.point).replace(/[\s.:;,]*$/, "."))}</b> ${esc(x.detail)}</li>`).join("")}</ul>` : "";
    if (long) {
      const w = row.querySelector(".vs-why"); w.hidden = false;
      w.querySelector(".vs-text").innerHTML = long + ((t.missing || []).length ? `<p class="missing"><b>What the filings didn't show:</b> ${t.missing.map(esc).join(" · ")}</p>` : "")
        ;
    }
    if ((t.sources || []).length) { const f = row.querySelector(".vs-srcs"); f.hidden = false; f.innerHTML = srcFold(t.sources); }
  }
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-totest]"), row = b && $(`#coBody .vs-row[data-k="${b.dataset.totest}"]`); if (!row) return;
  row.scrollIntoView({block: "start"}); row.tabIndex = -1; row.focus({preventScroll: true});
});
// A printed company record holds everything, the folded parts too; the folds return afterwards
let unfolded = [];
addEventListener("beforeprint", () => { if (!$("#coDialog").open) return; unfolded = $$("#coBody details:not([open])"); unfolded.forEach(d => { d.open = true; }); });
addEventListener("afterprint", () => { unfolded.forEach(d => { d.open = false; }); unfolded = []; });
// "Bigger": the verdict section takes the whole screen, and back again
document.addEventListener("click", e => {
  const b = e.target.closest(".vh-expand"); if (!b) return;
  const on = $("#coDialog").classList.toggle("wide"); b.setAttribute("aria-pressed", on); b.textContent = on ? "⤡ Smaller" : "⤢ Bigger";
  if (on) b.closest(".verdict").scrollIntoView({block: "start"});
});
document.addEventListener("click", e => { const o = e.target.closest("[data-open]"); if (o) openCompany(o.dataset.open);
  const d = e.target.closest("[data-discuss]"); if (d && window.TRI_discuss) TRI_discuss(d.dataset.discuss); });
$("#posTbl").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.matches("tr[data-open]")) { e.preventDefault(); openCompany(e.target.dataset.open); } });   // on the table, as its rows are redrawn; preventDefault, or the same key press lands on the Close button

/* ---------------- Reproducible draw ---------------- */
// Compact SHA-256 (works on file:// where crypto.subtle may be unavailable).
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
/* ---------------- The live draw: the whole list as dots, narrowed to the pick ---------------- */
(function liveDraw() {
  let D = window.TRI_DRAW || null, list = null, listSha = null, busy = false, poll = null, tick = null, cur = null;
  const draws = () => (D?.draws?.length ? D.draws : D?.last ? [D.last] : []);
  const cv = $("#ldGrid"), ctx = cv.getContext("2d"), reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const C = {dot: "rgba(15,74,64,.42)", dim: "rgba(15,74,64,.08)", live: "#b58a3d", win: "#a2412b", sweep: "rgba(181,138,61,.95)"};
  let G = {cols: 1, cell: 4, n: 0}, S = {shown: 0, lo: 0, hi: 0, sweep: -1, win: -1, pulse: 0};
  const when = t => t ? new Date(t).toLocaleString("en-US", {day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short"}) : "";
  const num = n => Number(n || 0).toLocaleString("en-US");
  const U = () => (D?.open?.universe) || (cur || D?.last)?.universe || null;
  function layout() {
    const n = list ? list.length : (U()?.count || 0); if (!n) return;
    const W = cv.parentElement.clientWidth - 20 || 600, maxH = Math.max(220, Math.min(innerHeight * .36, 420)), aspect = W / maxH;
    const cols = Math.ceil(Math.sqrt(n * aspect)), rows = Math.ceil(n / cols), cell = Math.min(W / cols, maxH / rows), dpr = devicePixelRatio || 1;
    cv.style.width = cols * cell + "px"; cv.style.height = rows * cell + "px"; cv.width = Math.round(cols * cell * dpr); cv.height = Math.round(rows * cell * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); G = {cols, cell, n}; paint();
  }
  function paint() {
    const {cols, cell, n} = G, g = cell > 5 ? 1 : cell > 3 ? .6 : .35, sz = cell - g * 2;
    ctx.clearRect(0, 0, cv.width, cv.height);
    for (let i = 0; i < n && i < S.shown; i++) {
      const inside = i >= S.lo && i < S.hi;
      ctx.fillStyle = i === S.win ? C.win : S.sweep >= 0 && Math.abs(i - S.sweep) < 3 ? C.sweep : inside ? (S.hi - S.lo < n ? C.live : C.dot) : C.dim;
      ctx.fillRect((i % cols) * cell + g, Math.floor(i / cols) * cell + g, sz, sz);
    }
    if (S.win >= 0) {                                   // the winner, larger, with a ring that pulses and then stays
      const x = (S.win % cols) * cell + cell / 2, y = Math.floor(S.win / cols) * cell + cell / 2, k = Math.max(cell * 2.2, 9);
      ctx.fillStyle = C.win; ctx.fillRect(x - k / 2, y - k / 2, k, k);
      ctx.strokeStyle = C.win; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(x, y, k * 1.1, 0, Math.PI * 2); ctx.stroke();
      if (S.pulse < .99) { ctx.globalAlpha = 1 - (S.pulse % 1); ctx.beginPath(); ctx.arc(x, y, k * 1.1 + (S.pulse % 1) * k * 4, 0, Math.PI * 2); ctx.stroke(); ctx.globalAlpha = 1; }
    }
  }
  const sym = i => list ? list[i][0] : "";
  const setReel = (left, s, name) => { $("#ldLeft").textContent = left; $("#ldSym").textContent = s; $("#ldName").textContent = name || ""; };
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const lock = on => { busy = on; $("#ldReplay").disabled = $("#ldTry").disabled = on; };
  async function countUp() {
    const n = G.n, t0 = performance.now(), dur = reduce ? 0 : 900;
    S = {shown: 0, lo: 0, hi: n, sweep: -1, win: -1, pulse: 0};
    while (true) {
      const k = dur ? Math.min(1, (performance.now() - t0) / dur) : 1;
      S.shown = Math.ceil(n * (1 - Math.pow(1 - k, 3))); $("#ldN").textContent = num(S.shown); paint();
      if (k >= 1) break; await new Promise(requestAnimationFrame);
    }
  }
  async function sweep(ms, stop) {                       // a bright cursor runs along the line-up, reading out tickers
    const t0 = performance.now();
    while ((ms && performance.now() - t0 < ms) || (stop && !stop())) {
      S.sweep = Math.floor(((performance.now() - t0) / 2600 % 1) * G.n);
      setReel(`${num(G.n)} in the running`, sym(S.sweep), ""); paint(); await new Promise(requestAnimationFrame);
    }
    S.sweep = -1;
  }
  async function narrow(index, pick) {                    // halve around the chosen place until one stock is left
    S.lo = 0; S.hi = G.n;
    while (S.hi - S.lo > 1) {
      const mid = (S.lo + S.hi) >> 1; if (index < mid) S.hi = mid; else S.lo = mid;
      setReel(`${num(S.hi - S.lo)} left`, S.hi - S.lo > 1 ? `${sym(S.lo)} … ${sym(S.hi - 1)}` : sym(S.lo), ""); paint();
      await sleep(reduce ? 0 : 420);
    }
    S.win = index; setReel(`No. ${num(index + 1)} of ${num(G.n)}`, pick[0], pick[1]);
    const t0 = performance.now();
    while (!reduce && performance.now() - t0 < 2400) { S.pulse = (performance.now() - t0) / 800; paint(); await new Promise(requestAnimationFrame); }
    S.pulse = .99; paint();
  }
  async function loadList(u) {
    if (!u?.file) return false;
    if (listSha === u.sha256 && list) return true;
    try {
      const res = await fetch(u.file);   // older draws' lists come gzipped and are unzipped here
      const t = u.gz ? await new Response(res.body.pipeThrough(new DecompressionStream("gzip"))).text() : await res.text();
      if (sha256(t) !== u.sha256) { $("#ldStatus").textContent = "The list file doesn't match its fingerprint in the record, so it isn't shown."; return false; }
      list = t.split("\n").filter(Boolean).map(l => { const i = l.indexOf("|"); return [l.slice(0, i), l.slice(i + 1)]; }); listSha = u.sha256; return true;
    } catch { return false; }
  }
  // kind: "real" (a draw on the record), "pretend" (this browser's own number, never recorded) or "open" (under way)
  function describe(kind = "real", fake = null) {
    const u = U(), l = kind === "real" ? (cur || D?.last) : null, o = kind === "open" ? D?.open : null;
    $("#ldN").textContent = num(u?.count);
    const created = u?.created && Object.values(u.created)[0];
    const none = !u;                                       // day one: nothing drawn, no list yet
    [".ld-count", ".ld-stage", ".ld-legend", ".ld-reel", "#ldTry", "#ldCheck"].forEach(q => { $("#drawDialog " + q).hidden = none; });
    $("#ldSrc").textContent = none ? "Nothing has been drawn yet. The first draw fetches that day's full list of U.S.-listed shares, puts it on the record, and only then picks one company from it. Every draw can be watched again here." : `${u.live ? "Fetched live" : "A list taken"}${u.fetched_at ? " " + when(u.fetched_at) : ""} from ${/^Nasdaq Trader/.test(u.source) ? "Nasdaq Trader's symbol directory, the list the U.S. exchanges publish themselves" : u.source.replace(/\s*\(.*$/, "")}${created ? `, a list the exchanges last refreshed ${TRI_ENTRY.dates(created)}` : ""}. Every listed share can be drawn: shell companies (SPACs), closed-end funds, partnerships' units and foreign companies' U.S. share receipts (ADRs) included. Only lines that are not a company's own shares are left out: ETFs, warrants, rights, preferred shares, bonds and test lines.`;
    $("#ldFind").hidden = $("#ldReplay").hidden = !draws().length || !!D?.open;
    $("#ldEyebrow").textContent = o ? "A real draw is under way" : kind === "pretend" ? "A pretend draw" : l ? `The draw of ${shortDate(l.date)}` : "The draws";
    $("#ldHowTitle").textContent = kind === "pretend" ? "How this pretend draw worked, and why it counts for nothing" : "How anyone can check this draw";
    const rows = [];
    if (u) rows.push(`<p><b>The list.</b> ${num(u.count)} stocks, sorted A to Z. Its fingerprint (SHA-256, a public formula that changes completely if one letter changes) is <code>${esc(u.sha256)}</code>.${u.file ? ` <a href="${esc(u.file)}" download="${esc(u.save_as || "")}">Download the list</a>${u.gz ? " (zipped)" : ""}.` : ""}${kind === "pretend" ? " A pretend draw uses the same list as the latest real one." : " It went on the record before the random number existed, so it couldn't be picked to suit the number."}</p>`);
    if (kind === "pretend" && fake) rows.push(`<p><b>The random number.</b> This browser's own, which nobody else can see or check. That's exactly why a pretend draw counts for nothing and never goes on the record.</p>
      <p><b>The pick.</b> Place ${num(fake.index + 1)} of ${num(u?.count)} in the A-to-Z list: ${esc(fake.ticker)}. A real draw uses a public random number instead, published by drand after the draw is asked for, so anyone can repeat the sum and land on the same company.</p>`);
    if (l) rows.push(`<p><b>The record.</b> Entry ${esc(l.seq)}, drawn ${esc(shortDate(l.date))}: ${esc(l.ticker)}, ${esc(l.name)}.</p><p><b>The random number.</b> drand round ${esc(l.round)}, published by the League of Entropy, a group of independent organisations that no single one controls. Anyone can look it up at <a href="https://api.drand.sh/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/public/${esc(l.round)}" rel="noopener">api.drand.sh</a>.${l.signature_checked ? " Its signature was checked against the group's public key before use." : ""}</p>
      <p><b>The sum.</b> Scramble <code>${esc(l.randomness?.slice(0, 12))}…|TRI|draw|${esc(l.date)}|${esc(u?.sha256?.slice(0, 12))}…</code> with SHA-256, read the result as one big number, divide by ${num(l.n)} and keep the remainder: ${num(l.index)}. Counting from zero down the A-to-Z list lands on ${esc(l.ticker)}.</p>`);
    if (o) rows.push(`<p><b>Under way.</b> Asked for ${esc(when(o.requested_at))}. The random number is drand round ${esc(o.round)}, published ${esc(when(o.round_at))}; nobody could know it when the draw was asked for.</p>`);
    $("#ldHow").innerHTML = rows.join("") || `<p>Nothing drawn yet.</p>`;
  }
  async function replay() {
    const l = cur || D?.last; if (busy || !l) return; lock(true); describe("real");
    $("#ldStatus").textContent = `Replaying the draw of ${shortDate(l.date)}.`;
    if (await loadList(l.universe)) { layout(); await countUp(); await sweep(reduce ? 0 : 1500); await narrow(l.index, list[l.index]); $("#ldStatus").textContent = `${l.ticker}, drawn ${shortDate(l.date)}. Same list, same number, same company, every time.`; }
    else { setReel("", l.ticker, l.name); $("#ldStatus").textContent = `${l.ticker}, drawn ${shortDate(l.date)}.`; }
    lock(false);
  }
  async function pretend() {
    if (busy) return; cur = draws()[0] || cur; fillPicker(); const u = U(); if (!(await loadList(u))) { $("#ldStatus").textContent = "The list couldn't be loaded here."; return; }
    lock(true); layout(); await countUp(); await sweep(reduce ? 0 : 1200);
    const r = new Uint32Array(2); crypto.getRandomValues(r); const idx = Number((BigInt(r[0]) << 32n | BigInt(r[1])) % BigInt(list.length));
    await narrow(idx, list[idx]); describe("pretend", {index: idx, ticker: list[idx][0]});
    $("#ldStatus").textContent = "A pretend draw with this browser's own randomness. It counts for nothing and never goes on the record.";
    lock(false);
  }
  async function watch() {                                 // a real draw in progress: wait for its random number, then for the result
    const o = D.open; lock(true); let done = false; describe("open");
    const ok = await loadList(o.universe); layout(); if (ok) await countUp();
    const at = Date.parse(o.round_at);
    clearInterval(tick); tick = setInterval(() => {
      const s = Math.round((at - Date.now()) / 1000);
      $("#ldStatus").textContent = s > 0 ? `The random number arrives in ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}. Nobody can know it before then.`
        : s > -1200 ? "The random number is out. The result is being written into the record; this view updates by itself."
        : "This one is taking longer than usual to reach the record. It is finished automatically within about 15 minutes, and the pick can't change: it is fixed by the random number already published.";
    }, 500);
    clearInterval(poll); poll = setInterval(async () => {
      try {
        const t = await (await fetch("data/draw.js?t=" + Date.now(), {cache: "no-store"})).text();
        const nd = JSON.parse(t.replace(/^window\.TRI_DRAW=/, "").replace(/;\s*$/, ""));
        if (nd.last && nd.last.request_seq === o.seq) { D = nd; done = true; }
      } catch {}
    }, 15000);
    if (ok) await sweep(0, () => done || !$("#drawDialog").open); else while (!done && $("#drawDialog").open) await sleep(1000);
    clearInterval(tick); clearInterval(poll); lock(false);
    if (done) { cur = D.last; fillPicker(); describe("real"); const l = D.last; if (await loadList(l.universe)) await narrow(l.index, list[l.index]); else setReel("", l.ticker, l.name);
      $("#ldStatus").textContent = `${l.ticker} is the new pick. It's on the record now.`; }
  }
  // Hover or tap a dot to see which stock it is
  const tip = $("#ldTip");
  cv.addEventListener("pointermove", e => {
    if (!list) return; const r = cv.getBoundingClientRect(), i = Math.floor((e.clientY - r.top) / G.cell) * G.cols + Math.floor((e.clientX - r.left) / G.cell);
    if (i < 0 || i >= list.length) { tip.hidden = true; return; }
    tip.hidden = false; tip.textContent = `${list[i][0]} · ${list[i][1]}`; tip.style.left = Math.min(e.clientX - r.left + 12, r.width - 180) + "px"; tip.style.top = (e.clientY - r.top + 14) + "px";
  });
  cv.addEventListener("pointerleave", () => { tip.hidden = true; });
  addEventListener("resize", () => { if ($("#drawDialog").open) layout(); });
  $("#ldReplay").addEventListener("click", replay);
  $("#ldTry").addEventListener("click", pretend);
  // Any draw on the record can be chosen, or found by its entry number, date, ticker or drand round
  const label = d => `${shortDate(d.date)} · ${d.ticker} · entry ${d.seq}`;
  function fillPicker() {
    const all = draws();
    $("#ldPick").innerHTML = yearOptions(all, d => d.date, d => { const i = all.indexOf(d); return `<option value="${i}"${d === cur ? " selected" : ""}>${esc(label(d))}${i === 0 ? " (latest)" : ""}</option>`; });
  }
  $("#ldPick").addEventListener("change", e => { cur = draws()[+e.target.value]; $("#ldFound").textContent = ""; describe("real"); replay(); });
  $("#ldQuery").addEventListener("change", e => {
    const q = e.target.value.trim().toUpperCase(); if (!q) return;
    const hit = draws().find(d => String(d.seq) === q || d.date === q || d.ticker.toUpperCase() === q || String(d.round) === q || shortDate(d.date).toUpperCase() === q);
    if (!hit) { $("#ldFound").textContent = `No draw on the record matches “${e.target.value.trim()}”.`; return; }
    cur = hit; fillPicker(); $("#ldFound").textContent = `Found: ${label(hit)}.`; describe("real"); replay();
  });
  $("#drawBtn").addEventListener("click", async () => {
    cur = cur || draws()[0] || null; fillPicker();
    openDialog($("#drawDialog")); describe(D?.open ? "open" : "real"); setReel("", "—", ""); $("#ldStatus").textContent = "";
    if (!U()) return;
    await loadList(U()); layout();
    if (D?.open) watch(); else if (D?.last) replay(); else pretend();
  });
})();

/* Responsive canvas: the stage always fills the screen. Layout units grow with
   the screen's own shape (no fixed ratio, no bars); the scale s keeps type fluid. */
function fitStage() {
  // Some in-app browsers report a page wider than the screen until it settles: the smaller figure is the real one
  const W = Math.min(innerWidth, document.documentElement.clientWidth) || innerWidth, H = innerHeight;
  if (!W || !H) return;   // a page still hidden has no size yet; a resize follows
  const flat = W >= H && H < 500, portrait = W / H < 0.95 || W < 1000 || flat;   // flat: a phone held sideways, at its real size
  document.documentElement.classList.toggle("portrait", portrait); document.documentElement.classList.toggle("flat", flat);
  // Phones and tablets scroll, so only their width sets the size of the type: a low window must not shrink it. Tablets get more room, not giant type.
  const phoneW = W < 360 ? Math.max(350, W / .9) : W <= 440 ? 400 : W <= 800 ? Math.min(640, W * .91) : Math.min(960, W / 1.25);
  const s = flat ? Math.min(1, Math.max(.85, W / 760)) : portrait ? W / phoneW : Math.min(W / 1280, H / 760);
  // Most computer screens, big ones too, are this low once scaled: Portfolios drops its spare lines so the whole chart shows
  document.documentElement.classList.toggle("compact", !portrait && H / s < 900);
  const st = $("#stage"); st.style.width = W / s + "px"; st.style.height = H / s + "px";
  st.style.transform = `scale(${s})`;
  document.documentElement.style.setProperty("--s", s.toFixed(4));
  if (fitStage.p !== portrait) { fitStage.p = portrait; renderPortfolios(); }
  fitBar(); updateChrome(); fitHero();
}
/* If the hero copy and the pillar strip together are taller than the screen, shrink both
   (zoom) until they fit. Runs on every resize, font load and tab change. */
function fitHero() {
  const hero = $(".hero"), copy = $(".hero-copy"), strip = $(".hero>.principles"), root = document.documentElement;
  if (!hero || !hero.offsetParent) return;
  root.style.setProperty("--hk", 1);
  if (root.classList.contains("portrait")) return;
  const natural = copy.getBoundingClientRect().height + strip.getBoundingClientRect().height;
  const s = +getComputedStyle(root).getPropertyValue("--s") || 1;          // stage scale (rects are in screen px)
  const room = hero.clientHeight - parseFloat(getComputedStyle(hero).paddingTop) - 12 - 16 - 10;
  const k = Math.min(1, Math.max(.55, room / (natural / s)));
  root.style.setProperty("--hk", k.toFixed(3));
}
document.fonts?.ready.then(fitHero);
addEventListener("resize", fitStage); addEventListener("pageshow", fitStage); fitStage();
new ResizeObserver(fitStage).observe(document.documentElement);   // in-app browsers can change size without a resize event

/* Keep --nav-h equal to the real top bar height (it wraps on small screens). */
function setNavH() {
  const root = document.documentElement, s = +getComputedStyle(root).getPropertyValue("--s") || 1;
  root.style.setProperty("--nav-h", ($("#topbar").getBoundingClientRect().height / s).toFixed(1) + "px");
}
function fitBar() {
  const bar = $("#topbar"), root = document.documentElement;
  root.style.setProperty("--bk", 1);
  root.style.setProperty("--bk", bar.scrollWidth > bar.clientWidth ? Math.max(.6, (bar.clientWidth - 6) / bar.scrollWidth).toFixed(3) : 1);
  setNavH();
}
document.fonts?.ready.then(fitBar);
new ResizeObserver(setNavH).observe($("#topbar")); fitBar();

/* ---------------- Start ---------------- */
route();
$("#coDialog").addEventListener("close", () => {
  tabTitle();
  if (!location.hash.startsWith("#co/")) return;
  if (history.state?.fromPage) history.back(); else history.replaceState(null, "", "#" + (current || "companies"));
});
// For anyone checking a draw in the browser console: TRI.pick(randomness, date, listSha256, listSize) gives the index
window.TRI = {sha256, data: LEDGER, pick: (rnd, date, usha, n) => Number(BigInt("0x" + sha256(`${rnd}|TRI|draw|${date}|${usha}`)) % BigInt(n))};

/* ---------------- A reload keeps the view ---------------- */
// Search, filters, the open pane, the portfolio, the discussion and a half-written comment, for as long as this browser tab is open.
(() => {
  let K; try { K = JSON.parse(sessionStorage.getItem("tri.view")) || {}; } catch { K = {}; }
  const keep = (k, v) => { K[k] = v; try { sessionStorage.setItem("tri.view", JSON.stringify(K)); } catch { /* private window: nothing is kept */ } };
  for (const id of ["search", "fStatus", "fPf", "fAgree", "thread", "cBody"]) {
    const el = $("#" + id), ev = /search|cBody/.test(id) ? "input" : "change";
    if (K[id]) { el.value = K[id]; if (el.value) el.dispatchEvent(new Event(ev, {bubbles: true})); else el.selectedIndex = 0; }
    el.addEventListener(ev, () => keep(id, el.value));
  }
  $("#cForm").addEventListener("submit", () => setTimeout(() => keep("cBody", $("#cBody").value), 4000));
  $$(".seg").forEach((g, i) => {
    if (K["seg" + i]) $(`[data-pane="${K["seg" + i]}"]`, g)?.click();
    g.addEventListener("click", e => { const b = e.target.closest("[data-pane]"); if (b) keep("seg" + i, b.dataset.pane); });
  });
  if (K.filter) $(`#filters [data-f="${K.filter}"]`)?.click();
  $("#filters").addEventListener("click", () => keep("filter", filter));
  if (K.pf) $(`.pf-switch [data-pf="${K.pf}"]`)?.click();
  ["click", "keyup"].forEach(ev => $(".pf-switch").addEventListener(ev, () => keep("pf", pfSel)));
})();

/* ---------------- View controls ---------------- */
const store = (k, v) => { try { v === undefined ? 0 : localStorage.setItem(k, v); return localStorage.getItem(k); } catch { return null; } };
function setBgOnly(on) {
  root.classList.toggle("bg-only", on); $("#viewBtn").setAttribute("aria-pressed", on);
  $("#viewBtn").setAttribute("aria-label", on ? "Show the panels again" : "Show the background only");
  $("#viewBtn").title = on ? "Show the panels again (V or Esc)" : "Background only (V)";
  updateChrome();
}
function setOpacity(v) { root.style.setProperty("--ui-a", (v / 100).toFixed(2)); $("#opRange").value = v; store("tri.opacity", v); }
$("#viewBtn").addEventListener("click", () => setBgOnly(!root.classList.contains("bg-only")));
$("#opRange").addEventListener("input", e => { if (root.classList.contains("bg-only")) setBgOnly(false); setOpacity(+e.target.value); });
// Background-only view is never restored on load, so the site never opens looking empty.
try { localStorage.removeItem("tri.bgOnly"); } catch {}
setOpacity(+(store("tri.opacity") || 100)); setBgOnly(false);
// In background-only view, a click or tap anywhere on the picture brings the panels back.
$("#stage").addEventListener("click", e => { if (root.classList.contains("bg-only") && !e.target.closest("#topbar, dialog")) { e.preventDefault(); e.stopPropagation(); setBgOnly(false); } }, true);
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
$$(".nav [role=tab], .nav button").forEach(b => b.addEventListener("click", () => { if (focused) toggleFocus(focused); if (root.classList.contains("bg-only")) setBgOnly(false); }));

/* ---------------- Live prices ---------------- */
async function loadLive() {
  if (location.protocol === "file:") return;
  let j = null;
  try { const r = await fetch("/api/live", {cache: "no-store"}); if (r.ok) j = await r.json(); } catch {}
  const ok = j && j.asOf && j.quotes && Object.keys(j.quotes).length;
  const had = LIVE;
  liveFails = ok ? 0 : liveFails + 1;
  if (ok || liveFails >= 3) LIVE = ok ? j : null;   // one missed answer keeps the last prices, with their own times
  asked = true;
  if (LIVE || had) renderPortfolios(); else liveLine();
}
// The line over the holdings. Every price shown is either a trade of the last minutes (live), the last trade, or the official close.
function liveLine() {
  const st = $("#liveState"); if (!st || !asked) return;
  const s = TRI_HOURS.session(), held = perf(pfSel).pos.filter(x => !x.exit);
  const n = held.filter(x => x.live).length, some = held.some(x => x.traded);
  const newest = Math.max(0, ...held.map(x => x.traded || 0)), shown = some ? "last live price or closing price" : "closing prices";
  const close = LEDGER.meta?.lastClose, atClose = some && !indexMoves() && close ? `values and returns at the ${shortDate(close)} close, newer prices beside it` : "";
  st.textContent = !s.open ? `Market closed${s.holiday ? ` for ${s.holiday}` : ""} until ${s.reopens} · ${atClose || shown}`
    : atClose ? `${upFirst(atClose)} · display only, never recorded`
    : n ? `Live prices, ${tradeTime(newest)}${n < held.length ? " · the rest show their last live price or closing price" : ""} · display only, never recorded`
    : !LIVE ? "Live prices unavailable · closing prices" : some ? "Last live price or closing price · display only, never recorded" : "Closing prices · no newer trade yet";
}
loadLive(); setInterval(loadLive, 5 * 60 * 1000);
// Every 15 minutes, reload if the built data changed (new entries and exits) or the day did; never while something is being
// read in a dialog or typed. With no version to compare, it reloads as before.
const dataVersion = async () => { try { const r = await fetch("data/site.js", {method: "HEAD", cache: "no-store"}); return r.ok ? r.headers.get("etag") || r.headers.get("last-modified") : null; } catch { return null; } };
const typing = () => [...$$("#cBody, .c-rform textarea")].some(x => x.value.trim());
let dataAtLoad = null; dataVersion().then(v => { dataAtLoad = v; });
setInterval(async () => {
  const quiet = () => !document.hidden && !document.querySelector("dialog[open]") && !focused && !typing();
  if (!quiet()) return;
  const v = await dataVersion();
  if ((!v || v !== dataAtLoad || iso(new Date()) !== iso(today)) && quiet()) location.reload();
}, 15 * 60 * 1000);
})();
