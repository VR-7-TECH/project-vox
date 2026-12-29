"""No network, customer data, phone calls, browser, or Tk display required."""

import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from tools import window_session as window
from vox.store import Store


class WindowSessionTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(temp).resolve() / "private-pilot.db"
        self.events = []
        self.session = window.Session(self.path, lambda k, v: self.events.append((k, v)))
        self.values = ("AC" + "d" * 32, "private-token" * 3, "+12025550141", "+12025550100")
        self.origin = "https://unit-vox.trycloudflare.com"
        self.sid = "PN" + "e" * 32
        self.child = Mock()
        self.child.poll.return_value = None
        self.voice, self.desk = MagicMock(), MagicMock()
        for sock, port in [(self.voice, 30001), (self.desk, 30002)]:
            sock.__enter__.return_value = sock
            sock.getsockname.return_value = ("127.0.0.1", port)
        self.reserve = self.enterContext(patch.object(window.pilot, "reserve"))
        self.reserve.side_effect = [self.voice, self.desk]
        self.tunnel = self.enterContext(patch.object(window.pilot, "quick_tunnel")).return_value
        self.tunnel.__enter__.return_value = (self.origin, self.child)
        self.preflight = self.enterContext(patch.object(window.pilot, "run_preflight"))
        self.lookup = self.enterContext(patch.object(window.pilot, "blank_number"))
        self.lookup.return_value = self.sid
        self.factory = self.enterContext(patch.object(window.pilot, "PilotServer"))
        self.server = self.factory.return_value
        self.server.ready = False

    def assert_private(self):
        self.assertEqual(sum(k == "finished" for k, _ in self.events), 1)
        self.assertEqual(self.events[-1][0], "finished")
        for secret in (*self.values, self.origin, self.sid, str(self.path)):
            self.assertNotIn(secret, repr(self.events))

    def assert_closed(self):
        self.voice.__exit__.assert_called_once()
        self.desk.__exit__.assert_called_once()
        self.tunnel.__exit__.assert_called_once()
        self.assertIsNone(self.session._server)
        self.assertIsNone(self.session._child)
        self.assert_private()

    def test_never_creates_or_repairs_a_missing_or_wrong_file(self):
        with self.assertRaises(ValueError):
            window.check_slot(self.path)
        self.session.run(*self.values)
        self.reserve.assert_not_called()
        self.assertFalse(self.path.exists())
        self.assertEqual(self.events[-1], ("finished", ""))
        self.assert_private()
        for content in (b"", b"not sqlite"):
            self.path.write_bytes(content)
            with self.assertRaises(ValueError):
                window.check_slot(self.path)
            self.assertEqual(self.path.read_bytes(), content)
        self.path.unlink()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE tickets(sid TEXT)")
        with self.assertRaises(ValueError):
            window.check_slot(self.path)

    def test_original_untouched_and_all_tickets_consume_the_slot(self):
        store = Store(self.path)
        original = self.path.read_bytes()
        window.check_slot(self.path)
        self.assertEqual(original, self.path.read_bytes())
        with store.db() as db:
            db.execute("INSERT INTO tickets VALUES('reserved','secret',1,0)")
        with self.assertRaisesRegex(ValueError, "already admitted"):
            window.check_slot(self.path)
        self.session.run(*self.values)
        self.assertEqual(self.events[0][0], "error")
        self.assertEqual(self.events[-1], ("finished", ""))
        self.reserve.assert_not_called()
        self.lookup.assert_not_called()
        self.assert_private()

    def test_invalid_credentials_rejected_before_tunnel(self):
        Store(self.path)
        self.session.run(*self.values[:3], self.values[2])
        self.assertEqual(self.events[0][0], "error")
        self.reserve.assert_not_called()
        self.assert_private()

    def test_cancel_before_start(self):
        self.session.stop()
        self.session.run(*self.values)
        self.reserve.assert_not_called()
        self.assertEqual(self.events, [("finished", "")])

    def test_cancel_during_preflight_even_if_terminate_fails(self):
        Store(self.path)
        self.child.terminate.side_effect = OSError(self.values[1])
        self.preflight.side_effect = lambda *_: self.session.stop()
        self.session.run(*self.values)
        self.child.terminate.assert_called_once()
        self.lookup.assert_not_called()
        self.factory.assert_not_called()
        self.assertEqual(self.events[-1], ("finished", ""))
        self.assert_closed()

    def test_preflight_reports_only_a_safe_code(self):
        Store(self.path)
        self.preflight.side_effect = window.pilot.CheckIssue("DNS")
        self.session.run(*self.values)
        self.assertTrue(self.events[-2][1].startswith("VOX-DNS "))
        self.lookup.assert_not_called()
        self.assert_closed()

    def test_failed_private_path_retains_safe_reason(self):
        Store(self.path)
        self.server.check_failure = "MARKER"
        self.session.run(*self.values)
        self.assertTrue(self.events[-2][1].startswith("VOX-MARKER "))
        self.assert_closed()

    def test_bad_route_never_echoes_exception_or_launches(self):
        Store(self.path)
        self.lookup.side_effect = ValueError(str(self.values))
        self.session.run(*self.values)
        self.factory.assert_not_called()
        self.assertEqual(self.events[-2][0], "error")
        self.assertEqual(self.events[-1], ("finished", ""))
        self.assert_closed()

    def test_slot_taken_during_route_check_blocks_start(self):
        store = Store(self.path)

        def take_slot(_):
            with store.db() as db:
                db.execute("INSERT INTO tickets VALUES('x','y',1,1)")
            return self.sid

        self.lookup.side_effect = take_slot
        self.session.run(*self.values)
        self.factory.assert_not_called()
        self.assertIn("already admitted", self.events[-2][1])
        self.assert_closed()

    def test_missing_after_preflight_stays_missing(self):
        Store(self.path)
        self.preflight.side_effect = lambda *_: self.path.unlink()
        self.session.run(*self.values)
        self.lookup.assert_not_called()
        self.factory.assert_not_called()
        self.assertFalse(self.path.exists())
        self.assert_closed()

    def test_tunnel_stops_before_the_route_check(self):
        Store(self.path)
        self.child.poll.return_value = 1
        self.session.run(*self.values)
        self.lookup.assert_not_called()
        self.assertEqual(self.events[-2], ("error", window._TUNNEL))
        self.assert_closed()

    def test_server_failure_excludes_private_details(self):
        Store(self.path)
        self.server.run.side_effect = SystemExit(self.values)
        self.session.run(*self.values)
        self.assertEqual(self.events[-2], ("error", window._SERVER))
        self.assertIn("Twilio unchanged", self.events[-2][1])
        self.assertEqual(self.events[-1], ("finished", ""))
        self.assert_closed()

    def test_unready_server_returns_without_exception(self):
        Store(self.path)
        self.session.run(*self.values)
        self.assertEqual(self.events[-2], ("error", window._CHECK))
        self.assertIn("Twilio unchanged", self.events[-2][1])
        self.assertEqual(self.events[-1], ("finished", ""))
        self.assert_closed()

    def test_tunnel_exits_while_waiting_for_ready(self):
        Store(self.path)
        self.server.run.side_effect = lambda **_: setattr(self.child.poll, "return_value", 1)
        self.session.run(*self.values)
        self.assertEqual(self.events[-2], ("error", window._TUNNEL))
        self.assert_closed()

    def test_failure_after_click_never_claims_unchanged(self):
        Store(self.path)

        def fail(**_):
            self.server.ready = True
            self.session.connector.connect()
            raise RuntimeError(self.origin, self.values)

        self.server.run.side_effect = fail
        with patch.object(self.session.connector, "finish") as finish:
            self.session.run(*self.values)
        finish.assert_called_once_with(self.server)
        self.assertEqual(self.events[-2], ("error", window._SESSION))
        self.assertNotIn("unchanged", self.events[-2][1])
        self.assert_closed()

    def test_cleanup_error_reported_after_cancel(self):
        Store(self.path)
        self.lookup.side_effect = lambda *_: self.session.stop()
        self.tunnel.__exit__.side_effect = ValueError(self.values)
        self.session.run(*self.values)
        self.factory.assert_not_called()
        self.assertEqual(self.events[-2][0], "error")
        self.assertIn("Task Manager", self.events[-2][1])
        self.assertNotIn("webhook", self.events[-2][1])
        self.assert_closed()

    def test_worker_launch_stop_and_redacted_result(self):
        store = Store(self.path)
        running = threading.Event()
        release = threading.Event()

        def serve(**_):
            self.server.ready = True
            with store.db() as db:
                db.execute("INSERT INTO tickets VALUES('x','y',1,1)")
            running.set()
            release.wait(3)

        self.server.run.side_effect = serve
        worker = threading.Thread(target=self.session.run, args=self.values)
        worker.start()
        try:
            self.assertTrue(running.wait(3))
            self.session.stop()
            self.assertIs(self.server.should_exit, True)
        finally:
            release.set()
            worker.join(4)
        self.assertFalse(worker.is_alive())
        self.preflight.assert_called_once_with(self.voice, self.origin, self.child)
        cfg = self.lookup.call_args.args[0]
        self.assertEqual(cfg.origin, self.origin)
        self.assertEqual(cfg.db, str(self.path))
        self.assertEqual(cfg.call_slots, 1)
        self.factory.assert_called_once_with(cfg, 30001, 30002, self.child)
        self.assertEqual(self.server.number_sid, self.sid)
        self.assertIs(self.server.notify, self.session.send)
        self.server.run.assert_called_once_with(sockets=[self.voice, self.desk])
        self.assertNotIn("error", [k for k, _ in self.events])
        self.assertIn("Admissions 1 | Relay sessions 0", self.events[-1][1])
        self.assert_closed()
