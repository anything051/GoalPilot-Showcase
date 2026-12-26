import tempfile
import unittest

from goalpilot.local_app.unified_plan import (
    build_unified_schedule, four_week_sample, four_week_gap_sample,
)
from goalpilot.local_app.unified_memory import seed_unified_memory
from goalpilot.memory_layers import LayeredMemoryStore


class Schedule(unittest.TestCase):
    def test_feasible(self):
        plan = build_unified_schedule(four_week_sample())
        self.assertEqual(plan["status"], "feasible")
        self.assertEqual(len(plan["tasks"]), 12)
        self.assertEqual(plan["summary"]["scheduled_minutes"], 1260)
        self.assertFalse(plan["summary"]["is_confirmed"])

    def test_gap(self):
        plan = build_unified_schedule(four_week_gap_sample())
        self.assertEqual(plan["status"], "infeasible")
        s = plan["summary"]
        self.assertEqual((s["demand_minutes"], s["scheduled_minutes"],
                          s["unscheduled_minutes"], s["gap_minutes"]), (1860, 960, 900, 360))

    def test_traceability(self):
        for sample in (four_week_sample, four_week_gap_sample):
            plan = build_unified_schedule(sample())
            for task in plan["tasks"]:
                blocks = [b["block_id"] for b in plan["blocks"] if b["task_id"] == task["task_id"]]
                self.assertCountEqual(blocks, task["block_ids"])
                self.assertEqual(task["minutes"], task["scheduled_minutes"] + task["unscheduled_minutes"])


class Memory(unittest.TestCase):
    cutoff = "2027-01-10T18:00:00+08:00"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        self.store = LayeredMemoryStore(self.root)
        seed_unified_memory(self.store, "synthetic-demo", self.cutoff)

    def test_disabled(self):
        reads = []
        result = self.store.recall("synthetic-demo", self.cutoff, False, history_probe=lambda *x: reads.append(x))
        self.assertFalse(result.preferences)
        self.assertEqual(reads, [])

    def test_owner_isolation(self):
        self.assertTrue(self.store.recall("synthetic-demo", self.cutoff, True).preferences)
        self.assertFalse(self.store.recall("synthetic-other", self.cutoff, True).preferences)

    def test_retract_and_reload(self):
        before = self.store.recall("synthetic-demo", self.cutoff, True)
        source = before.effective_source_ids[0]
        self.store.retract_source("synthetic-demo", source, as_of=self.cutoff)
        after = LayeredMemoryStore(self.root).recall("synthetic-demo", self.cutoff, True)
        self.assertNotIn(source, after.effective_source_ids)
        self.assertGreater(after.memory_version, before.memory_version)
