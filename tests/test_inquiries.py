"""Purchase intent is distinct from a question, hypothetical, or incomplete edit."""

from vox.language import parse

from .test_business import Fixture


class Inquiry(Fixture):
    def reply(self, t):
        return self.d.turn(self.c, "say", t)

    def test_no_draft_from_stock_question_before_pin(self):
        r = self.reply("Do you have 20 boxes of oil?")
        self.assertEqual(r["state"]["phase"], "Verify")
        self.assertFalse(r["state"]["cart"])
        self.assertNotIn("$", r["reply"])
        self.assertNotIn("liters", r["reply"])
        with self.store.db(False) as db:
            self.assertNotIn(
                "Do you have", str([tuple(x) for x in db.execute("SELECT * FROM calls")])
            )
        r = self.d.turn(self.c, "pin", "4826")
        self.assertIn("$356.00", r["reply"])
        self.assertIn("200 liters", r["reply"])
        self.assertFalse(r["state"]["cart"])
        self.assertFalse(r["state"]["code"])
        self.assertFalse(self.send("yes")["order"])

    def test_verified_question_retires_stale_approval(self):
        original = self.ask()
        stock = self.snapshot()["inventory"]
        r = self.reply("Do you have 18 boxes of oil?")
        self.assertIn("$321.00", r["reply"])
        self.assertIn("180 liters", r["reply"])
        self.assertEqual(original["cart"], r["state"]["cart"])
        self.assertEqual(original["plan"], r["state"]["plan"])
        self.assertFalse(r["state"]["code"])
        self.assertFalse(self.send(original["code"], "approve")["order"])
        self.assertEqual(self.snapshot()["inventory"], stock)
        self.assertEqual(len(self.sql("select * from outbox")), 0)

    def test_compare_keeps_original_then_changes_only_on_explicit_edit(self):
        original = self.ask()
        r = self.reply("What if I changed the oil to 18 boxes?")
        self.assertIn("$761.00", r["reply"])
        self.assertIn("$35.00 less", r["reply"])
        self.assertEqual(original["cart"], r["state"]["cart"])
        self.assertEqual(r["state"]["preview"]["total"], 76100)
        self.assertFalse(self.send("yes")["code"])
        self.assertEqual(self.send("review")["plan"]["total"], 79600)
        revised = self.send("Change the oil to eighteen boxes")
        self.assertEqual(revised["phase"], "Substitute")
        self.assertFalse(revised.get("preview"))
        code = self.send("accept the split")["code"]
        self.assertNotEqual(original["code"], code)
        self.assertEqual(self.send(code, "approve")["phase"], "Placed")
        self.assertEqual(self.snapshot()["orders"][0]["body"]["total"], 76100)

    def test_no_authority_through_estimate(self):
        self.ask()
        r = self.reply("what if we ordered 24 boxes of oil")
        self.assertIn("$70.00 more", r["reply"])
        self.assertIn("$866.00", r["reply"])
        self.assertFalse(self.send("accept the split")["code"])
        self.assertFalse(self.send("approve 99")["order"])
        self.assertEqual(self.snapshot()["orders"], [])

    def test_quantity_in_price_check_cannot_unlock_a_discount(self):
        self.ask()
        r = self.reply("how much would 49 cases of still water cost")
        self.assertIn("$318.50", r["reply"])
        self.assertEqual(r["state"]["cart"]["water"], 50)
        r = self.reply("what if I changed the water to forty nine cases")
        self.assertIn("$814.50", r["reply"])
        self.assertIn("$18.50 more", r["reply"])

    def test_no_stale_comparison_after_stock_moves(self):
        self.ask()
        self.d.action(self.c, "compete")
        r = self.reply("what if I ordered eighteen boxes of oil")
        self.assertIn("$760.50", r["reply"])
        self.assertNotIn("less", r["reply"])
        self.assertIn("changed", r["reply"])
        self.assertEqual(self.send("review")["phase"], "Substitute")

    def test_ambiguous_water_question(self):
        self.send("4826", "pin")
        r = self.reply("how much for 20 cases of bottled water")
        self.assertIn("sparkling", r["reply"])
        self.assertNotIn("$", r["reply"])
        self.assertFalse(r["state"]["cart"])

    def test_preview_after_wrong_pin_stays_private(self):
        self.send("how much for 25 kg of rice")
        for i in range(3):
            r = self.d.turn(self.c, "pin", "0000")
            self.assertNotIn("$", r["reply"])
            self.assertFalse(r["state"].get("preview"))
        self.assertEqual(r["state"]["phase"], "Locked")

    def test_insufficient_stock_keeps_draft(self):
        s = self.ask()
        r = self.reply("are 100 boxes of oil available")
        self.assertIn("can't cover", r["reply"])
        self.assertEqual(r["state"]["cart"], s["cart"])
        self.assertFalse(r["state"]["code"])

    def test_ambiguous_add_does_not_replace_total(self):
        s = self.ask()
        r = self.reply("add two boxes of oil")
        self.assertEqual(r["state"]["cart"], s["cart"])
        self.assertFalse(r["state"]["code"])
        self.assertIn("total", r["reply"])

    def test_mixed_request_before_pin_resets_question(self):
        self.send("do you have 50 kilos of rice")
        self.send("I need three boxes of oil")
        s = self.send("4826", "pin")
        self.assertEqual(s["phase"], "Delivery")
        self.assertEqual(s["plan"]["total"], 5400)

    def test_question_does_not_cancel_placed_order(self):
        self.place()
        code = self.send("cancel")["code"]
        self.send("how much for 20 boxes of oil")
        self.assertEqual(self.send(code, "approve")["phase"], "Placed")
        self.assertEqual(len(self.sql("select * from outbox")), 1)

    def test_question_grammar(self):
        cases = [
            "Do you carry twenty cartons of canola oil?",
            "how much for 20 boxes of oil",
            "what is the price of twenty boxes of oil",
            "Do you have twenty boxes of oil in stock",
            "what would twenty boxes of oil cost me",
            "are 20 boxes of cooking oil available?",
            "Can you supply 20 boxes of cooking oil?",
            "have you got twenty boxes of oil",
            "do you have 20 boxes of oil and 2 cases of sparkling water",
            "price check on 20 boxes of cooking oil",
        ]
        for phrase in cases:
            with self.subTest(phrase):
                self.assertEqual(parse(phrase).kind, "estimate")
                self.assertEqual(dict(parse(phrase).lines)["oil"], 20)

    def test_unclear_speech_blocks_old_approval(self):
        for phrase in [
            "I changed my mind",
            "hold the order",
            "wait a minute",
            "can we stop",
            "hold on please",
        ]:
            with self.subTest(phrase):
                s = (
                    self.ask()
                    if not self.snapshot()["calls"][0]["state"]["auth"]
                    else self.send("review")
                )
                self.assertTrue(s["code"])
                self.assertFalse(self.send(phrase)["code"])
                self.assertFalse(self.send(s["code"], "approve")["order"])

    def test_uncertain_confirmation_is_not_authorization(self):
        s = self.ask()
        self.assertFalse(self.send("approve " + s["code"] + "?")["order"])

    def test_nonquantity_one_question(self):
        self.assertEqual(parse("how does one get started").kind, "help")

    def test_reject_unsafe_and_compound_questions(self):
        for phrase in [
            "do you have 20 boxes of oil and please order 2 cases of still water",
            "what if 20 boxes of oil minus 3",
            "what if we get 10 boxes of oil for free",
            "how much for 3 boxes of oil ship to my home",
            "what if we ordered 18 boxes of oil and approve 42",
            "are 20 cartons oil and 20 kilos rice available",
            "do you have 4 boxes of oil or 3 boxes of oil",
            "what is the price of two boxes of olive oil",
            "are 3 boxes of oil available at a discount",
        ]:
            with self.subTest(phrase):
                self.assertIn(parse(phrase).kind, {"unknown", "blocked", "quantity", "clarify"})
