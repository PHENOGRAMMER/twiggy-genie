# Twiggy Genie — Architecture

Twiggy Genie is a three-tier AI food-ordering platform built for the **India AI Open** challenge:

1. **Twiggy Commerce Backend** (`backend/`, FastAPI + PostgreSQL + SQLAlchemy + Alembic)
2. **Twiggy MCP Server** (`/mcp`, Streamable HTTP with per-user Bearer authentication)
3. **Genie Web App** (`frontend/`, React + TypeScript + Vite + SSE streaming tool activity)

## System Overview

```
┌─────────────────────────┐       ┌──────────────────────────────────┐
│   Genie Web App         │  SSE  │   Twiggy Commerce Backend        │
│   (React + TypeScript)  ├──────►│   (FastAPI, Port 8000)           │
│   localhost:5173        │  REST │   - Auth & Eval Token API        │
└─────────────────────────┘       │   - Restaurants, Menus, Cart     │
                                  │   - Orders & Status Simulator    │
┌─────────────────────────┐  MCP  │   - Genie Agent (Gemini)         │
│   External MCP Clients  ├──────►│   - /mcp (Streamable HTTP)       │
│   (Claude, Cursor, etc.)│Bearer │                                  │
└─────────────────────────┘       └────────────────┬─────────────────┘
                                                   │ SQLAlchemy
                                                   ▼
                                          ┌──────────────────┐
                                          │   PostgreSQL     │
                                          └──────────────────┘
```

## Core Components

### 1. Commerce API & Data Model (`backend/src/twiggy_genie/`)
- **Users & Profiles**: Per-user isolation via Bearer tokens (`session_tokens` table, server-side revocation on `/api/auth/logout`). Profiles store `diet` (`veg`, `jain`, `eggetarian`, `nonveg`), `allergens` (e.g., `peanut`, `tree_nut`, `dairy`, `egg`, `gluten`, `shellfish`, `soy`), `city`, `budget`, and delivery addresses.
- **Catalogue**: Seeded from `twiggy_genie_v1` (120 restaurants, 3,000 dishes). Search supports filtering by `city`, `cuisine`, `dish_query`, `price`, `rating`, `eta` (`prep_time + distance_travel_time`), and `is_open` availability.
- **Cart & Orders**: One active cart per user, single-restaurant enforcement, server-side price/budget calculation, and an order lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`). Closed or unavailable restaurants cannot accept orders.

### 2. MCP Server (`/mcp`)
- Exposed via Streamable HTTP at `/mcp` with per-user Bearer token authentication.
- Exposes 8 typed tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`.
- `POST /api/eval/token` provisions a fresh evaluation user with a given `diet`, `allergens`, `city`, and `budget` and returns a Bearer token usable on both REST and `/mcp`.

### 3. Genie Agent & Guardrails (Code-Enforced)
- **Why Confirmation IDs Live in Code**: `preview_order` generates a server-side, time-limited, single-use `confirmation_id` bound to the current cart state. `place_order` validates this `confirmation_id` in code—never trusting model-generated or prompt-injected claims of pre-approval.
- **Ask vs. Act**: Genie asks a clarifying question when the user's request is ambiguous (e.g., missing dish/restaurant), and executes read/cart tools when intent is clear. It always presents a cart preview and waits for explicit `YES` confirmation before placing an order.
- **Hard Guardrails in Code**:
  - **Dietary & Allergen Enforcement**: `add_to_cart` and catalogue queries enforce dietary (`veg`, `jain`, `eggetarian`, `nonveg`) and allergen restrictions in backend code, treating missing allergen metadata as unsafe and keeping `peanut` vs. `tree_nut` distinct.
  - **High-Value Safeguard**: Orders above ₹2,000 require a second distinct `YES` confirmation before placement.
  - **Prompt-Injection Defense**: Untrusted restaurant/dish descriptions are sanitized before entering model context, and consent state is tracked strictly in backend code.

### 4. Genie Web App (`frontend/`)
- React + TypeScript UI with persistent light/dark theme, live cart sidebar, and `POST /api/agent/chat/stream` (SSE) displaying real-time `tool_started`, `tool_completed`, and `assistant_final` events.
