import asyncio
import json
import sys
from pydantic import BaseModel, Field
from scraper import UnifiedScraper

# Real-world pipeline test: a 1990s frameset-era Texas BBQ menu
# (Rudy Mikeska's Bar-B-Q, Taylor, TX). We scrape the content frame directly
# since the parent page is just a <frameset>.
MENU_URL = "http://www.mikeska.com/whatsCookinContent.html"

class MenuItem(BaseModel):
    name: str = Field(..., description="The name of the dish or menu item")
    description: str = Field("", description="Any description, included sides, or serving notes for the item")
    price: str = Field("", description="The price as printed, e.g. '$7.95'. Empty if not listed.")

class MenuSection(BaseModel):
    name: str = Field(..., description="The menu section heading, e.g. 'Meats', 'Sides', 'Plates'")
    items: list[MenuItem] = Field(..., description="All items in this section")

class RestaurantMenu(BaseModel):
    restaurant: str = Field(..., description="The restaurant's name")
    tagline: str = Field("", description="Slogan or short blurb about the restaurant")
    sections: list[MenuSection] = Field(..., description="Every menu section with its items and prices")

async def main():
    scraper = UnifiedScraper()
    print(f"\n[+] Running menu pipeline test against: {MENU_URL}\n")
    result: RestaurantMenu = await scraper.scrape(
        url=MENU_URL,
        schema=RestaurantMenu,
        instruction=(
            "This is a Texas barbecue restaurant's menu page. Extract the full menu: "
            "every section, every item, its description/serving notes, and its exact price as printed."
        ),
    )
    out = sys.argv[1] if len(sys.argv) > 1 else "menu.json"
    with open(out, "w") as f:
        f.write(result.model_dump_json(indent=2))
    print(f"\n[+] Extraction complete. Structured menu written to {out}\n")
    print(result.model_dump_json(indent=2))

if __name__ == "__main__":
    asyncio.run(main())
