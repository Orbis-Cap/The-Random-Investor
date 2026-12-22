"""Files the pages point to exist: each picture in both sizes, the phone icon, and every address in the page list for search engines."""
import pathlib
import re

SITE = pathlib.Path(__file__).resolve().parent.parent / "site"


def test_pictures_exist_in_both_sizes():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    names = re.findall(r'src(?:set)?="(img/[^"?]+)', html)
    assert len([n for n in names if n.endswith("-m.webp")]) == 5
    for n in names + ["img/hero.webp", "img/hero-m.webp", "img/icon-180.png"]:
        assert (SITE / n).is_file(), n


def test_page_list_for_search_engines():
    assert "sitemap.xml" in (SITE / "robots.txt").read_text()
    pages = re.findall(r"<loc>https://[^/]+/([^<]*)</loc>", (SITE / "sitemap.xml").read_text())
    assert "" in pages
    for p in pages:
        assert (SITE / f"{p or 'index'}.html").is_file(), p
