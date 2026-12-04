"""🤖 Two AI tiers (owner 2026-12-04): Sonnet for simple sorting, Opus for judgment calls; 💳 low-credit alerts."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import impact


class FakeClient:
    def __init__(self):
        self.calls = []
        outer = self

        class _M:
            def create(self, **kw):
                outer.calls.append(("plain", kw))
                return SimpleNamespace(model=kw["model"], usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=0),
                                       stop_reason="end_turn", content=[])

        class _B:
            def __init__(self):
                self.messages = _BM()

        class _BM:
            def create(self, **kw):
                outer.calls.append(("beta", kw))
                return SimpleNamespace(model=kw["model"], usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=0),
                                       stop_reason="end_turn", content=[])

        self.messages = _M()
        self.beta = _B()


class Tiers(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old = (impact.SPEND_FILE, impact.BALANCE_FILE, impact._spend, dict(impact.MODELS), dict(impact._bal))
        impact.SPEND_FILE = os.path.join(self.dir, "ai_spend.json")
        impact.BALANCE_FILE = os.path.join(self.dir, "ai_balance.json")
        impact._spend = None
        impact._bal["mtime"] = None
        impact.OUT_OF_CREDIT["at"] = None
        impact.MODELS.update(simple="claude-sonnet-5-5", judge="claude-opus-5-5")

    def tearDown(self):
        impact.SPEND_FILE, impact.BALANCE_FILE, impact._spend = self.old[:3]
        impact.MODELS.clear(); impact.MODELS.update(self.old[3])
        impact._bal.update(self.old[4])
        impact.OUT_OF_CREDIT["at"] = None

    def set_balance(self, usd, mtime):
        with open(impact.BALANCE_FILE, "w") as f:
            json.dump({"usd": usd}, f)
        os.utime(impact.BALANCE_FILE, (mtime, mtime))

    def test_tiers_pick_models(self):
        c = FakeClient()
        impact.call(c, "simple", {"model": "x", "max_tokens": 10})
        impact.call(c, "judge", {"model": "x", "max_tokens": 10})
        self.assertEqual([k["model"] for _, k in c.calls], ["claude-sonnet-5-5", "claude-opus-5-5"])
        self.assertTrue(all(kind == "beta" and k["fallbacks"] == "default" for kind, k in c.calls))

    def test_cost_recorded_and_saved(self):
        c = FakeClient()
        impact.call(c, "judge", {"max_tokens": 10})        # 1M input on Opus 5.5 = $4
        self.assertAlmostEqual(impact.spend()["usd"], 4.0)
        impact._spend = None                                  # reload from disk
        self.assertAlmostEqual(impact.spend()["by"]["claude-opus-5-5"], 4.0)
        self.assertAlmostEqual(impact.spend()["total"], 4.0)

    def test_no_balance_set(self):
        self.assertIsNone(impact.balance())
        self.assertIn("not set", impact.budget_line())
        sent = []
        impact.BudgetWatch(lambda t, s: sent.append(t)).check({})
        self.assertEqual(sent, [])

    def test_low_balance_warns_once_then_again_after_topup(self):
        c = FakeClient()
        impact.call(c, "simple", {"max_tokens": 10})        # $2 spent before the balance was set: not counted
        self.set_balance(5.0, 1000)
        self.assertAlmostEqual(impact.balance(), 5.0)
        sent = []
        w = impact.BudgetWatch(lambda t, s: sent.append(t))
        impact.call(c, "simple", {"max_tokens": 10})        # 3.00 left
        w.check({})
        self.assertEqual(sent, [])
        impact.call(c, "simple", {"max_tokens": 10})        # 1.00 left
        impact.record("claude-sonnet-5-5", SimpleNamespace(input_tokens=300_000, output_tokens=0))   # 0.40 left
        w.check({}); w.check({})
        self.assertEqual(len(sent), 1)
        self.assertIn("$0.40", sent[0])
        self.set_balance(10.0, 2000)                          # owner topped up
        self.assertAlmostEqual(impact.balance(), 10.0)
        w.check({})
        self.assertEqual(len(sent), 1)
        impact._spend = None; impact._bal["mtime"] = None     # restart keeps the count
        self.assertAlmostEqual(impact.balance(), 10.0)

    def test_out_of_credit_error_posts_once(self):
        class Broke(FakeClient):
            pass
        c = Broke()
        def boom(**kw):
            raise RuntimeError("Your credit balance is too low to access the Anthropic API.")
        c.beta.messages.create = boom
        sent = []
        w = impact.BudgetWatch(lambda t, s: sent.append(t))
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                impact.call(c, "judge", {"max_tokens": 10})
            w.check({})
        self.assertEqual(len(sent), 1)
        self.assertIn("ran out", sent[0])
        impact.call(FakeClient(), "judge", {"max_tokens": 10})   # works again after a top-up
        w.check({})
        self.assertIsNone(impact.OUT_OF_CREDIT["at"])

    def test_new_month_keeps_total(self):
        impact.record("claude-opus-5-5", SimpleNamespace(input_tokens=1_000_000, output_tokens=0),
                      now=datetime(2026, 12, 31, tzinfo=timezone.utc))
        s = impact.spend(now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(s["usd"], 0.0)
        self.assertAlmostEqual(s["total"], 4.0)


if __name__ == "__main__":
    unittest.main()
