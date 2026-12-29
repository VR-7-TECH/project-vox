"""One inbound test with a temporary SQLite file and no external services."""

import asyncio
import tempfile
import threading
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from tools import one_call, phone_route, private_pilot as pilot, voice_link, window_session
from vox.store import Store


class OneCallTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder).resolve() / "private-pilot.db"
        self.store = Store(self.path)
        self.pending = one_call.marker(self.path)
        self.values = ("AC" + "c" * 32, "fake-token" * 4, "+12025550100", "+12025550101")
        self.sid = "PN" + "a" * 32
        self.origin = "https://offline-test.trycloudflare.com"
        self.url = self.origin + "/voice"
        self.events = []
        self.session = window_session.Session(self.path, self.notify)
        self.child = Mock()
        self.child.poll.return_value = None
        self.state = "blank"
        self.button = self.session.connector.connect
        self.on_verified = self.spend
        self.elapsed = 0
        self.tunnel = self.replace(pilot, "quick_tunnel").return_value
        self.tunnel.__enter__.return_value = (self.origin, self.child)
        sockets = []
        for port in (30001, 30002):
            sock = Mock()
            sock.getsockname.return_value = ("127.0.0.1", port)
            sockets.append(nullcontext(sock))
        self.replace(pilot, "reserve", side_effect=sockets)
        self.replace(pilot, "run_preflight")
        self.browser = self.replace(pilot.webbrowser, "open_new_tab")
        self.probe = self.replace(pilot, "probe", return_value=True)
        self.read = self.replace(phone_route, "read_route", side_effect=self.lookup)
        self.post = self.replace(voice_link, "_post", side_effect=self.update)
        self.server_run = self.replace(pilot.PilotServer, "run", autospec=True, side_effect=self.serve)
        self.clock = self.replace(one_call, "time", wraps=time)
        self.clock.monotonic.side_effect = lambda: self.elapsed
        self.clock.sleep.return_value = None
        self.replace(one_call, "asyncio", wraps=asyncio).sleep = self.tick

    def replace(self, obj, name, **kwargs):
        return self.enterContext(patch.object(obj, name, **kwargs))

    async def tick(self, seconds):
        self.elapsed += seconds
        await asyncio.sleep(0)

    def lookup(self, cfg, pinned=None):
        return self.state, self.sid

    def update(self, cfg, sid, url):
        self.events.append("attach" if url else "clear")
        self.state = "matched" if url else "blank"
        return True

    def spend(self):
        with self.store.db() as db:
            db.execute("INSERT INTO tickets VALUES('fake','nonce',1,0)")

    def notify(self, kind, value):
        if kind == "progress":
            return
        self.events.append(kind)
        if kind == "ready":
            self.button()
        if kind == "verified":
            self.on_verified()

    def serve(self, server, sockets):
        async def run():
            await asyncio.wait_for(server.show_when_ready(), timeout=3)
        asyncio.run(run())

    def run_session(self):
        self.session.run(*self.values)
        self.browser.assert_not_called()
        self.assertEqual(self.events[-1], "finished")

    def test_no_button_no_change(self):
        self.button = self.session.stop
        self.run_session()
        self.assertEqual(self.events, ["ready", "finished"])
        self.post.assert_not_called()
        self.assertFalse(self.pending.exists())

    def test_single_connection_through_admission_and_restore(self):
        self.run_session()
        self.assertEqual(self.events, [
            "ready", "attach", "verified", "used", "restoring", "clear", "restored", "finished"
        ])
        self.assertEqual([c.args[1:] for c in self.post.call_args_list],
                         [(self.sid, self.url), (self.sid, "")])
        self.assertEqual(self.state, "blank")
        self.assertFalse(self.pending.exists())
        with self.assertRaisesRegex(ValueError, "already admitted"):
            window_session.check_slot(self.path)

    def test_slot_spent_between_preflight_and_button(self):
        def press():
            self.spend()
            self.session.connector.connect()
        self.button = press
        self.run_session()
        self.assertEqual(self.events, ["ready", "unsafe", "finished"])
        self.post.assert_not_called()
        self.assertFalse(self.pending.exists())

    def test_lost_acknowledgement_and_late_attach(self):
        def post(cfg, sid, url):
            if url:
                self.events.append("timeout")
                return False
            return self.update(cfg, sid, url)

        def late_arrival(_):
            self.events.append("late")
            self.state = "matched"

        self.post.side_effect = post
        self.clock.sleep.side_effect = late_arrival
        self.run_session()
        self.assertEqual(self.events, [
            "ready", "timeout", "unsafe", "restoring", "late", "clear", "restored", "finished"
        ])
        self.assertEqual([c.args[2] for c in self.post.call_args_list], [self.url, ""])
        self.assertFalse(self.pending.exists())

    def test_cancel_during_attach_restores_before_tunnel_exit(self):
        entered, cancelled, release = threading.Event(), threading.Event(), threading.Event()
        notes = []

        def blocked(cfg, sid, url):
            if url:
                notes.append(self.pending.read_text(encoding="ascii"))
                entered.set()
                if not release.wait(4):
                    return False
            return self.update(cfg, sid, url)

        def serve(server, sockets):
            async def run():
                server.probe = asyncio.create_task(server.show_when_ready())
                while not server.should_exit and not server.probe.done():
                    await asyncio.sleep(0.005)
                server.probe.cancel()
                await asyncio.gather(server.probe, return_exceptions=True)
                if server.probe.cancelled():
                    cancelled.set()
            asyncio.run(run())

        self.server_run.side_effect = serve
        self.post.side_effect = blocked
        self.tunnel.__exit__.side_effect = lambda *_: self.events.append("closed")
        thread = threading.Thread(target=self.session.run, args=self.values)
        thread.start()
        try:
            self.assertTrue(entered.wait(3))
            self.session.stop()
            self.assertTrue(cancelled.wait(2))
            self.assertTrue(self.pending.exists())
            self.tunnel.__exit__.assert_not_called()
        finally:
            release.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.events, [
            "ready", "attach", "restoring", "clear", "restored", "closed", "finished"
        ])
        self.assertFalse(self.pending.exists())
        for private in (*self.values, self.sid, self.origin, str(self.path)):
            self.assertNotIn(private, notes[0])

    def test_conflicting_route_during_cleanup_keeps_marker(self):
        def external_change():
            self.state = "conflict"
            self.session.stop()

        self.on_verified = external_change
        self.run_session()
        self.assertEqual(self.events, [
            "ready", "attach", "verified", "restoring", "check_twilio", "finished"
        ])
        self.post.assert_called_once()
        self.assertTrue(self.pending.is_file())
        with self.assertRaisesRegex(ValueError, "cleanup"):
            window_session.check_slot(self.path)

    def test_concurrent_window_cannot_overwrite_pending_marker(self):
        def press():
            self.pending.write_text("existing", encoding="ascii")
            self.session.connector.connect()

        self.button = press
        self.run_session()
        self.assertEqual(self.events, ["ready", "unsafe", "finished"])
        self.post.assert_not_called()
        self.assertEqual(self.pending.read_text(encoding="ascii"), "existing")

    def test_lost_tunnel_before_button(self):
        def press():
            self.child.poll.return_value = 1
            self.session.connector.connect()

        self.button = press
        self.run_session()
        self.assertIn("unsafe", self.events)
        self.post.assert_not_called()

    def test_failed_fresh_probe_never_arms(self):
        self.probe.side_effect = [True, False]
        self.run_session()
        self.assertEqual(self.events, ["ready", "unsafe", "finished"])
        self.post.assert_not_called()

    def test_probe_failure_after_attach_restores_without_permission_to_dial(self):
        self.probe.side_effect = [True, True, False]
        self.run_session()
        self.assertEqual(self.events, [
            "ready", "attach", "unsafe", "restoring", "clear", "restored", "finished"
        ])
        self.assertFalse(self.pending.exists())

    def test_no_admission_times_out_without_rearming(self):
        self.on_verified = self.session.connector.connect
        self.run_session()
        self.assertIn("verified", self.events)
        self.assertEqual(self.events[-5:], ["unsafe", "restoring", "clear", "restored", "finished"])
        self.assertEqual([c.args[2] for c in self.post.call_args_list], [self.url, ""])
        self.assertGreaterEqual(self.elapsed, 300)

    def test_time_budget_exhausted_while_waiting_for_button(self):
        self.clock.time.return_value = time.time() + pilot.WINDOW - 150
        self.run_session()
        self.assertEqual(self.events, ["ready", "unsafe", "finished"])
        self.post.assert_not_called()
        self.assertFalse(self.pending.exists())

    def test_live_call_and_short_reconnect_gap_keep_tunnel_open(self):
        async def tick(seconds):
            await self.tick(seconds)
            active = self.session._server.active_calls
            if self.elapsed in (1, 65):
                active.add("test")
            elif self.elapsed in (60, 110):
                active.discard("test")

        one_call.asyncio.sleep = tick
        self.run_session()
        self.assertEqual(self.events, [
            "ready", "attach", "verified", "used", "restoring", "clear", "restored", "finished"
        ])
        self.assertGreaterEqual(self.elapsed, 122)
        self.assertLess(self.elapsed, 130)
