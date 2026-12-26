import unittest
from contextlib import asynccontextmanager

from app.genie.context import FoodContext
from app.genie.agent import Agent
from app.genie.sessions import Conversation, Conversations
from app.genie.identity import Identity
from app.genie.gemini import GeminiFailure
from test_genie import ScriptedModel, answer, function, identity


class CatalogMCP:
    def __init__(self):
        self.calls = []
        self.fail_menu = False
        self.restaurants = [
            {"id": "R1", "name": "Kitchen One", "cuisine": "Indian", "rating": 4.5, "eta_minutes": 25, "is_open": True},
            {"id": "R2", "name": "Kitchen Two", "cuisine": "Indian", "rating": 4.2, "eta_minutes": 28, "is_open": True},
        ]
        self.dishes = [
            {"id": "D1", "restaurant_id": "R1", "name": "Paneer rice", "veg_type": "veg", "jain_friendly": True,
             "price": "180", "allergens": ["milk"], "spice_level": 4, "available": True, "rating": 4.4},
            {"id": "D2", "restaurant_id": "R1", "name": "Peanut rice", "veg_type": "veg", "jain_friendly": False,
             "price": "120", "allergens": ["peanuts"], "spice_level": 4, "available": True},
            {"id": "D3", "restaurant_id": "R2", "name": "Spiced dal", "veg_type": "veg", "jain_friendly": True,
             "price": "140", "allergens": ["mustard"], "spice_level": 3, "available": True},
            {"id": "D4", "restaurant_id": "R2", "name": "Unknown soup", "veg_type": "veg", "jain_friendly": True,
             "price": "100", "allergens": [], "spice_level": 4, "available": True},
        ]
        self.quantities = {}
        self.tools = {name: name for name in ("search_restaurants", "get_menu", "add_to_cart", "view_cart",
                                               "preview_order", "place_order", "track_order", "cancel_order")}

    async def call(self, name, args):
        self.calls.append((name, args))
        if name == "search_restaurants":
            return {"restaurants": self.restaurants}, False
        if name == "get_menu":
            if self.fail_menu:
                return {"error": "Unavailable"}, True
            rid = args["restaurant_id"]
            return {"restaurant": next(r for r in self.restaurants if r["id"] == rid),
                    "dishes": [d for d in self.dishes if d["restaurant_id"] == rid]}, False
        if name == "add_to_cart":
            did = args["dish_id"]
            self.quantities[did] = self.quantities.get(did, 0) + args["quantity"]
            return {"cart": {"items": [{"dish_id": did, "quantity": self.quantities[did]}]}}, False
        return {"error": "Unexpected call"}, True

    @asynccontextmanager
    async def connect(self, token):
        yield self


class ContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_failure_does_not_warn_of_cart_changes(self):
        class SearchMCP(CatalogMCP):
            async def call(self, name, args):
                return {"data": "read result"}, False
        model = ScriptedModel([function("search_restaurants", city="Hyderabad"), GeminiFailure("unavailable")])
        result = await Agent(model, SearchMCP().connect).respond(Conversation(), identity(), "Find restaurants")
        self.assertIn("No cart or order changes were made", result["message"])

    async def test_search_does_not_require_second_gemini_request(self):
        mcp = CatalogMCP()
        model = ScriptedModel([function("search_restaurants", city="Hyderabad")])
        result = await Agent(model, mcp.connect).respond(Conversation(), identity(), "Find vegetarian food")
        self.assertIn("Paneer rice", result["message"])
        self.assertEqual(len(model.histories), 1)

    async def test_cart_result_does_not_require_second_gemini_request(self):
        class CartMCP(CatalogMCP):
            async def call(self, name, args):
                if name == "view_cart":
                    return {"cart": {"items": [{"quantity": 2, "name": "Dal", "line_total": "280"}],
                                     "subtotal": "280", "delivery_fee": "25", "total": "305"}}, False
                return await super().call(name, args)
        model = ScriptedModel([])
        result = await Agent(model, CartMCP().connect).respond(Conversation(), identity(), "Show my cart")
        self.assertIn("Total ₹305", result["message"])
        self.assertEqual(len(model.histories), 0)

    async def test_combined_search_cheapest_and_add_more(self):
        mcp = CatalogMCP()
        model = ScriptedModel([function("search_restaurants", city="Hyderabad"), answer("Results")])
        agent, state = Agent(model, mcp.connect), Conversation()
        result = await agent.respond(state, identity(), "Find spicy vegetarian food without peanuts under ₹300 within 30 minutes")
        search = mcp.calls[0][1]
        self.assertEqual((search["diet"], search["max_price"], search["max_eta"]), ("veg", 300, 30))
        self.assertIn("Paneer rice", result["message"])
        self.assertNotIn("Peanut rice", result["message"])
        self.assertNotIn("Unknown soup", result["message"])
        self.assertIn("cross-contact", result["message"])
        result = await agent.respond(state, identity(), "Which one is cheapest?")
        self.assertIn("Spiced dal", result["message"])
        result = await agent.respond(state, identity(), "Add two plates of that")
        self.assertIn("Added 2", result["message"])
        await agent.respond(state, identity(), "Add two more")
        self.assertEqual(mcp.quantities, {"D3": 4})
        self.assertEqual(state.food.quantity, 4)

    async def test_ordinal_ambiguity_and_stale_menu(self):
        mcp = CatalogMCP()
        agent = Agent(ScriptedModel([function("search_restaurants", city="Hyderabad"), answer("Results")]), mcp.connect)
        state = Conversation()
        await agent.respond(state, identity(), "Find food")
        result = await agent.respond(state, identity(), "Add that one")
        self.assertIn("choose a dish", result["message"])
        mcp.dishes[0]["available"] = False
        result = await agent.respond(state, identity(), "Add the first dish")
        self.assertIn("could not be verified", result["message"])
        self.assertFalse(mcp.quantities)
        mcp.fail_menu = True
        result = await agent.respond(state, identity(), "Add the second dish")
        self.assertFalse(mcp.quantities)

    async def test_restaurant_reference_and_failed_menu(self):
        mcp = CatalogMCP()
        agent = Agent(ScriptedModel([function("search_restaurants", city="Hyderabad"), answer("Results")]), mcp.connect)
        state = Conversation()
        await agent.respond(state, identity(), "Find restaurants")
        mcp.fail_menu = True
        result = await agent.respond(state, identity(), "Show the second restaurant menu")
        self.assertIn("couldn't retrieve", result["message"])
        self.assertEqual(mcp.calls[-1], ("get_menu", {"restaurant_id": "R2"}))

    async def test_unrequested_preview_and_cross_user_context(self):
        mcp = CatalogMCP()
        agent = Agent(ScriptedModel([function("preview_order", address_id=1), answer("Please request a preview.")]), mcp.connect)
        state = Conversation()
        result = await agent.respond(state, identity(), "Show food")
        self.assertFalse(mcp.calls)
        self.assertIsNone(state.pending)
        sessions = Conversations()
        from uuid import uuid4
        cid = uuid4()
        first, second = sessions.acquire(1, cid), sessions.acquire(2, cid)
        first.food.constraints["diet"] = "jain"
        self.assertFalse(second.food.constraints)
        sessions.release(first)
        sessions.release(second)

    async def test_eta_address_clarification_resumes_search(self):
        mcp = CatalogMCP()
        model = ScriptedModel([function("search_restaurants", city="Hyderabad"), answer("Results")])
        agent, state = Agent(model, mcp.connect), Conversation()
        user = identity()
        user = Identity(user.user_id, user.token, user.profile,
                        [*user.addresses, {"id": 2, "city": "Hyderabad", "has_coordinates": True}])
        result = await agent.respond(state, user, "Find restaurants within 30 minutes")
        self.assertIn("Which delivery address", result["message"])
        self.assertFalse(mcp.calls)
        await agent.respond(state, user, "Use address 2")
        self.assertEqual(mcp.calls[0][1]["address_id"], 2)
        self.assertEqual(mcp.calls[0][1]["max_eta"], 30)

    def test_diets_budget_and_unknown_allergens(self):
        food = FoodContext()
        food.update("Suggest Jain food for two within ₹500 without peanuts")
        dish = CatalogMCP().dishes[0]
        self.assertTrue(food.eligible(dish, identity().profile))
        self.assertFalse(food.eligible({**dish, "price": "260"}, identity().profile))
        self.assertFalse(food.eligible({**dish, "allergens": None}, identity().profile))
        self.assertFalse(food.eligible({**dish, "veg_type": "egg"}, identity().profile))
        food.update("Reset my food filters")
        self.assertFalse(food.constraints)

    def test_hinglish_constraints(self):
        food = FoodContext()
        food.update("veg wala spicy kam khana 300 ke andar 30 min mein bina peanuts")
        self.assertEqual(food.constraints["diet"], "veg")
        self.assertEqual(food.constraints["max_spice"], 2)
        self.assertEqual(food.constraints["budget"], "300")
        self.assertEqual(food.constraints["max_eta"], 30)
        self.assertIn("peanut", food.constraints["avoid"])
        food.update("peanuts ke bina chatpata food 250 tak")
        self.assertEqual(food.constraints["min_spice"], 3)
        self.assertEqual(food.constraints["budget"], "250")

    async def test_hinglish_cart_lookup_and_stream_events(self):
        from app.genie.agent import event_sink
        events = []
        class CartMCP(CatalogMCP):
            async def call(self, name, args):
                if name == "view_cart":
                    return {"cart": {"items": [{"quantity": 1, "name": "Dal", "line_total": "140"}],
                                     "subtotal": "140", "delivery_fee": "25", "total": "165"}}, False
                return await super().call(name, args)
        token = event_sink.set(events.append)
        try:
            result = await Agent(ScriptedModel([]), CartMCP().connect).respond(Conversation(), identity(), "mera cart dikhao")
        finally:
            event_sink.reset(token)
        self.assertIn("Total ₹165", result["message"])
        self.assertEqual(events, [{"type": "tool", "name": "view_cart", "is_error": False, "status": "completed"}])
        self.assertIn("usage", result)
