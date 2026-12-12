"""Company website reader (protocol 1e): trust, point-in-time, what is read, blinding."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "jobs"))
import irsite, research


class FakeFetch:
    def __init__(self, files):
        self.files, self.count = files, 0

    def get(self, url, check=True, limit=None):
        self.count += 1
        if url not in self.files:
            raise OSError("404")
        return self.files[url], url, {}

    def close(self):
        pass


class TestWebsite(unittest.TestCase):
    def test_dates_and_domains(self):
        self.assertEqual([d for _, d in irsite.dates_in("Filed March 4, 2024; 5 Jan 2022; 2023-12-01")], ["2024-03-04", "2022-01-05", "2023-12-01"])
        self.assertEqual(irsite.site_of("ir.example.com"), "example.com")
        self.assertEqual(irsite.site_of("www.example.co.uk"), "example.co.uk")
        named = irsite.domains_in("See www.example.com, https://www.sec.gov/ and www.sedarplus.ca and www.example.com/investors")
        self.assertEqual(named, {"example.com": 2})

    def test_kinds(self):
        c = lambda t, u="https://x.com/a.pdf": irsite.classify(dict(text=t, url=u))
        self.assertEqual(c("2025 Annual Information Form"), ("annual_information_form", 2025))
        self.assertEqual(c("Management Information Circular 2025"), ("circular", 2025))
        self.assertEqual(c("Q3 2025 MD&A"), ("quarterly", 2025))
        self.assertEqual(c("Annual Report 2024"), ("annual_report", 2024))
        self.assertEqual(c("Letter to Shareholders"), ("letter", None))
        self.assertEqual(c("Annual Report 2024 (published March 3, 2025)"), ("annual_report", 2024))

    def test_listing_date_is_the_one_next_to_the_link(self):
        links, _ = irsite.parse_links('<ul><li><span>March 22, 2024</span> <a href="/f/aif-2023.pdf">Annual Information Form 2023</a></li>'
                                      '<li><span>March 20, 2025</span> <a href="/f/aif-2024.pdf">Annual Information Form 2024</a></li></ul>', "https://x.com/ir/")
        self.assertEqual(irsite.listing_date(links[0]), "2024-03-22")

    def _gather(self, links, files, as_of="2025-06-30", site=True):
        old = (irsite.find_site, irsite.crawl, irsite.Fetcher, irsite.read_doc)
        try:
            irsite.find_site = lambda *a, **k: dict(domain="x.com", how="given to the SEC (EDGAR)", home="https://x.com/", start=["https://x.com/"]) if site else dict(domain=None, how="none")
            irsite.crawl = lambda s, f, log=print: ([dict(url="https://x.com/ir/")], links)
            irsite.Fetcher = lambda log=print: FakeFetch(files)
            irsite.read_doc = lambda raw, url: (("[p. 1]\n" + raw.decode()), 1, {"ModDate": raw.decode()[:10]} if raw[:2] == b"20" else {})
            irsite.KEEP.clear()
            return irsite.gather("1", {"name": "X Corp"}, as_of, "", ["gap"], log=lambda *a: None)
        finally:
            irsite.find_site, irsite.crawl, irsite.Fetcher, irsite.read_doc = old

    def test_point_in_time(self):
        body = lambda d: (d + " " + "Risk factors and our business. " * 200).encode()
        links = [dict(url="https://cdn.x/aif24.pdf", text="Annual Information Form 2024", context="March 20, 2025", found_on="https://x.com/ir/"),
                 dict(url="https://cdn.x/aif25.pdf", text="Annual Information Form 2025", context="March 19, 2026", found_on="https://x.com/ir/"),
                 dict(url="https://cdn.x/circ.pdf", text="Management Information Circular 2025", context="", found_on="https://x.com/ir/"),
                 dict(url="https://cdn.x/letter.pdf", text="Letter to Shareholders 2024", context="April 1, 2025", found_on="https://x.com/ir/"),
                 dict(url="https://cdn.x/ar.pdf", text="Annual Report 2024", context="March 1, 2025", found_on="https://x.com/ir/")]
        files = {"https://cdn.x/aif24.pdf": body("intro"), "https://cdn.x/aif25.pdf": body("intro"),
                 "https://cdn.x/circ.pdf": body("nodate"), "https://cdn.x/letter.pdf": body("intro"),
                 "https://cdn.x/ar.pdf": body("2025-08-01")}   # the file says it changed after the judging date
        r = self._gather(links, files)
        used = {d["title"]: d for d in r["documents"]}
        self.assertEqual(sorted(used), ["Annual Information Form 2024", "Letter to Shareholders 2024"])
        why = {n["title"]: n["why"] for n in r["not_used"]}
        self.assertIn("published after", why["Annual Information Form 2025"])
        self.assertIn("no published date", why["Management Information Circular 2025"])
        self.assertIn("dated after", why["Annual Report 2024"])
        d = used["Annual Information Form 2024"]
        self.assertEqual((d["published"], d["source"], d["id"][0]), ("2025-03-20", irsite.SOURCE, "W"))
        self.assertEqual(len(d["sha256"]), 64)
        self.assertIn(d["sha256"], irsite.KEEP)

    def test_a_period_end_is_not_a_published_date(self):
        self.assertIsNone(irsite.listing_date(dict(text="Annual Report for the year ended December 31, 2024", context="")))
        self.assertEqual(irsite.listing_date(dict(text="Annual Report 2024", context="Published March 3, 2025 for the year ended December 31, 2024")), "2025-03-03")
        body = ("Our business and its risks. " * 200).encode()
        # an HTML report (no file dates) whose only date is the period it covers: not used before it can be shown to exist
        links = [dict(url="https://x.com/ar24.htm", text="Annual Report for the year ended December 31, 2024", context="", found_on="https://x.com/ir/")]
        r = self._gather(links, {"https://x.com/ar24.htm": body}, as_of="2025-01-15")
        self.assertEqual(r["documents"], [])
        self.assertIn("after the period it covers", r["not_used"][0]["why"])
        # a listing date that falls inside the fiscal year proves nothing either
        links = [dict(url="https://x.com/l24.pdf", text="2024 Letter to Shareholders", context="December 1, 2024", found_on="https://x.com/ir/")]
        r = self._gather(links, {"https://x.com/l24.pdf": body}, as_of="2025-01-15")
        self.assertEqual(r["documents"], [])
        # a circular dated in its meeting year reports on the year before, so its date does prove it
        links = [dict(url="https://x.com/c.pdf", text="2025 Management Information Circular", context="April 1, 2025", found_on="https://x.com/ir/")]
        r = self._gather(links, {"https://x.com/c.pdf": body}, as_of="2025-06-30")
        self.assertEqual([d["published"] for d in r["documents"]], ["2025-04-01"])

    def test_a_domain_only_the_filing_names_must_name_the_company(self):
        text = "Auditor www.kpmg.com. Visit www.examplegold.com or www.examplegold.com/investors"
        home = {"https://www.examplegold.com/": b"<html><title>Welcome</title><body>Precious things</body></html>"}
        r = irsite.find_site("Example Gold Corp", {}, text, FakeFetch(home), log=lambda *a: None)
        self.assertIsNone(r["domain"])
        home = {"https://www.examplegold.com/": b"<html><title>Example Gold</title><body>Example Gold Corp</body></html>"}
        r = irsite.find_site("Example Gold Corp", {}, text, FakeFetch(home), log=lambda *a: None)
        self.assertEqual(r["domain"], "examplegold.com"); self.assertIn("home page names the company", r["how"])
        # a domain the company gives the SEC needs no such check
        r = irsite.find_site("Example Gold Corp", {"website": "www.egold.com"}, "", FakeFetch({"https://www.egold.com/": b"<html></html>"}), log=lambda *a: None)
        self.assertEqual((r["domain"], r["how"]), ("egold.com", "given to the SEC (EDGAR)"))

    def test_no_trusted_site_reads_nothing(self):
        r = self._gather([], {}, site=False)
        self.assertEqual((r["site"], r["documents"]), (None, []))

    def test_blinding_keeps_ids_and_drops_names_addresses_and_prices(self):
        pack = dict(company=dict(name="Example Gold Corp", ticker="EXG", tickers=["EXG"]), price=10.0, test7={},
                    documents=dict(company_website=dict(source=irsite.SOURCE, site="examplegold.com", home="https://www.examplegold.com/",
                                                        documents=[dict(id="W1", type="annual_report", year=2024, published="2025-03-01", pages=90,
                                                                        title="Example Gold 2024 Annual Report", url="https://cdn/x.pdf", sha256="ab")],
                                                        sections=dict(letter=[dict(doc="W1", type="annual_report", year=2024,
                                                                                   text="[p. 3]\nDear shareholders, Example Gold had a fine year.\nOur share price rose 40%.\nSee www.examplegold.com.")]))))
        b = research.blind(pack)["documents"]["company_website"]
        self.assertEqual(b["documents"], [dict(id="W1", type="annual_report", year=2024, published="2025-03-01", pages=90)])
        t = b["sections"]["letter"][0]["text"]
        self.assertNotIn("Example Gold", t); self.assertNotIn("share price", t); self.assertNotIn("examplegold", t)
        self.assertIn("[p. 3]", t)
        self.assertNotIn("site", b); self.assertNotIn("home", b)


if __name__ == "__main__":
    unittest.main()
