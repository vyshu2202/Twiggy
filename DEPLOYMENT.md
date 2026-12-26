# Deploy Twiggy

## Prerequisites

Push the project, including `twiggy_genie_v1`, to your Git hosting provider. Keep local `.env` files out of Git. You need Render and Vercel accounts, a production PostgreSQL instance, and a Gemini API project with sufficient quota.

## PostgreSQL

Create a separate production PostgreSQL database in Render. Use its internal connection URL for the Render backend when both services share a region. The application accepts standard `postgresql://` URLs and selects the installed psycopg driver automatically. Enter the URL in the backend environment settings.

The backend runs Alembic migrations at startup. For a separately managed migration run, use the production database URL in `DATABASE_URL` and run from `backend`.

```bash
python -m alembic upgrade head
python -m alembic current
python -m app.db.importer --validate-only
python -m app.db.importer
```

Run the import once against the production database from a machine that can reach it. For an external connection, use the database provider's external connection URL. The importer is idempotent by ID. It preserves existing dish availability. New dishes have unknown availability until explicitly set. Review the catalog and set availability for approved dish IDs.

```bash
python -m app.db.availability available --ids D0001 D0002
```

Use actual approved IDs. Verify the importer's restaurant, dish and orphan counts. Check availability in PostgreSQL before opening ordering.

## Render backend

Create a Blueprint from `render.yaml`, or create a Python web service with the repository root as its root directory. The build command installs `backend/requirements.txt`. The start command runs migrations and launches Uvicorn on Render's assigned port. The readiness path is `/ready`, which checks PostgreSQL. `/health` reports process health.

Set `DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `TOKEN_SECRET`, `FRONTEND_ORIGIN` and `APP_ENV` in the service's environment settings. Use `production` for `APP_ENV`. Keep credentials in the hosting dashboard. The Blueprint uses a free web service for initial setup. For a paid service, move migrations to Render's pre-deploy command and remove them from the start command. This is preferable for multiple instances.

The Genie client defaults to the same backend's `/mcp` using the service port. Leave `MCP_SERVER_URL` unset for the single-service setup. The public MCP URL is the backend URL followed by `/mcp`.

## Vercel frontend

Import the repository into Vercel and select `frontend` as the root directory. The Vite preset builds `dist`. Set `VITE_API_BASE_URL` to the public Render backend URL in Vercel's production environment, then deploy. The frontend reads this value at build time. Redeploy after changing it. Set the backend's `FRONTEND_ORIGIN` to the deployed frontend origin and redeploy the backend.

Only public frontend configuration belongs in variables prefixed `VITE_`.

## Verification

1. Open `/health` and `/ready` on the backend. The latter returns `{"status":"ready"}` when PostgreSQL responds.
2. Open `/docs` and confirm the restaurant and menu endpoints return the imported catalog.
3. Open the frontend, use a dedicated test account, and check profile, address and cart behavior.
4. Run `python -m app.genie.check` in the backend environment to check live Gemini generation. This consumes Gemini quota.
5. Try a Genie search and a follow-up in the same conversation. Check the displayed tool activity.
6. Review a test cart preview. Place an order only after explicit confirmation and use only a dedicated test account for tracking and cancellation.

## Troubleshooting

- A failed migration needs the production database connection and migration logs checked before retrying.
- An empty menu may mean the import has not run or dish availability has not been set.
- A frontend still calling localhost needs the Vercel production variable set and a new build.
- Gemini 429 indicates a rate or quota limit. Check the Google project quota. Temporary 503/504 responses can also occur.
- Genie sessions are process-local. A restart clears conversation history, and multiple backend instances do not share sessions.
