"""Structured, conversation-local catalog context. Values originate in MCP results."""
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation


def amount(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def allergen(value):
    key = re.sub(r"[ -]+", "_", value.strip().lower())
    return {"peanuts": "peanut", "eggs": "egg", "tree_nuts": "tree_nut"}.get(key, key)


@dataclass
class FoodContext:
    constraints: dict = field(default_factory=dict)
    restaurants: list = field(default_factory=list)
    dishes: list = field(default_factory=list)
    selected: dict | None = None
    quantity: int = 1
    displayed: str | None = None
    last_order_id: int | None = None
    address_id: int | None = None
    pending_action: dict | None = None

    def update(self, message):
        text = message.lower()
        previous = dict(self.constraints)
        if re.search(r"\b(?:clear|reset) (?:my |all )?(?:food )?(?:filters|constraints|preferences)\b", text):
            self.constraints.clear()
            self.dishes.clear()
            self.restaurants.clear()
            self.selected = None
            self.displayed = None
        # Only explicit constraints are retained. The profile remains enforced by Commerce.
        for pattern, diet in ((r"\bjain\b", "jain"), (r"\beggetarian\b", "eggetarian"),
                              (r"\b(?:non[ -]?veg(?:etarian)?|nonvegetarian)\b", "nonveg"),
                              (r"\b(?:veg|vegetarian)\b", "veg")):
            if re.search(pattern, text):
                self.constraints["diet"] = diet
                break
        budget = re.search(
            r"(?:under|below|within|budget(?: of)?|up to|less than)\s*(?:₹|rs\.?\s*|inr\s*)?\s*(\d+(?:\.\d+)?)"
            r"|(?:₹|rs\.?\s*|inr\s*)?\b(\d+(?:\.\d+)?)\s*(?:₹|rs\.?|inr|rupees?)?\s*(?:ke andar|se kam|tak|ke neeche)\b",
            text,
        )
        if budget and (budget.group(2) or not re.search(r"(?:minutes?|mins?)\b", text[budget.end():budget.end()+9])):
            amount_str = budget.group(1) or budget.group(2)
            # Avoid treating "30 min ke andar" as a budget.
            snippet = budget.group(0)
            if not re.search(r"\b(?:minutes?|mins?)\b", snippet):
                self.constraints["budget"] = amount_str
        eta = re.search(
            r"(?:within|under|in|less than)\s+(\d+)\s*(?:minutes?|mins?)\b"
            r"|\b(\d+)\s*(?:minutes?|mins?)\s*(?:mein|me|ke andar|tak)\b",
            text,
        )
        if eta:
            self.constraints["max_eta"] = int(eta.group(1) or eta.group(2))
        if re.search(r"\b(?:mild|not spicy|less spicy|spicy kam|kam spicy|teekha kam|kam teekha|halka)\b", text):
            self.constraints.pop("min_spice", None)
            self.constraints["max_spice"] = 2
        elif re.search(r"\b(?:spicy|hot|teekha|zyada spicy|jyada spicy|chatpata)\b", text):
            self.constraints["min_spice"] = 3
            self.constraints.pop("max_spice", None)
        avoid = re.search(r"\b(?:without|avoid|allergic to|allergy to|no|bina)\s+([a-z_ -]+?)(?=[,.!?]|\s+(?:under|within|for|please|and (?:find|show)|ke andar|mein)\b|$)", text)
        if avoid:
            values = [allergen(v) for v in re.split(r"\s+(?:and|or|aur)\s+|\s*,\s*", avoid.group(1)) if v.strip()]
            self.constraints["avoid"] = sorted(set(self.constraints.get("avoid", []) + values))
        avoid_suffix = re.search(r"\b([a-z_]+)\s+ke\s+bina\b", text)
        if avoid_suffix:
            self.constraints["avoid"] = sorted(set(self.constraints.get("avoid", []) + [allergen(avoid_suffix.group(1))]))
        rating = re.search(r"(?:rating(?: of)?|rated|at least)\s*(\d(?:\.\d+)?)\s*(?:stars?|rating)?", text)
        if rating and 0 <= float(rating.group(1)) <= 5 and not eta:
            self.constraints["min_rating"] = float(rating.group(1))
        elif re.search(r"\b(?:good|high|highly rated)\s+ratings?\b|\bhighly rated\b", text):
            self.constraints["min_rating"] = 4.0
        people = re.search(r"\bfor\s+(two|three|four|\d+)\s*(?:people|persons?|diners?)?\b", text)
        if people:
            count = {"two": 2, "three": 3, "four": 4}.get(people.group(1))
            self.constraints["people"] = count or min(20, max(1, int(people.group(1))))
        if previous != self.constraints:
            # Previously displayed numbers no longer describe the new filter set.
            self.dishes.clear()
            self.restaurants.clear()
            self.selected = None
            self.displayed = None

    def eligible(self, dish, profile):
        if dish.get("available") is not True:
            return False
        for diet in (profile.get("diet"), self.constraints.get("diet")):
            kind = dish.get("veg_type")
            allowed = {"veg": kind == "veg", "nonveg": kind in {"veg", "egg", "nonveg"},
                       "eggetarian": kind in {"veg", "egg"},
                       "jain": kind == "veg" and dish.get("jain_friendly") is True}
            if diet and not allowed.get(diet, False):
                return False
        avoid = {allergen(a) for a in [*profile.get("allergens", []), *self.constraints.get("avoid", [])]}
        listed = dish.get("allergens")
        if avoid and (not isinstance(listed, list) or not listed or not all(isinstance(a, str) and a.strip() for a in listed)
                      or avoid.intersection(allergen(a) for a in listed)):
            return False
        price = amount(dish.get("price"))
        budget = amount(self.constraints.get("budget", profile.get("default_budget")))
        if price is None or (budget is not None and price * self.constraints.get("people", 1) > budget):
            return False
        spice = dish.get("spice_level")
        if "min_spice" in self.constraints and (not isinstance(spice, int) or spice < self.constraints["min_spice"]):
            return False
        if "max_spice" in self.constraints and (not isinstance(spice, int) or spice > self.constraints["max_spice"]):
            return False
        return True

    def restaurant_eligible(self, restaurant):
        if self.constraints.get("max_eta") is not None:
            eta = amount(restaurant.get("eta_minutes"))
            if eta is None or eta > self.constraints["max_eta"]:
                return False
        if self.constraints.get("min_rating") is not None:
            rating = amount(restaurant.get("rating"))
            if rating is None or rating < amount(self.constraints["min_rating"]):
                return False
        return True

    def restaurant_for(self, restaurant_id):
        return next((r for r in self.restaurants if r.get("id") == restaurant_id), {})

    def observe(self, name, result, profile):
        if name == "search_restaurants" and isinstance(result.get("restaurants"), list):
            self.restaurants = result["restaurants"][:30]
            self.dishes = []
            self.selected = None
            self.displayed = "restaurants"
        elif name == "get_menu" and isinstance(result.get("dishes"), list):
            restaurant = result.get("restaurant") or {}
            search = next((r for r in self.restaurants if r.get("id") == restaurant.get("id")), {})
            self.dishes = [{**d, "restaurant_name": restaurant.get("name"),
                            "restaurant_open": restaurant.get("is_open"),
                            "restaurant_rating": search.get("rating"), "eta_minutes": search.get("eta_minutes")}
                           for d in result["dishes"][:100] if self.eligible(d, profile) and self.restaurant_eligible(search)]
            self.selected = None
            self.displayed = "dishes"
        elif name == "add_to_cart":
            self.quantity = next((i["quantity"] for i in result.get("cart", {}).get("items", [])
                                  if self.selected and i.get("dish_id") == self.selected.get("id")), self.quantity)
        elif name in {"track_order", "cancel_order"} and isinstance(result.get("id"), int):
            self.last_order_id = result["id"]

    def select(self, message):
        """Return (dish, clarification) for references, or (None, None) for unrelated text."""
        text = message.lower()
        ordinal = re.search(r"\b(first|second|third|fourth|fifth|[1-9](?:st|nd|rd|th))\b", text)
        cheapest = bool(re.search(r"\b(?:cheapest|lowest priced|least expensive)\b", text))
        reference = bool(re.search(r"\b(?:that one|this one|that dish|this dish|that|it|same dish|more)\b", text))
        if ordinal or cheapest:
            if self.displayed != "dishes" or not self.dishes:
                return None, "Which dish would you like? Please open a restaurant menu first."
            if ordinal:
                label = ordinal.group(1)
                index = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4}.get(label)
                if index is None:
                    index = int(label[0]) - 1
                if index >= len(self.dishes):
                    return None, "That number is not in the current dish list. Which dish do you mean?"
                return self.dishes[index], None
            prices = [amount(d.get("price")) for d in self.dishes]
            valid = [p for p in prices if p is not None]
            matches = [d for d, p in zip(self.dishes, prices) if valid and p == min(valid)]
            return (matches[0], None) if len(matches) == 1 else (None, "Several dishes share the lowest price. Which one do you mean?")
        if reference:
            if self.selected:
                return self.selected, None
            if len(self.dishes) == 1:
                return self.dishes[0], None
            return None, "Which dish do you mean? Please choose a dish number or name."
        return None, None

    def display(self):
        if self.displayed == "dishes":
            def details(d):
                parts = [f'{d.get("name")} · {d.get("restaurant_name") or "Restaurant"} · ₹{d.get("price")}']
                if d.get("rating") is not None:
                    parts.append(f'dish rating {d["rating"]}')
                if d.get("eta_minutes") is not None:
                    parts.append(f'restaurant ETA {d["eta_minutes"]} min')
                if d.get("restaurant_open") is False:
                    parts.append("closed")
                return " · ".join(parts)
            listing = "\n".join(f'{i}. {details(d)}' for i, d in enumerate(self.dishes[:12], 1)) or "No dishes match your current constraints. Would you like to adjust them?"
            if self.constraints.get("people", 1) > 1:
                listing += f'\nBudget check assumes {self.constraints["people"]} portions, one per person, before delivery. Please verify serving sizes.'
            if self.constraints.get("avoid"):
                listing += "\nAllergen filtering uses catalog data. Confirm cross-contact with the restaurant."
            return listing
        if self.displayed == "restaurants":
            return "\n".join(f'{i}. {r.get("name")} · {r.get("cuisine")} · rating {r.get("rating")}'
                             + (f' · {r["eta_minutes"]} min' if r.get("eta_minutes") is not None else "")
                             + (" · closed" if r.get("is_open") is False else "")
                             for i, r in enumerate(self.restaurants, 1)) or "No restaurants match your current constraints. Would you like to adjust them?"
        return ""
