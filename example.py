import asyncio
import json
from pydantic import BaseModel, Field
from scraper import UnifiedScraper

# Define the exact data structure we want the LLM to extract
class RepositoryInfo(BaseModel):
    name: str = Field(..., description="The name of the repository")
    description: str = Field(..., description="The main description or tagline of the repository")
    stars: str = Field(..., description="The number of stars the repository has (e.g. '1.5k')")
    languages: list[str] = Field(..., description="The programming languages used in the repository")

async def main():
    # Uses OPENROUTER_API_KEY from .env
    # To run this, create a .env file and add OPENROUTER_API_KEY=your_key
    scraper = UnifiedScraper()
    
    url = "https://github.com/ScrapeGraphAI/Scrapegraph-ai"
    print(f"\n[+] Initiating unified scrape for: {url}\n")
    
    try:
        # We pass the URL and the Pydantic schema we want it mapped to
        # By default, it tries static httpx first, then auto-swaps to playwright if it fails
        result: RepositoryInfo = await scraper.scrape(
            url=url,
            schema=RepositoryInfo,
            instruction="Extract the primary repository statistics and details."
        )
        
        print("\n[+] Extraction Complete! Structured Data:\n")
        print(result.model_dump_json(indent=2))
        
    except Exception as e:
        print(f"\n[-] Scraping failed: {e}")

if __name__ == "__main__":
    asyncio.run(main())
