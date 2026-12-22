/* Every download is saved under a name that says what it is and the date and time of the version inside, with the right
   ending, e.g. TRI-record_2026-12-22_1427-UTC.html. The names come from the build (data/downloads.js, or the link itself).
   The download attribute alone isn't enough: "Save link as", some phones and Vercel's address without .html ignore or lose
   it. So the name also travels in the address (?as=...) and the server repeats it to the browser (vercel.json). */
(() => {
  "use strict";
  let names = window.TRI_DOWNLOADS || {}, loaded = Date.now();
  const web = /^https?:$/.test(location.protocol);
  const prepare = a => {
    const u = new URL(a.getAttribute("href"), location.href);
    if (u.origin !== location.origin && web) return;   // a monthly copy on GitHub: its own name is already dated
    if (!a.dataset.file) a.dataset.file = u.href.slice(new URL(".", location.href).href.length).replace(/[?#].*$/, "");
    const file = a.dataset.file, given = a.getAttribute("download"), name = names[file] || (/^TRI-/.test(given) ? given : "");
    if (!name) return;
    a.setAttribute("download", name);
    // On the live site a page's own address has no .html; asking for it directly avoids a redirect
    if (web) a.setAttribute("href", (location.protocol === "https:" ? file.replace(/\.html$/, "") : file) + "?as=" + encodeURIComponent(name));
  };
  const link = e => e.target.closest?.("a[download]");
  for (const t of ["pointerdown", "focusin", "contextmenu"]) document.addEventListener(t, e => { const a = link(e); if (a) prepare(a); }, true);
  document.addEventListener("click", async e => {
    const a = link(e); if (!a) return;
    // A page left open may be older than the files: ask for the current names first, so a name never says an older version
    if (web && Date.now() - loaded > 5 * 60000) {
      e.preventDefault(); loaded = Date.now();
      try { const t = await (await fetch("data/downloads.js", {cache: "no-store"})).text(); names = JSON.parse(t.slice(t.indexOf("{"), t.lastIndexOf("}") + 1)); } catch { /* keep the names this page has */ }
      prepare(a); a.click(); return;
    }
    prepare(a);
  }, true);
})();
