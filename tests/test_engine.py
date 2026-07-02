"""Crawl engine: extraction completeness, crawl bounds, exporters. No network."""
import json

import pytest

from scraper.engine import (
    DeepScraper,
    EXPORTERS,
    build_zip,
    export_html,
    export_json,
    export_markdown,
    export_text,
    extract_page,
)

FIXTURE_HTML = """
<html>
<head>
  <title>Widget Shop — Home</title>
  <meta name="description" content="The best widgets on the internet.">
  <meta property="og:title" content="Widget Shop">
  <script type="application/ld+json">{"@type": "Organization", "name": "Widget Shop"}</script>
  <style>body { color: red; }</style>
</head>
<body>
  <h1>Welcome to Widget Shop</h1>
  <h2>Featured widgets</h2>
  <p>We sell widgets of every kind.</p>
  <a href="/catalog">Catalog</a>
  <a href="/about#team">About us</a>
  <a href="https://other-site.example/partner">Partner</a>
  <a href="mailto:hi@widgets.example">Email</a>
  <img src="/img/widget.png" alt="A widget">
  <table>
    <tr><th>Name</th><th>Price</th></tr>
    <tr><td>Basic</td><td>$5</td></tr>
  </table>
  <script>console.log("noise")</script>
</body>
</html>
"""


@pytest.fixture
def page():
    return extract_page(FIXTURE_HTML, "https://widgets.example/")


def test_extracts_every_corner(page):
    assert page.title == "Widget Shop — Home"
    assert page.description == "The best widgets on the internet."
    assert page.meta["og:title"] == "Widget Shop"
    assert {"level": 1, "text": "Welcome to Widget Shop"} in page.headings
    assert {"level": 2, "text": "Featured widgets"} in page.headings
    assert page.structured_data == [{"@type": "Organization", "name": "Widget Shop"}]
    assert page.tables == [[["Name", "Price"], ["Basic", "$5"]]]
    assert page.images == [{"src": "https://widgets.example/img/widget.png", "alt": "A widget"}]


def test_links_are_absolute_deduped_and_http_only(page):
    hrefs = [l["href"] for l in page.links]
    assert "https://widgets.example/catalog" in hrefs
    assert "https://widgets.example/about" in hrefs  # fragment stripped
    assert "https://other-site.example/partner" in hrefs
    assert not any(h.startswith("mailto:") for h in hrefs)


def test_text_and_markdown_exclude_noise(page):
    assert "We sell widgets of every kind." in page.text
    assert "console.log" not in page.text
    assert "color: red" not in page.text
    assert "Welcome to Widget Shop" in page.markdown


def test_exporters_produce_all_formats(page):
    pages = [page]

    data = json.loads(export_json(pages))
    assert data["page_count"] == 1
    assert data["pages"][0]["title"] == "Widget Shop — Home"

    text = export_text(pages)
    assert "Widget Shop — Home" in text and "We sell widgets" in text

    md = export_markdown(pages)
    assert md.startswith("# Widget Shop — Home")
    assert "Source: <https://widgets.example/>" in md
    assert "[Catalog](https://widgets.example/catalog)" in md

    html = export_html(pages)
    assert "<h1>Widget Shop — Home</h1>" in html
    assert 'href="https://widgets.example/catalog"' in html


def test_zip_bundles_every_format(page):
    import io
    import zipfile

    artifacts = {fmt: exporter([page]) for fmt, exporter in EXPORTERS.items()}
    blob = build_zip(artifacts)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = set(zf.namelist())
    assert names == {"scrapify-export.txt", "scrapify-export.md",
                     "scrapify-export.json", "scrapify-export.html"}


class FakeSite:
    """In-memory site served straight into DeepScraper.fetch."""

    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.fetched: list[str] = []

    async def fetch(self, url: str) -> str:
        self.fetched.append(url)
        if url not in self.pages:
            raise RuntimeError(f"404: {url}")
        return self.pages[url]


def _site():
    return FakeSite({
        "https://widgets.example/": (
            '<html><head><title>Home</title></head><body>'
            '<a href="/a">A</a><a href="/b">B</a>'
            '<a href="https://elsewhere.example/x">offsite</a></body></html>'
        ),
        "https://widgets.example/a": (
            '<html><head><title>A</title></head><body><a href="/c">C</a></body></html>'
        ),
        "https://widgets.example/b": '<html><head><title>B</title></head><body>leaf</body></html>',
        "https://widgets.example/c": '<html><head><title>C</title></head><body>deep leaf</body></html>',
    })


async def test_crawl_follows_same_origin_links_to_depth():
    site = _site()
    scraper = DeepScraper.__new__(DeepScraper)
    scraper.fetch = site.fetch

    pages = await scraper.crawl("https://widgets.example/", max_depth=2, max_pages=25)
    titles = [p.title for p in pages]
    assert titles == ["Home", "A", "B", "C"]
    # Off-origin link is never fetched
    assert all("elsewhere.example" not in u for u in site.fetched)


async def test_crawl_respects_page_budget():
    site = _site()
    scraper = DeepScraper.__new__(DeepScraper)
    scraper.fetch = site.fetch

    pages = await scraper.crawl("https://widgets.example/", max_depth=5, max_pages=2)
    assert len(pages) == 2


async def test_crawl_reports_progress():
    site = _site()
    scraper = DeepScraper.__new__(DeepScraper)
    scraper.fetch = site.fetch
    seen = []

    async def on_progress(count):
        seen.append(count)

    await scraper.crawl("https://widgets.example/", max_depth=1, max_pages=25,
                        on_progress=on_progress)
    assert seen == [1, 2, 3]
