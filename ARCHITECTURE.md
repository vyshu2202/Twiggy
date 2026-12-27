# Twiggy architecture

## Deployment and boundaries

The system uses one FastAPI service on Render with a Commerce API and an MCP sub-application mounted at `/mcp`. Both share the same Commerce service layer and PostgreSQL database. Keeping one backend deployment reduces operational work during the hackathon. Separate Python modules preserve clear boundaries.

The React app on Vercel calls the backend for authentication and Genie chat. Genie runs server-side, keeping the Gemini key private. Genie acts as an MCP client of the same Streamable HTTP endpoint used by external assistants. Forward the authenticated user's bearer token to MCP for each request. The MCP server validates it and passes the user identity into Commerce services. External clients connect directly to the public MCP URL using a bearer token. Confirm the client supports custom bearer headers.

```text
React -> FastAPI Genie -> MCP /mcp -> Commerce services -> PostgreSQL
External MCP client ------> MCP /mcp -> Commerce services -> PostgreSQL
React -> FastAPI authentication and profile routes -> Commerce services
```

![alt text](<Twiggy System Architecture Infographic.png>)
## Responsibilities

Commerce owns validation, permissions, transactions and persistence. MCP tools validate their input shapes and invoke Commerce operations. They never query the database directly. SQLAlchemy sessions are scoped to requests or operations and closed after use. Shared settings live in `app/config.py`. Credentials come from environment variables.

## Planned request flow

1. A user signs up or logs in and receives a bearer token. Profile data includes city, delivery address, diet, allergens and default budget.
2. Genie asks clarification questions when the request lacks necessary details. Gemini selects tools and the backend calls MCP with the user's token. The web interface displays messages, tool activity, cart and order details.
3. MCP authenticates the token and routes calls to Commerce. Commerce applies user-specific dietary and allergen restrictions and validates availability.
4. A preview calculates current totals and creates a confirmation ID bound to the user and the order contents. Placement requires explicit user confirmation. Orders above ₹2,000 require additional confirmation. Changed carts or prices require a fresh preview.
5. Commerce persists the order atomically. Tracking reads its status, the simulator advances eligible statuses, and cancellation enforces valid state transitions.

## Tool contract

| MCP tool | Commerce responsibility |
| --- | --- |
| search_restaurants | Filter by city, cuisine, price, rating, ETA and diet |
| get_menu | Return menu dishes and availability |
| add_to_cart | Validate and update the user's cart |
| view_cart | Return the user's cart |
| preview_order | Calculate totals and issue confirmation ID |
| place_order | Validate confirmation and create the order |
| track_order | Return the user's order status |
| cancel_order | Cancel an eligible user-owned order |

Cart updates and removals are available through authenticated Commerce routes. The MCP interface exposes the eight tools above.

## Evaluation endpoint

`POST /api/eval/token` accepts diet, allergens, city and budget, creates a fresh user and returns a token. It accepts veg, nonveg, Jain and eggetarian dietary values with consistent normalization. It uses the same token issuance and validation mechanism as normal login. The token works with Commerce and can be validated by future MCP tools. Decide deployment access controls for this evaluation endpoint before public release.

## Trust and safety

Treat restaurant and menu descriptions as untrusted data. Keep them separate from system instructions, limit their size and never let them authorize actions. Enforce restrictions and confirmation in Commerce independently of model output. Scope carts, confirmations and orders to the authenticated user. Avoid logging tokens, credentials or sensitive profile details.

## Implementation status

The project shell, database layer, catalog importer, Commerce API, authentication, profile management, evaluation token endpoint, simulator, MCP server, Genie backend (including SSE streaming, Hinglish intent parsing, and token/cost tracking), and React storefront (including live cart bar, voice ordering, and time-of-day suggestions) are implemented.

## Walkthrough design notes

- **Why the confirmation ID lives in code:** `place_order` is excluded from the model's callable tools and enforced strictly in `app/commerce/service.py`. Only a valid, unexpired, unconsumed, user-owned `confirmation_id` from `preview_order` with a matching cart revision, address, and price snapshot can place an order. Orders above ₹2,000 require an extra `high_value_confirmed` flag.
- **Ask vs. act:** Genie executes read/discovery calls immediately, asks a clarifying question whenever a dish, restaurant, or address selection is ambiguous, and always pauses after `preview_order` for explicit confirmation (`confirm order`, or `confirm high value order` above ₹2,000).
- **Eval failure example:** The initial smoke run against Gemini Flash (`backend/evaluation/reports/report.md`, `E01` and `E02`) hit `HTTP 429` due to upstream quota limits; retries were restricted to transient failures only (never duplicating MCP writes), and token/cost tracking was added via `usage_tracker` so future full runs (≥ 25 scenarios) report honest token and cost numbers.

## Database relationships

Users have one profile, multiple addresses, one cart and multiple orders. Profiles store city, diet, allergens and budget. Cart items link carts to dishes and enforce unique dishes per cart. Restaurants own dishes through a foreign key. Orders contain order items with a name and price snapshot. Confirmations hold the user, cart, expiry, snapshot and optional resulting order. Future Commerce operations must verify ownership, expiry and explicit confirmation before placement.

Catalog IDs are preserved from the source. Restaurant coordinates, cuisine, opening hours and status, rating and price band are stored on restaurants. Dish classification, Jain flag, allergens, price, preparation time, spice level and rating are stored on dishes. Availability remains unknown when the source does not supply it. Monetary values use fixed precision numeric columns.

## MCP transport and authentication

FastMCP serves stateless Streamable HTTP at `/mcp`. The FastAPI lifespan
starts and stops the SDK session manager. The SDK validates Host and Origin
headers. Configure allowed hosts and origins through environment settings.
Each HTTP request must carry a bearer JWT. Middleware uses the same token
validator as the Commerce API and places the verified user ID in the ASGI
request state. Tool adapters read that state and open a transaction scoped
to the user. Client-supplied user IDs are rejected as unknown arguments.

The adapters call existing Commerce services and repositories for search,
menu, cart, preview, placement, tracking and cancellation. Delivery quotes
use an owned address. The catalog has no dish descriptions, so menu responses
return null for that field. Restaurant descriptions remain untrusted data.
The server instructs clients to treat catalog text as data and obtain explicit
confirmation. Commerce independently checks ownership, expiry, cart revision,
prices and the additional high-value confirmation flag.

## Genie orchestration

The authenticated chat router snapshots the user's profile and address IDs,
then releases its database session. Genie discovers tools over Streamable
HTTP with the user's bearer token. The Google Gen AI SDK receives tool schemas
and a bounded conversation history. The agent validates function arguments
against the discovered schemas and executes allowed calls through MCP.
Catalog descriptions and address text are removed from model input.

Order placement is excluded from the model's callable tools. A successful preview
creates a pending confirmation in the user's conversation. Exact confirmation
messages trigger placement through MCP using the stored ID. High-value orders
require a second, distinct confirmation message. Other messages invalidate
the pending preview. Rejected placement triggers a new preview when possible.
Commerce remains responsible for final ownership, expiry, cart and price checks.

Conversation state is held in a bounded, expiring in-process store keyed by
verified user ID and conversation UUID. Per-conversation locks serialize turns.
The reset endpoint clears that user's history and pending confirmation.
Deploy with one worker until shared state is introduced. The model never receives
the bearer token.
