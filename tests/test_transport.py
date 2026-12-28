"""Loopback ASGI fixtures. No account, speech service, network or real calls."""

import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

from vox.config import Settings
from vox.server import create

from .examples import SAMPLE


class Session(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "vox.db")
        self.cfg = Settings(
            self.path,
            "X" * 42,
            "5932",
            "https://unit.example",
            "AC" + "0" * 32,
            "t" * 32,
            "+12025550144",
        )
        self.app = create(self.cfg)
        self.c = TestClient(self.app)
        self.addCleanup(self.c.close)
        self.form = {
            "AccountSid": self.cfg.account,
            "CallSid": "CA" + "a" * 32,
            "To": self.cfg.number,
            "From": "+12025550100",
            "Direction": "inbound",
            "OtherValidParam": " retained ",
        }
        self.signer = RequestValidator(self.cfg.token)
        self.bearer = {"Authorization": "Bearer " + self.cfg.operator}

    def signature(self, path="/voice", form=None, proto="https"):
        return {
            "X-Twilio-Signature": self.signer.compute_signature(
                proto + "://unit.example" + path, form or {}
            )
        }

    def webhook(self):
        return self.c.post("/voice", data=self.form, headers=self.signature(form=self.form))

    def fixture(self):
        r = self.webhook()
        self.assertEqual(r.status_code, 200)
        node = ET.fromstring(r.text).find("Connect/ConversationRelay")
        assert node is not None
        self.assertEqual(node.get("url"), "wss://unit.example/relay")
        self.assertEqual(node.get("interruptible"), "speech")
        self.assertEqual(node.get("welcomeGreetingInterruptible"), "speech")
        self.assertEqual(node.get("reportInputDuringAgentSpeech"), "any")
        self.assertEqual(node.get("dtmfDetection"), "true")
        self.assertEqual(node.get("partialPrompts"), "true")
        self.assertEqual(node.get("partialPromptOnHangup"), "false")
        self.assertEqual(node.get("includeInPrompt"), "turn-state")
        self.assertEqual(node.get("applicationReconnect"), "true")
        self.assertEqual(node.get("echoPromptFiltering"), "true")
        self.assertEqual(node.get("elevenlabsTextNormalization"), "on")
        self.assertNotIn(self.form["From"], r.text)
        return {
            "type": "setup",
            "callSid": self.form["CallSid"],
            "sessionId": "VX" + "1" * 32,
            "accountSid": self.cfg.account,
            "customParameters": {"ticket": node.find("Parameter").get("value")},
        }

    def ws(self, proto="https"):
        return self.c.websocket_connect("/relay", headers=self.signature("/relay", proto=proto))

    def poll(self):
        return self.c.get("/api/data", headers=self.bearer).json()

    def hear(self, token):
        # The test caller learns approval digits from the signed voice socket alone.
        prompt = re.search(r"To approve, press ([0-9]) then ([0-9]) on your keypad", token)
        if prompt:
            self.last_challenge = "".join(prompt.groups())
        return token

    def speak(self, s, text):
        s.send_json({"type": "prompt", "last": True, "voicePrompt": text})
        r = s.receive_json()
        self.assertEqual((r["type"], r["last"]), ("text", True))
        self.assertNotIn("interruptible", r, "Preserve the speech-only TwiML policy")
        return self.hear(r["token"])

    def key(self, s, x):
        for digit in x:
            s.send_json({"type": "dtmf", "digit": digit})
        return self.hear(s.receive_json()["token"])

    def quote_for_keypad(self, ws, setup):
        ws.send_json(setup)
        self.speak(ws, SAMPLE)
        self.key(ws, self.cfg.pin)
        self.speak(ws, "still")
        reply = self.speak(ws, "accept the split")
        self.assertIn("$796.00", reply)
        self.assertIn("on your keypad", reply)
        self.assertNotIn("say approve", reply)
        return self.last_challenge

    def test_approval_private_on_desk_and_history(self):
        setup = self.fixture()
        with self.ws() as ws:
            first = self.quote_for_keypad(ws, setup)
            self.assertRegex(first, r"^[0-9]{2}$")
            self.speak(ws, "make that eighteen boxes")
            self.assertIn("$761.00", self.speak(ws, "accept the split"))
            fresh = self.last_challenge
            self.assertNotEqual(first, fresh)
            current = self.poll()
            self.assertTrue(current["calls"][0]["state"]["approval_pending"])
            self.assertNotIn("code", current["calls"][0]["state"])
            self.assertNotIn("To approve, press", str(current))
            prompts = [e["agent"] for e in current["events"] if "Keypad prompt" in e["agent"]]
            self.assertEqual(len(prompts), 2)
            self.assertIn("$796.00", prompts[0])
            self.assertIn("$761.00", prompts[1])
            self.assertIn("placed", self.key(ws, fresh))
            self.assertIn("on your keypad", self.speak(ws, "cancel"))
            cancel = self.last_challenge
            snapshot = self.poll()
            self.assertNotIn("To approve, press", str(snapshot))
            self.assertNotIn("code", snapshot["calls"][0]["state"])
            self.assertTrue(snapshot["calls"][0]["state"]["approval_pending"])
            self.assertIn("cancelled", self.key(ws, cancel))
            self.assertFalse(self.poll()["calls"][0]["state"]["approval_pending"])
            self.assertTrue(self.c.get("/api/integrity", headers=self.bearer).json()["intact"])

    def test_unselected_call_also_hides_challenge(self):
        setup = self.fixture()
        with self.ws() as ws:
            self.quote_for_keypad(ws, setup)
            desk = self.app.state.desk
            other = desk.start("Bench")
            view = self.c.get("/api/data", params={"call": other}, headers=self.bearer).json()
            self.assertEqual(view["chosen"], other)
            states = {r["source"]:r["state"] for r in view["calls"]}
            self.assertNotIn("code", states["Twilio"])
            self.assertTrue(states["Twilio"]["approval_pending"])
            self.assertIn("code", states["Bench"])

    def test_echo_of_approval_cannot_place_an_order(self):
        setup = self.fixture()
        with self.ws() as ws:
            code = self.quote_for_keypad(ws, setup)
            stock = self.poll()["inventory"]
            # The last words of the old voice prompt, without the lead-in.
            reply = self.speak(ws, f"approve {code[0]} {code[1]}.")
            self.assertIn("keypad", reply)
            self.assertFalse(self.poll()["calls"][0]["state"]["approval_pending"])
            self.assertFalse(self.poll()["orders"])
            self.assertEqual(self.poll()["inventory"], stock)
            self.assertIn("$796.00", self.speak(ws, "review"))
            self.assertIn("doesn't match", self.key(ws, code))
            fresh = self.last_challenge
            self.assertIn("placed", self.key(ws, fresh))
            self.assertEqual(len(self.poll()["orders"]), 1)

    def test_voice_cannot_cancel_even_with_current_code(self):
        setup = self.fixture()
        with self.ws() as ws:
            code = self.quote_for_keypad(ws, setup)
            self.key(ws, code)
            stock = self.poll()["inventory"]
            self.assertIn("on your keypad", self.speak(ws, "cancel"))
            old = self.last_challenge
            self.assertIn("stays in place", self.speak(ws, "confirm code " + old))
            self.assertEqual(self.poll()["orders"][0]["status"], "Placed")
            self.assertEqual(self.poll()["inventory"], stock)
            self.assertFalse(self.poll()["calls"][0]["state"]["approval_pending"])
            self.speak(ws, "cancel")
            self.assertIn("on your keypad", self.speak(ws, "review"))
            fresh = self.last_challenge
            self.assertIn("doesn't match", self.key(ws, old))
            self.assertIn("cancelled", self.key(ws, fresh))
            self.assertEqual(self.poll()["orders"][0]["status"], "Cancelled")

    def test_interrupt_is_not_the_end_of_an_unfinished_prompt(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            ws.send_json(dict(type="prompt", last=False, voicePrompt="wait", turnState="start"))
            ws.send_json(dict(type="interrupt"))
            for digit in self.cfg.pin:
                ws.send_json(dict(type="dtmf", digit=digit))
            self.assertIn("PIN", self.speak(ws, SAMPLE))
            self.assertFalse(self.poll()["calls"][0]["state"]["auth"])
            self.assertIn("still", self.key(ws, self.cfg.pin))

    def test_protocol_full_approval(self):
        setup = self.fixture()
        with self.ws() as s:
            s.send_json(setup)
            s.send_json({"type": "prompt", "last": False, "voicePrompt": "cancel"})
            self.assertIn("PIN", self.speak(s, SAMPLE))
            self.assertIn("still", self.key(s, "5932"))
            self.assertIn("200 liters", self.speak(s, "still"))
            self.assertIn("$796.00", self.speak(s, "yes"))
            old = self.last_challenge
            s.send_json({"type": "interrupt", "utteranceUntilInterrupt": "50 cases"})
            self.assertIn("180 liters", self.speak(s, "make that eighteen boxes"))
            self.assertIn("$761.00", self.speak(s, "yes"))
            self.assertIn("doesn't match", self.key(s, old))
            code = self.last_challenge
            self.assertIn("placed", self.key(s, code))
            self.assertIn("placed", self.speak(s, "order status"))
            self.assertEqual(len(self.poll()["orders"]), 1)
            self.assertEqual(len(self.poll()["live"]), 1)
            self.assertNotIn("+12025550100", str(self.poll()))
            self.assertEqual(self.webhook().status_code, 409)

    def test_inquiry_during_quote_and_mixed_keypad(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, "5932")
            self.speak(ws, "still")
            self.speak(ws, "accept the split")
            old = self.last_challenge
            ws.send_json({"type": "dtmf", "digit": old[0]})
            self.assertIn("$761.00", self.speak(ws, "what if I changed the oil to eighteen boxes"))
            ws.send_json({"type": "dtmf", "digit": old[1]})
            self.assertIn("No active", self.speak(ws, "approve " + old))
            self.assertEqual(len(self.poll()["orders"]), 0)
            self.assertIn("$796.00", self.speak(ws, "review"))
            self.assertIn("180 liters", self.speak(ws, "make it eighteen boxes"))
            self.assertIn("$761.00", self.speak(ws, "yes"))
            new = self.last_challenge
            self.assertIn("placed", self.key(ws, new))
            self.assertEqual(self.poll()["orders"][0]["body"]["total"], 76100)

    def test_star_routes_even_with_partial_pin(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.assertIn("flagged", self.key(ws, "59*"))
            self.assertEqual(self.poll()["calls"][0]["state"]["phase"], "Review queue")
            self.assertEqual(len(self.poll()["orders"]), 0)

    def test_provisional_speech_clears_partial_keypad(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, "5932")
            self.speak(ws, "still")
            self.speak(ws, "yes")
            code = self.last_challenge
            ws.send_json(dict(type="dtmf", digit=code[0]))
            ws.send_json(dict(type="prompt", last=False, voicePrompt="wait"))
            ws.send_json(dict(type="dtmf", digit=code[1]))
            self.assertIn("No order", self.speak(ws, "order status"))
            self.assertFalse(self.poll()["orders"])

    def test_whole_keypad_approval_during_unfinished_speech(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            self.speak(ws, "yes")
            code = self.last_challenge
            ws.send_json(dict(type="prompt", last=False, voicePrompt="wait, change"))
            for digit in code:
                ws.send_json(dict(type="dtmf", digit=digit))
            self.assertIn("180 liters", self.speak(ws, "make that eighteen boxes"))
            self.assertFalse(self.poll()["orders"])
            self.assertIn("$761.00", self.speak(ws, "accept the split"))
            fresh = self.last_challenge
            self.assertNotEqual(fresh, code)
            self.assertIn("placed", self.key(ws, fresh))

    def test_early_speech_disables_digits_until_final_turn(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            self.speak(ws, "yes")
            code = self.last_challenge
            for state, last in [
                ("start", False),
                ("interim", False),
                ("interim", True),
                ("end", False),
            ]:
                ws.send_json(
                    dict(type="prompt", last=last, voicePrompt="approve " + code, turnState=state)
                )
                for digit in code:
                    ws.send_json(dict(type="dtmf", digit=digit))
            ws.send_json(
                dict(
                    type="prompt",
                    last=True,
                    voicePrompt="Wait, I meant 18 boxes, not 20.",
                    turnState="end",
                )
            )
            self.assertIn("180 liters", ws.receive_json()["token"])
            self.assertFalse(self.poll()["orders"])
            self.assertEqual(self.poll()["calls"][0]["state"]["phase"], "Substitute")
            self.assertIn("$761.00", self.speak(ws, "accept the split"))
            self.assertIn("doesn't match", self.key(ws, code))
            self.assertFalse(self.poll()["orders"])

    def test_release_of_unfinished_approval_on_disconnect(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            self.speak(ws, "yes")
            code = self.last_challenge
            ws.send_json(
                dict(type="prompt", last=False, turnState="interim", voicePrompt="approve " + code)
            )
        with self.ws() as ws:
            ws.send_json(dict(setup, connectionType="reconnect"))
            self.assertIn("Back", ws.receive_json()["token"])
            self.assertIn("No active", self.speak(ws, "approve " + code))
            self.assertFalse(self.poll()["orders"])

    def test_keypad_during_partial_cancellation_correction(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            self.speak(ws, "yes")
            self.key(ws, self.last_challenge)
            self.speak(ws, "cancel")
            code = self.last_challenge
            ws.send_json(dict(type="prompt", last=False, voicePrompt="no"))
            for digit in code:
                ws.send_json(dict(type="dtmf", digit=digit))
            self.assertIn("stays in place", self.speak(ws, "no"))
            self.assertEqual(self.poll()["orders"][0]["status"], "Placed")
            self.assertFalse(self.poll()["calls"][0]["state"]["approval_pending"])

    def test_repair_two_misheard_quantities_before_approval(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE.replace("50 cases", "60 cases").replace("20 boxes", "80 boxes"))
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            wrong_quote = self.speak(ws, "accept the split")
            self.assertIn("six zero cases", wrong_quote)
            self.assertIn("eight zero standard boxes", wrong_quote)
            old = self.last_challenge
            fixed = self.speak(ws, "make that one six cases")
            self.assertIn("one six cases", fixed)
            self.assertIn("180 liters", self.speak(ws, "make that one eight boxes"))
            quote = self.speak(ws, "accept the split")
            self.assertIn("one eight standard boxes", quote)
            self.assertIn("$565.00", quote)
            self.assertIn("doesn't match", self.key(ws, old))
            self.assertFalse(self.poll()["orders"])
            current = self.last_challenge
            self.assertIn("placed", self.key(ws, current))
            receipt = self.poll()["orders"][0]["body"]
            self.assertEqual(receipt["total"], 56500)
            self.assertEqual(receipt["liters"], 180)
            self.assertEqual(receipt["lines"][0]["n"], 16)

    def test_status_before_and_after_purchase_never_starts_approval(self):
        setup = self.fixture()
        questions = (
            "is it all confirmed?",
            "can I get the reference number",
            "is it on the books now",
            "do I have a receipt",
            "is there an order ID",
        )
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            self.speak(ws, "yes")
            for q in questions:
                self.assertIn("No order has been placed", self.speak(ws, q), q)
                self.assertFalse(self.poll()["calls"][0]["state"]["approval_pending"])
            self.assertFalse(self.poll()["orders"])
            self.speak(ws, "review")
            self.key(ws, self.last_challenge)
            oid = self.poll()["orders"][0]["id"]
            for q in questions:
                self.assertIn(oid, self.speak(ws, q), q)
            self.assertEqual(len(self.poll()["orders"]), 1)
            self.speak(ws, "cancel")
            self.key(ws, self.last_challenge)
            for q in questions:
                self.assertIn("cancelled", self.speak(ws, q), q)

    def test_reconnect(self):
        setup = self.fixture()
        with self.ws("wss") as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, "5932")
            self.speak(ws, "still")
            self.speak(ws, "yes")
            code = self.last_challenge
        with self.ws() as ws:
            ws.send_json(dict(setup, connectionType="reconnect", reconnectAttempt=1))
            self.assertIn("Back", ws.receive_json()["token"])
            self.assertIn("No active approval", self.speak(ws, "approve " + code))
            self.assertIn("$796.00", self.speak(ws, "read that back"))
            self.assertEqual(len(self.poll()["calls"]), 1)

    def test_wrong_ticket(self):
        with self.ws() as ws:
            ws.send_json(dict(self.fixture(), customParameters={"ticket": "bad"}))
            self.assertEqual(ws.receive_json()["type"], "end")
        self.assertFalse(self.poll()["calls"])

    def resume(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            self.speak(ws, "accept the split")
            code = self.last_challenge
            self.assertTrue(code)
        return dict(setup, connectionType="reconnect", reconnectAttempt=1), code

    def test_replay_of_interim_speech_only_commits_final_text_to_draft(self):
        setup, old = self.resume()
        before = self.poll()
        with self.ws() as ws:
            ws.send_json(setup)
            self.assertIn("Back", ws.receive_json()["token"])
            for _ in range(497):
                ws.send_json({"type": "prompt", "last": False, "voicePrompt": "cancel the order"})
            for digit in old:
                ws.send_json({"type": "dtmf", "digit": digit})
            self.assertIn("180 liters", self.speak(ws, "make that eighteen boxes"))
            snapshot = self.poll()
            state = snapshot["calls"][0]["state"]
            self.assertEqual(state["cart"]["oil"], 18)
            self.assertEqual(state["phase"], "Substitute")
            self.assertFalse(state["approval_pending"])
            self.assertFalse(snapshot["orders"])
            self.assertEqual(before["inventory"], snapshot["inventory"])
            self.assertIn("$761.00", self.speak(ws, "I accept the split"))
            self.assertIn("doesn't match", self.key(ws, old))
            self.assertFalse(self.poll()["orders"])

    def test_replay_never_relaxes_keypad_limit(self):
        setup, _ = self.resume()
        with self.ws() as ws:
            ws.send_json(setup)
            self.assertIn("Back", ws.receive_json()["token"])
            for _ in range(66):
                ws.send_json({"type": "dtmf", "digit": "3"})
            self.assertEqual(ws.receive_json()["type"], "end")
        self.assertFalse(self.poll()["orders"])

    def test_partial_allowance_is_bounded(self):
        setup, _ = self.resume()
        with self.ws() as ws:
            ws.send_json(setup)
            self.assertIn("Back", ws.receive_json()["token"])
            for _ in range(566):
                ws.send_json({"type": "prompt", "last": False, "voicePrompt": "yes"})
            self.assertEqual(ws.receive_json()["type"], "end")
        self.assertFalse(self.poll()["orders"])

    def test_partial_allowance_expires_after_reconnect(self):
        setup, _ = self.resume()
        with patch("vox.relay.time") as timer, self.ws() as ws:
            timer.monotonic.side_effect = [100.0] + [110.0] * 66
            ws.send_json(setup)
            self.assertIn("Back", ws.receive_json()["token"])
            for _ in range(66):
                ws.send_json({"type": "prompt", "last": False, "voicePrompt": "change"})
            self.assertEqual(ws.receive_json()["type"], "end")
        self.assertFalse(self.poll()["orders"])

    def test_partial_allowance_does_not_apply_on_first_connection(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            for _ in range(66):
                ws.send_json({"type": "prompt", "last": False, "voicePrompt": "change"})
            self.assertEqual(ws.receive_json()["type"], "end")

    def test_only_valid_setup_modes_can_claim_ticket(self):
        setup = self.fixture()
        for extra in (
            dict(sessionId=""),
            dict(connectionType="resume"),
            dict(connectionType="reconnect"),
        ):
            with self.ws() as ws:
                ws.send_json(dict(setup, **extra))
                self.assertEqual(ws.receive_json()["type"], "end")
        self.assertFalse(self.poll()["calls"])
        with self.ws() as ws:
            ws.send_json(dict(setup, connectionType="initial"))
            self.assertIn("PIN", self.speak(ws, SAMPLE))

    def test_disconnect_invalidates_approval_before_reconnect(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            self.speak(ws, "yes")
            old = self.last_challenge
            self.assertTrue(old)
        after = self.poll()["calls"][0]["state"]
        self.assertFalse(after["approval_pending"])
        self.assertEqual(after["phase"], "Paused")
        self.assertFalse(self.poll()["orders"])

    def test_budget_over_signed_socket(self):
        setup = self.fixture()
        with self.ws() as ws:
            ws.send_json(setup)
            self.speak(ws, SAMPLE)
            self.key(ws, self.cfg.pin)
            self.speak(ws, "still")
            self.speak(ws, "yes")
            old = self.last_challenge
            self.assertIn(
                "$792.00", self.speak(ws, "my budget is seven hundred and ninety two dollars")
            )
            self.assertIn("4 ten-liter and 32 five-liter", self.speak(ws, "use budget option"))
            self.assertIn("$792.00", self.speak(ws, "accept the split"))
            self.assertIn("doesn't match", self.key(ws, old))
            self.assertFalse(self.poll()["orders"])
            fresh = self.last_challenge
            self.assertIn("placed", self.key(ws, fresh))
            self.assertEqual(self.poll()["orders"][0]["body"]["total"], 79200)
        with self.ws() as ws:
            ws.send_json(dict(setup, connectionType="reconnect", reconnectAttempt=1))
            self.assertIn("Back", ws.receive_json()["token"])
            self.speak(ws, "approve " + fresh)
            self.assertEqual(len(self.poll()["orders"]), 1)

    def test_expired_ticket(self):
        setup = self.fixture()
        self.app.state.desk.clock = lambda: 9999999999
        with self.ws() as ws:
            ws.send_json(setup)
            self.assertEqual(ws.receive_json()["type"], "end")

    def test_wrong_account(self):
        with self.ws() as ws:
            ws.send_json(dict(self.fixture(), accountSid="ACother"))
            self.assertEqual(ws.receive_json()["type"], "end")

    def test_duplicate_connection(self):
        setup = self.fixture()
        with self.ws() as s:
            s.send_json(setup)
            self.speak(s, SAMPLE)
            with self.ws() as other:
                other.send_json(setup)
                self.assertEqual(other.receive_json()["type"], "end")
            self.assertIn("still", self.key(s, "5932"))

    def test_bad_socket_signature(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.c.websocket_connect("/relay", headers={"X-Twilio-Signature": "invalid"}):
                self.fail()

    def test_signature_scope(self):
        self.assertEqual(self.c.post("/voice", data=self.form).status_code, 403)
        self.assertEqual(
            self.c.post(
                "/voice",
                data=dict(self.form, From="+12025550113"),
                headers=self.signature(form=self.form),
            ).status_code,
            403,
        )
        self.assertEqual(
            self.c.post(
                "/voice?x=y", data=self.form, headers=self.signature(form=self.form)
            ).status_code,
            400,
        )

    def test_wrong_number(self):
        self.form["To"] = "+12025550111"
        self.assertEqual(self.webhook().status_code, 403)

    def test_forged_direction(self):
        self.form["Direction"] = "outbound-api"
        self.assertEqual(self.webhook().status_code, 403)

    def test_twilio_published_signature_vector(self):
        params = dict(
            Digits="1234",
            To="+18005551212",
            From="+14158675310",
            Caller="+14158675310",
            CallSid="CA1234567890ABCDE",
        )
        self.assertTrue(
            RequestValidator("12345").validate(
                "https://example.com/myapp.php?foo=1&bar=2", params, "L/OH5YylLD5NRKLltdqwSvS0BnU="
            )
        )

    def test_dashboard_auth(self):
        self.assertEqual(self.c.get("/api/data").status_code, 401)
        self.assertEqual(self.c.post("/api/start", json={}).status_code, 401)
        self.assertTrue(self.c.get("/api/integrity", headers=self.bearer).json()["intact"])
        self.assertEqual(self.c.post("/api/start", headers=self.bearer, json={}).status_code, 403)
        self.assertIn("frame-ancestors", self.c.get("/").headers["content-security-policy"])

    def test_dashboard_limits(self):
        for _ in range(26):
            r = self.c.get("/api/data")
        self.assertEqual(r.status_code, 429)

    def test_local_only(self):
        with TestClient(create(Settings(self.path, self.cfg.operator))) as c:
            self.assertEqual(c.post("/voice", data=self.form).status_code, 404)
            self.assertTrue(c.get("/health").json()["ok"])
            c.headers.update(self.bearer)
            cid = c.post("/api/start", json={}).json()["id"]
            data = {"id": cid, "kind": "say", "text": SAMPLE, "key": "unique-test-request"}
            r = c.post("/api/turn", json=data)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(c.post("/api/turn", json=data).json(), r.json())
            self.assertEqual(c.post("/api/turn", json=dict(data, price=0)).status_code, 422)
            self.assertEqual(
                c.post("/api/turn", json=dict(data, kind="pin", text="12a4")).status_code, 422
            )
            self.assertEqual(c.post("/api/turn", json=dict(data, text="x" * 4100)).status_code, 413)

    def test_default_does_not_enable_public_origin(self):
        with self.assertRaises(ValueError):
            Settings(self.path, self.cfg.operator, origin="http://example.com")
        with self.assertRaises(ValueError):
            Settings(self.path, "short")
