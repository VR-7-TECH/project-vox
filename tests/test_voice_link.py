"""All HTTP traffic uses synthetic US1 responses through an in-memory transport."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qsl

import httpx

from tools import voice_link as link


class VoiceLinkTest(unittest.TestCase):
    def setUp(self):
        self.cfg = SimpleNamespace(
            account="AC" + "a" * 32, token="test-only-" * 4, number="+12025550121",
            origin="https://mock-session.trycloudflare.com",
        )
        self.sid = "PN" + "b" * 32
        self.url = self.cfg.origin + "/voice"
        self.handler = Mock()
        original = httpx.Client

        def fake(**kwargs):
            return original(transport=httpx.MockTransport(self.handler), **kwargs)

        self.client = self.enterContext(patch.object(httpx, "Client", side_effect=fake))

    def route(self, url=None, **changes):
        row = dict(
            account_sid=self.cfg.account, phone_number=self.cfg.number, sid=self.sid,
            capabilities={"voice": True}, voice_receive_mode="voice", status="in-use",
            voice_caller_id_lookup=False, voice_application_sid="", trunk_sid=None,
            voice_fallback_url=None, status_callback="", voice_method="POST",
            voice_fallback_method="POST", status_callback_method="POST", voice_url=url,
        )
        return httpx.Response(200, json={"incoming_phone_numbers": [row | changes],
                                         "next_page_uri": None})

    def requests(self, methods):
        calls = [c.args[0] for c in self.handler.call_args_list]
        self.assertEqual([r.method for r in calls], methods.split())
        self.handler.reset_mock()
        return calls

    def test_one_field_only_and_independent_verification(self):
        for fn, old, new in [(link.attach, None, self.url), (link.restore, self.url, "")]:
            self.handler.side_effect = [self.route(old), httpx.Response(200), self.route(new)]
            self.assertTrue(fn(self.cfg, self.sid))
            before, post, after = self.requests("GET POST GET")
            self.assertEqual(before.url, after.url)
            self.assertEqual(before.url.params["PhoneNumber"], self.cfg.number)
            self.assertEqual(str(post.url), "https://api.twilio.com/2010-04-01/Accounts/"
                             f"{self.cfg.account}/IncomingPhoneNumbers/{self.sid}.json")
            self.assertTrue(post.headers["Authorization"].startswith("Basic "))
            self.assertEqual(post.headers["Content-Type"], "application/x-www-form-urlencoded")
            self.assertEqual(parse_qsl(post.content.decode(), keep_blank_values=True),
                             [("VoiceUrl", new)])
        for c in self.client.call_args_list:
            self.assertIs(c.kwargs["trust_env"], False)
            self.assertIs(c.kwargs["follow_redirects"], False)
            self.assertTrue(c.kwargs["verify"].check_hostname)
            self.assertTrue(0 < c.kwargs["timeout"] <= 6)

    def test_invalid_target_never_uses_http(self):
        for fn in (link.attach, link.restore):
            for field, bad in (("origin", self.cfg.origin + "/extra"),
                               ("origin", self.cfg.origin + ".invalid"),
                               ("account", self.cfg.account + "/x"), ("number", "")):
                with patch.object(self.cfg, field, bad):
                    self.assertFalse(fn(self.cfg, self.sid))
            self.assertFalse(fn(self.cfg, self.sid + "?q"))
            self.assertFalse(fn(self.cfg, None))
        self.client.assert_not_called()

    def test_never_overwrite_a_changed_or_conflicting_route(self):
        for fn, old in [(link.attach, None), (link.restore, self.url)]:
            for change in ({"sid": "PN" + "f" * 32}, {"phone_number": "+12025550135"},
                           {"account_sid": "AC" + "c" * 32}, {"status_callback": "handler"},
                           {"voice_method": "GET"}, {"trunk_sid": "other"},
                           {"voice_url": self.url + "?other"}):
                self.handler.side_effect = [self.route(old, **change)]
                self.assertFalse(fn(self.cfg, self.sid))
                self.requests("GET")
        self.handler.side_effect = [self.route(self.url), self.route()]
        self.assertFalse(link.attach(self.cfg, self.sid))
        self.assertTrue(link.restore(self.cfg, self.sid))
        self.requests("GET GET")

    def test_post_success_alone_never_suffices(self):
        for fn, old, new in [(link.attach, "", self.url), (link.restore, self.url, None)]:
            for result in (self.route(old), self.route(new, sid="PN" + "c" * 32),
                           self.route(new, status_callback="changed"), httpx.ReadTimeout("lost")):
                self.handler.side_effect = [self.route(old), httpx.Response(200), result]
                self.assertFalse(fn(self.cfg, self.sid))
                self.requests("GET POST GET")

    def test_no_redirect_retry_or_error_disclosure(self):
        trace = io.StringIO()
        with redirect_stdout(trace), redirect_stderr(trace):
            for result in (httpx.Response(307, headers={"Location": "https://example.invalid"}),
                           httpx.Response(403, text=self.cfg.token), httpx.ReadTimeout(self.url)):
                self.handler.side_effect = [self.route(), result]
                self.assertFalse(link.attach(self.cfg, self.sid))
                self.requests("GET POST")
        self.assertEqual(trace.getvalue(), "")

    def test_lost_acknowledgements_still_allow_verified_cleanup(self):
        self.handler.side_effect = [self.route(), httpx.ReadTimeout("lost"), self.route(self.url),
                                    httpx.ReadTimeout("lost"), self.route()]
        self.assertFalse(link.attach(self.cfg, self.sid))
        self.assertTrue(link.restore(self.cfg, self.sid))
        self.requests("GET POST GET POST GET")
