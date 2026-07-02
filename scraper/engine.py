"""Deep-crawl engine: pooled browser fetching, bounded same-origin crawling,
full per-page extraction, and multi-format exporters.

This is the v2 path. The v1 UnifiedScraper (LLM field extraction for a single
page) lives untouched in agent.py.
"""
import asyncio
import html as html_escape
import io
import json
import logging
import os
import zipfile
from dataclasses import asdict, dataclass, field
from typing import Awaitable, Callable
from urllib.parse import urldefrag, urljoin, urlparse

import html2text
import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("scrapify.engine")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

EXPORT_FORMATS = ("text", "markdown", "json", "html")


@dataclass
class PageData:
    """Everything worth keeping from one crawled page."""
    url: str
    title: str = ""
    description: str = ""
    meta: dict = field(default_factory=dict)        # og:/twitter:/name meta tags
    headings: list = field(default_factory=list)    # [{"level": 1, "text": ...}]
    links: list = field(default_factory=list)       # [{"href": ..., "text": ...}]
    images: list = field(default_factory=list)      # [{"src": ..., "alt": ...}]
    tables: list = field(default_factory=list)      # [[["cell", ...], ...], ...]
    structured_data: list = field(default_factory=list)  # JSON-LD blocks
    text: str = ""
    markdown: str = ""


class BrowserPool:
    """One shared Chromium, N concurrent contexts — instead of a full browser
    launch per request."""

    def __init__(self, max_contexts: int = 4):
        self._semaphore = asyncio.Semaphore(max_contexts)
        self._lock = asyncio.Lock()
        self._playwright = None
        self._browser = None

    async def _ensure_browser(self):
        async with self._lock:
            if self._browser is None or not self._browser.is_connected():
                from playwright.async_api import async_playwright
                self._playwright = await async_playwright().start()
                # SCRAPIFY_CHROMIUM_PATH points at a system/pre-installed
                # Chromium when Playwright's own download isn't present
                executable = os.getenv("SCRAPIFY_CHROMIUM_PATH")
                self._browser = await self._playwright.chromium.launch(
                    headless=True, executable_path=executable or None
                )
        return self._browser

    async def fetch(self, url: str) -> str:
        browser = await self._ensure_browser()
        async with self._semaphore:
            context = await browser.new_context(user_agent=USER_AGENT)
            try:
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(1500)
                return await page.content()
            finally:
                await context.close()

    async def close(self):
        async with self._lock:
            if self._browser is not None:
                await self._browser.close()
                self._browser = None
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None


def _normalize(base_url: str, href: str) -> str | None:
    """Absolute URL with fragment stripped; None if not crawlable http(s)."""
    absolute, _ = urldefrag(urljoin(base_url, href))
    if urlparse(absolute).scheme not in ("http", "https"):
        return None
    return absolute


def extract_page(page_html: str, url: str) -> PageData:
    """Pull every corner of a page: metadata, outline, links, images, tables,
    JSON-LD, readable text, and Markdown. Pure CPU — run off the event loop."""
    soup = BeautifulSoup(page_html, "html.parser")
    page = PageData(url=url)

    if soup.title and soup.title.string:
        page.title = soup.title.string.strip()

    for tag in soup.find_all("meta"):
        key = tag.get("property") or tag.get("name")
        content = tag.get("content")
        if key and content:
            page.meta[key] = content
    page.description = page.meta.get("description") or page.meta.get("og:description") or ""

    for level in range(1, 7):
        for h in soup.find_all(f"h{level}"):
            text = h.get_text(" ", strip=True)
            if text:
                page.headings.append({"level": level, "text": text})

    seen_links = set()
    for a in soup.find_all("a", href=True):
        href = _normalize(url, a["href"])
        if href and href not in seen_links:
            seen_links.add(href)
            page.links.append({"href": href, "text": a.get_text(" ", strip=True)})

    for img in soup.find_all("img", src=True):
        src = _normalize(url, img["src"])
        if src:
            page.images.append({"src": src, "alt": img.get("alt", "")})

    for table in soup.find_all("table"):
        rows = []
        for tr in table.find_all("tr"):
            cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if cells:
                rows.append(cells)
        if rows:
            page.tables.append(rows)

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            page.structured_data.append(json.loads(script.string or ""))
        except (json.JSONDecodeError, TypeError):
            continue

    # Clean copy for text/markdown: drop non-content elements
    for element in soup(["script", "style", "iframe", "noscript", "svg", "path"]):
        element.decompose()
    page.text = soup.get_text("\n", strip=True)

    converter = html2text.HTML2Text()
    converter.ignore_images = False
    converter.ignore_tables = False
    converter.body_width = 0
    page.markdown = converter.handle(str(soup))

    return page


class DeepScraper:
    """Bounded same-origin BFS crawl, extracting everything from every page."""

    def __init__(self, pool: BrowserPool | None = None):
        self.pool = pool or BrowserPool()

    async def fetch(self, url: str) -> str:
        """Static-first fetch with pooled-browser fallback for JS pages."""
        body = None
        try:
            async with httpx.AsyncClient(follow_redirects=True) as client:
                response = await client.get(url, timeout=15.0, headers={"User-Agent": USER_AGENT})
                response.raise_for_status()
                body = response.text
            if len(body) >= 500 and "You need to enable JavaScript" not in body and 'id="root"' not in body:
                return body
            logger.info("JS-rendered page suspected for %s, using browser pool", url)
        except Exception as e:
            logger.warning("Static fetch failed for %s (%s), using browser pool", url, e)
        try:
            return await self.pool.fetch(url)
        except Exception:
            if body is not None:
                # Browser unavailable/failed but we do have static HTML — use it
                logger.warning("Browser fetch failed for %s, keeping static HTML", url)
                return body
            raise

    async def crawl(
        self,
        url: str,
        max_depth: int = 2,
        max_pages: int = 25,
        on_progress: Callable[[int], Awaitable[None]] | None = None,
    ) -> list[PageData]:
        origin = urlparse(url).netloc
        start = _normalize(url, "")
        queue: list[tuple[str, int]] = [(start, 0)]
        visited: set[str] = {start}
        pages: list[PageData] = []

        while queue and len(pages) < max_pages:
            current, depth = queue.pop(0)
            try:
                page_html = await self.fetch(current)
            except Exception as e:
                logger.warning("Skipping %s: %s", current, e)
                continue

            page = await asyncio.to_thread(extract_page, page_html, current)
            pages.append(page)
            if on_progress:
                await on_progress(len(pages))

            if depth < max_depth:
                for link in page.links:
                    href = link["href"]
                    if urlparse(href).netloc == origin and href not in visited:
                        visited.add(href)
                        queue.append((href, depth + 1))

        if not pages:
            raise RuntimeError(f"Could not fetch any page starting from {url}")
        return pages


# --- exporters ---

def export_json(pages: list[PageData]) -> str:
    return json.dumps({"page_count": len(pages), "pages": [asdict(p) for p in pages]},
                      indent=2, ensure_ascii=False)


def export_text(pages: list[PageData]) -> str:
    blocks = []
    for p in pages:
        header = f"{p.title or p.url}\n{p.url}"
        blocks.append(f"{header}\n{'=' * 72}\n\n{p.text}")
    return "\n\n\n".join(blocks) + "\n"


def export_markdown(pages: list[PageData]) -> str:
    blocks = []
    for p in pages:
        lines = [f"# {p.title or p.url}", "", f"> Source: <{p.url}>", ""]
        if p.description:
            lines += [f"*{p.description}*", ""]
        lines.append(p.markdown.strip())
        if p.links:
            lines += ["", "## Links found on this page", ""]
            lines += [f"- [{l['text'] or l['href']}]({l['href']})" for l in p.links]
        blocks.append("\n".join(lines))
    return "\n\n---\n\n".join(blocks) + "\n"


def export_html(pages: list[PageData]) -> str:
    esc = html_escape.escape
    sections = []
    for p in pages:
        parts = [f"<section><h1>{esc(p.title or p.url)}</h1>",
                 f'<p><a href="{esc(p.url)}">{esc(p.url)}</a></p>']
        if p.description:
            parts.append(f"<p><em>{esc(p.description)}</em></p>")
        for h in p.headings:
            parts.append(f"<h{h['level'] + 1}>{esc(h['text'])}</h{h['level'] + 1}>"
                         if h["level"] < 6 else f"<h6>{esc(h['text'])}</h6>")
        parts.append(f"<pre>{esc(p.text)}</pre>")
        if p.links:
            items = "".join(f'<li><a href="{esc(l["href"])}">{esc(l["text"] or l["href"])}</a></li>'
                            for l in p.links)
            parts.append(f"<h2>Links</h2><ul>{items}</ul>")
        parts.append("</section>")
        sections.append("".join(parts))
    body = "<hr>".join(sections)
    return (f"<!doctype html><html><head><meta charset=\"utf-8\">"
            f"<title>Scrapify export ({len(pages)} pages)</title></head>"
            f"<body>{body}</body></html>")


EXPORTERS = {
    "json": export_json,
    "text": export_text,
    "markdown": export_markdown,
    "html": export_html,
}


def build_zip(artifacts: dict[str, str]) -> bytes:
    """Bundle format -> content into a single zip download."""
    extensions = {"text": "txt", "markdown": "md", "json": "json", "html": "html"}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for fmt, content in artifacts.items():
            zf.writestr(f"scrapify-export.{extensions.get(fmt, fmt)}", content)
    return buffer.getvalue()
