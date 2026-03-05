# 🧭 NavAgent | نافِذ

**Autonomous Multi-Agent Travel Planner for Riyadh, Saudi Arabia**

NavAgent is an agentic AI system that generates personalized, multi-day travel itineraries for Riyadh. A user provides their preferences — interests, budget, travel dates, group size, and travel style — and a coordinated pipeline of six specialized AI agents researches destinations, verifies real-time data, optimizes routes, and self-reflects on plan quality before producing a final itinerary.

The name **نافِذ** (Nafidh) means "effective" or "one who carries through" in Arabic.

---

## Features

- Multi-day itinerary planning with per-day themes
- Six specialized agents coordinated by a LangGraph StateGraph
- ✅ Real-time opening hours verification via Google Places API
- Live weather forecast integration (OpenWeatherMap)
- Travel time and distance between stops (Google Maps Distance Matrix API)
- RAG search over a local ChromaDB database of 72 Riyadh attractions
- Event discovery from a local events dataset, supplemented by live web scraping (Webook.com)
- 🔎 Self-reflection and automatic replanning on detected violations
- User-triggered plan modification (add, replace, or reorder stops)
- 🛡 Hallucination guard: blocks LLM-invented place IDs and factual claims
- Budget guard: estimates per-person cost and flags overruns
- Short-term memory (LangGraph MemorySaver) and long-term memory (SQLite) per session
- Bilingual UI in Arabic and English (Streamlit)
- 🗺 Interactive map with stop markers (Folium)

---

## Architecture

### Agent Pipeline

The system uses a **LangGraph StateGraph** with 12 nodes. Six of them are intelligent agents; the rest are tool-execution and guardrail nodes.

```
input_processor
    |
planner_agent          -- decomposes the request into tasks and search queries
    |
research_agent         -- queries ChromaDB (RAG) + Google Places in parallel
    |
verifier_agent         -- validates opening hours per candidate via Google Places
    |
weather_checker        -- fetches forecast for the trip date (OpenWeatherMap)
    |
route_optimizer        -- LLM selects and schedules 4-5 places per day with real travel times
    |
budget_validator       -- checks estimated costs against user budget
    |
webook_checker         -- scrapes/merges live events from Webook.com
    |
reflection_agent       -- scores the plan; detects duplicates, time conflicts, missing evidence
    |
  [needs_replan?]
    |-- yes --> replanner_agent --> research_agent (loop, max 1 replan)
    |-- no  --> hallucination_guard --> response_formatter --> END
```

### The Six Agents

| Agent | Role |
|---|---|
| **Planner** | Analyzes user preferences, produces ordered tasks and RAG search queries. Injects long-term memory context to avoid repeating previously visited places. |
| **Research** | Runs multiple RAG queries against ChromaDB and Google Places searches in parallel. Deduplicates and ranks candidates by Google rating. |
| **Verifier** | Calls Google Places Details API for each candidate to fetch real-time opening hours. Falls back to local DB hours on API failure. |
| **Optimizer** | Uses an LLM (with structured JSON output) to select and schedule 4–5 places per day, then fetches real travel times between consecutive stops via Google Maps Distance Matrix. Enforces no-new-facts policy on all LLM descriptions. |
| **Reflection** | Performs deterministic hard checks (duplicate places, time conflicts, missing evidence) then an LLM quality review. Triggers a replan if critical issues are found. |
| **Replanner** | Interprets the reflection report and any explicit user modification instruction, decides on an action (replace items, reorder, reduce budget, or accept), and re-routes back to the research agent if needed. |

### 🛡 Guardrails

- **InputValidator** — validates user request fields before the pipeline starts
- **HallucinationGuard** — removes itinerary items whose `poi_id` is not in the verified candidate list
- **BudgetGuard** — checks estimated total cost against the user's budget and reports violations

### Memory

- **Short-term** — LangGraph `MemorySaver` checkpointer, scoped per session thread
- **Long-term** — SQLite, stores visited places, travel style, and preferred categories across sessions

---

## Tech Stack

| Layer | Technology |
|---|---|
| Agent orchestration | LangGraph 0.2 (StateGraph) |
| LLM | OpenAI GPT (structured JSON output via `response_format`) |
| Vector DB / RAG | ChromaDB + OpenAI `text-embedding-3-small` |
| Places & hours | Google Places API (Text Search + Place Details) |
| Travel times | Google Maps Distance Matrix API |
| Weather | OpenWeatherMap Forecast API |
| Event scraping | Playwright (Webook.com) |
| UI | Streamlit 1.41, Folium (interactive map) |
| Data models | Pydantic v2 |
| Long-term memory | SQLite |
| Language | Python 3.10 |

---

## Project Structure

```
navagent/
├── run.py                        # Entry point (launches Streamlit)
├── requirements.txt
├── data/
│   ├── riyadh_attractions.json   # 72 Riyadh places (seeds ChromaDB)
│   ├── riyadh_events.json        # Local events dataset
│   └── seed_database.py          # Seeds ChromaDB + SQLite
├── frontend/
│   ├── app.py                    # Streamlit UI (bilingual AR/EN)
│   ├── components/               # UI components (itinerary cards, map, badges)
│   └── styles/
├── navagent/
│   ├── core/
│   │   ├── graph.py              # LangGraph StateGraph (main pipeline)
│   │   ├── state.py              # NavState TypedDict
│   │   ├── models.py             # Pydantic v2 data models
│   │   ├── llm_client.py         # OpenAI wrapper
│   │   └── config.py             # Settings (pydantic-settings)
│   ├── agents/
│   │   ├── planner_agent.py
│   │   ├── research_agent.py
│   │   ├── verifier_agent.py
│   │   ├── optimizer_agent.py
│   │   ├── reflection_agent.py
│   │   └── replanner_agent.py
│   ├── tools/
│   │   ├── rag_tool.py           # ChromaDB semantic search
│   │   ├── places_tool.py        # Google Places API
│   │   ├── maps_tool.py          # Google Maps Distance Matrix
│   │   ├── weather_tool.py       # OpenWeatherMap
│   │   └── webook_scraper.py     # Playwright scraper
│   ├── guardrails/
│   │   ├── input_validator.py
│   │   ├── hallucination_guard.py
│   │   └── budget_guard.py
│   ├── memory/
│   │   ├── short_term.py         # LangGraph MemorySaver
│   │   └── long_term.py          # SQLite preferences
│   └── evaluation/
│       └── metrics.py
```

---

## Setup

### Requirements

- Python 3.10+
- API keys for: OpenAI, Google Maps (Places + Distance Matrix), OpenWeatherMap

### Installation

```bash
git clone <repo-url>
cd navagent
pip install -r requirements.txt
playwright install chromium
```

### Configuration

Create a `.env` file in the project root:

```
OPENAI_API_KEY=sk-...
GOOGLE_MAPS_API_KEY=AIza...
OPENWEATHER_API_KEY=...
```

### Seed the Database

This step populates the ChromaDB vector store and SQLite database from `data/riyadh_attractions.json`. It requires your OpenAI API key for embedding generation.

```bash
python data/seed_database.py
```

### Run

```bash
streamlit run run.py
```

---

## Agentic Design Patterns

| Pattern | Where applied |
|---|---|
| **Planning** | Planner Agent structures the request into ordered subtasks and targeted search queries before any tool is called |
| **Tool Use** | Research, Verifier, Optimizer, and Weather nodes call external APIs and the local vector DB; results are grounded in verified facts |
| **Reflection** | Reflection Agent evaluates the completed plan with both deterministic checks and an LLM quality review, triggering a replan loop when issues are found |
| **Multi-Agent Collaboration** | Six specialized agents pass shared state through a LangGraph StateGraph; each agent has a single responsibility and communicates only through the graph state |

---

## Notes

- The system is designed for Riyadh only. All places in the local database are located in Riyadh, Saudi Arabia.
- Cost estimates shown in the UI are clearly labelled as estimates (based on Google price level or local DB price ranges), not verified prices.
- The hallucination guard ensures the LLM cannot invent place IDs; only candidates returned by the Research and Verifier agents can appear in the final itinerary.
- The replan loop is capped at one iteration to prevent infinite cycles.
