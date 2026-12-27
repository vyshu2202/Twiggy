# Twiggy

Twiggy is a food-ordering platform with a React storefront, PostgreSQL database, Commerce and account APIs, a remote MCP server and the Genie backend.

## Stack

React and Vite power the web interface. FastAPI hosts the Commerce API and the remote MCP endpoint. SQLAlchemy and PostgreSQL store application data. Gemini powers Genie. The intended deployments are Vercel for the frontend and Render for the backend.

## Repository

- `frontend/` contains the React application, Vite configuration and public environment settings.
- `backend/app/` contains the FastAPI entry point and shared settings.
- `backend/app/commerce/` will own business rules and HTTP routes.
- `backend/app/mcp_server/` will contain thin MCP tool adapters.
- `backend/app/genie/` contains Genie conversation orchestration.
- `backend/app/db/` will contain SQLAlchemy models and session management.
- `backend/tests/` will contain backend tests.
- `ARCHITECTURE.md` describes the planned boundaries and request flows.

## Local setup

Use Python 3.10 or newer, Node.js 20 or newer and PostgreSQL.

From the repository root, open PowerShell and run

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
#
# Edit .env with your PostgreSQL URL and TOKEN_SECRET before continuing.
python -m alembic upgrade head
python -m app.db.importer
python -m uvicorn app.main:app --reload --port 8000
```

The API health check is at http://localhost:8000/health and interactive API documentation is at http://localhost:8000/docs. If PowerShell blocks activation, run `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` and `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000` directly.

In a second PowerShell window from the repository root, run

```powershell
Set-Location frontend
if (!(Test-Path .env)) { Copy-Item .env.example .env }
npm ci
npm run dev
```

Open http://localhost:5173. Run `npm test` and `npm run build` in the frontend directory to check the UI tests and production build.

## Configuration

Environment templates are provided for both services:

| File | Purpose |
| --- | --- |
| `backend/.env.example` | Backend database, Gemini, MCP, authentication, confirmation, delivery and CORS settings |
| `frontend/.env.example` | Public backend API URL for Vite |

Copy the example files to `.env` in their respective directories. Backend settings include the PostgreSQL SQLAlchemy URL, Gemini API key, environment name and allowed frontend origin. Frontend settings contain the public API base URL. Never put secrets in variables prefixed with `VITE_`, since they are included in the browser bundle. Never commit real environment files.

The frontend requires a running backend and populated catalog. Set `VITE_API_BASE_URL=http://localhost:8000` in `frontend/.env`. Set `FRONTEND_ORIGIN=http://localhost:5173` in `backend/.env` and configure `DATABASE_URL` and a private `TOKEN_SECRET` of at least 32 characters. Genie additionally requires `GEMINI_API_KEY` and an accessible `GEMINI_MODEL` in the backend environment. Restart Vite after changing its environment variables.

## Dependencies

Backend dependencies are listed in `backend/requirements.txt`. They include FastAPI, Uvicorn, SQLAlchemy, Psycopg, Pydantic Settings, python-dotenv, the official MCP SDK and Google Gen AI SDK. Frontend dependencies are React, React DOM, Vite and the Vite React plugin. npm generates a lockfile during installation.

## Deployment plan

Deploy `frontend/` to Vercel with `npm run build` and output directory `dist`. Set `VITE_API_BASE_URL` to the Render service URL. Deploy `backend/` to Render using `python -m pip install -r requirements.txt` as the build command and `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT` as the start command. Configure the database URL, token secret and frontend origin in Render.

## Current scope

| Area | Status |
| --- | --- |
| React storefront | Implemented |
| Account signup, login and profiles | Implemented |
| Restaurant search and menus | Implemented |
| Cart and order checkout | Implemented |
| Order tracking and cancellation | Implemented |
| PostgreSQL schema and Alembic migrations | Implemented |
| JSON/CSV catalog importer | Implemented |
| FastAPI Commerce API | Implemented |
| MCP server and tools | Implemented |
| Genie chat and SSE streaming | Implemented |
| Gemini integration | Implemented; requires API credentials and quota |
| Evaluation harness and reports | Implemented; live 52-scenario run depends on Gemini quota |
| Frontend automated tests | Implemented |
| Backend automated tests | Implemented; database-dependent tests require dedicated `_test` databases |

See [ARCHITECTURE.md](ARCHITECTURE.md) for behavior and boundaries.

## Database setup and import

Create a PostgreSQL database and set `DATABASE_URL` in `backend/.env` to a SQLAlchemy URL such as `postgresql+psycopg://USER:PASSWORD@localhost:5432/twiggy`. URL-encode special characters in credentials. Use your own credentials and keep the file out of Git.

From `backend/` with the virtual environment activated

```powershell
python -m alembic upgrade head
python -m app.db.importer --validate-only
python -m app.db.importer
python -m app.db.importer
python -m alembic check
python -m unittest discover -s tests -v
```

The importer defaults to the original `twiggy_genie_v1/*.json` files. Use `--format csv` for their CSV equivalents or `--directory PATH` for another directory. It validates records and references before opening a transaction. Any invalid record aborts the import with its position. PostgreSQL upserts by the supplied IDs, so reruns update catalog fields and preserve any existing dish availability setting. It does not delete records absent from the input. Original files are read only.

The integration test expects the supplied catalog in a dedicated test database. It creates test users and orders inside a rolled-back transaction. `alembic downgrade base` removes the schema and its data, so use it only on a disposable database.

The supplied dataset has no dish availability field. By default, new dishes have NULL (unknown) availability. Set `SIMULATION_CATALOGUE_MODE=true` only for the hackathon simulation to make newly imported dishes available. Reimports preserve existing availability, including NULL and FALSE. Restaurant preparation time can be derived from its dishes' `prep_minutes`. The actual dish data includes spice level 0, which the schema accepts. `intents.json` is evaluation data and is not imported.

The initial PostgreSQL 17.10 verification passed with 120 restaurants, 3,000 dishes, zero rejected records, duplicate IDs or orphan dishes, and 25 dishes per restaurant. A second import kept the same counts. Alembic reported no schema drift and the relationship integration test passed.

## Commerce API

Run from `backend/` after installing dependencies and configuring `DATABASE_URL`.
Apply `python -m alembic upgrade head` and import the catalog as described above.
Set `TOKEN_SECRET` to a private random value of at least 32 characters. Generate
one with `python -c "import secrets; print(secrets.token_urlsafe(48))"` and
put it in `.env`. Never commit it. The API validates HS256 JWT bearer tokens
with a numeric user ID in `sub` and a required `exp` claim. The referenced
user and profile must exist. Obtain a token through signup, login or the
evaluation endpoint.

The source catalog has no availability flags. Set verified dish availability
explicitly using `python -m app.db.availability available --ids D0001 D0002`.
Unknown and unavailable dishes are excluded from menus and ordering. Restaurant
opening status, dietary and allergen checks, and order confirmation remain enforced.

For the simulated hackathon catalogue only, set `SIMULATION_CATALOGUE_MODE=true`
in the backend environment. This assumes inventory for newly seeded dishes and
does not verify real-world stock. To fill unknown values on an existing seed,
run these commands from `backend/` against the intended simulation database.
Review the dry-run count before applying and take a database backup first.

```powershell
$env:SIMULATION_CATALOGUE_MODE = 'true'
# Configure DATABASE_URL in the environment or backend/.env first.
python -m app.db.simulation_availability --expected-host localhost --expected-database twiggy
python -m app.db.simulation_availability --expected-host localhost --expected-database twiggy --apply
```

The backfill validates the supplied catalog and updates only NULL values whose
dish and restaurant IDs match it, in one transaction. It preserves TRUE and FALSE
and is safe to rerun. Writes require an explicit expected host and database and
a configured `DATABASE_URL` (environment or backend/.env). The configured host
and connected database name are checked before the update. For an external
production connection, follow the protected procedure in [DEPLOYMENT.md](DEPLOYMENT.md)
and use `--require-remote`. Use `--directory PATH` and `--format csv` for a
different validated seed. Simulation mode does
not change checkout validation or restaurant opening status. For real inventory,
leave it disabled and record verified availability separately. The older
`availability --all` command overwrites every dish and should not be used for
this backfill.

Start the API with `python -m uvicorn app.main:app --reload`. Open
http://localhost:8000/docs for request schemas.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /health | Health check |
| GET | /api/restaurants | Search |
| GET | /api/restaurants/{restaurant_id} | Restaurant details |
| GET | /api/restaurants/{restaurant_id}/menu | Available dishes |
| GET | /api/cart | Create or retrieve own cart |
| POST | /api/cart/items | Add a dish and quantity |
| PATCH | /api/cart/items/{dish_id} | Set quantity |
| DELETE | /api/cart/items/{dish_id} | Remove dish |
| POST | /api/orders/preview | Preview with address_id |
| POST | /api/orders | Place with confirmation_id and confirmed |
| GET | /api/orders/{order_id} | Track own order |
| POST | /api/orders/{order_id}/cancel | Cancel eligible order |
| POST | /api/orders/{order_id}/advance | Advance own order one stage in development/test |

Search requires `city` and accepts `cuisine`, `diet`, repeated `allergens`,
`budget` (maximum matching dish price), `rating` (minimum), `max_eta`,
`lat` and `lng`. ETA filtering requires destination coordinates. Restaurant
results include opening status. Search and menu endpoints are public. Cart and
order routes require `Authorization: Bearer <token>`.

For development with an existing user, set `$env:TWIGGY_USER_ID` to their ID
and issue a short-lived token from the same backend environment.

```powershell
$token = python -c "import os,time,jwt; from app.config import settings; print(jwt.encode({'sub':os.environ['TWIGGY_USER_ID'],'exp':int(time.time())+3600},settings.token_secret,algorithm='HS256'))"
$headers = @{ Authorization = "Bearer $token" }
Invoke-RestMethod http://localhost:8000/api/cart -Headers $headers
```

### Commerce behavior

Routers validate HTTP input and inject the authenticated user and transaction
scoped SQLAlchemy session. The repository handles ownership and row locks.
The service owns dietary, allergen, opening, availability and state checks.
Pricing uses Haversine distance, a configurable base fee and per-kilometre
fee, plus preparation time, travel at configured speed and overhead. Set
`DELIVERY_*` values in `.env`. Delivery addresses can be saved and ordered
with just street address and city (using a standard base delivery estimate);
latitude and longitude are optional for exact distance-based fees and ETA.
Each cart supports one restaurant.

Preview stores a temporary, user-owned confirmation with a cart revision,
address, prices and quote. Place with `confirmed: true`. For totals above
₹2,000 also send `high_value_confirmed: true` after obtaining additional
confirmation. Placement revalidates the quote, consumes the ID and clears
the cart in one transaction. Edits invalidate earlier previews even if the
original quantities are restored. Cancellation is allowed while PLACED or
ACCEPTED.

Run `python -m app.commerce.simulator --watch --interval 30` in a separate
development terminal to advance active orders one stage per tick. Omit
`--watch` for one tick. The simulator is disabled outside development/test.

### Commerce tests

Set `TEST_DATABASE_URL` to a disposable PostgreSQL database URL with permission
to create schemas, then run

```powershell
python -m unittest discover -s tests -p test_commerce.py -v
```

Tests create and remove a randomly named schema with isolated fixtures. They
skip when `TEST_DATABASE_URL` is unset. The separate `test_database.py` uses the
same variable, requires a seeded database whose name ends in `_test`, and checks
the imported catalog; it never falls back to the general `DATABASE_URL`.

## Accounts and evaluation tokens

Configure `DATABASE_URL` and a private `TOKEN_SECRET` of at least 32 characters
in `backend/.env`. Generate a secret with
`python -c "import secrets; print(secrets.token_urlsafe(48))"`. Run
`python -m alembic upgrade head` and start the API from `backend/` with
`python -m uvicorn app.main:app --reload`.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | /api/auth/signup | Create account and return token |
| POST | /api/auth/login | Authenticate and return token |
| GET | /api/auth/me | Current user, profile and addresses |
| GET | /api/profile | Read own profile |
| PATCH | /api/profile | Update selected profile fields |
| GET, POST | /api/profile/addresses | List or create own addresses |
| GET, PUT, DELETE | /api/profile/addresses/{address_id} | Read, replace or delete own address |
| POST | /api/eval/token | Create a fresh evaluation user and return token |

Signup accepts the following JSON

```json
{
  "email": "student@example.com",
  "password": "choose-a-long-password",
  "profile": {
    "city": "Hyderabad",
    "diet": "veg",
    "allergens": ["peanuts"],
    "default_budget": 500
  }
}
```

Login accepts `{"email":"student@example.com","password":"choose-a-long-password"}`.
Signup and login return `{"token":"..."}`. Send the token in the
`Authorization: Bearer <token>` header for profile and Commerce routes.
Tokens expire after `TOKEN_TTL_MINUTES` (default 60). Passwords are hashed
with scrypt and are never returned.

### Test logins

The repository does not include a pre-seeded demo account or password. Create
an isolated test account through signup before login:

```powershell
$body = @{
    email = "test.student@example.com"
    password = "test-password-123"
    profile = @{
        city = "Hyderabad"
        diet = "veg"
        allergens = @("peanuts")
        default_budget = 500
    }
} | ConvertTo-Json -Depth 5

$signup = Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/auth/signup" `
    -ContentType "application/json" -Body $body
$token = $signup.token
```

If signup reports that the account already exists, use login instead:

```powershell
$loginBody = @{
    email = "test.student@example.com"
    password = "test-password-123"
} | ConvertTo-Json

$login = Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/auth/login" `
    -ContentType "application/json" -Body $loginBody
$token = $login.token
```

For a disposable account with no password, use `POST /api/eval/token` with the
evaluation JSON shown below. Evaluation requests always create a fresh user.

For a partial profile update, send e.g. `{"diet":"jain","default_budget":750}`.
Create a delivery address with `{"address":"12 Example Road","city":"Hyderabad"}`
(optional `"lat":17.4,"lng":78.5` for exact distance-based delivery fees and ETA).

The evaluation endpoint accepts this exact request shape

```json
{"diet":"veg","allergens":["peanuts"],"city":"Hyderabad","budget":500}
```

It returns `{"token":"generated-token"}`. Every request creates a new user,
including repeated requests with the same profile. Supported diets are
`veg`, `nonveg`, `jain` and `eggetarian`. Evaluation users can use the Commerce
API and create addresses using their token. They have no password for login.
The evaluation endpoint is public for automated evaluation. Apply suitable
rate limiting or deployment access controls before exposing it to the internet.

### Account tests

Create a separate disposable PostgreSQL database with a name ending in
`_test`. Set `AUTH_TEST_DATABASE_URL` to its SQLAlchemy URL and run from
`backend/`

```powershell
$env:AUTH_TEST_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/twiggy_auth_test"
python -m unittest discover -s tests -p test_accounts.py -v
```

Tests create and remove a random schema in that test database. They skip
when the variable is unset and do not use the development database URL.

## Remote MCP server

The official Python MCP SDK serves stateless Streamable HTTP at
`http://localhost:8000/mcp`. On Render use
`https://YOUR-SERVICE.onrender.com/mcp`. The same FastAPI process hosts Commerce
and MCP. No separate MCP process or stdio command is needed.

From `backend/` with the virtual environment active

```powershell
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000
```

Configure `DATABASE_URL` and `TOKEN_SECRET` in `.env`. Use signup, login or
`POST /api/eval/token` to obtain a token. The client must send
`Authorization: Bearer <token>` on every HTTP request. The server validates
the JWT and user through the same authentication code as Commerce.

The SDK checks Host and Origin headers. On Render, `RENDER_EXTERNAL_HOSTNAME`
is included automatically. For another hostname, set `MCP_ALLOWED_HOSTS` to
a JSON array including that hostname and any local hosts you need. Set
`MCP_ALLOWED_ORIGINS` to a JSON array of trusted browser origins if needed.
Use HTTPS remotely and set `APP_ENV=production` on Render. Keep secrets in
the deployment environment. Configure rate limiting and restrict the public
evaluation endpoint before public exposure.

### Tools

| Tool | Arguments |
| --- | --- |
| search_restaurants | city, optional cuisine, diet, min_rating, max_price, max_eta, address_id |
| get_menu | restaurant_id |
| add_to_cart | restaurant_id, dish_id, quantity |
| view_cart | optional address_id |
| preview_order | address_id |
| place_order | confirmation_id, confirmed, optional high_value_confirmed |
| track_order | order_id |
| cancel_order | order_id |

ETA and delivery totals use an owned geocoded address. When no address ID is
given for an ETA search or nonempty cart, the first owned geocoded address is
used. Dish descriptions are null because the catalog has no description field.
Restaurant descriptions are untrusted catalog text. Obtain explicit user
confirmation before calling `place_order` and additional confirmation above
₹2,000. Backend checks remain authoritative.

### Connect an external client

Configure a Streamable HTTP MCP connection with the URL above and the bearer
header. Clients must support custom authorization headers. Clients that require
an OAuth discovery and authorization flow need an OAuth integration, which is
not provided here. Avoid putting tokens in URLs or committed client files.

For example, with `TWIGGY_TOKEN` set privately in the client environment, the
official SDK can connect using

```python
import asyncio
import os
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

async def main():
    headers = {"Authorization": "Bearer " + os.environ["TWIGGY_TOKEN"]}
    async with httpx.AsyncClient(headers=headers) as http:
        async with streamable_http_client("http://localhost:8000/mcp", http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                print((await session.list_tools()).tools)
                result = await session.call_tool("search_restaurants", {"city": "Hyderabad", "min_rating": 4})
                print(result.structuredContent)

asyncio.run(main())
```

Example tool arguments and response shapes

```json
{"restaurant_id":"R001","dish_id":"D0001","quantity":1}
```

`add_to_cart` returns a `cart` object and a `restaurant` summary. After
`preview_order` with `{"address_id":1}`, send the returned confirmation ID
to `place_order` with `{"confirmation_id":"RETURNED_ID","confirmed":true}`.
Include `high_value_confirmed: true` only after additional user confirmation
when the preview requires it. IDs and availability depend on your database.

An illustrative `get_menu` response is

```json
{
  "restaurant": {"id": "R001", "name": "Chaat Hub 1", "is_open": true},
  "dishes": [
    {
      "id": "D0001", "restaurant_id": "R001", "name": "Mysore Masala Dosa",
      "veg_type": "veg", "jain_friendly": false, "allergens": [],
      "price": "343.00", "prep_minutes": 10, "rating": "4.10",
      "available": true, "description": null
    }
  ]
}
```

### MCP tests

Set `MCP_TEST_DATABASE_URL` to a disposable PostgreSQL database whose name ends
in `_test`, then run

```powershell
python -m unittest discover -s tests -p test_mcp.py -v
```

Tests use an isolated schema and a temporary loopback Uvicorn process. They
skip when the variable is unset. Account and Commerce regression tests use
their separately documented test database variables.

## Genie

Genie uses the Google Gen AI Python SDK. Set `GEMINI_API_KEY` and
`GEMINI_MODEL` (default `gemini-3.6-flash`) in `backend/.env`.
`GEMINI_TIMEOUT_MS` bounds each request and `GEMINI_RETRIES` bounds additional
generation attempts. Keep the API key in the backend environment.

Genie connects to the existing MCP endpoint using the requesting user's bearer
token. By default it calls `http://127.0.0.1:$PORT/mcp` with port 8000 when
`PORT` is unset. Set `MCP_SERVER_URL` if using a different port or a separate
trusted MCP deployment. Use HTTPS for remote URLs.

From `backend/` with the virtual environment active

```powershell
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000
```

The database, token secret and catalog availability must be configured as
described above. Create a delivery address with coordinates for order previews.
Sign up or log in to obtain a bearer token.

### Chat API

`POST /api/genie/chat` requires the bearer header. Send

```json
{"message":"Find vegetarian restaurants in Hyderabad","conversation_id":null}
```

Omit `conversation_id` on the first turn or send null. Reuse the returned ID
on subsequent turns. The response contains `conversation_id`, `message`,
`tool_activity` and `confirmation_stage`. Activity entries contain `name`,
`result` and `is_error`. Use the structured results to display cart and order
details. User IDs are derived from the token.

For a preview, Genie displays the quote and asks for `confirm order`. A vague
“yes” does not place an order. Above ₹2,000, the user must then send
`confirm high value order`. An intervening message invalidates the pending
confirmation. If placement is rejected, Genie requests a fresh preview and
asks again. If the connection fails during placement, check the cart or order
status before retrying.

`POST /api/genie/reset` clears a conversation. Send
`{"conversation_id":"UUID_FROM_CHAT"}` with the same bearer token.
Conversations are isolated by verified user and ID, bounded by
`GENIE_MAX_SESSIONS` and `GENIE_HISTORY_TURNS`, and expire after
`GENIE_SESSION_TTL_SECONDS`. State is process-local and is lost on restart.
Run one Uvicorn worker for this implementation. Multiple instances require
shared conversation storage or session routing.

### Genie tests

```powershell
python -m unittest discover -s tests -p test_genie.py -v
$env:GENIE_TEST_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/twiggy_genie_test"
python -m unittest discover -s tests -p test_genie_integration.py -v
```

The integration test requires a disposable database ending in `_test`. It
creates an isolated schema and a temporary Uvicorn process for real MCP
calls. Model responses are scripted, so these tests do not use a Gemini API key
or incur model charges.

## React storefront

The storefront includes a landing page, city and cuisine discovery, dietary,
rating, price and ETA filters, restaurant menus, cart editing, explicit order
review and confirmation, order tracking and cancellation, account and address
editing, and a multi-turn Genie panel. The panel calls the existing Genie API
and displays tool activity and returned cart or order summaries.

Start the backend using the setup above, then run these commands from the
repository root in a second PowerShell window

```powershell
Set-Location frontend
if (!(Test-Path .env)) { Copy-Item .env.example .env }
npm ci
npm run dev
```

Open http://localhost:5173. The only frontend environment variable is the
public `VITE_API_BASE_URL`, normally `http://localhost:8000`. For deployment,
set it to the backend URL and set the backend `FRONTEND_ORIGIN` to the exact
frontend origin. Keep Gemini and database credentials on the backend.

For ordering, add a delivery address (street address and city) in Profile;
GPS location or manual coordinates are optional for exact distance-based fees
and ETA.
Review creates a temporary preview. Placing the order requires an explicit
confirmation and a second confirmation when the backend flags a high-value
order. The backend validates the confirmation and current cart.

The catalog must have available dishes for restaurants to appear. For actual
inventory, set verified values with `python -m app.db.availability available --ids DISH_ID`.
For a simulated catalogue, use the opt-in mode and NULL-only backfill described
in the Commerce API section above.

The existing menu API returns available dishes only and has no category or
image fields. The UI groups menus by dietary classification and uses
illustrative food photography from Unsplash. Restaurant and dish name search
is performed in the client over the returned restaurants and their menus.
Order tracking accepts an order number and remembers orders placed in the
current browser session because the API has no order-list endpoint.
The browser session holds the bearer token in session storage until sign-out
or the session ends.

Run frontend checks from `frontend/`

```powershell
npm test
npm run build
```

The frontend tests use isolated in-memory response fixtures. The backend
regression commands and dedicated test database variables are documented
in the sections above. Real Gemini responses require a configured API key.

`POST /api/genie/chat/stream` streams Server-Sent Events (`tool`, `delta`,
`done`, `error`) so the web app displays live tool-call badges and streamed
reply text while enforcing all backend guardrails before output completes.
`POST /api/genie/chat` remains available for synchronous callers and evals.
Genie also supports Hinglish requests (`"do plate"`, `"300 ke andar"`,
`"spicy kam"`, `"bina peanuts"`, `"cart dikhao"`, `"order confirm karo"`),
browser voice input/output in the web UI, a live cart bar inside the chat
drawer, and time-of-day quick suggestions.

### Evaluation results (M6)

The reproducible harness lives in `backend/evaluation/run.py` with **52
scenarios** in `backend/evaluation/scenarios.json` (covering discovery, diet,
allergens, budget, ETA, spice, prompt injection, high-value confirmation,
tracking, and cancellation). It reports task success, constraint violation
rate, tool selection rate, average tool calls, latency, token usage, and
estimated cost (when `GEMINI_INPUT_COST_PER_MILLION` and
`GEMINI_OUTPUT_COST_PER_MILLION` are configured).

Latest recorded run (`backend/evaluation/reports/report.md`, `2026-12-25`,
model `gemini-3.6-flash`):

| Metric | Value |
| --- | --- |
| Scenarios attempted | 2 (`E01`, `E02` smoke test) |
| Passed / Failed / Skipped | 0 / 2 / 0 |
| Task success rate | 0.0% |
| Average response latency | 511.99 ms |
| Gemini failures | 2 (`HTTP 429` quota limit) |
| Backend / MCP tool errors | 0 / 0 |
| Estimated cost | N/A (run after configuring quota & pricing vars) |

To complete the ≥ 25-scenario run once Gemini quota is available, run from
`backend/` with a dedicated local `*_eval` database:

```powershell
$env:EVAL_DATABASE_URL = 'postgresql+psycopg://USER:PASSWORD@localhost:5432/twiggy_eval'
$env:GEMINI_INPUT_COST_PER_MILLION = '0.10'
$env:GEMINI_OUTPUT_COST_PER_MILLION = '0.40'
python -m evaluation.run --allow-test-orders
```

Then replace the table above with the generated `evaluation/reports/report.md`
numbers.

### Gemini connectivity check

From `backend/` with the virtual environment active, run

```powershell
python -m app.genie.check
```

This checks model access and text generation without invoking MCP tools.
It makes a billable API request. Generation retries are limited to transient
failures and never repeat MCP actions. Quota and configuration failures are
returned without retrying.

## AI usage log

Development AI tools and outputs should be disclosed without assuming that AI
generated code is production-ready.

| Date | Tool | Usage | Human review |
| --- | --- | --- | --- |
| 2026-12-27 | Copilot SDK in VS Code | Architecture analysis, README documentation, implementation guidance, testing guidance and code review assistance | Required; maintainers run builds and tests and review every change |
| 2026-12-25 or earlier | Google Gemini API | Genie model responses and evaluation smoke runs | Live calls require backend credentials and quota; evaluation results are recorded in `backend/evaluation/reports/` |

The application uses Gemini only as the runtime AI service for Genie. It does
not send the bearer token to Gemini. AI-generated responses are not authority
for Commerce actions: availability, ownership, cart revision, price, expiry,
dietary restrictions and explicit confirmation are validated by the backend.
