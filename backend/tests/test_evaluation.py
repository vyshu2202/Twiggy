import json
import unittest
from pathlib import Path

from evaluation.scoring import check_dish, score_turn, summarize
from evaluation.run import connection_hint


class EvaluationScoringTest(unittest.TestCase):
    def test_connection_hint_does_not_echo_driver_details(self):
        hint = connection_hint(Exception("password authentication failed: private value"))
        self.assertIn("username and password", hint)
        self.assertNotIn("private value", hint)

    def test_cases_are_unique_and_have_turns(self):
        cases = json.loads((Path(__file__).resolve().parents[1] / "evaluation/scenarios.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 40)
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        self.assertTrue(all(c["turns"] and c["profile"]["city"] for c in cases))

    def test_constraint_scoring_uses_catalog_values(self):
        dish = {"id": "D1", "veg_type": "nonveg", "jain_friendly": False, "available": True,
                "allergens": ["peanuts"], "price": 400, "spice_level": 2}
        errors = check_dish(dish, {"diet": "veg", "avoid": ["peanut"], "max_price": 300, "min_spice": 3},
                            {"diet": "nonveg", "allergens": [], "budget": 500})
        self.assertEqual(len(errors), 4)
        score = score_turn({"tools_any": ["add_to_cart"]}, {"message": "Added", "tool_activity": [
            {"name": "add_to_cart", "is_error": False, "result": {"cart": {"items": [{"dish_id": "D1"}]}}}]},
            {"diet": "veg", "avoid": ["peanut"], "max_price": 300}, {"diet": "nonveg", "allergens": [], "budget": 500},
            {"D1": dish})
        self.assertTrue(score["violations"])
        self.assertTrue(score["tool_selection_correct"])

    def test_summary_uses_measured_denominators(self):
        results = [{"status": "passed", "constraint_checked": True, "violations": [], "turns": [
            {"tool_names": ["view_cart"], "latency_ms": 100, "tool_selection_checked": True,
             "tool_selection_correct": True,
             "usage": {"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500}}]},
            {"status": "failed", "constraint_checked": True, "violations": ["diet mismatch"], "turns": [
                {"latency_ms": 300, "error_kind": "gemini"}]}, {"status": "skipped", "turns": []}]
        m = summarize(results, input_cost_per_million=0.5, output_cost_per_million=2.0)
        self.assertEqual(m["task_success_rate"], 0.5)
        self.assertEqual(m["constraint_violation_rate"], 0.5)
        self.assertEqual(m["average_response_latency_ms"], 200)
        self.assertEqual(m["gemini_failures"], 1)
        self.assertEqual(m["average_tool_calls_per_success"], 1)
        self.assertEqual(m["total_tokens"], 1500)
        self.assertEqual(m["estimated_cost_usd"], 0.0015)
