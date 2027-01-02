/* One entry of the record in plain words: a name for every field and a readable value, never raw code.
   Used by ledger.html, and written into the one-page record by tools/record_html.py, so it stands on its own. */
window.TRI_ENTRY = (() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const LABEL = {done_by: "The AI behind each part", part: "Part", by: "AI model", research_state: "Number of the kept research", seq: "Entry number", v: "Format version", prev: "Previous entry's fingerprint", hash: "This entry's fingerprint", id: "Company number", cik: "SEC company number",
    file_sha256: "File's fingerprint", sha256: "Fingerprint", record_sha256: "Fingerprint of the one-page record", protocol_sha256: "Research rules' fingerprint", calibration_sha256: "Practice cases' fingerprint", universe_sha256: "Stock list's fingerprint",
    requested_at: "Asked for", request_on_record_at: "Request on the record", round_published_at: "Random number published", decided_at: "Decided", fetched_at: "List fetched", created: "Last refreshed by the exchange",
    round: "Random number's round", randomness: "The public random number", chain: "Which public random source", public_key: "The source's public key", signature: "The source's signature", signature_checked: "Signature checked",
    digest: "Result of the sum", index: "Place in the list, counting from zero", n: "Stocks in the list", method: "How it was picked", seed: "What the random choice started from", timing: "Timing",
    accepts_ai: "Took every AI call unchanged", tests_overridden: "Tests I changed", test_notes: "My notes on the tests", drafted_with_ai: "Drafted with AI help", model: "AI model", calibrated: "Confirmed by the monthly AI check", protocol: "Version of the research rules",
    disagreements: "Tests the answers split on", votes: "Each answer", one_liner: "In one line", test7: "Test 7, the price", tests: "The seven tests", rerun_reason: "Why it was run again", supersedes: "The verdict it replaces", prompt_edits: "Changed instructions",
    review: "The second AI's check", reviewer: "Checked by", reviewers: "Checked by", rounds: "Rounds of questions", objections: "Questions raised", disputed: "Still disputed", changed: "Changed after questions", outcome: "Outcome", overall_before: "Verdict before the check",
    market_cap: "Company's market value", ex_date: "Ex-dividend or split date", ratio: "New shares for each old share", amount: "Amount per share", topup_max: "Most that could be added", margin_of_safety: "Margin of safety", rule: "Reason", counts_from: "Counts from",
    target_seq: "About entry", universe_seq: "Stock list (entry number)", request_seq: "Request (entry number)", universe_count: "Stocks in the list", universe_source: "Where the list came from", count: "Number of stocks", redraw: "Drawn before", test_fixture: "Made-up test entry",
    replaces: "Right figures", cancels: "Never happened", adds: "Adds a late", cash_per_share: "Cash per share", new_price: "Buyer's closing price", cost_share: "Share of the cost that moves", head: "Last fingerprint of the year", kept_as: "Kept as", bytes: "Size in bytes",
    cross_check: "Compared with a second list", against: "Compared with", in_both: "In both lists", only_in_list: "Only in this list", only_in_other: "Only in the other list", filter_version: "Version of the list rules", live: "Fetched live",
    params: "The money rules", stake: "Each position", commission: "Commission", taxes: "Taxes", taf_per_share: "FINRA fee per share sold", taf_max: "Most the FINRA fee can be", taf_note: "About the FINRA fee", sec_fee_per_million: "SEC fee per $1 million sold", sec_fee_note: "About the SEC fee",
    spread_tiers: "Trading cost by company size", half_spread: "Cost of a trade", benchmark_half_spread: "Cost of an index trade", min_cap: "From a market value of", label: "Company size", cash_rate: "Interest on Cash", wc_topup: "Adding to a Warren–Charlie holding", random_review: "Random yearly review", entry_funding: "How a purchase is paid", entry_funding_note: "About paying for a purchase", rules_version: "Version of the money rules",
    diluted_shares: "Shares, all dilution counted", base_owner_earnings: "Yearly owner earnings", conservative_value_per_share: "Careful value per share", discount_rate: "Discount rate", growth_used: "Growth used", growth_company: "The company's growth", growth_peer_median: "Competitors' middle growth", growth_note: "About growth", price_at_or_below_value: "Price at or below that value",
    multiple_at_or_below_peer_p25: "Cheaper than three in four competitors", multiple_comparison_basis: "What the price is compared by", peer_multiple_p25: "Price multiple of the cheapest quarter of competitors", peer_multiples_n: "Competitors compared", own_history_multiples_n: "Past years compared", price_multiple: "Price multiple", missing: "Not available",
    understand: "Understandability", moat: "Durable advantage", economics: "Business economics", management: "Management", balance: "Balance sheet", predict: "Predictability", valuation: "Valuation"};
  const WORD = {pass: "Pass", fail: "Fail", hold: "Hold", sell: "Sell", exit: "Sold", random: "Random Portfolio", wc: "Warren–Charlie Portfolio", entry: "First purchase", topup: "Added to a holding", redraw: "Drawn again", owner: "Asked for by the owner", weekly: "Weekly draw", annual: "Yearly", event: "After news", quarterly: "Quarterly",
    drand: "drand, a public random number", secrets: "This computer's own random number", "test-fixture": "Made up for a test entry", cash_first: "From Cash first", review: "Review", agreed: "Agreed", disputed: "Still disputed", cash_takeover: "Cash takeover", stock_merger: "Stock merger", spinoff: "Spin-off", delisting: "Delisting", bankruptcy: "Bankruptcy",
    X1: "The original reasoning was wrong", X2: "The moat or the business economics wore away", X3: "Management could no longer be trusted", X4: "The balance sheet put survival in doubt", RW1: "The yearly random draw said Sell", RW2: "The company was bought out for cash", RW3: "It merged into another company", RW4: "It was delisted or went bankrupt"};
  const WORDED = new Set(["result", "decision", "portfolio", "kind", "rule", "action", "method", "outcome", "votes", "overall_before", "entry_funding", "adds"]), MONEY = new Set(["price", "amount", "stake", "market_cap", "min_cap", "new_price", "cash_per_share", "topup_max", "conservative_value_per_share", "base_owner_earnings", "taf_max", "sec_fee_per_million", "taf_per_share", "commission", "taxes"]),
    SHARE = new Set(["half_spread", "benchmark_half_spread", "margin_of_safety", "discount_rate", "growth_used", "growth_company", "growth_peer_median", "cost_share"]), COUNT = new Set(["diluted_shares", "count", "universe_count", "n", "index", "bytes", "in_both", "only_in_list", "only_in_other"]);
  const label = k => LABEL[k] || (/\./.test(k) ? k : (k.charAt(0).toUpperCase() + k.slice(1)).replace(/_/g, " "));
  const day = s => new Date(String(s).slice(0, 10) + "T12:00:00Z").toLocaleDateString("en-US", {day: "numeric", month: "short", year: "numeric", timeZone: "UTC"});
  const DAY = /^\d{4}-\d\d-\d\d$/, TIME = /^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?/;
  // openrouter:nvidia/nemotron-3-ultra-550b-a55b:free -> Nemotron 3 Ultra
  const model = m => String(m).startsWith("own:") ? String(m).slice(4) : String(m).replace(/^[a-z]+:/, "").replace(/:free$/, "").split("/").pop().split("-").filter(w => !/^(a?\d+(\.\d+)?[bm]|reasoning|instruct|it|preview|latest|exp|\d{3,})$/i.test(w))
    .map(w => /^(glm|gpt|lfm|oss)$/i.test(w) ? w.toUpperCase() : /^\d/.test(w) ? w : w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
  // A date inside a sentence, in the same style as the rest; file names and lines that are scrambled stay as they are
  const dates = s => String(s ?? "").replace(/(^|[\s(])(\d{4}-\d\d-\d\d)(?![-\/\w]|\.\w)/g, (_, a, d) => a + day(d));
  // Rounded for reading: cents, whole dollars from $10,000, four decimals under a dollar. The stored line keeps every digit.
  const money = (v, k) => (v < 0 ? "−$" : "$") + Math.abs(v).toLocaleString("en-US", Math.abs(v) >= 1e4 ? {maximumFractionDigits: 0} : {minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: k === "taf_per_share" ? 6 : Math.abs(v) < 1 ? 4 : 2});
  const share = (v, k) => +(v * 100).toFixed(/spread/.test(k) ? 4 : k === "discount_rate" ? 2 : 1) + "%";
  const RULE = /^Pass if price <= (conservative )?value per share AND price multiple <= peer 25th percentile/;
  const plain = s => String(s).replace(RULE, "Passes if the price is no higher than the careful value per share, and the price multiple is no higher than that of the cheapest quarter of competitors")
    .replace(/ ?<= ?/g, " at or below ").replace(/ ?>= ?/g, " at or above ").replace(/^judgement: /, "").replace(/ \(section 1c?\)/g, "").replace(/\bpeers\b/g, "competitors").replace(/\bpeer median( growth)?/g, "competitors’ middle growth");
  function word(k, v) {
    if (k === "random_review" && /SHA-256/.test(v)) return "Once a year from each holding's first purchase, a public random number decides: odd means Sell, even means Hold";
    if (v === null || v === undefined || v === "") return "Not available";
    if (typeof v === "boolean") return v ? "Yes" : "No";
    if (/^(model|reviewers?|by)$/.test(k)) return [...new Set(String(v).split(",").map(model))].join(", ");
    if (typeof v === "number") return MONEY.has(k) ? money(v, k) : SHARE.has(k) ? share(v, k) : COUNT.has(k) ? v.toLocaleString("en-US") : String(v);
    if (k === "multiple_comparison_basis" && v === "peer") return "Competitors’ price multiples";
    if (v === "pass" || v === "fail") return WORD[v];
    if (WORDED.has(k)) return WORD[v] || plain(v);
    if (/^(growth_note|multiple_comparison_basis|missing)$/.test(k) || (k === "reason" && /^fewer than \d/.test(v))) return dates(plain(v));
    if (DAY.test(v)) return day(v);
    if (TIME.test(v)) return `${day(v)}, ${v.slice(11, 16)} UTC`;
    if (k === "sec_fee_note") return dates(String(v).replace(/; update with a config_change.*/, ""));
    return LABEL[v] && /^(disputed|changed|disagreements|tests_overridden)$/.test(k) ? LABEL[v] : dates(v);
  }
  function value(k, v) {
    if (Array.isArray(v)) return !v.length ? "None" : v.some(x => x && typeof x === "object") ? `<ol>${v.map(x => `<li>${value(k, x)}</li>`).join("")}</ol>` : v.map(x => esc(word(k, x))).join(", ");
    if (v && typeof v === "object") return Object.keys(v).length ? `<dl class="sub">${Object.entries(v).map(([n, x]) => `<div><dt>${esc(n === "rule" && /^(Pass if|fewer than)/.test(x) ? "How it was judged" : label(n))}</dt><dd>${value(n, x)}</dd></div>`).join("")}</dl>` : "None";
    return esc(word(k, v));
  }
  const TAIL = ["seq", "v", "prev", "hash"];
  const rows = e => ["date", ...Object.keys(e).filter(k => k !== "type" && k !== "date" && !TAIL.includes(k)).sort(), ...TAIL].filter(k => k in e).map(k => `<tr><td>${esc(label(k))}</td><td>${value(k, e[k])}</td></tr>`).join("");
  return {rows, day, dates, label, model, money};
})();
