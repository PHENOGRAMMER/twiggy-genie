# Twiggy Genie web app bundle

This bundle adds a React + TypeScript interface and an additive Server-Sent Events (SSE) endpoint for real MCP tool activity.

## What it changes

- Replaces the starter Vite screen with the Twiggy Genie chat workspace.
- Adds profile-based demo access, account sign-in/sign-up, chat, visible MCP tool activity, a live REST-backed cart, quantity changes, item removal, address entry, and checkout confirmation through the existing Genie consent flow.
- Adds a persistent light/night mode toggle to the authentication and workspace screens, and revokes the server token on sign-out.
- Adds `POST /api/agent/chat/stream`. The existing `POST /api/agent/chat` endpoint and its response contract remain unchanged.
- The stream emits real tool-start and tool-complete events, then the completed assistant response. The current Gemini client is non-streaming, so assistant text is delivered as a final event rather than token-by-token.
- Configures Vite to proxy `/api` to `http://127.0.0.1:8000` during development.

## Apply on Windows

1. Extract the ZIP into the project root (`twiggy-genie`), allowing the `frontend` files to overwrite the Vite starter files.
2. From the project root, run:

   ```powershell
   python .\backend_patch\apply_backend_patch.py
   ```

   The script validates all source anchors before changing either backend file and creates `.before_webapp_sse.bak` backups.

3. Install/check the frontend:

   ```powershell
   cd .\frontend
   npm install
   npm run build
   npm run lint
   ```

4. Start the backend in a separate PowerShell window:

   ```powershell
   cd "$HOME\OneDrive\Desktop\twiggy-genie\backend"
   .\.venv\Scripts\Activate.ps1
   $env:PYTHONPATH = "$PWD\src"
   python -m uvicorn twiggy_genie.main:app --host 127.0.0.1 --port 8000 --reload --app-dir src
   ```

   If the virtual environment is already active, do not activate it again.

5. Start the frontend in another PowerShell window:

   ```powershell
   cd "$HOME\OneDrive\Desktop\twiggy-genie\frontend"
   npm run dev
   ```

6. Open the local URL Vite prints (normally `http://127.0.0.1:5173`). Choose **Try the demo** to create a challenge evaluation profile, or sign in/create an account.

## Safety/checkout behaviour

- The cart is loaded and mutated only through authenticated backend REST routes.
- The checkout button asks Genie to prepare a preview. It does not call the order-placement endpoint directly.
- The confirmation buttons send separate `YES` or `NO` chat turns to the existing backend consent handler. High-value orders retain the backend's separate second confirmation requirement.
- An address can be added from the cart panel. Account sign-up also supports an optional address.

## Notes

- Session bearer tokens are kept in `sessionStorage`, not embedded in source code.
- The chat messages are held in the browser for the current page session. The backend persists conversation turns, but this bundle does not add a conversation-history listing API.
- The frontend intentionally does not expose raw tool arguments or tool outputs in the activity timeline.

## MCP Server & Test Token (`POST /api/eval/token`)

The Twiggy MCP server is exposed via Streamable HTTP at `http://127.0.0.1:8000/mcp` and requires a per-user Bearer token.

### Generate a Test Token

```powershell
$body = '{"diet":"veg","allergens":["peanut"],"city":"Pune","budget":500}'
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/eval/token -Method Post -ContentType 'application/json' -Body $body
```

This creates a fresh user with the specified profile and returns `{"token": "..."}`, which can be passed as `Authorization: Bearer <token>` to `/mcp` (or any authenticated REST endpoint).

### Exposed MCP Tools
`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

## Evaluation Benchmark (25 Intents)

Run the end-to-end 25-intent evaluation script from `backend/`:

```powershell
cd backend
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe scripts\evaluate_25_intents.py
```

Latest results (`scripts/evaluation_25_gemini_3_5_flash_lite_report.md`):
- **Evaluated**: 25/25 intents (0 interrupted)
- **Outcome**: 18 PASS, 7 PARTIAL, 0 FAIL
- **Full case success rate**: 72.00%
- **Check pass rate**: 100.00% (0 policy-check failures)
- **Average tool calls**: 2.96
- **Average latency**: 17.51s
- **LLM cost**: unavailable (token usage not instrumented)

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full system architecture and guardrail design.
