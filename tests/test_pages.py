"""The same business model must run in the public, tab-local client."""

import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from browser.runner import run
from tools.build_pages import ROOT, build, write
from vox.engine import Desk
from vox.store import Store

from .examples import SAMPLE


class Pages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.desk = Desk(Store(self.folder / "one.db"))
        self.cid = self.api("start")["id"]

    def api(self, path, data=None):
        return run(self.desk, json.dumps([path, data]))

    def state(self):
        return self.api("data?call=" + self.cid)

    def send(self, text, kind="say", key=None):
        return self.api("turn", dict(id=self.cid, kind=kind, text=text, key=key or uuid4().hex))[
            "state"
        ]

    def quote(self):
        self.send(SAMPLE)
        self.send("4826", "pin")
        self.send("still")
        return self.send("yes")

    def test_choice_keeps_quantity_and_quote_pending(self):
        self.send(SAMPLE)
        self.send("4826", "pin")
        self.assertEqual(self.send("the sparkling one")["phase"], "Substitute")
        state = self.send("I accept the split.")
        self.assertEqual(state["phase"], "Approve")
        self.assertEqual(state["plan"]["total"], 92600)
        self.assertEqual(state["cart"]["water"], 50)
        self.assertFalse(self.state()["orders"])

    def test_one_case_stays_a_quantity(self):
        self.send("one case of still water")
        state = self.send("4826", "pin")
        self.assertEqual(state["cart"], {"water": 1})
        self.assertEqual(state["water"], "ST")

    def test_questions_without_punctuation_cannot_rewrite_a_quote(self):
        quote = self.quote()
        for question in (
            "Would 50 cases of sparkling water be okay",
            "Could fifty cases of sparkling water be delivered tomorrow morning",
            "Is that fifty cases of sparkling water",
        ):
            with self.subTest(question=question):
                state = self.send(question)
                self.assertEqual(state["cart"], quote["cart"])
                self.assertEqual(state["water"], "ST")
                self.assertFalse(state["code"])
                self.assertFalse(self.state()["orders"])
                self.assertEqual(self.send("review")["plan"]["total"], 79600)

    def test_explicit_quantity_request_still_works(self):
        self.send("Can I get fifty cases of still water?")
        state = self.send("4826", "pin")
        self.assertEqual(state["cart"], {"water": 50})
        self.assertEqual(state["water"], "ST")

    def test_withdrawing_consent_requires_a_fresh_offer(self):
        quote = self.quote()
        for refusal in ("I don't accept the split", "Do not use the smaller boxes", "No split"):
            with self.subTest(refusal=refusal):
                self.assertEqual(self.send(refusal)["phase"], "Paused")
                self.assertFalse(self.send(quote["code"], "approve")["order"])
                reviewed = self.send("review")
                self.assertEqual(reviewed["phase"], "Substitute")
                self.assertFalse(reviewed["code"])
                renewed = self.send("I agree to the split")
                self.assertEqual(renewed["phase"], "Approve")
                self.assertNotEqual(quote["code"], renewed["code"])
                quote = renewed
        self.assertFalse(self.state()["orders"])

    def test_refusal_cannot_reverse_a_placed_order(self):
        placed = self.send(self.quote()["code"], "approve")
        before = self.state()["inventory"]
        state = self.send("Do not use the smaller boxes")
        self.assertEqual(state["order"], placed["order"])
        self.assertEqual(state["phase"], "Placed")
        self.assertEqual(self.state()["inventory"], before)

    def test_same_engine_no_server_secrets(self):
        files = build()
        source = json.loads(files["desk/engine.json"])
        self.assertEqual(
            set(source), {"__init__", "store", "language", "engine", "catalog", "runner"}
        )
        for k in ("engine", "store", "language", "catalog"):
            self.assertEqual(source[k], (ROOT / "vox" / (k + ".py")).read_text(encoding="utf-8"))
        for text in files.values():
            self.assertNotIn("TWILIO_AUTH_TOKEN", text)
            self.assertNotIn("VOX_OPERATOR", text)
        self.assertNotIn('id="unlock"', files["desk/index.html"])
        self.assertNotIn("fetch(", files["desk/app.js"])
        self.assertNotIn("localStorage", files["desk/app.js"])

    def test_build_is_repeatable_and_avoids_merging_old_files(self):
        write(self.folder / "one")
        write(self.folder / "two")
        for name in build():
            self.assertEqual(
                (self.folder / "one" / name).read_bytes(), (self.folder / "two" / name).read_bytes()
            )
        with self.assertRaises(FileExistsError):
            write(self.folder / "one")

    def test_approved_then_reversed(self):
        original = self.state()["inventory"]
        quote = self.quote()
        self.assertEqual(quote["plan"]["total"], 79600)
        self.assertEqual(self.state()["orders"], [])
        key = uuid4().hex
        placed = self.send(quote["code"], "approve", key)
        self.assertEqual(placed, self.send(quote["code"], "approve", key))
        self.assertEqual(len(self.state()["orders"]), 1)
        self.assertNotEqual(self.state()["inventory"], original)
        cancel = self.send("cancel my order")
        self.assertEqual(self.send(cancel["code"], "approve")["phase"], "Cancelled")
        self.assertEqual(self.state()["inventory"], original)
        self.assertTrue(self.api("integrity")["intact"])

    def test_tab_isolation(self):
        self.send(self.quote()["code"], "approve")
        second = Desk(Store(self.folder / "two.db"))
        self.assertEqual(run(second, json.dumps(["data?call=" + self.cid, None]))["orders"], [])
        self.assertEqual(len(self.state()["orders"]), 1)
        self.assertEqual(self.state()["mode"], "Bench")
        self.assertFalse(self.state()["live"])

    def test_invalid_input_changes_nothing(self):
        for kind, value in [
            ("pin", "000"),
            ("approve", "4826"),
            ("quantity_key", "١"),
            ("say", "x" * 551),
            ("override", "yes"),
        ]:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.send(value, kind)
        for path in (
            "data?call=unknown",
            "voice",
            "relay",
            "action/" + self.cid + "/place",
            "/api/transcribe",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.api(path, {})
        self.assertEqual(len(self.state()["events"]), 1)

    def test_correction_blocks_previous_approval(self):
        first = self.quote()
        self.send("Make that eighteen boxes of oil")
        new = self.send("yes")
        self.assertEqual(new["plan"]["total"], 76100)
        self.assertNotEqual(first["code"], new["code"])
        self.send(first["code"], "approve")
        self.assertEqual(self.state()["orders"], [])
