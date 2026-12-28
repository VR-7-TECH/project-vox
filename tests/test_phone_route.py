"""Synthetic US1 number data only. No call or external API access."""
import asyncio
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import httpx

from tools import phone_route as route, private_pilot as pilot
from vox.store import Store


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "plain.db"
        self.cfg = pilot.pilot_settings(self.path, "https://fake-vox.trycloudflare.com",
                                        "AC" + "a" * 32, "test-private-" * 3,
                                        "+12025550121", "+12025550127")
        self.sid = "PN" + "e" * 32
        self.row = dict(account_sid=self.cfg.account, phone_number=self.cfg.number, sid=self.sid,
                        capabilities={"voice":True}, voice_receive_mode="voice", status="in-use",
                        voice_caller_id_lookup=False, voice_application_sid="", trunk_sid=None,
                        voice_fallback_url=None, status_callback="", voice_method="POST",
                        voice_fallback_method="POST", status_callback_method="POST", voice_url=None)
        self.server = SimpleNamespace(settings=self.cfg, number_sid=self.sid,
                                      tunnel=Mock(), should_exit=False, marker="mock-marker")
        self.server.tunnel.poll.return_value = None

    def payload(self, **changes):
        return dict(incoming_phone_numbers=[self.row | changes], next_page_uri=None)

    def test_only_confirm_exact_webhook(self):
        for value in (None,""):
            self.assertEqual(route.parse_route(self.payload(voice_url=value), self.cfg),
                             ("blank",self.sid))
        exact = self.cfg.origin + "/voice"
        self.assertEqual(route.parse_route(self.payload(voice_url=exact),self.cfg,self.sid),
                         ("matched",self.sid))
        for wrong in [exact + "/", exact + "?foo=1", exact.upper(), exact.replace("https","http"),
                      exact.replace("fake", "other"), "https://example.invalid/voice"]:
            self.assertEqual(route.parse_route(self.payload(voice_url=wrong),self.cfg)[0],"conflict")

    def test_incomplete_ambiguous_record_not_blank(self):
        for key in self.row:
            row = self.payload()
            del row["incoming_phone_numbers"][0][key]
            self.assertIsNone(route.parse_route(row, self.cfg)[1],key)
        for body in (None,{},[],self.payload() | {"next_page_uri":"/next"},
                     self.payload() | {"incoming_phone_numbers":[self.row,self.row]}):
            self.assertIsNone(route.parse_route(body,self.cfg)[1])

    def test_unsafe_settings_rejected(self):
        for key, value in dict(voice_application_sid="app",status_callback="handler",
                               voice_fallback_url="fallback",trunk_sid="trunk",voice_method="GET",
                               capabilities={"voice": False},voice_caller_id_lookup=True,
                               status="not-in-use",voice_receive_mode="fax",phone_number=self.cfg.pilot_from,
                               account_sid="AC"+"d"*32).items():
            self.assertIsNone(route.parse_route(self.payload(**{key:value}),self.cfg)[1],key)
        self.assertIsNone(route.parse_route(self.payload(),self.cfg,"PN"+"f"*32)[1])

    def mock_request(self, callback):
        original = httpx.Client
        def fake(**kwargs):
            self.assertIs(kwargs["trust_env"],False)
            self.assertIs(kwargs["follow_redirects"],False)
            self.assertTrue(kwargs["verify"].check_hostname)
            return original(transport=httpx.MockTransport(callback),**kwargs)
        self.enterContext(patch.object(route.httpx,"Client",side_effect=fake))

    def test_api_is_read_only_and_number_scoped(self):
        def handle(req):
            self.assertEqual(req.method,"GET")
            self.assertEqual(req.url.scheme,"https")
            self.assertEqual(req.url.host,"api.twilio.com")
            self.assertEqual(req.url.path, "/2010-04-01/Accounts/"+self.cfg.account+"/IncomingPhoneNumbers.json")
            self.assertEqual(req.url.params["PhoneNumber"],self.cfg.number)
            self.assertNotIn(self.cfg.token,str(req.url))
            self.assertNotIn(self.cfg.pilot_from,str(req.url))
            self.assertTrue(req.headers["Authorization"].startswith("Basic "))
            return httpx.Response(200,json=self.payload())
        self.mock_request(handle)
        self.assertEqual(route.blank_number(self.cfg),self.sid)

    def test_redirect_never_followed(self):
        handler = Mock(return_value=httpx.Response(302,headers={"Location":"https://example.invalid"}))
        self.mock_request(handler)
        self.assertEqual(route.read_route(self.cfg),("unknown",None))
        handler.assert_called_once()

    def test_bad_api_and_auth_response_do_not_leak(self):
        handler = Mock(side_effect=[httpx.Response(403,text="secret"),httpx.Response(200,text="secret"),
                                    httpx.Response(200,content=b"x"*131073),
                                    httpx.Response(200,json=self.payload(voice_url="private")),
                                    httpx.ReadTimeout("secret")])
        self.mock_request(handler)
        for i in range(5):
            with self.assertRaises(ValueError) as err:
                route.blank_number(self.cfg)
            self.assertIn("VOX-ROUTE",str(err.exception))
            self.assertNotIn("secret",str(err.exception))

    def test_no_file_created_to_check_slot(self):
        import sqlite3
        with self.assertRaises(sqlite3.Error):
            route.used_slot(self.path)
        self.assertFalse(self.path.exists())
        store = Store(self.path)
        self.assertFalse(route.used_slot(self.path))
        with store.db() as db:
            db.execute("INSERT INTO tickets VALUES('x','y',1,0)")
        self.assertTrue(route.used_slot(self.path))

    def monitor(self, states, used=False, probe=True):
        trace = io.StringIO()
        with (patch.object(route, "read_route", side_effect=[(s,self.sid) for s in states]),
              patch.object(route,"used_slot",return_value=used),
              patch.object(route.asyncio,"sleep"), redirect_stdout(trace)):
            asyncio.run(route.watch_route(self.server, Mock(return_value=probe)))
        text=trace.getvalue()
        for private in (self.cfg.origin, self.cfg.number, self.cfg.token, self.cfg.account, self.sid):
            self.assertNotIn(private,text)
        return text

    def test_one_verified_signal_then_clear(self):
        text=self.monitor(["blank","matched","matched","blank"])
        self.assertEqual(text.count("ROUTE VERIFIED"),1)
        self.assertIn("ROUTE CLEARED",text)

    def test_spent_admission_never_invites_dial(self):
        text=self.monitor(["matched","blank"],used=True)
        self.assertIn("ADMISSION RECORDED",text)
        self.assertNotIn("ROUTE VERIFIED",text)

    def test_window_gets_link_then_verified_used_and_cleared(self):
        server = pilot.PilotServer(self.cfg, 12345, 12346, self.server.tunnel)
        server.number_sid = self.sid
        server.notify = Mock()
        states = ["blank", "matched", "matched", "blank"]
        trace = io.StringIO()
        with (patch.object(pilot, "probe", return_value=True) as probe,
              patch.object(pilot.webbrowser, "open_new_tab", return_value=True) as browser,
              patch.object(route, "read_route", side_effect=[(s, self.sid) for s in states]),
              patch.object(route, "used_slot", side_effect=[False, True]),
              patch.object(route.asyncio, "sleep"), redirect_stdout(trace)):
            asyncio.run(server.show_when_ready())
        browser.assert_called_once_with("http://127.0.0.1:12346/#key=" + self.cfg.operator)
        self.assertEqual(probe.call_args_list, [call(self.cfg.origin, server.marker)] * 2)
        settings_url = (f"https://1console.twilio.com/account/{self.cfg.account}/us1/senders-hub/"
                        f"phone-numbers/{self.sid}/configure/voice?tab=emergency-calling-configuration")
        self.assertEqual(server.notify.call_args_list, [
            call("link", (self.cfg.origin + "/voice", self.cfg.pin, self.cfg.pilot_until, settings_url)),
            call("verified", None), call("used", None), call("cleared", None),
        ])
        for private in (self.cfg.origin, self.cfg.token, self.cfg.operator, self.cfg.pin,
                        self.cfg.account, self.cfg.number, self.cfg.pilot_from, self.sid):
            self.assertNotIn(private, trace.getvalue())

    def test_window_cannot_rearm_after_used_even_if_later_read_is_empty(self):
        self.server.notify = Mock()
        states = ["matched", "matched", "matched", "blank"]
        with (patch.object(route, "read_route", side_effect=[(s, self.sid) for s in states]),
              patch.object(route, "used_slot", side_effect=[True, True, False]),
              patch.object(route.asyncio, "sleep"), patch("builtins.print")):
            asyncio.run(route.watch_route(self.server, Mock(return_value=True)))
        self.assertEqual(self.server.notify.call_args_list, [call("used", None), call("cleared", None)])

    def test_window_revokes_verified_state_on_conflict(self):
        self.server.notify = Mock()
        self.monitor(["matched", "conflict"])
        self.assertEqual(self.server.notify.call_args_list, [call("verified", None), call("unsafe", None)])

    def test_window_never_sends_link_if_identifier_invalid_or_tunnel_stopped(self):
        for sid, exit_code in [("PN-invalid", None), (self.sid, 1)]:
            with self.subTest(sid=sid, exit_code=exit_code):
                self.server.tunnel.poll.return_value = exit_code
                server = pilot.PilotServer(self.cfg, 12345, 12346, self.server.tunnel)
                server.number_sid = sid
                server.notify = Mock()
                with (patch.object(pilot, "probe", return_value=True),
                      patch.object(pilot.webbrowser, "open_new_tab", return_value=True),
                      patch.object(pilot, "watch_route") as watch):
                    asyncio.run(server.show_when_ready())
                server.notify.assert_called_once_with("unsafe", None)
                self.assertTrue(server.should_exit)
                watch.assert_not_awaited()

    def test_ambiguous_or_dead_endpoint_never_invites_dial(self):
        self.assertNotIn("ROUTE VERIFIED",self.monitor(["conflict"]))
        self.assertNotIn("ROUTE VERIFIED",self.monitor(["matched"],probe=False))
        with patch.object(route.time,"time",return_value=self.cfg.pilot_until-120):
            self.assertNotIn("ROUTE VERIFIED",self.monitor(["matched"]))
        self.server.tunnel.poll.return_value=1
        self.assertNotIn("ROUTE VERIFIED",self.monitor(["matched"]))

    def test_mistyped_launcher_never_starts(self):
        with (patch.object(pilot,"sys") as system,patch.object(pilot,"prepare_client") as prep,
              patch("builtins.input",side_effect=["CHECK","","wrong"]),patch("builtins.print")):
            for f in (system.stdin,system.stdout,system.stderr):
                f.isatty.return_value=True
            for _ in range(3):
                pilot.main(phone_only=True)
            prep.assert_not_called()

    def test_dedicated_setup_no_practice_total_and_rejects_route_conflict(self):
        from contextlib import contextmanager
        @contextmanager
        def fake_tunnel(port):
            yield self.cfg.origin,self.server.tunnel
        with (patch.object(pilot,"sys") as system,patch.object(pilot,"prepare_client"),
              patch.object(pilot,"DB",self.path),patch.object(pilot,"quick_tunnel",fake_tunnel),
              patch.object(pilot,"read_secret",side_effect=[self.cfg.account,self.cfg.number,
                self.cfg.pilot_from,self.cfg.token]),
              patch.object(pilot,"run_preflight"),patch.object(pilot,"blank_number",
                  side_effect=ValueError("VOX-ROUTE")),patch.object(pilot,"PilotServer") as listen,
              patch("builtins.input",return_value="PILOT"),patch("builtins.print") as output):
            for f in (system.stdin,system.stdout,system.stderr):
                f.isatty.return_value=True
            with self.assertRaisesRegex(ValueError,"VOX-ROUTE"):
                pilot.main(phone_only=True)
            listen.assert_not_called()
            self.assertNotIn("$761",str(output.call_args_list))
