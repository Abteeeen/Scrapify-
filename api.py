from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, create_model, Field
from typing import List, Dict, Any
from scraper import UnifiedScraper
import os

app = FastAPI(title="Unified Scraper API")

# Lazily initialized scraper instance (uses GROQ_API_KEY from .env), so the
# app can be imported/served without a key until the first scrape
_scraper: UnifiedScraper | None = None

def get_scraper() -> UnifiedScraper:
    global _scraper
    if _scraper is None:
        _scraper = UnifiedScraper()
    return _scraper

class FieldDefinition(BaseModel):
    name: str
    description: str
    type: str = "string" # can be 'string' or 'list'

class ScrapeRequest(BaseModel):
    url: str
    fields: List[FieldDefinition]
    instruction: str = ""

@app.post("/api/scrape")
async def api_scrape(request: ScrapeRequest):
    if not request.fields:
        raise HTTPException(status_code=400, detail="Must provide at least one field to extract.")
        
    try:
        # Dynamically build a Pydantic Model from the requested fields
        # E.g., title=(str, Field(..., description="article title"))
        model_fields = {}
        for f in request.fields:
            if f.type == "list":
                model_fields[f.name] = (List[str], Field(..., description=f.description))
            else:
                model_fields[f.name] = (str, Field(..., description=f.description))
            
        DynamicSchema = create_model("DynamicSchema", **model_fields)
        
        # Run the unified scraper engine
        result = await get_scraper().scrape(
            url=request.url,
            schema=DynamicSchema,
            instruction=request.instruction
        )
        
        return result.model_dump()
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# Serve the Awwwards-worthy frontend
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
async def root():
    return FileResponse("static/index.html")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
