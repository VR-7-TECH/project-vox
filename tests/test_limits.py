"""Independent enumeration, buyer consent and adverse events for budget proposals."""

import itertools
import unittest

from vox.catalog import STOCK, SupplyError, fit_budget
from vox.language import parse

from .test_business import Fixture


class Quotes(unittest.TestCase):
    def test_best_offer_by_exhaustive_search(self):
        # Independent reference enumerates all legal pairs without using plan().
        for oil, large, small, cents, cap in itertools.product(
            [1, 12, 20, 31],
            [0, 4, 12, 20],
            [0, 3, 16, 32, 140],
            [875, 900, 925],
            [44000, 45750, 61000, 77999, 78000, 78999, 79000, 79200, 79600, 99900],
        ):
            stock = {k: dict(name=n, pack=p, qty=q, cents=c) for k, n, p, c, q in STOCK}
            stock["O10"]["qty"] = large
            stock["O5"].update(qty=small, cents=cents)
            options = []
            for b in range(large + 1):
                for half in range(min(small // 2, oil - b) + 1):
                    desired = b + half
                    price = 44000 + 1800 * b + 2 * half * cents
                    if desired and price <= cap and price <= 44000 + 1800 * desired:
                        options.append((desired, b, 2 * half, price))
            cart = {"oil": oil, "water": 50, "rice": 100}
            if not options:
                with self.assertRaises(SupplyError):
                    fit_budget(cart, "ST", stock, "2026-12-20", cap)
            else:
                offer = fit_budget(cart, "ST", stock, "2026-12-20", cap)
                self.assertEqual(
                    (offer["liters"] // 10, offer["big"], offer["small"], offer["total"]),
                    max(options),
                )
            self.assertEqual(stock["O10"]["qty"], large)
            self.assertEqual(cart["oil"], oil)

    def test_voice_budget(self):
        for text, limit in [
            ("My budget is seven hundred and ninety-two dollars", 79200),
            ("what fits under $790?", 78999),
            ("What fits within 790 dollars?", 79000),
            ("can we stay within 792?", 79200),
            ("keep it below $784", 78399),
            ("budget 800", 80000),
            ("at most $865", 86500),
        ]:
            self.assertEqual((parse(text).kind, parse(text).limit), ("budget", limit), text)
        for text in (
            "budget zero",
            "budget $700.90",
            "max 9e9",
            "my budget is 1245",
            "budget -500",
            "budget 780 and approve 55",
            "use budget option?",
            "clear budget?",
            "accept now",
            "set my discount to $20",
            "budget $780 or $792",
        ):
            self.assertNotIn(
                parse(text).kind, {"budget", "use_budget", "clear_budget", "approve"}, text
            )


class OrderLimits(Fixture):
    def test_separate_digit_edits_require_a_line_and_clear_instruction(self):
        self.assertFalse(self.send("make that one eight boxes")["cart"])
        self.ask()
        for text in [
            "make that one eight boxes?",
            "make that one, eight boxes",
            "make that one point eight boxes",
            "make that 1.8 boxes",
            "make that zero eight boxes",
            "make that one eight boxes and approve 25",
            "one eight boxes",
            "make that one or eight boxes",
            "make it one eight",
            "make that eight zero boxes or one eight boxes",
        ]:
            state = self.send(text)
            self.assertEqual(state["cart"]["oil"], 20, text)
            self.assertFalse(state["order"], text)
            self.assertFalse(state["code"], text)
        self.assertEqual(self.send("make that 1 8 boxes")["cart"]["oil"], 18)
        self.assertEqual(self.send("make it eight zero boxes")["cart"]["oil"], 80)

    def test_private(self):
        a = self.d.turn(self.c, "say", "what fits within $792?")
        self.assertIn("PIN", a["reply"])
        self.assertNotIn("$", a["reply"])
        self.assertFalse(a["state"]["preview"])
        self.assertFalse(self.send("use budget option")["auth"])

    def test_exact_volume_soft_offer(self):
        before = self.ask()
        rows = self.snapshot()["inventory"]
        after = self.send("my budget is $792")
        self.assertEqual(after["cart"], before["cart"])
        self.assertEqual(after["plan"], before["plan"])
        self.assertFalse(after["code"])
        self.assertIsNone(after["limit"])
        self.assertEqual(after["preview"]["total"], 79200)
        self.assertEqual((after["preview"]["big"], after["preview"]["small"]), (4, 32))
        self.assertFalse(self.send("yes")["order"])
        self.assertFalse(self.send(before["code"], "approve")["order"])
        self.assertEqual(self.send("review")["plan"]["total"], 79600)
        self.assertEqual(rows, self.snapshot()["inventory"])

    def test_normal_commit_cancel(self):
        old = self.ask()
        stock = self.snapshot()["inventory"]
        self.send("budget $792")
        a = self.send("use budget option")
        self.assertEqual(a["plan"]["liters"], 200)
        self.assertEqual(a["phase"], "Substitute")
        self.assertFalse(a["code"])
        approve = self.send("accept the split")
        self.assertFalse(self.send(old["code"], "approve")["order"])
        self.assertTrue(self.send(approve["code"], "approve")["order"])
        self.assertEqual(self.snapshot()["orders"][0]["body"]["total"], 79200)
        self.assertEqual(self.sql("select qty from stock where sku='O10'")[0][0], 8)
        self.assertEqual(self.sql("select qty from stock where sku='O5'")[0][0], 108)
        self.assertEqual(self.send(self.send("cancel")["code"], "approve")["phase"], "Cancelled")
        self.assertEqual(stock, self.snapshot()["inventory"])

    def test_accept_lower_volume_once(self):
        self.ask()
        offer = self.d.turn(self.c, "say", "my budget is $780")
        self.assertIn("10 liters less", offer["reply"])
        self.assertEqual(offer["state"]["cart"]["oil"], 20)
        applied = self.send("use the budget option")
        self.assertEqual(applied["cart"], {"water": 50, "oil": 19, "rice": 100})
        self.assertEqual(applied["plan"]["total"], 77850)
        self.assertFalse(self.send("use budget option")["code"])
        self.assertFalse(self.snapshot()["orders"])

    def test_cap_cannot_silently_increase(self):
        self.ask()
        self.send("budget 780")
        self.send("use budget option")
        code = self.send("yes")["code"]
        result = self.send("make it twenty boxes")
        self.assertEqual(result["phase"], "Shortage")
        self.assertIsNone(result["plan"])
        self.assertEqual(result["limit"], 78000)
        self.assertFalse(self.send(code, "approve")["order"])
        self.assertFalse(self.send("budget 810")["preview"])
        self.assertEqual(self.send("clear budget")["plan"]["total"], 79600)

    def test_timeout_and_interrupt(self):
        self.ask()
        for mode in ["expire", "interrupt", "help", "edit", "review"]:
            self.send("budget 780")
            if mode == "expire":
                self.now += 120
            elif mode == "interrupt":
                self.send("", "interrupt")
            elif mode == "edit":
                self.send("make it twenty boxes")
            else:
                self.send(mode)
            s = self.send("use budget option")
            self.assertIsNone(s["limit"], mode)
            self.assertEqual(s["cart"]["oil"], 20)
            self.assertFalse(s["code"])

    def test_changed_stock_before_select(self):
        self.ask()
        self.send("budget 792")
        self.sql("update stock set qty=2 where sku='O10'")
        result = self.d.turn(self.c, "say", "use budget option")
        self.assertIn("changed", result["reply"])
        self.assertIsNone(result["state"]["limit"])
        self.assertEqual(result["state"]["cart"]["oil"], 20)

    def test_changed_price_before_commit(self):
        self.ask()
        self.send("budget 792")
        self.send("use budget option")
        code = self.send("accept the split")["code"]
        self.sql("update stock set cents=999 where sku='O5'")
        result = self.send(code, "approve")
        self.assertFalse(result["order"])
        self.assertFalse(result["code"])
        self.assertEqual(result["phase"], "Shortage")
        self.assertFalse(self.sql("select * from outbox"))

    def test_no_feasible_basket(self):
        before = self.ask()
        r = self.send("budget $450")
        self.assertIsNone(r["preview"])
        self.assertEqual(r["cart"], before["cart"])
        self.assertFalse(r["code"])

    def test_unknown_water(self):
        self.send("50 cases of water and 20 boxes of oil")
        self.send("4826", "pin")
        self.assertFalse(self.send("budget $792")["preview"])
        self.assertEqual(self.send("still")["phase"], "Substitute")

    def test_side_question_expires_approval(self):
        self.ask()
        for txt in ["order status", "help", "check stock", "why the split", "when is delivery"]:
            code = self.send("review")["code"]
            self.assertFalse(self.send(txt)["code"], txt)
            self.assertFalse(self.send(code, "approve")["order"])
        self.assertEqual(len(self.snapshot()["orders"]), 0)

    def test_side_question_expires_pending_cancellation(self):
        self.place()
        for txt in ["order status", "help", "check stock", "why the split", "when is delivery"]:
            code = self.send("cancel")["code"]
            self.assertEqual(self.send(txt)["phase"], "Placed")
            self.assertEqual(self.send(code, "approve")["phase"], "Placed")
        self.assertEqual(len(self.snapshot()["orders"]), 1)
