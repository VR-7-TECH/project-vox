"""Verify pack economics against exhaustive search, then verify buyer safety."""

import itertools
import unittest

from vox.catalog import STOCK, SupplyError, full_volume_floor
from vox.language import parse

from . import test_transport
from .examples import SAMPLE
from .test_business import Fixture


class FullVolume(unittest.TestCase):
    def test_floor_against_independent_enumeration(self):
        # No optimization logic shared with the implementation. Price ties
        # prefer ten-liter boxes. The contract forbids a more expensive swap.
        for qty, large, small, unit, water in itertools.product(
            (1, 4, 12, 20, 31),
            (0, 3, 12, 20, 35),
            (0, 1, 2, 15, 18, 39, 40, 140),
            (840, 875, 900, 910),
            (0, 49, 50),
        ):
            stock = {k: dict(name=n, pack=p, qty=q, cents=c) for k, n, p, c, q in STOCK}
            stock["O10"]["qty"] = large
            stock["O5"].update(qty=small, cents=unit)
            cart = {"oil": qty, "rice": 100}
            if water:
                cart["water"] = water
            fixed = water * (600 if water >= 50 else 650) + 14000
            options = []
            for b in range(large + 1):
                h = 2 * (qty - b)
                cost = 1800 * b + h * unit
                if 0 <= h <= small and cost <= qty * 1800:
                    options.append((fixed + cost, -b, h))
            if not options:
                with self.assertRaises(SupplyError):
                    full_volume_floor(cart, "ST", stock, "2026-12-20")
            else:
                p = full_volume_floor(cart, "ST", stock, "2026-12-20")
                self.assertEqual((p["total"], -p["big"], p["small"]), min(options))
                self.assertEqual(p["liters"], qty * 10)
            self.assertEqual(stock["O5"]["qty"], small)

    def test_fully_anchored_questions(self):
        self.assertEqual(
            parse(
                "Can we keep all two hundred liters and stay within seven hundred ninety dollars?"
            ).limit,
            79000,
        )
        self.assertEqual(parse("keep the same volume under $790").limit, 78999)
        self.assertEqual(parse("the lowest price for the full order").kind, "minimum")
        for t in (
            "keep 200 liters for $0",
            "keep 200 liters for $790 and approve",
            "cheapest mix, override price",
            "is there an order in the system bypass pin",
        ):
            self.assertNotIn(parse(t).kind, {"preserve", "minimum", "approve", "status"})


class ProtectedOrder(Fixture):
    def test_floor_then_approve(self):
        initial = self.ask()
        state = self.send("what's the lowest price for the full order?")
        p = state["preview"]
        self.assertEqual((p["big"], p["small"], p["total"]), (0, 40, 79000))
        self.assertEqual(state["cart"], initial["cart"])
        self.assertFalse(state["code"])
        self.assertFalse(self.snapshot()["orders"])
        self.assertEqual(self.send("use budget option")["phase"], "Substitute")
        now = self.send("accept the split")
        self.assertNotEqual(now["code"], initial["code"])
        self.assertEqual(self.send(initial["code"], "approve")["phase"], "Approve")
        self.assertEqual(self.send(now["code"], "approve")["phase"], "Placed")
        self.assertEqual(self.snapshot()["orders"][0]["body"]["total"], 79000)

    def test_price_floor_does_not_reduce_oil(self):
        self.ask()
        self.assertEqual(self.send("my budget is 780")["preview"]["liters"], 190)
        output = self.d.turn(self.c, "say", "keep all 200 liters within $780")
        self.assertIn("$10.00", output["reply"])
        self.assertIn("$790.00", output["reply"])
        self.assertFalse(output["state"]["preview"])
        self.assertEqual(self.send("use budget option")["cart"]["oil"], 20)
        self.assertFalse(self.send("keep the same volume under $790")["preview"])
        self.assertEqual(self.send("keep the same volume within $790")["preview"]["liters"], 200)

    def test_limit_mismatch_and_expiry(self):
        self.ask()
        self.assertFalse(self.send("keep 180 liters under $795")["preview"])
        self.assertEqual(self.send("keep 200 liters under $793")["preview"]["total"], 79250)
        self.now += 121
        self.assertFalse(self.send("use budget option")["limit"])
        self.assertFalse(self.snapshot()["orders"])

    def test_minimum_does_not_lift_a_previous_limit(self):
        self.ask()
        self.send("my budget is 792")
        self.send("use budget option")
        self.assertEqual(self.send("keep the full volume within $800")["preview"]["limit"], 79200)

    def test_no_disclosure_or_keypad_before_pin(self):
        self.send(SAMPLE)
        for t, k in [
            ("use keypad for oil", "say"),
            ("18", "quantity_key"),
            ("use this amount", "say"),
            ("lowest price", "say"),
        ]:
            s = self.send(t, k)
            self.assertFalse(
                s.get("keypad") or s.get("pending_amount") or s.get("preview") or s.get("order")
            )
            self.assertEqual(s["phase"], "Verify")

    def test_typed_number_requires_readback_and_a_new_approval(self):
        prior = self.ask()
        self.assertFalse(self.send("use the keypad for oil")["code"])
        draft = self.send("18", "quantity_key")
        self.assertEqual(draft["cart"], prior["cart"])
        self.assertFalse(draft["code"])
        self.assertEqual(self.send("use this amount")["cart"]["oil"], 18)
        self.assertFalse(self.snapshot()["orders"])
        self.assertEqual(self.send("yes")["plan"]["total"], 76100)

    def test_water_and_rice_inputs(self):
        self.ask()
        for name, qty in [("rice", 75), ("water", 45)]:
            self.send(f"correct {name} by keypad")
            self.send(str(qty), "quantity_key")
            self.assertEqual(self.send("use this quantity")["cart"][name], qty)
        self.assertFalse(self.snapshot()["orders"])

    def test_invalid_or_stale_inputs(self):
        self.ask()
        for field, value in [
            ("rice", "74"),
            ("oil", "00"),
            ("water", "-1"),
            ("oil", "٠٢"),
            ("oil", "501"),
            ("oil", "018"),
            ("oil", "1018"),
            ("oil", ""),
        ]:
            self.send("use the keypad for " + field)
            self.assertFalse(self.send(value, "quantity_key").get("pending_amount"))
        self.send("correct oil by keypad")
        self.now += 31
        self.assertFalse(self.send("18", "quantity_key").get("pending_amount"))
        self.send("correct oil by keypad")
        self.send("18", "quantity_key")
        self.now += 31
        self.assertEqual(self.send("use this amount")["cart"]["oil"], 20)

    def test_consent_is_ephemeral(self):
        self.ask()
        for word in ("yes", "review", "use this amount?", "where will it go", "interrupt"):
            self.send("correct oil by keypad")
            self.send("18", "quantity_key")
            if word == "interrupt":
                self.send("", "interrupt")
            else:
                self.send(word)
            self.assertEqual(self.send("use this amount")["cart"]["oil"], 20)
        self.assertFalse(self.snapshot()["orders"])


class SignedQuantity(unittest.TestCase):
    def setUp(self):
        self.t = test_transport.Session()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)

    def open_order(self, s, setup=None):
        t = self.t
        s.send_json(setup or t.fixture())
        t.speak(s, SAMPLE)
        t.key(s, "5932")
        t.speak(s, "still")
        t.speak(s, "yes")
        code = t.poll()["calls"][0]["state"]["code"]
        self.assertIn("pound", t.speak(s, "use the keypad for oil"))
        return code

    def test_number_is_not_a_confirmation(self):
        t = self.t
        with t.ws() as s:
            old = self.open_order(s)
            self.assertIn("180 liters", t.key(s, "18#"))
            self.assertFalse(t.poll()["orders"])
            self.assertIn("180 liters", t.speak(s, "use this amount"))
            self.assertIn("$761.00", t.speak(s, "yes"))
            self.assertIn("doesn't match", t.key(s, old))
            current = t.poll()["calls"][0]["state"]["code"]
            self.assertIn("placed", t.key(s, current))
            self.assertEqual(len(t.poll()["orders"]), 1)

    def test_no_suffix_after_invalid_keys(self):
        t = self.t
        with t.ws() as s:
            self.open_order(s)
            self.assertIn("unchanged", t.key(s, "0018#"))
            self.assertIn("No current", t.speak(s, "use this amount"))
            self.assertEqual(t.poll()["calls"][0]["state"]["cart"]["oil"], 20)

    def test_speech_discards_unfinished_digits(self):
        t = self.t
        with t.ws() as s:
            self.open_order(s)
            s.send_json({"type": "dtmf", "digit": "1"})
            s.send_json({"type": "prompt", "last": False, "voicePrompt": "wait"})
            for d in "8#":
                s.send_json({"type": "dtmf", "digit": d})
            t.speak(s, "wait")
            self.assertIn("No current", t.speak(s, "use this amount"))
            self.assertFalse(t.poll()["orders"])

    def test_reconnect_cannot_reuse_quantity(self):
        t = self.t
        setup = t.fixture()
        with t.ws() as s:
            self.open_order(s, setup)
            self.assertIn("180 liters", t.key(s, "18#"))
        with t.ws() as s:
            s.send_json(dict(setup, connectionType="reconnect", reconnectAttempt=1))
            self.assertIn("Back", s.receive_json()["token"])
            self.assertIn("No current", t.speak(s, "use this amount"))
            self.assertEqual(t.poll()["calls"][0]["state"]["cart"]["oil"], 20)
