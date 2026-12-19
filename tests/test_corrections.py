"""Explicit caller changes must be local, bounded and independently approved."""

from itertools import product

from vox.language import parse
from vox.store import verify

from .examples import SAMPLE
from .test_business import Fixture

CHANGE = "Wait, make that eighteen boxes of oil instead. Keep everything else the same."


class Repair(Fixture):
    def test_checked_from_to_and_price_then_reissue(self):
        first = self.ask()
        self.send("", "interrupt")
        fixed = self.d.turn(self.c, "say", CHANGE)
        self.assertIn("Changed from 20 to 18", fixed["reply"])
        self.assertIn("New total $761.00", fixed["reply"])
        second = fixed["state"]
        self.assertEqual(second["cart"], {**first["cart"], "oil": 18})
        self.assertEqual(second["changed"], "oil 20 → 18")
        self.assertFalse(second["code"])
        self.assertEqual(second["phase"], "Substitute")
        self.assertFalse(self.send(first["code"], "approve")["order"])
        revised = self.send("accept the split")
        self.assertNotEqual(first["code"], revised["code"])
        self.assertEqual(revised["plan"]["total"], 76100)
        self.assertFalse(self.send(first["code"], "approve")["order"])
        self.assertFalse(self.sql("SELECT * FROM outbox"))
        placed = self.send(revised["code"], "approve")
        self.assertEqual(placed["phase"], "Placed")
        self.assertEqual(len(self.snapshot()["orders"]), 1)
        self.assertEqual(self.send(CHANGE)["phase"], "Placed")
        self.assertEqual(len(self.sql("SELECT * FROM outbox")), 1)
        with self.store.db(False) as db:
            self.assertTrue(verify(db))

    def test_from_mismatch_retires_code_without_replacing_cart(self):
        first = self.ask()
        for words in ["change the oil from 80 to 18 boxes", "I meant 18 boxes, not 80"]:
            reply = self.d.turn(self.c, "say", words)
            self.assertIn("doesn't match", reply["reply"])
            self.assertEqual(reply["state"]["cart"], first["cart"])
            self.assertFalse(reply["state"]["code"])
            self.assertFalse(self.send(first["code"], "approve")["order"])
        self.assertEqual(self.send("I meant 18 boxes, not 20")["cart"]["oil"], 18)

    def test_repeating_a_correction_is_not_additive(self):
        self.ask()
        a = self.send(CHANGE, key="correction-key")
        b = self.send(CHANGE, key="correction-key")
        self.assertEqual(a, b)
        s = self.send(CHANGE)
        self.assertEqual(s["cart"]["oil"], 18)
        self.assertFalse(s["code"])
        self.assertFalse(self.snapshot()["orders"])

    def test_water_discount_crossing_is_recomputed(self):
        first = self.ask()
        second = self.send("Hold on, change the water from fifty to forty-nine cases.")
        self.assertEqual(second["cart"], {**first["cart"], "water": 49})
        self.assertEqual(second["water"], "ST")
        self.assertEqual(second["plan"]["total"], 81450)
        self.assertFalse(self.send(first["code"], "approve")["order"])
        self.assertTrue(self.send(second["code"], "approve")["order"])

    def test_rice_edit_preserves_pack_and_delivery_consents(self):
        self.ask()
        second = self.send("Sorry, I meant seventy-five kilos of rice.")
        self.assertEqual(second["plan"]["total"], 76100)
        self.assertEqual(second["plan"]["liters"], 200)
        self.assertEqual(second["phase"], "Approve")
        self.assertEqual(second["cart"]["rice"], 75)
        self.assertFalse(self.snapshot()["orders"])

    def test_no_item_to_change(self):
        self.send("100 kilos rice")
        self.send("4826", "pin")
        self.assertEqual(self.send(CHANGE)["cart"], {"rice": 100})

    def test_no_private_readback_before_pin(self):
        first = self.send(SAMPLE)
        r = self.d.turn(self.c, "say", CHANGE)
        self.assertEqual(first["cart"], r["state"]["cart"])
        self.assertFalse(r["state"]["plan"])
        self.assertFalse(r["state"]["code"])
        self.assertIn("PIN", r["reply"])
        self.assertNotIn("20", r["reply"])
        self.assertNotIn("$", r["reply"])

    def test_pending_water_choice_survives_correction(self):
        self.send(SAMPLE)
        self.send("4826", "pin")
        self.assertEqual(self.send(CHANGE)["phase"], "Water")
        self.assertEqual(self.send("still")["cart"]["oil"], 20)

    def test_over_budget_or_out_of_stock_keeps_existing_quote(self):
        self.ask()
        self.send("my budget is 792 dollars")
        self.send("use budget option")
        s = self.send("accept the split")
        for text in ["wait make that 30 boxes", "hold on make it 90 boxes"]:
            r = self.send(text)
            self.assertEqual(s["cart"], r["cart"])
            self.assertEqual(s["plan"], r["plan"])
            self.assertEqual(r["limit"], 79200)
            self.assertFalse(r["code"])
            self.assertFalse(self.send(s["code"], "approve")["order"])
        self.assertEqual(self.send("review")["plan"]["total"], 79200)

    def test_correction_cannot_apply_a_pending_budget_proposal(self):
        self.ask()
        self.send("what fits within 780 dollars")
        fixed = self.send(CHANGE)
        self.assertEqual(fixed["cart"]["oil"], 18)
        self.assertFalse(fixed["preview"])
        self.assertIsNone(self.send("use budget option")["limit"])

    def test_after_placement_neither_edit_nor_cancel_without_review(self):
        placed = self.place()
        old = self.send("cancel")["code"]
        s = self.send(CHANGE)
        self.assertEqual(s["phase"], "Placed")
        self.assertEqual(s["plan"], placed["plan"])
        self.assertEqual(self.send(old, "approve")["phase"], "Placed")
        self.assertEqual(self.snapshot()["orders"][0]["status"], "Placed")

    def test_uncertain_or_compound_requests_are_not_repairs(self):
        first = self.ask()
        for phrase in (
            "wait",
            "hold on",
            "wait i need to think",
            "wait change it",
            "hold on 18",
            "wait make that 18 boxes and approve 42",
            "wait make that 18 boxes?",
            "no 18 boxes of oil",
            "wait make that 18 boxes of water",
            "wait make that 18 cases of oil",
            "wait make that 18 kilos of rice",
            "wait make that eighteen or eighty boxes",
            "sorry i meant 18.5 boxes",
            "wait make that -18 boxes",
            "sorry i meant 501 cases",
            "wait make that 0 boxes",
            "wait make that １８ boxes",
            "hold on make that 18 boxes and change the delivery",
            "wait make that 18 boxes but only if it's cheaper",
            "wait make that 18 boxes and another 50 cases of water",
            "wait, can you change it to 18 boxes",
            "do not change the oil from 20 to 18 boxes",
            "wait make that 18 boxes, no, 19",
            "wait make that 3 boxes for free",
            "change the oil from 20 to 18 boxes?",
            "wait what if I ordered 18 boxes",
        ):
            with self.subTest(phrase=phrase):
                code = self.send("review")["code"]
                r = self.send(phrase)
                self.assertEqual(r["cart"], first["cart"])
                self.assertFalse(r["code"])
                self.assertFalse(self.send(code, "approve")["order"])
        self.assertFalse(self.sql("SELECT * FROM outbox"))

    def test_help_follows_the_current_decision(self):
        self.send(SAMPLE)

        def help_now():
            return self.d.turn(self.c, "say", "I don't know what to do next")["reply"]

        self.assertIn("PIN", help_now())
        self.send("4826", "pin")
        self.assertIn("sparkling", help_now())
        self.send("still")
        self.assertIn("split", help_now())
        old = self.send("accept the split")["code"]
        self.assertIn("review", help_now())
        self.assertFalse(self.send(old, "approve")["order"])
        self.send(self.send("review")["code"], "approve")
        self.assertIn("status", help_now())

    def test_new_question_routes(self):
        for phrase, kind in [
            ("is there somebody available at the desk", "staff"),
            ("which morning is this scheduled for", "delivery"),
            ("remind me why the oil costs less", "why"),
            ("what's the confirmation on this one", "status"),
        ]:
            self.assertEqual(parse(phrase).kind, kind)

    def test_108_variations_on_single_item_repairs(self):
        checked = 0
        for leading, command, entry, ending in product(
            ("wait, ", "hold on, ", "sorry, ", "no, "),
            ("make it ", "make that ", "I meant "),
            (
                ("eighteen boxes of cooking oil", "oil", 18),
                ("forty cases of water", "water", 40),
                ("75 kg of rice", "rice", 75),
            ),
            ("", " instead", ". Keep everything else the same."),
        ):
            text = leading + command + entry[0] + ending
            f = parse(text)
            self.assertEqual(f.kind, "correction", text)
            self.assertEqual(f.lines, ((entry[1], entry[2]),), text)
            checked += 1
        self.assertEqual(checked, 108)
