"""Conversation orchestration and explicit order confirmation."""
import asyncio
import json
import re
from contextvars import ContextVar
from datetime import datetime, timezone

from fastapi import HTTPException
from google.genai import types

from app.config import settings
from app.genie.gemini import Gemini, GeminiFailure, usage_tracker
from app.genie.mcp_client import MCPUnavailable, connect_mcp

event_sink: ContextVar = ContextVar("genie_event_sink", default=None)

CONFIRM = {"confirm", "yes confirm", "confirm order", "yes confirm order", "order confirm karo", "confirm karo order"}
HIGH_CONFIRM = {"confirm high value order", "yes confirm high value order"}


def emit_event(event):
    sink = event_sink.get()
    if sink is not None:
        sink(event)


def normalized(message):
    return " ".join(message.lower().replace(",", "").strip().rstrip(".!").split())


def requested_quantity(text):
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
             "seven": 7, "eight": 8, "nine": 9, "ten": 10,
             "ek": 1, "do": 2, "teen": 3, "chaar": 4, "char": 4, "paanch": 5, "panch": 5}
    match = re.search(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|ek|do|teen|chaar|char|paanch|panch)\b", text)
    return (int(match.group(1)) if match.group(1).isdigit() else words[match.group(1)]) if match else 1


def mentions_dish(text, name):
    stop = {"add", "put", "the", "two", "one", "three", "more", "please", "plate", "plates", "some"}
    words = lambda s: {w.rstrip("s") for w in re.findall(r"[a-z]+", s.lower()) if len(w) > 2 and w not in stop}
    return bool(words(text) & words(name or ""))


async def verify_add(mcp, args, food, profile, activity, text):
    menu, failed = await mcp.call("get_menu", {"restaurant_id": args.get("restaurant_id")})
    activity.append({"name": "get_menu", "result": menu, "is_error": failed})
    dishes = menu.get("dishes", []) if not failed else []
    dish = next((d for d in dishes if d.get("id") == args.get("dish_id")), None)
    matches = [d for d in dishes if mentions_dish(text, d.get("name")) and food.eligible(d, profile)]
    restaurant = menu.get("restaurant") or {}
    grounded = any(d.get("id") == args.get("dish_id") for d in food.dishes)
    named_restaurant = bool(restaurant.get("name") and restaurant["name"].lower() in text)
    if (not dish or not (menu.get("restaurant") or {}).get("is_open") or not food.eligible(dish, profile)
            or not food.restaurant_eligible(food.restaurant_for(args.get("restaurant_id")))
            or not (grounded or named_restaurant) or len(matches) != 1 or matches[0].get("id") != dish.get("id")):
        return {"error": "The dish is ambiguous or could not be verified. Ask the user to select a dish."}, True
    if args.get("quantity") != requested_quantity(text):
        return {"error": "Confirm the requested quantity with the user."}, True
    return {**dish, "restaurant_name": restaurant.get("name")}, False


async def inspect_search(mcp, result, food, profile, activity, seen, text):
    """Verify menu-only constraints and food recommendations through the same MCP concurrently."""
    wants_food = bool(re.search(r"\b(food|dish(?:es)?|meal|recommend|compare|eat)\b", text))
    menu_filter = any(k in food.constraints for k in ("avoid", "min_spice", "max_spice"))
    if not (wants_food or menu_filter) or not isinstance(result.get("restaurants"), list):
        return result
    restaurants = [
        r for r in result["restaurants"][:8]
        if r.get("is_open") is True and food.restaurant_eligible(r)
    ]
    semaphore = asyncio.Semaphore(4)

    async def fetch_menu(restaurant):
        args = {"restaurant_id": restaurant["id"]}
        key = ("get_menu", json.dumps(args, sort_keys=True))
        if key in seen:
            return restaurant, *seen[key]
        async with semaphore:
            menu, failed = await mcp.call("get_menu", args)
        seen[key] = (menu, failed)
        entry = {"name": "get_menu", "result": menu, "is_error": failed}
        activity.append(entry)
        emit_event({"type": "tool", "name": "get_menu", "is_error": failed,
                    "status": "failed" if failed else "completed"})
        return restaurant, menu, failed

    fetched = await asyncio.gather(*(fetch_menu(r) for r in restaurants))
    verified, dishes = [], []
    for restaurant, menu, failed in fetched:
        if failed:
            continue
        current = [{**d, "restaurant_name": restaurant.get("name"), "restaurant_open": True,
                    "restaurant_rating": restaurant.get("rating"), "eta_minutes": restaurant.get("eta_minutes")}
                   for d in menu.get("dishes", []) if food.eligible(d, profile)]
        if current:
            verified.append(restaurant)
            dishes.extend(current)
    food.restaurants = verified
    if wants_food:
        food.dishes = dishes[:12]
        food.displayed = "dishes"
    else:
        food.displayed = "restaurants"
    return {"restaurants": verified, "verified_dishes": dishes[:30],
            "checked_restaurant_count": len(restaurants)}


def compact_context(food):
    return {
        "constraints": food.constraints,
        "restaurants": [
            {k: r.get(k) for k in ("id", "name", "cuisine", "rating", "eta_minutes", "is_open")}
            for r in food.restaurants[:12]
        ],
        "dishes": [
            {k: d.get(k) for k in ("id", "restaurant_id", "restaurant_name", "name", "price", "veg_type", "spice_level", "rating", "allergens")}
            for d in food.dishes[:12]
        ],
        "selected": (
            {k: food.selected.get(k) for k in ("id", "restaurant_id", "name", "price")}
            if food.selected else None
        ),
        "quantity": food.quantity,
    }


def text_content(role, text):
    return types.Content(role=role, parts=[types.Part(text=text)])


def model_data(value):
    # Catalog descriptions and delivery addresses are unnecessary for tool selection.
    if isinstance(value, dict):
        return {k: model_data(v) for k, v in value.items()
                if k not in {"description", "confirmation_id", "delivery_address"}}
    if isinstance(value, list):
        return [model_data(v) for v in value[:30]]
    return value


def preview_message(preview, high=False):
    cart = preview["cart"]
    lines = [f'{i["quantity"]} × {i["name"]} — ₹{i["line_total"]}' for i in cart["items"]]
    lines += [f'Subtotal ₹{cart["subtotal"]}', f'Delivery ₹{cart["delivery_fee"]}',
              f'Total ₹{cart["total"]}', f'ETA {cart["eta_minutes"]} minutes']
    if preview.get("delivery_address"):
        lines.append(f'Deliver to {preview["delivery_address"]}')
    lines.append("Please reply “confirm order” to place it.")
    if high:
        lines.append("This exceeds ₹2,000 and will require an additional confirmation.")
    return "\n".join(lines)


def address_question(addresses):
    options = ", ".join(f'#{a["id"]} ({a["city"]})' for a in addresses)
    return f"Which delivery address should I use? Reply with ‘address ID’. Available addresses are {options}."


def completed_message(name, result):
    """Render authoritative commerce results without another provider request."""
    if name == "add_to_cart" and isinstance(result.get("cart"), dict):
        return "Added to your cart.\n" + cart_message(result["cart"])
    if name == "view_cart" and isinstance(result.get("cart"), dict):
        return cart_message(result["cart"])
    if name in {"track_order", "cancel_order"} and "id" in result and "status" in result:
        return f'Order #{result["id"]} · {result["status"].replace("_", " ")} · Total ₹{result.get("total", "—")}'
    return None


def cart_message(cart):
    items = cart.get("items", [])
    if not items:
        return "Your cart is empty."
    lines = [f'{i["quantity"]} × {i["name"]} — ₹{i["line_total"]}' for i in items]
    for field, label in (("subtotal", "Subtotal"), ("delivery_fee", "Delivery"), ("total", "Total")):
        if cart.get(field) is not None:
            lines.append(f'{label} ₹{cart[field]}')
    if cart.get("eta_minutes") is not None:
        lines.append(f'ETA {cart["eta_minutes"]} minutes')
    return "\n".join(lines)


def expired(pending):
    try:
        return datetime.fromisoformat(pending["expires_at"]) <= datetime.now(timezone.utc)
    except (ValueError, TypeError, KeyError):
        return True


class Agent:
    def __init__(self, model=None, connector=None):
        self.model = model or Gemini()
        self.connector = connector or connect_mcp

    async def respond(self, state, identity, message):
        usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        usage_token = usage_tracker.set(usage)
        try:
            return await self._respond(state, identity, message, usage)
        finally:
            usage_tracker.reset(usage_token)

    async def _respond(self, state, identity, message, usage):
        text = normalized(message)
        state.food.update(message)
        food = state.food
        turn = [text_content("user", json.dumps({"message": message, "profile": identity.profile,
                    "addresses": identity.addresses, "food_context": compact_context(food)}, ensure_ascii=False))]
        activity = []

        def record_activity(entry):
            activity.append(entry)
            emit_event({"type": "tool", "name": entry["name"], "is_error": entry["is_error"],
                        "status": "failed" if entry["is_error"] else "completed"})

        def finish(reply, stage=None, content=None):
            # Store compact plain text in history so old tool/catalog blobs aren't re-sent every turn.
            stored_reply = content if (content is not None and not any(
                getattr(p, "function_call", None) for p in (content.parts or [])
            )) else text_content("model", reply)
            state.turns.append([text_content("user", message), stored_reply])
            state.turns[:] = state.turns[-max(1, settings.genie_history_turns):]
            return {"message": reply, "tool_activity": activity, "confirmation_stage": stage, "usage": dict(usage)}

        pending = state.pending
        if pending and expired(pending):
            state.pending = pending = None
            if text in CONFIRM | HIGH_CONFIRM:
                return finish("That preview expired. Please request a new order preview.")

        if pending and text in {"yes", "haan", "ha", "ji"}:
            prompt = "confirm high value order" if pending["stage"] == "high_value" else "confirm order"
            return finish(f'Please reply "{prompt}" to confirm the displayed order.', pending["stage"])
        if pending and pending["stage"] == "high_value" and text in CONFIRM:
            return finish('Please reply "confirm high value order" for the additional confirmation.', "high_value")

        if pending and ((pending["stage"] == "confirm" and text in CONFIRM) or
                        (pending["stage"] == "high_value" and text in HIGH_CONFIRM)):
            if pending["high"] and pending["stage"] == "confirm":
                pending["stage"] = "high_value"
                return finish("This order exceeds ₹2,000. Please reply “confirm high value order” "
                              "to confirm the additional amount.", "high_value")
            # Clear before the network call. A lost response may still mean the order was placed.
            state.pending = None
            try:
                async with self.connector(identity.token) as mcp:
                    result, failed = await mcp.call("place_order", {
                        "confirmation_id": pending["id"], "confirmed": True,
                        "high_value_confirmed": pending["high"],
                    })
                    activity.append({"name": "place_order", "result": result, "is_error": failed})
                    if failed:
                        refreshed, refresh_failed = await mcp.call("preview_order", {
                            "address_id": pending["address_id"]})
                        activity.append({"name": "preview_order", "result": refreshed, "is_error": refresh_failed})
                        if not refresh_failed:
                            state.pending = {"id": refreshed["confirmation_id"],
                                             "expires_at": refreshed["expires_at"],
                                             "high": refreshed["requires_high_value_confirmation"],
                                             "address_id": pending["address_id"], "stage": "confirm"}
                            return finish("The order needs a fresh preview.\n" +
                                          preview_message(refreshed, state.pending["high"]), "confirm")
                        return finish("The order could not be placed or previewed. Please review your cart.")
                return finish(f'Order {result["id"]} was placed. Total ₹{result["total"]}.')
            except Exception:
                activity.append({"name": "place_order", "result": {"error": "Status unknown"}, "is_error": True})
                return finish("I could not verify placement. Check your cart or order status before retrying.")

        # Any intervening message invalidates the pending confirmation.
        state.pending = None
        if text in CONFIRM | HIGH_CONFIRM:
            return finish("There is no active preview. Please request a new order preview.")

        forced_call = None
        all_addresses = identity.addresses
        coord_addresses = [a for a in all_addresses if a.get("has_coordinates")]
        address_match = re.search(r"\baddress\s*#?\s*(\d+)\b", text)
        if address_match:
            address_id = int(address_match.group(1))
            chosen = next((a for a in all_addresses if a["id"] == address_id), None)
            if not chosen:
                return finish("That address is unavailable for delivery. Please choose one of your saved addresses.")
            pending_action = food.pending_action
            if pending_action and pending_action["name"] == "search_restaurants" and not chosen.get("has_coordinates"):
                return finish("That address does not have coordinates for ETA filtering. Choose another address or remove the ETA limit.")
            food.address_id = address_id
            if pending_action:
                action, food.pending_action = pending_action, None
                args = {**action["args"], "address_id": address_id}
                forced_call = types.Content(role="model", parts=[types.Part(
                    function_call=types.FunctionCall(name=action["name"], args=args))])
                text = action["text"]
        else:
            food.pending_action = None
        if food.address_id and not any(a["id"] == food.address_id for a in all_addresses):
            food.address_id = None

        # A plain cart lookup needs no model call, so it also works during Gemini rate limits.
        if re.fullmatch(r"(?:please )?(?:show(?: me)?|view|check|open) (?:my |the )?cart|(?:mera )?cart dikhao", text):
            args = {"address_id": food.address_id} if food.address_id else {}
            try:
                async with self.connector(identity.token) as mcp:
                    result, failed = await mcp.call("view_cart", args)
                    record_activity({"name": "view_cart", "result": result, "is_error": failed})
                    if failed:
                        return finish("I couldn't retrieve your cart. " + result.get("error", "Please try again."))
                    return finish(cart_message(result["cart"]))
            except MCPUnavailable:
                return finish("The Twiggy cart service is temporarily unavailable. Please try again.")

        # Resolve references using the exact numbered list shown to this user.
        # Re-read the menu before a write so stale availability and extra constraints are checked.
        is_add = bool(re.match(r"^(yes )?(please )?(add|put)\b", text))
        is_cheapest = bool(re.search(r"\b(?:cheapest|lowest priced|least expensive)\b", text))
        is_ordinal = bool(re.search(r"\b(first|second|third|fourth|fifth|[1-9](?:st|nd|rd|th))\b", text))
        if re.search(r"\bcompare\b", text) and food.displayed == "dishes" and food.dishes:
            return finish("Here are the current options by price, rating and estimated delivery time.\n" + food.display())
        if re.search(r"\b(?:menu|menus|restaurant)\b", text) and not is_add and not is_cheapest and (
            is_ordinal or "same restaurant" in text
        ):
            restaurant = None
            if "same restaurant" in text and food.selected:
                restaurant = {"id": food.selected.get("restaurant_id")}
            elif "same restaurant" in text and len({d.get("restaurant_id") for d in food.dishes}) == 1 and food.dishes:
                restaurant = {"id": food.dishes[0].get("restaurant_id")}
            elif is_ordinal and food.displayed == "restaurants":
                label = re.search(r"\b(first|second|third|fourth|fifth|[1-9](?:st|nd|rd|th))\b", text).group(1)
                index = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4}.get(label)
                if index is None:
                    index = int(label[0]) - 1
                if index < len(food.restaurants):
                    restaurant = food.restaurants[index]
            if not restaurant or not restaurant.get("id"):
                return finish("Which restaurant menu would you like to see?")
            try:
                async with self.connector(identity.token) as mcp:
                    menu, failed = await mcp.call("get_menu", {"restaurant_id": restaurant["id"]})
                    activity.append({"name": "get_menu", "result": menu, "is_error": failed})
                    if failed:
                        return finish("I couldn't retrieve that menu. Please try again.")
                    food.observe("get_menu", menu, identity.profile)
                    food.dishes = food.dishes[:12]
                    return finish(food.display())
            except MCPUnavailable:
                return finish("The menu service is temporarily unavailable. Please try again.")
        if is_add and not re.search(r"\b(?:that|this|it|more|same|first|second|third|fourth|fifth|\d+(?:st|nd|rd|th))\b", text):
            matches = [d for d in food.dishes if mentions_dish(text, d.get("name"))]
            if len(matches) > 1:
                return finish("Several dishes match. Please choose a dish number.")
            if len(matches) == 1:
                food.selected = matches[0]
                text += " that dish"
        if is_add or is_cheapest or (is_ordinal and food.displayed == "dishes"):
            selected, clarification = food.select(text)
            if clarification:
                return finish(clarification)
            if selected:
                food.selected = selected
                if not is_add:
                    return finish(f'{selected["name"]} at {selected.get("restaurant_name") or "the restaurant"} '
                                  f'costs ₹{selected["price"]}. Would you like to add it?')
                quantity = requested_quantity(text)
                if not 1 <= quantity <= 100:
                    return finish("Please choose a quantity between 1 and 100.")
                try:
                    async with self.connector(identity.token) as mcp:
                        menu, failed = await mcp.call("get_menu", {"restaurant_id": selected["restaurant_id"]})
                        activity.append({"name": "get_menu", "result": menu, "is_error": failed})
                        dish = next((d for d in menu.get("dishes", []) if d.get("id") == selected["id"]), None)
                        if (failed or not dish or not food.eligible(dish, identity.profile)
                                or not (menu.get("restaurant") or {}).get("is_open")
                                or not food.restaurant_eligible(food.restaurant_for(selected["restaurant_id"]))):
                            return finish("That dish could not be verified against your current constraints. Please choose another.")
                        result, failed = await mcp.call("add_to_cart", {"restaurant_id": selected["restaurant_id"],
                                                                      "dish_id": selected["id"], "quantity": quantity})
                        activity.append({"name": "add_to_cart", "result": result, "is_error": failed})
                        if failed:
                            return finish("I couldn't add that dish. Please check your cart.")
                        food.observe("add_to_cart", result, identity.profile)
                        return finish(f'Added {quantity} × {selected["name"]} to your cart.')
                except MCPUnavailable:
                    return finish("The connection was interrupted. Check your cart before retrying.")

        try:
            async with self.connector(identity.token) as mcp:
                seen = {}
                menu_batch = False
                for _ in range(6):
                    history = [part for previous in state.turns for part in previous] + turn
                    if forced_call is not None:
                        content, forced_call = forced_call, None
                    else:
                        content = await self.model.generate(history, list(mcp.tools.values()))
                    calls = [p.function_call for p in (content.parts or []) if p.function_call]
                    if not calls:
                        reply = "\n".join(p.text for p in (content.parts or [])
                                          if p.text and not p.thought).strip()
                        # Numbered results and their order must match the reference resolver.
                        if food.displayed and food.display() and any(
                            a["name"] in {"search_restaurants", "get_menu"} and not a["is_error"] for a in activity
                        ) and not any(a["name"] in {"add_to_cart", "cancel_order", "view_cart", "track_order"}
                                      for a in activity):
                            food.dishes = food.dishes[:12] if food.displayed == "dishes" else food.dishes
                            return finish(food.display())
                        return finish(reply or "Could you clarify your request?", content=content)
                    turn.append(content)
                    responses = []
                    preview = None
                    preview_address_id = None
                    completed = None
                    discovery_result = False
                    tool_failure = None
                    connection_failed = False
                    for index, call in enumerate(calls):
                        name = call.name
                        try:
                            args = dict(call.args or {})
                        except (ValueError, TypeError):
                            responses.append(types.Part(function_response=types.FunctionResponse(
                                id=call.id, name=name, response={"error": "Invalid tool arguments"})))
                            continue
                        needs_coords = name == "search_restaurants" and bool(
                            food.constraints.get("max_eta") or args.get("max_eta") is not None)
                        needs_address = name == "preview_order" or needs_coords
                        candidates = coord_addresses if needs_coords else all_addresses
                        if needs_address and not (food.address_id and any(a["id"] == food.address_id for a in candidates)) and len(candidates) != 1:
                            # The model's call was not executed, so do not retain an unanswered call.
                            turn.pop()
                            if not candidates:
                                return finish("Please add a delivery address with coordinates for ETA filtering."
                                              if needs_coords else "Please add a delivery address first.")
                            food.pending_action = {"name": name, "args": args, "text": text}
                            return finish(address_question(candidates))
                        if name in {"search_restaurants", "preview_order"}:
                            chosen_address = (food.address_id if food.address_id and any(a["id"] == food.address_id for a in candidates)
                                              else (candidates[0]["id"] if len(candidates) == 1 else None))
                            if chosen_address and (name == "preview_order" or any(a["id"] == chosen_address and a.get("has_coordinates") for a in all_addresses)):
                                args["address_id"] = chosen_address
                            else:
                                args.pop("address_id", None)
                        if name == "search_restaurants":
                            if not args.get("cuisine") and food.constraints.get("cuisine"):
                                args["cuisine"] = food.constraints["cuisine"]
                            for field, target in (("diet", "diet"), ("budget", "max_price"),
                                                  ("max_eta", "max_eta"), ("min_rating", "min_rating")):
                                if field in food.constraints:
                                    value = food.constraints[field]
                                    args[target] = float(value) if field == "budget" else value
                            if len(identity.addresses) == 1 and identity.addresses[0].get("has_coordinates"):
                                args["address_id"] = identity.addresses[0]["id"]
                        key = (name, json.dumps(args, sort_keys=True))
                        if name == "view_cart" and tool_failure:
                            result, failed = {"error": tool_failure}, True
                        elif connection_failed or index >= 8:
                            result, failed = {"error": "Tool call limit or connection failure"}, True
                        elif key in seen:
                            result, failed = seen[key]
                        elif name == "place_order" or (preview is not None and name in {
                            "add_to_cart", "cancel_order", "preview_order"
                        }):
                            result, failed = {"error": "Action requires a separate confirmation"}, True
                        elif name == "add_to_cart" and not re.match(r"^(yes )?(please )?(add|put)\b", text):
                            result, failed = {"error": "Ask the user to explicitly add the selected items"}, True
                        elif name == "cancel_order" and not re.match(r"^(please )?cancel\b", text):
                            result, failed = {"error": "Ask the user to explicitly request cancellation"}, True
                        elif name == "cancel_order" and args.get("order_id") not in (
                            {int(n) for n in re.findall(r"\b\d+\b", text)} | {food.last_order_id}
                        ):
                            result, failed = {"error": "Ask the user for the order ID to cancel"}, True
                        elif name == "preview_order" and not re.search(
                            r"\b(preview|checkout|check out|place (?:the |my |an )?order|review (?:my |the )?order|order summary)\b", text
                        ):
                            result, failed = {"error": "Ask whether the user wants an order preview"}, True
                        else:
                            if name == "add_to_cart":
                                try:
                                    verified_dish, rejected = await verify_add(mcp, args, food, identity.profile, activity, text)
                                except MCPUnavailable:
                                    connection_failed = True
                                    verified_dish, rejected = {"error": "Menu verification failed"}, True
                                if rejected:
                                    responses.append(types.Part(function_response=types.FunctionResponse(
                                        id=call.id, name=name, response=verified_dish)))
                                    continue
                            entry = {"name": name, "result": {"error": "Status unknown"}, "is_error": True}
                            activity.append(entry)
                            try:
                                result, failed = await mcp.call(name, args)
                            except MCPUnavailable:
                                connection_failed = True
                                result, failed = {"error": "Connection lost; action status may be unknown"}, True
                            seen[key] = (result, failed)
                            entry.update(result=result, is_error=failed)
                            emit_event({"type": "tool", "name": entry["name"], "is_error": entry["is_error"],
                                        "status": "failed" if entry["is_error"] else "completed"})
                            if failed and name == "view_cart":
                                tool_failure = result.get("error", "I couldn't retrieve your cart.")
                            if not failed:
                                if name == "get_menu" and not menu_batch:
                                    food.dishes = []
                                    menu_batch = True
                                if name == "get_menu" and menu_batch:
                                    previous = list(food.dishes)
                                    food.observe(name, result, identity.profile)
                                    food.dishes = (previous + food.dishes)[:100]
                                else:
                                    food.observe(name, result, identity.profile)
                                if name == "add_to_cart":
                                    food.selected = verified_dish
                                    food.observe(name, result, identity.profile)
                                if name == "search_restaurants":
                                    if args.get("cuisine"):
                                        food.constraints["cuisine"] = args["cuisine"]
                                    try:
                                        result = await inspect_search(mcp, result, food, identity.profile, activity, seen, text)
                                        seen[key] = (result, False)
                                    except MCPUnavailable:
                                        connection_failed = True
                                        result, failed = {"error": "Menu verification was interrupted"}, True
                                if not failed:
                                    completed = completed_message(name, result) or completed
                                    if name == "search_restaurants" and isinstance(result.get("restaurants"), list):
                                        discovery_result = True
                                    if name == "get_menu" and isinstance(result.get("dishes"), list):
                                        discovery_result = True
                        if name == "preview_order" and not failed:
                            preview = result
                            preview_address_id = args["address_id"]
                        responses.append(types.Part(function_response=types.FunctionResponse(
                            id=call.id, name=name, response=model_data(result))))
                    turn.append(types.Content(role="user", parts=responses))
                    if connection_failed:
                        return finish("The MCP connection was interrupted. Check your cart or order "
                                      "status before retrying any changes.")
                    if preview:
                        state.pending = {"id": preview["confirmation_id"], "expires_at": preview["expires_at"],
                                         "high": preview["requires_high_value_confirmation"],
                                         "address_id": preview_address_id, "stage": "confirm"}
                        return finish(preview_message(preview, state.pending["high"]), "confirm")
                    if completed:
                        return finish(completed)
                    if tool_failure:
                        return finish("I couldn't retrieve your cart. " + tool_failure)
                    if discovery_result and not re.search(
                        r"\b(add|put|cancel|preview|checkout|place|order|cart|track)\b", text
                    ):
                        return finish(food.display())
                return finish("I reached the tool limit. Please narrow your request.")
        except (MCPUnavailable, GeminiFailure) as exc:
            if activity:
                detail = exc.message if isinstance(exc, GeminiFailure) else "The Twiggy connection was interrupted."
                if any(a["name"] in {"add_to_cart", "place_order", "cancel_order"} for a in activity):
                    return finish(detail + " Review the tool activity and cart before retrying any changes.")
                return finish(detail + " No cart or order changes were made.")
            if isinstance(exc, GeminiFailure):
                raise HTTPException(exc.status, exc.message) from None
            raise HTTPException(503, "Twiggy MCP is unavailable. Please try again.") from None
