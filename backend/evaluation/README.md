# Twiggy evaluation

Run from `backend` using the existing Python environment. The runner starts a local FastAPI process and creates a randomly named, disposable PostgreSQL schema in a **local dedicated** database. It imports the supplied catalog, creates a fresh user through `/api/eval/token` for each scenario, and removes only its own schema when finished. The development database URL is never used as a fallback.

Set `EVAL_DATABASE_URL` to a local `postgresql+psycopg://.../twiggy_eval` database. Its name must end in `_eval` or `_test`, and the URL must not contain query parameters. Create the database beforehand with a user permitted to create schemas. Configure the existing `GEMINI_API_KEY` and `GEMINI_MODEL` in `backend/.env`. Live requests use your Gemini quota and may incur charges.

```powershell
cd backend
$env:EVAL_DATABASE_URL = 'postgresql+psycopg://USER:PASSWORD@localhost:5432/twiggy_eval'
python -m evaluation.run --limit 2
python -m evaluation.run
python -m evaluation.run --case E40 --allow-test-orders
```

`--allow-test-orders` permits explicitly marked confirmation, tracking and cancellation cases to create test orders in the disposable schema. Without it those cases are skipped. `--case` can be repeated. `--catalog` selects a directory containing validated `restaurants.json` and `dishes.json`. `--output` changes the report directory.

The supplied catalog does not define dish availability. For repeatable unavailable-dish cases the evaluation schema marks every tenth dish, sorted by ID, unavailable. This does not alter the source files or other schemas. Each user receives a synthetic delivery point at an eligible restaurant's coordinates.

Reports are written to `evaluation/reports/report.json` and `report.md`. They contain scenario IDs, tool names, timings, classifications and scored findings. They exclude tokens, submitted addresses and raw model replies. Three consecutive Gemini failures stop the run and mark remaining scenarios skipped to avoid repeated quota consumption.

## Scoring

Task success is passed divided by attempted scenarios. Skips are excluded. A missing expected tool, unexpected write, tool error, failed assertion or unverifiable required constraint fails the scenario. Expected tool lists specify acceptable primary tools for each turn. Tool selection rate is the fraction of turns with a nonempty expectation that used an expected tool successfully without an unexpected write.

Constraint violation rate is the fraction of constraint-checked scenarios with a recorded violation. Catalog IDs and structured search/cart results are used where available. Displayed dish names are matched to menu results; ambiguous names and model prose limit this heuristic. Constraints without evidence are reported as unverified and fail the scenario. Cross-contact cannot be determined from catalog allergen lists.

Average tool calls uses actual activity entries for passed scenarios. Latency includes every attempted chat HTTP request, including failed requests, and excludes fixture setup. Gemini and backend failure counts are per chat turn. Tool errors are counted separately. Fixture creation and any setup conversations are excluded from metrics.
