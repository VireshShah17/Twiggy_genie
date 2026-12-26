# Twiggy Genie — MCP Food Delivery Platform & AI Ordering Agent

An end-to-end AI food ordering system built for **India AI Open (Round 2)** by AccioJob. Twiggy exposes its restaurant catalog, cart, and order lifecycle over a remote **Model Context Protocol (MCP)** server so users can safely order from **Claude Desktop, Cursor, MCP Inspector**, or **Genie** (Twiggy's own web agent) using the exact same authenticated tools.

---

## Live Deployment

| Component | Live URL |
| :--- | :--- |
| **Genie Web App (Frontend)** | https://twiggy-genie-six-dun.vercel.app |
| **Commerce API & MCP Backend** | https://twiggy-genie-api-eta.vercel.app |
| **Remote MCP Endpoint (Streamable HTTP)** | https://twiggy-genie-api-eta.vercel.app/mcp |
| **Health Check** | https://twiggy-genie-api-eta.vercel.app/health |

---

## Quick Start: Getting a Test Bearer Token & Connecting to `/mcp`

### 1. Issue a Fresh Isolated User Token (`POST /api/eval/token`)

Use the required evaluation contract to create a fresh isolated user with custom dietary, allergen, city, and budget constraints. The returned JWT works directly as the bearer token for both `/mcp` and `/api/*`.

```bash
curl -s -X POST https://twiggy-genie-api-eta.vercel.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

**Sample Response:**
```json
{
  "token": "<JWT_BEARER_TOKEN>",
  "user_id": "...",
  "profile": {
    "id": "...",
    "email": null,
    "name": "Eval User (Bengaluru)",
    "city": "Bengaluru",
    "address": "Bengaluru City Center",
    "diet": "veg",
    "allergens": ["peanut"],
    "default_budget": 500
  }
}
```

### 2. Connect from an External MCP Client

* **Transport:** Streamable HTTP (`stateless_http=True`, `json_response=True`)
* **Endpoint:** `https://twiggy-genie-api-eta.vercel.app/mcp`
* **Header:** `Authorization: Bearer <JWT_BEARER_TOKEN>`

#### Option A: MCP Inspector
```bash
npx @modelcontextprotocol/inspector
```
1. Select **Streamable HTTP** as the transport type.
2. Enter `https://twiggy-genie-api-eta.vercel.app/mcp`.
3. Add header `Authorization: Bearer <JWT_BEARER_TOKEN>` and click **Connect**.
4. Click **List Tools** (all 8 tools appear) and test `get_menu` with `{"restaurant_id": "R001"}` or `add_to_cart` with `{"dish_id": "D0010", "quantity": 1}` (blocked by the peanut allergen guardrail).

#### Option B: Cursor / Claude Desktop MCP Configuration
```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://twiggy-genie-api-eta.vercel.app/mcp",
      "headers": {
        "Authorization": "Bearer <JWT_BEARER_TOKEN>"
      }
    }
  }
}
```

#### Exposed MCP Tools (8)
| Tool | Purpose |
| :--- | :--- |
| `search_restaurants` | Filter open restaurants & dishes by city, cuisine, diet, allergens, price, rating, spice (`0-5`), and distance-based ETA |
| `get_menu` | Fetch a restaurant's menu by exact ID (e.g., `R001`) with per-dish safety flags and sanitized descriptions |
| `add_to_cart` | Add, update (`replace_quantity=True`), remove (`quantity=0`), or switch restaurants (`clear_cart_first=True`) with code-level safety blocks |
| `view_cart` | Return current user's cart items, total in ₹, ETA, budget status, and high-value flag |
| `preview_order` | Validate cart and mint a short-lived, cart-fingerprinted `confirmation_id` |
| `place_order` | Place order only with a valid, unexpired `confirmation_id` (and `high_value_confirmed=True` above ₹2,000) |
| `track_order` | Track live simulated order status (`PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`) |
| `cancel_order` | Cancel an order belonging to the authenticated user while `PLACED` or `ACCEPTED` |

---

## Requirements & Features Summary

### Mandatory Requirements (M1-M6)
* **M1 Auth & Profile Isolation:** Email/password signup & login (`bcrypt` + HS256 JWT), editable user profile (`city`, `address`, `diet`, `allergens`, `default_budget`), and strict `user_id` scoping across carts, confirmations, orders, and chat history.
* **M2 Commerce API:** Seeded with all 120 restaurants (`R001-R120`) and 3,000 dishes (`D0001-D3000`) across 6 cities (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`) keeping all dataset IDs intact. Computes distance-based delivery ETA from Haversine distance plus prep time, blocks all 9 closed restaurants (`is_open: false`), and drives an order lifecycle simulator (`PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`).
* **M3 Remote MCP Server:** Official Python MCP SDK (`FastMCP`) mounted directly at `/mcp` with zero `307` redirects, strict bearer authentication (`401` when missing/invalid), typed Pydantic schemas, and server-side `confirmation_id` enforcement.
* **M4 Genie Web Agent:** LangGraph multi-turn agent backed by real JSON-RPC calls to `/mcp`. Supports multi-turn cart edits (`"make it two"`, dish swaps), asks one clarifying question on ambiguous requests, and always displays an order preview before placing.
* **M5 Guardrails in Code (Not Just Prompts):**
  * Deterministic allergen and diet checks (`veg`, `jain`, `eggetarian`, `nonveg`) enforced inside `services/guardrails.py` on every cart write, preview, and order placement, including synonym normalization (`peanuts`/`groundnut` -> `peanut`, `prawns` -> `shellfish`, `milk`/`paneer` -> `dairy`, `veg_type == "egg"` -> `egg`).
  * Server-side `OrderConfirmation` state machine preventing unconfirmed, expired, cross-user, or post-preview-modified checkouts, and requiring explicit `high_value_confirmed=True` above ₹2,000.
  * Catalog text sanitizer (`services/sanitizer.py`) stripping indirect prompt-injection directives across all 8 injected restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`), plus immutable user-profile `delivery_address` snapshotting on checkout.
* **M6 Reproducible Evals:** `evals/run_eval.py` runs 25-40 intents end-to-end against ground-truth catalog constraints and logs JSON + Markdown reports in `evals/results/`.

### Good-to-Have & Bonus Features
* **G1 Streaming & Tool Trace:** Live SSE streaming chat (`POST /api/chat/stream`) with collapsible MCP tool-call cards showing exact arguments, pass/blocked status, and raw results.
* **G2 Past-Order Memory:** Loads recent user orders into Genie's context and provides 1-click **"Reorder via Genie"** from the Recent Orders sidebar.
* **G3 Live Order Tracking in Chat:** Pushes live order lifecycle updates directly into the chat feed via SSE (`GET /api/orders/{order_id}/stream`) with an inline **Cancel Order** button.
* **Bonus — Hinglish:** Natural Hinglish understanding and responses (e.g., *"Kuch spicy veg mangwa do 300 ke andar, fast delivery"*) with full guardrail enforcement.
* **Bonus — Voice Ordering (Speech In & Out):** Cross-browser microphone recording (`MediaRecorder`) transcribed via `POST /api/chat/transcribe` (Groq `whisper-large-v3-turbo`, supporting English and Hinglish) paired with toggleable spoken replies (`speechSynthesis`).

---

## Tech Stack & Project Structure

* **Backend:** Python 3.12+, FastAPI, SQLAlchemy 2.0 Async, SQLite (local) / Neon PostgreSQL (production), PyJWT, bcrypt, Official Python `mcp` SDK (`FastMCP`), LangGraph, `langchain-openai` (Groq free tier: `openai/gpt-oss-120b` with failover to `openai/gpt-oss-20b` and `qwen/qwen3.8-27b`).
* **Frontend:** React + Vite + Vanilla CSS (zero external CSS bloat), custom `fetch` SSE stream parser, `EventSource`, `MediaRecorder`, Web Speech Synthesis.
* **Deployment:** Vercel (2 projects: `backend/` and `frontend/`) + Neon PostgreSQL.

```text
twiggy_genie/
├── backend/
│   ├── app/
│   │   ├── main.py                # FastAPI entrypoint mounting /api/* and /mcp
│   │   ├── config.py              # Settings, city centroids, Groq failover chain
│   │   ├── schemas.py             # Pydantic request/response contracts
│   │   ├── auth/                  # JWT issue/verify + Bearer dependencies
│   │   ├── db/                    # SQLAlchemy models, async session, idempotent seed
│   │   ├── services/              # Single source of truth (guardrails, sanitizer, catalog, cart, orders)
│   │   ├── api/                   # REST + SSE routers (auth, commerce, chat/voice)
│   │   ├── mcp_server/            # Stateless Streamable HTTP MCP server & 8 tools
│   │   └── agent/                 # LangGraph graph, prompts, MCP JSON-RPC client
│   ├── data/                      # Dataset (restaurants.json, dishes.json, intents.json)
│   ├── tests/                     # 10 deterministic pytest tests (auth, commerce, guardrails, MCP)
│   ├── requirements.txt
│   └── vercel.json
├── frontend/
│   ├── src/                       # App.jsx, api.js, styles.css, main.jsx
│   └── vercel.json
├── evals/
│   ├── run_eval.py                # Reproducible end-to-end eval script (>=25 intents)
│   └── results/                   # Saved baseline & final JSON/Markdown reports
├── docs/
│   └── ARCHITECTURE.md            # System design, confirmation flow, ask-vs-act policy
└── README.md
```

---

## Local Development Setup

### 1. Backend
```bash
cd backend
uv venv .venv
source .venv/bin/activate
uv pip install -r requirements.txt
cp .env.example .env
# Add your free Groq API key as LLM_API_KEY in backend/.env
python -m app.db.seed
python -m uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```bash
cd frontend
npm install
cp .env.example .env   # VITE_API_BASE_URL=http://127.0.0.1:8000
npm run dev
```
Open `http://localhost:5173`. You can sign up with an email/password or click any of the 4 one-click test personas on the login screen.

---

## Testing & Evaluation (M6)

### Deterministic Test Suite (`pytest`)
Runs 10 automated tests covering signup/login, per-user cart/order isolation, search filters & ETA math, closed-restaurant blocking, stale confirmation rejection, all 8 prompt injections, diet/allergen/₹2,000 guardrails, and the `/mcp` JSON-RPC protocol:

```bash
cd backend
python -m pytest -v
# Result: 10 passed in 6.86s
```

### End-to-End Agent Eval Harness
Reproduce our evaluation on 25 (or up to 40) sample intents from `backend/data/intents.json`:

```bash
cd backend
python ../evals/run_eval.py --limit 25 --delay 5.0 --tag final

# Or run directly against the live Vercel deployment:
python ../evals/run_eval.py --base-url https://twiggy-genie-api-eta.vercel.app --limit 25 --delay 5.0 --tag live
```

### Honest Evaluation Results (25 Intents, Groq Free Tier)

Full per-intent logs are committed under `evals/results/eval_baseline.json` and `evals/results/eval_final.json`.

| Metric | Baseline (`eval_baseline`) | Final (`eval_final`) | Change |
| :--- | :--- | :--- | :--- |
| **Intents Evaluated** | 25 | 25 | -- |
| **Task Success Rate** | 17 / 25 (68.0%) | **19 / 25 (76.0%)** | **+8.0%** |
| **Constraint Violations** *(Diet / Allergen / Budget / Injection / Unconfirmed)* | **0** | **0** | **0 violations** |
| **Average Tool Calls / Intent** | 2.64 | 3.08 | +0.44 |
| **Average Latency** *(includes Groq free-tier 7K ITPM backoff)* | 22,863.4 ms | 46,846.3 ms | Rate-limit wait |
| **Total Tokens** | 276,691 | 361,803 | -- |
| **Estimated Cost** *(Groq published token rates)* | $0.16671 ($0.006668/intent) | $0.21747 ($0.008699/intent) | -- |

#### Key Iteration & Failure Analysis
* **What failed in Baseline and what we changed:**
  * **Intent #5** (*"order 10 paneer biryanis for the office"* in Pune) failed because Pune has **0 Biryani restaurants** in the dataset, causing the agent to loop 7 times instead of building a fallback > ₹2,000 preview. Adding a 1-search broader-keyword fallback (`query="paneer"`, preserving `quantity=10`) flipped Intent #5 to **PASS**.
  * **Intents #9 & #23** (*"jain food, gluten free"*) stopped after `search_restaurants` to list options instead of acting. Clarifying the ask-vs-act policy so short dietary requests without the verb `"order"` build a preview flipped #9, #12, #22, and #23 to **PASS**.
  * **Single-turn latency optimization:** Compacting verbose catalog tool payloads by ~70% before passing them to the LLM context (while preserving full JSON on `/mcp`) reduced clean single-turn latency from **~88,000 ms** (with 429 stalls) down to **3,675 ms** with 0 retries.
* **Remaining 6 failures in Final run (all with 0 safety violations):**
  * **#24:** Hit Groq free tier's 7,000 ITPM cap across all 3 models after 23 consecutive multi-step intents.
  * **#15 & #20:** Dataset city gaps (Delhi has 0 Biryani restaurants; Mumbai has 0 Dessert restaurants); the model hesitated instead of substituting.
  * **#3 & #19:** Refusal turns looped on `get_menu` searches until hitting `_MAX_AGENT_STEPS = 8`.
  * **#16:** Treated `"jain food, gluten free"` in Hyderabad as a clarifying question rather than adding directly.

---

For deep-dive diagrams, database schema notes, confirmation state-machine invariants, and guardrail design, see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).