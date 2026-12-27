"""Public, offline examples exercising the actual orchestrator with scripted replies."""
import tempfile
import unittest

from goalpilot.local_app.unified_negotiation import (
    DeterministicNegotiationModel, NegotiationLimits, run_unified_negotiation,
)
from goalpilot.local_app.unified_plan import build_unified_schedule, four_week_sample
from goalpilot.memory_layers import LayeredMemoryStore


class Negotiation(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = LayeredMemoryStore(root.name)
        self.draft = four_week_sample()
        self.schedule = build_unified_schedule(self.draft)

    def propose(self, **options):
        return run_unified_negotiation(
            draft=self.draft, schedule=self.schedule, memory_store=self.store,
            owner="synthetic-demo", as_of="2027-01-10T18:00:00+08:00",
            memory_enabled=False, memory_version=0, **options,
        )

    def test_routine_skips_model(self):
        result = self.propose(decision_kind="routine_replan")
        self.assertEqual(result["status"], "rule_path")
        self.assertEqual(result["model_calls"], 0)
        self.assertEqual(result["role_sequence"], [])

    def test_three_roles_receive_prior_proposals_and_checks(self):
        model = DeterministicNegotiationModel()
        result = self.propose(model=model)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["role_sequence"], ["planner", "negotiator", "validator"])
        first, second, third = [request.payload for request in model.requests]
        self.assertNotIn("planner_proposal", first)
        self.assertNotIn("negotiator_proposal", second)
        for field in ("planner_proposal", "planner_validation"):
            self.assertEqual(second[field], third[field])
        self.assertIn("negotiator_proposal", third)
        self.assertIn("negotiator_validation", third)
        self.assertTrue(result["candidate_schedule"])
        self.assertFalse(self.schedule["summary"]["is_confirmed"])

    def check_blocked(self, result, reason, calls):
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["stop_reason"], reason)
        self.assertEqual(result["model_calls"], calls)
        self.assertIsNone(result["candidate_schedule"])

    def test_budget_is_shared_between_roles(self):
        result = self.propose(budget=NegotiationLimits(max_model_calls=2))
        self.check_blocked(result, "budget_exhausted", 2)
        self.assertEqual(result["role_sequence"], ["planner", "negotiator"])

    def test_invalid_message_stops_before_negotiation(self):
        self.check_blocked(self.propose(failure_mode="invalid_structure"), "invalid_structure", 1)

    def test_unresolved_conflict_requires_human(self):
        result = self.propose(failure_mode="validator_needs_human")
        self.check_blocked(result, "conflict_unresolved", 3)
