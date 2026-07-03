import asyncio
import sys
from pydantic import BaseModel, Field
from scraper import UnifiedScraper

# Real-world pipeline test targets:
#   - Legacy static site:  http://www.mikeska.com/whatsCookinContent.html (1990s frameset)
#   - Modern dynamic site: https://grannystacosatx.square.site/s/order (JS-rendered Square menu)
MENU_URL = sys.argv[1] if len(sys.argv) > 1 else "https://grannystacosatx.square.site/s/order"
OUT = sys.argv[2] if len(sys.argv) > 2 else "menu.json"

class MenuItem(BaseModel):
    name: str = Field(..., description="The name of the dish or menu item")
    description: str = Field("", description="Any description, ingredients, or serving notes for the item")
    price: str = Field("", description="The price as printed, e.g. '$7.95'. Empty if not listed.")

class MenuSection(BaseModel):
    name: str = Field(..., description="The menu section heading, e.g. 'Tacos', 'Sides', 'Drinks'")
    items: list[MenuItem] = Field(..., description="All items in this section")

class RestaurantMenu(BaseModel):
    restaurant: str = Field(..., description="The restaurant's name")
    tagline: str = Field("", description="Slogan or short blurb about the restaurant")
    sections: list[MenuSection] = Field(..., description="Every menu section with its items and prices")

class SandboxScraper(UnifiedScraper):
    """UnifiedScraper with the dynamic fetch adapted for sandboxed CI environments:
    Chromium can't complete TLS through the egress proxy here, so page requests are
    fulfilled via httpx (which is proxy-aware). Everything else - detection heuristic,
    minification, LLM extraction - is the stock pipeline."""

    async def _fetch_dynamic(self, url: str) -> str:
        import httpx
        from playwright.async_api import async_playwright

        client = httpx.AsyncClient(follow_redirects=True, timeout=30)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True, executable_path="/opt/pw-browsers/chromium")
                page = await browser.new_page(viewport={"width": 1280, "height": 1000})

                async def handler(route, request):
                    try:
                        r = await client.request(
                            request.method, request.url, content=request.post_data_buffer,
                            headers={k: v for k, v in request.headers.items() if not k.startswith(":")})
                        await route.fulfill(
                            status=r.status_code, body=r.content,
                            headers={k: v for k, v in r.headers.items()
                                     if k.lower() not in ("content-encoding", "transfer-encoding", "content-length", "connection")})
                    except Exception:
                        await route.abort()

                await page.route("**/*", handler)
                await page.goto(url, wait_until="networkidle", timeout=90000)
                # Scroll the document AND any inner scroll containers until the
                # visible text stops growing, so lazy-loaded sections render
                prev = -1
                for _ in range(40):
                    n = await page.evaluate("""() => {
                        window.scrollTo(0, document.documentElement.scrollHeight);
                        [...document.querySelectorAll('*')]
                            .filter(e => e.scrollHeight > e.clientHeight + 200 && e.clientHeight > 300)
                            .forEach(e => e.scrollTop = e.scrollHeight);
                        return document.body.innerText.length;
                    }""")
                    if n == prev:
                        break
                    prev = n
                    await page.wait_for_timeout(700)
                await page.wait_for_timeout(1500)
                content = await page.content()
                await browser.close()
                return content
        finally:
            await client.aclose()

async def main():
    scraper = SandboxScraper()
    print(f"\n[+] Running menu pipeline test against: {MENU_URL}\n")
    result: RestaurantMenu = await scraper.scrape(
        url=MENU_URL,
        schema=RestaurantMenu,
        instruction=(
            "This is a restaurant's digital menu page. Extract the full menu: "
            "every section, every item, its description, and its exact price as printed. "
            "Ignore navigation, ordering UI, hours, and cart text."
        ),
    )
    with open(OUT, "w") as f:
        f.write(result.model_dump_json(indent=2))
    print(f"\n[+] Extraction complete. Structured menu written to {OUT}\n")
    print(result.model_dump_json(indent=2))

if __name__ == "__main__":
    asyncio.run(main())
