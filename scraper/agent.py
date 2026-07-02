import asyncio
import logging
import os
from typing import Type, TypeVar, Optional, List
import httpx
from bs4 import BeautifulSoup
import html2text
from pydantic import BaseModel
from openai import AsyncOpenAI
import instructor
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("scrapify.agent")

T = TypeVar('T', bound=BaseModel)

# The fallback free models on Groq (mixtral-8x7b-32768 and gemma2-9b-it were
# decommissioned by Groq and always failed, so they are gone from the chain)
FALLBACK_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "openai/gpt-oss-20b",
]

class ScraperException(Exception):
    pass

class UnifiedScraper:
    def __init__(self, api_key: Optional[str] = None):
        """Initialize the unified scraper agent. Uses OPENROUTER_API_KEY from env if not provided."""
        self.api_key = api_key or os.getenv("GROQ_API_KEY")
        if not self.api_key:
            raise ValueError("GROQ_API_KEY is required. Pass it or set it in .env")
        
        # We use standard OpenAI client pointed to Groq
        self.client = instructor.from_openai(
            AsyncOpenAI(
                base_url="https://api.groq.com/openai/v1",
                api_key=self.api_key,
            ),
            mode=instructor.Mode.JSON  # JSON mode is most reliable for generic/free OpenRouter models
        )
        
        # Setup Markdown converter for minification
        self.md_converter = html2text.HTML2Text()
        self.md_converter.ignore_links = False
        self.md_converter.ignore_images = True
        self.md_converter.ignore_tables = False

    async def _fetch_static(self, url: str, timeout: float = 10.0) -> str:
        """Fast fetching for simple pages."""
        async with httpx.AsyncClient(follow_redirects=True) as client:
            # Send standard browser headers to bypass basic blocks
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            }
            response = await client.get(url, timeout=timeout, headers=headers)
            response.raise_for_status()
            return response.text

    async def _fetch_dynamic(self, url: str) -> str:
        """Heavier fetching using headless Playwright for JS-rendered pages."""
        from playwright.async_api import async_playwright
        
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True, executable_path=os.getenv("SCRAPIFY_CHROMIUM_PATH") or None
            )
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            page = await context.new_page()
            
            # domcontentloaded + short settle: "networkidle" hangs forever on
            # pages with long-polling/analytics traffic
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(1500)
            content = await page.content()
            
            await browser.close()
            return content

    def _minify(self, html_content: str) -> str:
        """Strips scripts, styles, and converts HTML to dense Markdown for LLMs."""
        soup = BeautifulSoup(html_content, "html.parser")
        
        # Remove noisy elements
        for element in soup(["script", "style", "nav", "footer", "iframe", "noscript", "svg", "path"]):
            element.decompose()
            
        cleaned_html = str(soup)
        return self.md_converter.handle(cleaned_html)

    async def scrape(self, url: str, schema: Type[T], force_js: bool = False, instruction: str = "") -> T:
        """
        The main scraping pipeline:
        1. Fetch (Static by default, falls back to Dynamic if empty/failed, or if force_js=True)
        2. Minify (HTML -> Markdown)
        3. Extract (LLM + Pydantic + Fallback Chain)
        """
        raw_html = ""
        
        if force_js:
            logger.info("Fetching %s with Playwright (dynamic)", url)
            raw_html = await self._fetch_dynamic(url)
        else:
            try:
                logger.info("Fetching %s with HTTPX (static)", url)
                raw_html = await self._fetch_static(url)
                # Basic heuristic to detect JS-only pages (very short body or specific frameworks)
                if len(raw_html) < 500 or "You need to enable JavaScript" in raw_html or "id=\"root\"" in raw_html:
                    logger.info("Detected JS-rendered page, falling back to Playwright")
                    raw_html = await self._fetch_dynamic(url)
            except Exception as e:
                logger.warning("Static fetch failed (%s), falling back to Playwright", e)
                raw_html = await self._fetch_dynamic(url)

        logger.info("Minifying HTML to Markdown")
        # BeautifulSoup parsing is CPU-bound; keep it off the event loop
        markdown_content = await asyncio.to_thread(self._minify, raw_html)
        
        # Prevent token overflow by truncating absurdly large pages (optional safety limit)
        if len(markdown_content) > 100000:
            markdown_content = markdown_content[:100000]

        prompt = (
            f"Extract the exact requested data from the following webpage content.\n"
            f"Adhere strictly to the requested schema.\n"
            f"{'Additional Instructions: ' + instruction if instruction else ''}\n\n"
            f"--- PAGE CONTENT ---\n{markdown_content}"
        )

        logger.info("Beginning LLM extraction (with fallback chain)")
        return await self._extract_with_fallbacks(prompt, schema)

    async def _extract_with_fallbacks(self, prompt: str, schema: Type[T]) -> T:
        """Executes the prompt through the fallback chain until successful."""
        last_error = None
        
        for model in FALLBACK_MODELS:
            logger.info("Trying model %s", model)
            try:
                response = await self.client.chat.completions.create(
                    model=model,
                    response_model=schema,
                    messages=[
                        {"role": "system", "content": "You are a precise web scraping data extraction agent."},
                        {"role": "user", "content": prompt}
                    ],
                    max_retries=2 # Instructor handles internal retries for schema validation failures
                )
                logger.info("Extraction succeeded with %s", model)
                return response
            except Exception as e:
                logger.warning("Model %s failed: %s", model, str(e)[:200])
                last_error = e
                continue
                
        raise ScraperException(f"All fallback models failed. Last error: {last_error}")
