import asyncio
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

T = TypeVar('T', bound=BaseModel)

# The fallback free models on Groq
FALLBACK_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "mixtral-8x7b-32768",
    "gemma2-9b-it"
]

# Equivalent fallback chain when running against OpenRouter
OPENROUTER_FALLBACK_MODELS = [
    "meta-llama/llama-3.3-70b-instruct",
    "meta-llama/llama-3.1-8b-instruct",
    "mistralai/mixtral-8x7b-instruct",
    "google/gemma-2-9b-it"
]

class ScraperException(Exception):
    pass

class UnifiedScraper:
    def __init__(self, api_key: Optional[str] = None):
        """Initialize the unified scraper agent. Uses OPENROUTER_API_KEY from env if not provided."""
        self.api_key = api_key or os.getenv("GROQ_API_KEY") or os.getenv("OPENROUTER_API_KEY")
        if not self.api_key:
            raise ValueError("GROQ_API_KEY or OPENROUTER_API_KEY is required. Pass it or set it in .env")

        # Groq takes priority; otherwise fall back to OpenRouter (same OpenAI-compatible API)
        if api_key or os.getenv("GROQ_API_KEY"):
            base_url, self.models = "https://api.groq.com/openai/v1", FALLBACK_MODELS
        else:
            base_url, self.models = "https://openrouter.ai/api/v1", OPENROUTER_FALLBACK_MODELS

        self.client = instructor.from_openai(
            AsyncOpenAI(
                base_url=base_url,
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
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            page = await context.new_page()
            
            # Wait until network is mostly idle to ensure JS has rendered
            await page.goto(url, wait_until="networkidle")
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
        used_static = False

        if force_js:
            print(f"[*] Fetching {url} with Playwright (Dynamic)...")
            raw_html = await self._fetch_dynamic(url)
        else:
            try:
                print(f"[*] Fetching {url} with HTTPX (Static)...")
                raw_html = await self._fetch_static(url)
                # Basic heuristic to detect JS-only pages (very short body or specific frameworks)
                if len(raw_html) < 500 or "You need to enable JavaScript" in raw_html or "id=\"root\"" in raw_html:
                    print("[*] Detected JS-rendered page. Falling back to Playwright...")
                    raw_html = await self._fetch_dynamic(url)
                else:
                    used_static = True
            except Exception as e:
                print(f"[*] Static fetch failed ({e}). Falling back to Playwright...")
                raw_html = await self._fetch_dynamic(url)

        print("[*] Minifying HTML to Markdown...")
        markdown_content = self._minify(raw_html)

        # Markup heuristics can miss JS apps (SPA shells don't all use id="root");
        # an all-but-empty page after minification is the reliable tell. Without this,
        # the LLM is handed nothing and hallucinates plausible-looking data.
        if used_static and len(markdown_content.strip()) < 200:
            print("[*] Static fetch produced no visible content. Falling back to Playwright...")
            raw_html = await self._fetch_dynamic(url)
            markdown_content = self._minify(raw_html)


        # Prevent token overflow by truncating absurdly large pages (optional safety limit)
        if len(markdown_content) > 100000:
            markdown_content = markdown_content[:100000]

        prompt = (
            f"Extract the exact requested data from the following webpage content.\n"
            f"Adhere strictly to the requested schema.\n"
            f"{'Additional Instructions: ' + instruction if instruction else ''}\n\n"
            f"--- PAGE CONTENT ---\n{markdown_content}"
        )

        print("[*] Beginning LLM Extraction (with fallback chain)...")
        return await self._extract_with_fallbacks(prompt, schema)

    async def _extract_with_fallbacks(self, prompt: str, schema: Type[T]) -> T:
        """Executes the prompt through the fallback chain until successful."""
        last_error = None
        
        for model in self.models:
            print(f"    -> Trying model: {model}...")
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
                print(f"    [+] Success with {model}!")
                return response
            except Exception as e:
                print(f"    [-] Failed with {model}: {str(e)[:100]}...")
                last_error = e
                continue
                
        raise ScraperException(f"All fallback models failed. Last error: {last_error}")
