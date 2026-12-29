"""Only synthetic credentials and loopback. No Twilio or cloudflared account access."""

import asyncio
import getpass
import tempfile
import threading
import time
import unittest
import warnings
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from tools import private_pilot as pilot
from vox.server import create

from . import test_transport


class Laptop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "sandbox.db"
        self.values = ["AC" + "e" * 32, "fake-token-" * 3, "+12025550141", "+12025550100"]
        self.url = "https://laptop-unit.trycloudflare.com"
        self.cfg = pilot.pilot_settings(self.path, self.url, *self.values)
        self.child = Mock()
        self.child.poll.return_value = None

    def test_local_status_never_invents_a_pilot(self):
        self.assertIn("unknown", pilot.local_result(self.path))
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"private invalid database")
        self.assertIn("unknown", pilot.local_result(self.path))
        self.assertEqual(self.path.read_bytes(), b"private invalid database")

    def test_local_status_excludes_desk_orders_and_counts_cancellations_separately(self):
        store = pilot.Store(self.path)
        with store.db() as db:
            db.execute("INSERT INTO tickets VALUES('private','hidden',1,1)")
            db.execute("INSERT INTO calls VALUES('private','Twilio','private',1,1,'{}')")
            db.execute("INSERT INTO calls VALUES('other','Desk','desk',1,1,'{}')")
            db.execute("INSERT INTO orders VALUES('draft','other',1,'{}','Placed')")
        before = pilot.local_result(self.path)
        self.assertIn("Admissions 1 | Relay sessions 1 | Placed orders 0", before)
        with store.db() as db:
            db.execute("INSERT INTO orders VALUES('sensitive','private',1,'{}','Placed')")
        placed = pilot.local_result(self.path)
        self.assertIn("Placed orders 1 | Cancelled orders 0", placed)
        self.assertIn("Carrier unverified", placed)
        for field in ("private", "sensitive", "hidden", str(self.path)):
            self.assertNotIn(field, placed)
        with store.db() as db:
            db.execute("UPDATE orders SET status='Cancelled' WHERE call='private'")
        self.assertIn("Placed orders 0 | Cancelled orders 1", pilot.local_result(self.path))

    def test_pilot_has_its_own_random_operator_and_non_default_pin(self):
        other = pilot.pilot_settings(self.path, self.url, *self.values)
        self.assertNotEqual(other.operator, self.cfg.operator)
        self.assertEqual(self.cfg.call_slots, 1)
        self.assertAlmostEqual(self.cfg.pilot_until, time.time() + 1200, delta=2)
        self.assertEqual(self.cfg.pilot_from, self.values[-1])
        self.assertNotIn(self.cfg.token, repr(self.cfg))
        self.assertFalse(self.cfg.mic or self.cfg.preview)
        with patch.object(pilot.secrets, "randbelow", side_effect=[4826, 12]):
            self.assertEqual(pilot.pilot_settings(self.path, self.url, *self.values).pin, "0012")

    def test_malformed_or_unintended_destination_not_accepted(self):
        for url in (
            "https://trycloudflare.com",
            self.url + "/",
            self.url + "?from=bad",
            self.url + ".example",
            self.url + ":80",
            "http://test.trycloudflare.com",
            "https://name@test.trycloudflare.com",
            "https://.trycloudflare.com",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                pilot.pilot_settings(self.path, url, *self.values)
        with self.assertRaises(ValueError):
            pilot.pilot_settings(self.path, self.url, *self.values[:-1], self.values[2])

    def test_no_getpass_fallback(self):
        def fallback(*args):
            warnings.warn("Would echo", getpass.GetPassWarning)

        with (
            patch.object(pilot.getpass, "getpass", fallback),
            self.assertRaises(getpass.GetPassWarning),
        ):
            pilot.read_secret("test")

    def test_no_redirected_credentials(self):
        with (
            patch.object(pilot.sys.stdin, "isatty", return_value=False),
            self.assertRaises(ValueError),
        ):
            pilot.main()

    def test_interactive_cancel_precedes_tunnel_or_secret_access(self):
        with (
            patch.object(pilot, "DB", self.path),
            patch.object(pilot, "sys") as fake,
            patch.object(pilot, "quick_tunnel") as open_tunnel,
            patch.object(pilot, "read_secret") as read,
            patch("builtins.input", return_value=""),
            patch("builtins.print"),
        ):
            for s in (fake.stdin, fake.stdout, fake.stderr):
                s.isatty.return_value = True
            pilot.main()
            open_tunnel.assert_not_called()
            read.assert_not_called()

    def test_laptop_blocks_second_slot_after_restart(self):
        t = test_transport.Session()
        t.setUp()
        self.addCleanup(t.doCleanups)
        pilot.unused(self.path)
        t.cfg = self.cfg
        t.form.update(AccountSid=self.cfg.account, From=self.cfg.pilot_from, To=self.cfg.number)
        with TestClient(pilot.voice_only(create(self.cfg))) as client:
            t.c = client
            from twilio.request_validator import RequestValidator

            validator = RequestValidator(self.cfg.token)

            def post():
                sig = validator.compute_signature(self.url + "/voice", t.form)
                return client.post("/voice", data=t.form, headers={"X-Twilio-Signature": sig})

            self.assertIn("ConversationRelay", post().text)
            t.form["CallSid"] = "CA" + "3" * 32
            self.assertIn("Reject", post().text)
        with self.assertRaisesRegex(ValueError, "already used"):
            pilot.unused(self.path)
        for path in self.path.parent.glob("sandbox.db*"):
            for value in [*self.values, self.cfg.operator]:
                self.assertNotIn(value.encode(), path.read_bytes())

    def test_probe_wrong_instance_and_no_authorization(self):
        seen = []

        def mock(req):
            self.assertNotIn("authorization", req.headers)
            self.assertNotIn("x-twilio-signature", req.headers)
            seen.append(req.url.path)
            if req.url.path == "/voice":
                self.assertEqual(req.content, b"Probe=unsigned")
                return httpx.Response(403, json={"detail": "Forbidden"})
            return httpx.Response(404, headers={"X-Vox-Instance": "different"})

        with httpx.Client(transport=httpx.MockTransport(mock), trust_env=False) as client:
            self.assertFalse(pilot.check_edge(client, self.url, "mine"))
        # A wrong session should stop before even an unsigned POST.
        self.assertEqual(seen, ["/api/data"])
        seen.clear()
        with httpx.Client(transport=httpx.MockTransport(mock), trust_env=False) as client:
            self.assertTrue(pilot.check_edge(client, self.url, "different"))
        self.assertEqual(seen, ["/api/data", "/voice"])

    def test_dead_tunnel_or_expiry_stops_server(self):
        s = pilot.PilotServer(self.cfg, 12345, 12346, self.child)
        with (
            patch("builtins.print"),
            patch.object(pilot.time, "time", return_value=self.cfg.pilot_until),
        ):
            self.assertTrue(asyncio.run(s.on_tick(0)))
        self.child.poll.return_value = 1
        with patch("builtins.print"):
            self.assertTrue(asyncio.run(s.on_tick(0)))

    def test_probes_exhausted_no_weblink_or_pin(self):
        s = pilot.PilotServer(self.cfg, 12345, 12346, self.child)
        with (
            patch.object(pilot, "probe", side_effect=httpx.ConnectError("test")),
            patch.object(pilot.asyncio, "sleep"),
            patch.object(pilot.webbrowser, "open_new_tab") as browser,
            patch("builtins.print") as out,
        ):
            asyncio.run(s.show_when_ready())
            self.assertTrue(s.should_exit)
            self.assertFalse(s.ready)
            browser.assert_not_called()
            self.assertNotIn(self.cfg.origin, str(out.call_args_list))
            self.assertNotIn(self.cfg.pin, str(out.call_args_list))

    def test_two_ports_open_only_after_correct_probe_and_hide_secrets(self):
        opened = threading.Event()
        with pilot.reserve() as phone, pilot.reserve() as desk:
            p = phone.getsockname()[1]
            d = desk.getsockname()[1]
            local = f"http://127.0.0.1:{d}"
            edge = f"http://127.0.0.1:{p}"
            s = pilot.PilotServer(self.cfg, p, d, self.child)

            def local_probe(url, marker):
                with httpx.Client(trust_env=False, timeout=3) as c:
                    return url == self.url and pilot.check_edge(c, edge, marker)

            def launch(url):
                if url == local + "/#key=" + self.cfg.operator:
                    opened.set()
                    return True
                return False

            with (
                patch.object(pilot, "probe", local_probe),
                patch.object(pilot.webbrowser, "open_new_tab", launch),
                patch("builtins.print") as out,
            ):
                thread = threading.Thread(
                    target=s.run, kwargs={"sockets": [phone, desk]}, daemon=True
                )
                thread.start()
                try:
                    self.assertTrue(opened.wait(8))
                    with httpx.Client(trust_env=False, timeout=3) as c:
                        auth = {"Authorization": "Bearer " + self.cfg.operator}
                        self.assertEqual(c.get(local + "/api/data").status_code, 401)
                        data = c.get(local + "/api/data", headers=auth).json()
                        self.assertEqual(data["mode"], "Twilio")
                        self.assertEqual(data["call_slots"], {"used": 0, "allowed": 1})
                        self.assertEqual(c.get(edge + "/api/data", headers=auth).status_code, 404)
                        self.assertEqual(
                            c.post(local + "/api/start", headers=auth).status_code, 404
                        )
                        self.assertFalse(pilot.check_edge(c, edge, "stale"))
                        self.assertFalse(data["orders"])
                finally:
                    s.should_exit = True
                    thread.join(6)
                self.assertFalse(thread.is_alive())
                self.assertTrue(s.ready)
                self.assertIn(self.url + "/voice", str(out.call_args_list))
                for value in [*self.values, self.cfg.operator]:
                    self.assertNotIn(value, str(out.call_args_list))

    def test_prepared_listener_uses_selector_and_owns_only_duplicates(self):
        with pilot.reserve() as voice, pilot.reserve() as desk:
            s = pilot.PilotServer(self.cfg, voice.getsockname()[1], desk.getsockname()[1], self.child)
            self.assertIs(s.config.get_loop_factory(), asyncio.SelectorEventLoop)
            with patch.object(pilot.uvicorn.Server, "run", side_effect=OSError) as run:
                with self.assertRaises(OSError):
                    s.run(sockets=[voice, desk])
                self.assertEqual([s.fileno() for s in run.call_args.kwargs["sockets"]], [-1, -1])
            self.assertGreaterEqual(voice.fileno(), 0)
            self.assertGreaterEqual(desk.fileno(), 0)

    def test_failed_second_duplicate_releases_first_before_startup(self):
        s = pilot.PilotServer(self.cfg, 30001, 30002, self.child)
        first, second = Mock(), Mock()
        with pilot.reserve() as voice, patch.object(pilot.uvicorn.Server, "run") as run:
            first.dup.return_value = voice.dup()
            second.dup.side_effect = OSError
            with self.assertRaises(OSError):
                s.run(sockets=[first, second])
            self.assertEqual(first.dup.return_value.fileno(), -1)
            self.assertGreaterEqual(voice.fileno(), 0)
            self.assertFalse(s.ready)
            run.assert_not_called()

    def test_failed_local_handoff_never_offers_connect(self):
        s = pilot.PilotServer(self.cfg, 30001, 30002, self.child)
        s.notify = Mock()
        s.connector = Mock()
        with patch.object(pilot, "check_local", side_effect=pilot.CheckIssue("LOCAL")), \
             patch.object(pilot, "probe") as probe:
            asyncio.run(s._start_checks())
        self.assertTrue(s.should_exit)
        self.assertFalse(s.ready)
        self.assertEqual(s.check_failure, "LOCAL")
        probe.assert_not_called()
        s.connector.manage.assert_not_called()

    def test_desktop_reuses_preflight_listener_then_connects_and_restores(self):
        """Run the actual desktop worker and both servers, entirely on loopback."""
        from tools import phone_route, voice_link, window_session

        db = self.path.resolve().with_name("private-pilot.db")
        pilot.unused(db)
        observed, writes, errors = [], [], []
        sid = "PN" + "d" * 32
        def event(kind, value):
            observed.append(kind)
            if kind == "ready":
                if writes:
                    errors.append("premature write")
                worker.connector.connect()
            elif kind == "verified":
                worker.stop()
            elif kind == "error":
                errors.append(value)

        worker = window_session.Session(db, event)
        def check(origin, marker):
            pilot.check_local(tunnel.call_args.args[0], marker)
            return True

        def lookup(*args):
            return ("matched" if writes and writes[-1] else "blank", sid)

        def change(cfg, number_sid, url):
            if number_sid != sid or url not in ("", self.url + "/voice"):
                errors.append("unexpected target")
                return False
            writes.append(bool(url))
            return True

        with (
            patch.object(pilot, "quick_tunnel") as tunnel,
            patch.object(pilot, "wait_edge"),
            patch.object(pilot, "check_order"),
            patch.object(pilot, "probe", check),
            patch.object(phone_route, "read_route", lookup),
            patch.object(voice_link, "_post", change),
            patch.object(pilot.webbrowser, "open_new_tab") as browser,
        ):
            tunnel.return_value.__enter__.return_value = self.url, self.child
            thread = threading.Thread(target=worker.run, args=self.values, daemon=True)
            thread.start()
            thread.join(18)
            if thread.is_alive():
                worker.stop()
                thread.join(8)
                self.fail("Desktop did not reach verified in time: " + str(observed))
            self.assertFalse(errors, errors)
            self.assertEqual(observed[-5:], ["ready", "verified", "restoring", "restored", "finished"])
            self.assertEqual(writes, [True, False])
            browser.assert_not_called()
            window_session.check_slot(db)
