# 🕷️ Scrapify (formerly Scraper Agent)

A blazing fast, dynamic, and LLM-powered web scraping engine. 
Built as a "10x better" alternative to heavy node-graph scraping frameworks, Scrapify follows the **Ponytail** rule of software design: *deletion over addition, boring over clever.* 

Instead of writing complex scraping pipelines, you just paste a URL, define the exact data fields you want in plain English, and the agent perfectly extracts it into structured JSON.

## 🚀 Features
- **Smart Routing:** Automatically defaults to lightning-fast static HTTP fetching. If it detects a JavaScript-rendered or blank page, it seamlessly hot-swaps to a headless `Playwright` browser.
- **Extreme Minification:** Raw HTML breaks LLM token limits and slows down generation. Scrapify strips scripts, styles, and SVG paths, converting the DOM into ultra-dense Markdown before feeding it to the AI.
- **Dynamic Pydantic Generation:** The FastAPI backend takes your requested fields (e.g., "Headline (List)", "Price (Text)") and creates Pydantic classes on the fly.
- **Groq LPU Speed:** Powered by Groq's insanely fast LLMs (`llama-3.3-70b-versatile` and `mixtral-8x7b-32768`) via the `instructor` library to guarantee perfectly formatted JSON arrays and objects.
- **Awwwards-Worthy UI:** Includes a zero-build, single-file frontend interface built with GSAP animations, glassmorphism, and Apple-tier typography.

## 🛠️ Installation & Usage

1. Clone this repository.
2. Install the minimal dependencies:
   ```bash
   pip install -r requirements.txt
   playwright install chromium
   ```
3. Create a `.env` file in the root directory and add your Groq API key:
   ```env
   GROQ_API_KEY=gsk_your_api_key_here
   ```
4. Start the backend and frontend simultaneously:
   ```bash
   python api.py
   ```
5. Open your browser and go to `http://localhost:8000`.

## 🧠 AI Agent Configuration (Ponytail)
This repository contains an `AGENTS.md` and `.cursorrules` file. These enforce the **Ponytail** coding rules. Any AI agent (like Claude, Cline, or Cursor) that opens this repository will automatically adopt a lazy, token-optimizing, YAGNI (You Aren't Gonna Need It) mindset when modifying the code. 

## 🔮 Future Plans & Fable 5 Handoff
As this workflow is handed off to **CLAUDE-FABLE 5**, our future roadmap includes:
1. **Agentic Loops:** Allowing the scraper to click pagination buttons ("Next Page") automatically until a condition is met.
2. **Stealth Capabilities:** Adding stealth plugins to the Playwright instance to bypass advanced Cloudflare/Datadome protections.
3. **Database Integration:** Adding a direct export pipeline to save scraped structured data into Supabase or CSV.
4. **Agentic Reasoning:** If a requested field is hidden behind a modal or a tab, the AI agent dynamically writes Playwright code to click the tab before extracting.
