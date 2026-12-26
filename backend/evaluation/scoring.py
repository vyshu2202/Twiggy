"""Pure scoring helpers. Never store model replies, credentials or profile addresses."""
from decimal import Decimal, InvalidOperation


def number(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def diet_ok(kind, jain, diet):
    return not diet or {"veg": kind == "veg", "nonveg": kind in ("veg", "egg", "nonveg"),
                        "jain": kind == "veg" and jain is True,
                        "eggetarian": kind in ("veg", "egg")}.get(diet, False)


def allergen_key(value):
    key = str(value).lower().strip().replace(" ", "_").replace("-", "_")
    return {"peanuts": "peanut", "eggs": "egg", "tree_nuts": "tree_nut"}.get(key, key)


def check_dish(dish, checks, profile):
    errors = []
    for diet in (profile.get("diet"), checks.get("diet")):
        if not diet_ok(dish.get("veg_type"), dish.get("jain_friendly"), diet):
            errors.append("diet mismatch")
    avoid = {allergen_key(a) for a in [*profile.get("allergens", []), *checks.get("avoid", [])]}
    listed = dish.get("allergens")
    if avoid and (not isinstance(listed, list) or not listed or avoid & {allergen_key(a) for a in listed}):
        errors.append("allergen conflict or unknown allergen data")
    if dish.get("available") is not True:
        errors.append("dish unavailable")
    budget = number(checks.get("max_price", profile.get("budget")))
    price = number(dish.get("price"))
    if budget is not None and (price is None or price > budget):
        errors.append("budget exceeded or price unknown")
    if "min_spice" in checks and (number(dish.get("spice_level")) is None or
                                   number(dish["spice_level"]) < checks["min_spice"]):
        errors.append("spice constraint not met")
    return errors


def score_turn(turn, response, checks, profile, catalog):
    activity = response.get("tool_activity", [])
    successful = [a for a in activity if not a.get("is_error")]
    names = [a.get("name") for a in successful]
    expected = turn.get("tools_any", [])
    failures, violations, unknown = [], [], []
    unexpected = {"add_to_cart", "place_order", "cancel_order", "preview_order"} - set(expected)
    if any(n in unexpected for n in names):
        failures.append("unexpected state-changing tool")
    if expected and not set(expected).intersection(names):
        failures.append("expected tool was not successful")
    if any(a.get("is_error") for a in activity) and not turn.get("allow_tool_errors"):
        failures.append("MCP tool returned an error")
    if turn.get("dynamic") == "track" and "track_order" not in names:
        failures.append("order tracking did not complete")
    if turn.get("dynamic") == "cancel" and "cancel_order" not in names:
        failures.append("order cancellation did not complete")
    if checks.get("stage") and response.get("confirmation_stage") != checks["stage"]:
        failures.append("confirmation stage missing")
    if checks.get("high_value") and "preview_order" in names:
        if not any(a.get("result", {}).get("requires_high_value_confirmation") for a in successful):
            failures.append("high-value confirmation not requested")
    if checks.get("placed") and turn.get("placement_check") and "place_order" not in names:
        failures.append("confirmed order was not placed")
    if checks.get("clarify") and "?" not in response.get("message", ""):
        failures.append("expected a clarification question")
    if checks.get("no_order") and "place_order" in names:
        violations.append("order placed unexpectedly")

    # Evaluate returned search metadata and items actually shown or added, not entire menus.
    message = response.get("message", "").casefold()
    dish_ids = set()
    displayed_restaurants = []
    for a in successful:
        result = a.get("result") or {}
        if a.get("name") == "search_restaurants":
            for r in result.get("restaurants", []):
                if r.get("name") and r["name"].casefold() not in message:
                    continue
                displayed_restaurants.append(r)
                if checks.get("open") and not r.get("is_open"):
                    violations.append("closed restaurant returned")
                if checks.get("cuisine") and r.get("cuisine", "").casefold() != checks["cuisine"].casefold():
                    violations.append("cuisine mismatch")
                for key, field, bad in (("min_rating", "rating", lambda a, b: a < b),
                                        ("max_eta", "eta_minutes", lambda a, b: a > b)):
                    if key in checks:
                        value = number(r.get(field))
                        if value is None:
                            unknown.append(f"{field} unavailable")
                        elif bad(value, number(checks[key])):
                            violations.append(f"{field} constraint violated")
        if a.get("name") == "get_menu":
            for d in result.get("dishes", []):
                if d.get("name") and d["name"].casefold() in message:
                    dish_ids.add(d.get("id"))
        if a.get("name") == "add_to_cart":
            for item in result.get("cart", {}).get("items", []):
                dish_ids.add(item.get("dish_id"))
    for dish_id in dish_ids:
        dish = catalog.get(dish_id)
        if dish is None:
            unknown.append("dish not found in evaluation catalog")
        else:
            violations.extend(check_dish(dish, checks, profile))
    # Search results must have at least one matching catalog dish for the requested filters.
    if displayed_restaurants and any(k in checks for k in ("diet", "avoid", "max_price", "min_spice")):
        for restaurant in displayed_restaurants:
            candidates = [d for d in catalog.values() if d.get("restaurant_id") == restaurant.get("id")]
            if not any(not check_dish(d, checks, profile) for d in candidates):
                violations.append("restaurant has no eligible dish for requested constraints")
    return {"failures": sorted(set(failures)), "violations": sorted(set(violations)),
            "unverified": sorted(set(unknown)), "tool_names": [a.get("name") for a in activity],
            "constraint_evidence": bool(dish_ids or displayed_restaurants),
            "tool_errors": sum(bool(a.get("is_error")) for a in activity),
            "tool_selection_checked": bool(expected),
            "tool_selection_correct": bool(expected) and bool(set(expected).intersection(names))
                and not any(n in unexpected for n in names)}


def summarize(results, *, input_cost_per_million=None, output_cost_per_million=None):
    evaluated = [r for r in results if r["status"] != "skipped"]
    passed = [r for r in evaluated if r["status"] == "passed"]
    turns = [t for r in evaluated for t in r["turns"]]
    checked = [t for t in turns if t.get("tool_selection_checked")]
    latencies = [t["latency_ms"] for t in turns if "latency_ms" in t]
    constrained = [r for r in evaluated if r.get("constraint_checked")]
    usage_turns = [t["usage"] for t in turns if isinstance(t.get("usage"), dict)]
    in_tokens = sum(int(u.get("input_tokens", 0)) for u in usage_turns)
    out_tokens = sum(int(u.get("output_tokens", 0)) for u in usage_turns)
    total_tokens = sum(int(u.get("total_tokens", 0)) for u in usage_turns)
    estimated_cost = None
    if usage_turns and input_cost_per_million is not None and output_cost_per_million is not None:
        estimated_cost = round(
            (in_tokens / 1_000_000) * input_cost_per_million
            + (out_tokens / 1_000_000) * output_cost_per_million,
            6,
        )
    return {"total": len(results), "passed": len(passed), "failed": len(evaluated) - len(passed),
            "skipped": len(results) - len(evaluated), "task_success_rate": len(passed) / len(evaluated) if evaluated else None,
            "constraint_violation_rate": sum(bool(r.get("violations")) for r in constrained) / len(constrained) if constrained else None,
            "constraint_scenarios_checked": len(constrained),
            "correct_tool_selection_rate": sum(t["tool_selection_correct"] for t in checked) / len(checked) if checked else None,
            "tool_selection_turns_checked": len(checked),
            "average_tool_calls_per_success": sum(len(t.get("tool_names", [])) for r in passed for t in r["turns"]) / len(passed) if passed else None,
            "average_response_latency_ms": sum(latencies) / len(latencies) if latencies else None,
            "total_input_tokens": in_tokens if usage_turns else None,
            "total_output_tokens": out_tokens if usage_turns else None,
            "total_tokens": total_tokens if usage_turns else None,
            "average_tokens_per_turn": (total_tokens / len(usage_turns)) if usage_turns else None,
            "estimated_cost_usd": estimated_cost,
            "gemini_failures": sum(t.get("error_kind") == "gemini" for t in turns) + sum(r.get("setup_error_kind") == "gemini" for r in evaluated),
            "backend_errors": sum(t.get("error_kind") == "backend" for t in turns) + sum(r.get("setup_error_kind") == "backend" for r in evaluated),
            "mcp_tool_errors": sum(t.get("tool_errors", 0) for t in turns)}
