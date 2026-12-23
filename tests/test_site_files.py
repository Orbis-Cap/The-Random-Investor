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


def test_story_sheet_scrolls_on_phones():
    """On phones every scroller inside a tab grows to its content, except the story sheet: it lies over the home page and scrolls by itself."""
    css = (SITE / "css" / "site.css").read_text(encoding="utf-8")
    assert ".portrait .panel .scroller:not(.table-wrap,.sheet-body)" in css


def test_no_page_offers_the_update_feed():
    """The site offers no "follow updates" link; the feed file itself is still built."""
    for f in [*SITE.glob("*.html"), SITE / "js/app.js", SITE.parent / "tools/company_pages.py"]:
        text = f.read_text(encoding="utf-8")
        assert "feed.xml" not in text and "follow updates" not in text.lower(), f.name
