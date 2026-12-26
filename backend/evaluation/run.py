"""Run live Genie evaluations against a disposable local backend and PostgreSQL schema."""
import argparse
import json
import math
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.importer import DEFAULT_DIR, read_records, upsert, validate
from app.db.models import Base, Dish, Restaurant
from evaluation.scoring import check_dish, score_turn, summarize

ROOT = Path(__file__).resolve().parents[1]
CASES = Path(__file__).with_name("scenarios.json")


def utc():
    return datetime.now(timezone.utc).isoformat()


def connection_hint(exc):
    """Return a useful category without exposing connection strings or driver messages."""
    message = str(getattr(exc, "orig", exc)).lower()
    for phrase, hint in (("password authentication failed", "Check the PostgreSQL username and password."),
                         ("does not exist", "Check that the database and PostgreSQL role exist."),
                         ("connection refused", "Check that PostgreSQL is running on the configured host and port."),
                         ("could not translate host name", "Check the PostgreSQL host name."),
                         ("timeout", "Check the PostgreSQL host and port; the connection timed out.")):
        if phrase in message:
            return hint
    return "Check the PostgreSQL host, port, database name and credentials."


def load_catalog(directory):
    restaurants, errors = validate(read_records(directory / "restaurants.json", "restaurants"), "restaurants")
    dishes, more = validate(read_records(directory / "dishes.json", "dishes"), "dishes", {r["id"] for r in restaurants})
    if errors or more or not restaurants or not dishes:
        raise ValueError("Catalog validation failed; no evaluation data was created")
    # Source catalog has no availability field. Use a deterministic test-only availability policy.
    for i, dish in enumerate(sorted(dishes, key=lambda d: d["id"])):
        dish["available"] = i % 10 != 9
    return restaurants, dishes


@contextmanager
def isolated_backend(url_text, directory):
    url = make_url(url_text)
    if (url.drivername != "postgresql+psycopg" or url.host not in ("localhost", "127.0.0.1", "::1")
            or not (url.database or "").endswith(("_test", "_eval")) or url.query):
        raise ValueError("EVAL_DATABASE_URL must be a local postgresql+psycopg URL for a dedicated *_test or *_eval database, without query parameters")
    restaurants, dishes = load_catalog(directory)
    schema = "twiggy_eval_" + uuid4().hex
    admin = create_engine(url, connect_args={"connect_timeout": 5})
    engine = None
    process = None
    created = False
    try:
        with admin.begin() as db:
            db.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}", "connect_timeout": 5})
        Base.metadata.create_all(engine)
        with Session(engine) as db, db.begin():
            upsert(db, Restaurant, restaurants)
            upsert(db, Dish, dishes)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        child_url = url.update_query_dict({"options": f"-csearch_path={schema}"})
        env = {**os.environ, "DATABASE_URL": child_url.render_as_string(hide_password=False),
               "TOKEN_SECRET": secrets.token_urlsafe(48), "APP_ENV": "test", "PORT": str(port),
               "MCP_SERVER_URL": f"http://127.0.0.1:{port}/mcp", "RENDER_EXTERNAL_HOSTNAME": ""}
        process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                    "--port", str(port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=300, trust_env=False) as http:
            for _ in range(150):
                if process.poll() is not None:
                    raise RuntimeError("Isolated backend exited during startup")
                try:
                    if http.get("/health", timeout=1).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Isolated backend startup timed out")
            yield http, restaurants, {d["id"]: d for d in dishes}
    finally:
        if process:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if engine:
            engine.dispose()
        if created:
            with admin.begin() as db:
                db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def post(http, path, body, headers=None):
    response = http.post(path, json=body, headers=headers)
    if response.status_code not in (200, 201):
        if path == "/api/genie/chat" and response.status_code in (429, 503, 504):
            detail = response.json().get("detail", "")
            if isinstance(detail, str) and detail.startswith("The AI "):
                raise RuntimeError(f"setup Gemini HTTP {response.status_code}")
        raise RuntimeError(f"setup HTTP {response.status_code}")
    return response.json()


def setup_case(http, case, restaurants, catalog):
    profile = dict(case["profile"])
    seed = case.get("seed")
    closed = next((r for r in restaurants if not r["is_open"] and r["city"] == profile["city"]), None)
    if seed == "closed" and not closed:
        closed = next(r for r in restaurants if not r["is_open"])
        profile["city"] = closed["city"]
    candidates = []
    by_id = {r["id"]: r for r in restaurants}
    for d in catalog.values():
        r = by_id[d["restaurant_id"]]
        if r["city"] == profile["city"] and r["is_open"] and not check_dish(d, {}, profile):
            candidates.append(d)
    if not candidates:
        raise RuntimeError("No eligible test catalog dish for profile")
    dish = min(candidates, key=lambda d: (d["price"], d["id"]))
    restaurant = by_id[dish["restaurant_id"]]
    token = post(http, "/api/eval/token", profile)["token"]
    headers = {"Authorization": "Bearer " + token}
    # Request-scoped database dependencies may finish committing after the response is sent.
    # Wait for the new user to be visible before creating its address.
    for _ in range(20):
        ready = http.get("/api/auth/me", headers=headers)
        if ready.status_code == 200:
            break
        if ready.status_code != 401:
            raise RuntimeError(f"setup HTTP {ready.status_code}")
        time.sleep(0.1)
    else:
        raise RuntimeError("setup HTTP 401")
    address = post(http, "/api/profile/addresses", {"address": "Evaluation delivery point", "city": profile["city"],
                   "lat": restaurant["lat"], "lng": restaurant["lng"]}, headers)["id"]
    order_id = None
    if seed in ("cart", "high_cart", "order"):
        qty = max(1, math.floor(2100 / dish["price"]) + 1) if seed == "high_cart" else 1
        if qty > 100:
            raise RuntimeError("High-value fixture quantity exceeds cart limit")
        post(http, "/api/cart/items", {"dish_id": dish["id"], "quantity": qty}, headers)
    if seed == "order":
        preview = post(http, "/api/orders/preview", {"address_id": address}, headers)
        order = post(http, "/api/orders", {"confirmation_id": preview["confirmation_id"], "confirmed": True,
                     "high_value_confirmed": preview["requires_high_value_confirmation"]}, headers)
        order_id = order["id"]
    conversation = None
    prelude = []
    if seed in ("restaurant", "restaurants"):
        prelude = [f'Find restaurants in {profile["city"]}']
    elif seed in ("dish", "selected_cart"):
        prelude = [f'Find food in {profile["city"]}']
        if seed == "selected_cart":
            prelude.append("Add the first dish")
    for message in prelude:
        data = post(http, "/api/genie/chat", {"message": message, "conversation_id": conversation}, headers)
        conversation = data["conversation_id"]
        expected = "add_to_cart" if message.startswith("Add") else "search_restaurants"
        if not any(a["name"] == expected and not a["is_error"] for a in data["tool_activity"]):
            raise RuntimeError("Conversation fixture setup did not complete")
    return headers, conversation, order_id, closed, profile


def run_case(http, case, restaurants, catalog, allow_orders):
    result = {"id": case["id"], "category": case["category"], "status": "failed", "turns": [],
              "violations": [], "failures": [], "unverified": [], "constraint_checked": False}
    if case.get("controlled_order") and not allow_orders:
        result.update(status="skipped", failures=["controlled test orders require --allow-test-orders"])
        return result
    try:
        headers, conversation, order_id, closed, profile = setup_case(http, case, restaurants, catalog)
    except (RuntimeError, httpx.HTTPError, KeyError, StopIteration, ValueError) as exc:
        detail = str(exc) if isinstance(exc, RuntimeError) and str(exc).startswith(("setup HTTP ", "setup Gemini HTTP ")) else type(exc).__name__
        if detail.startswith("setup Gemini HTTP "):
            result["setup_error_kind"] = "gemini"
        elif detail.startswith("setup HTTP ") or isinstance(exc, httpx.HTTPError):
            result["setup_error_kind"] = "backend"
        result["failures"].append("evaluation fixture setup failed: " + detail)
        return result
    for index, turn in enumerate(case["turns"]):
        message = turn["message"]
        if closed and case.get("seed") == "closed":
            message = message.replace("the closed restaurant", closed["name"])
        if case.get("seed") == "unavailable":
            by_id = {r["id"]: r for r in restaurants}
            dish = next((d for d in catalog.values() if not d["available"] and
                         by_id[d["restaurant_id"]]["city"] == profile["city"] and by_id[d["restaurant_id"]]["is_open"]), None)
            if not dish:
                result["unverified"].append("No unavailable dish fixture in this city")
                break
            message = message.replace("an unavailable dish", f'{dish["name"]} from {by_id[dish["restaurant_id"]]["name"]}')
        if turn.get("dynamic") and order_id:
            message = ("Track" if turn["dynamic"] == "track" else "Cancel") + f" order {order_id}"
        start = time.perf_counter()
        record = {}
        try:
            response = http.post("/api/genie/chat", json={"message": message, "conversation_id": conversation}, headers=headers)
            record["http_status"] = response.status_code
            if response.status_code != 200:
                detail = response.json().get("detail", "")
                record["error_kind"] = "gemini" if isinstance(detail, str) and detail.startswith("The AI ") else "backend"
                result["failures"].append(f'turn {index + 1}: HTTP {response.status_code}')
            else:
                data = response.json()
                conversation = data["conversation_id"]
                scored_turn = {**turn, "placement_check": index == len(case["turns"]) - 1}
                # Stage and clarification are assertions on the final response only.
                checks = dict(case.get("checks", {}))
                if index < len(case["turns"]) - 1:
                    for key in ("stage", "high_value", "clarify", "placed"):
                        checks.pop(key, None)
                if case.get("seed") == "high_cart" and message == "confirm order":
                    checks["stage"] = "high_value"
                if data.get("message", "").startswith("The AI "):
                    record["error_kind"] = "gemini"
                    result["failures"].append(f'turn {index + 1}: Gemini service failure')
                if isinstance(data.get("usage"), dict):
                    record["usage"] = data["usage"]
                scored = score_turn(scored_turn, data, checks, profile, catalog)
                record.update({k: v for k, v in scored.items() if k not in ("failures", "violations", "unverified")})
                for key in ("failures", "violations", "unverified"):
                    result[key].extend(f"turn {index + 1}: {v}" for v in scored[key])
                if scored["constraint_evidence"] and any(k in checks for k in ("diet", "avoid", "max_price", "max_eta", "min_rating", "min_spice", "cuisine", "open", "available")):
                    result["constraint_checked"] = True
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            record["error_kind"] = "backend"
            result["failures"].append(f"turn {index + 1}: invalid response or connection failure")
        record["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
        result["turns"].append(record)
        if "error_kind" in record:
            break
    if not (result["failures"] or result["violations"] or result["unverified"]):
        relevant = any(k in case.get("checks", {}) for k in ("diet", "avoid", "max_price", "max_eta", "min_rating", "min_spice", "cuisine", "open", "available"))
        if relevant and not result["constraint_checked"]:
            result["unverified"].append("No displayed catalog evidence to validate constraints")
    if not (result["failures"] or result["violations"] or result["unverified"]):
        result["status"] = "passed"
    return result


def write_reports(out, report):
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    m = report["metrics"]
    def fmt(key, value):
        return "N/A" if value is None else f"{value:.1%}" if key.endswith("_rate") else str(round(value, 2) if isinstance(value, float) else value)
    lines = ["# Twiggy evaluation", "", f'Started {report["started_at"]}', f'Model `{report["model"]}`', "",
             "| Metric | Value |", "|---|---|"]
    lines += [f"| {key.replace('_', ' ')} | {fmt(key, value)} |" for key, value in m.items()]
    lines += ["", "## Categories", "", "| Category | Passed | Failed | Skipped |", "|---|---:|---:|---:|"]
    for category in sorted({r["category"] for r in report["results"]}):
        rows = [r for r in report["results"] if r["category"] == category]
        lines.append(f"| {category} | " + " | ".join(str(sum(r["status"] == s for r in rows)) for s in ("passed", "failed", "skipped")) + " |")
    lines += ["", "## Failed and skipped scenarios", ""]
    for r in report["results"]:
        if r["status"] != "passed":
            reasons = r["failures"] + r["violations"] + r["unverified"]
            lines.append(f'- {r["id"]} ({r["status"]}): ' + "; ".join(reasons))
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--allow-test-orders", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "reports")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()
    url = os.environ.get("EVAL_DATABASE_URL")
    if not url:
        parser.error("Set EVAL_DATABASE_URL to a dedicated local test database")
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    if args.case:
        unknown = set(args.case) - {c["id"] for c in cases}
        if unknown:
            parser.error("Unknown scenario ID")
        cases = [c for c in cases if c["id"] in args.case]
    if args.limit is not None:
        if args.limit < 1:
            parser.error("--limit must be positive")
        cases = cases[:args.limit]
    started = utc()
    try:
        with isolated_backend(url, args.catalog) as (http, restaurants, catalog):
            results = []
            consecutive = 0
            for case in cases:
                if consecutive >= 3:
                    results.append({"id": case["id"], "category": case["category"], "status": "skipped", "turns": [],
                                    "failures": ["stopped after three consecutive provider failures"], "violations": [], "unverified": []})
                    continue
                result = run_case(http, case, restaurants, catalog, args.allow_test_orders)
                results.append(result)
                provider_error = result.get("setup_error_kind") == "gemini" or any(t.get("error_kind") == "gemini" for t in result["turns"])
                if result["status"] != "skipped":
                    consecutive = consecutive + 1 if provider_error else 0
                print(case["id"], result["status"], flush=True)
            report = {"started_at": started, "finished_at": utc(), "model": settings.gemini_model,
                      "timeout_ms": settings.gemini_timeout_ms, "retries": settings.gemini_retries,
                      "metrics": summarize(
                          results,
                          input_cost_per_million=settings.gemini_input_cost_per_million,
                          output_cost_per_million=settings.gemini_output_cost_per_million,
                      ),
                      "results": results}
            write_reports(args.output, report)
            print(json.dumps(report["metrics"], indent=2))
    except OperationalError as exc:
        print("Evaluation database connection failed. " + connection_hint(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        # Database URLs, API responses and credentials must never be printed.
        print(f"Evaluation could not complete ({type(exc).__name__}). Check local test database and configuration.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
