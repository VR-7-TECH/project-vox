"""Exercise the laptop's two-way path without contacting Cloudflare or Twilio."""

import contextlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from websockets.asyncio.client import connect

from tools import line_check
from tools import private_pilot as pilot

from . import test_loopback

ORIGIN = "https://test-connection.trycloudflare.com"


class LineCheck(unittest.TestCase):
    def setUp(self):
        self.child = Mock()
        self.child.poll.return_value = None
        self.slot = Path(self.enterContext(tempfile.TemporaryDirectory())) / "live.db"
        self.enterContext(patch.object(pilot, "DB", self.slot))
        self.enterContext(
            patch.object(
                pilot,
                "sys",
                SimpleNamespace(
                    platform=pilot.sys.platform, stdin=Mock(), stdout=Mock(), stderr=Mock()
                ),
            )
        )
        self.enterContext(patch.object(pilot, "prepare_client"))
        self.hidden = self.enterContext(patch.object(pilot, "read_secret"))
        self.output = self.enterContext(patch("builtins.print"))
        self.browser = self.enterContext(patch.object(pilot.webbrowser, "open_new_tab"))
        self.synthetic_databases = []
        factory = pilot.create

        def watch(cfg):
            self.synthetic_databases.append(Path(cfg.db))
            self.assertNotEqual(Path(cfg.db), self.slot)
            return factory(cfg)

        self.enterContext(patch.object(pilot, "create", watch))

    def local_route(self, host, trust=None, break_ws=False):
        """Terminate at the test listener only. Leave the external signature base unchanged."""
        https = "https://" if trust else "http://"
        wss = "wss://" if trust else "ws://"
        client = httpx.AsyncClient

        class LocalClient(client):
            def __init__(self, *args, **kwargs):
                kwargs["verify"] = trust or True
                super().__init__(*args, **kwargs)

            async def post(self, url, **kwargs):
                if url != ORIGIN + "/voice":
                    raise RuntimeError("Unexpected HTTP destination")
                return await super().post(https + host + "/voice", **kwargs)

        def upgrade(url, **kwargs):
            self.assertEqual(url, ORIGIN.replace("https:", "wss:") + "/relay")
            if break_ws:
                raise OSError("synthetic private detail")
            kwargs["ssl"] = trust
            return connect(wss + host + "/relay", **kwargs)

        def check(origin, marker):
            self.assertEqual(origin, ORIGIN)
            with httpx.Client(verify=trust or True, trust_env=False, timeout=3) as c:
                return pilot.check_edge(c, https + host, marker)

        self.enterContext(
            patch.object(line_check, "httpx", SimpleNamespace(AsyncClient=LocalClient))
        )
        self.enterContext(patch.object(line_check, "connect", upgrade))
        self.enterContext(patch.object(pilot, "probe", check))

    def run_command(self, choice="CHECK", break_ws=False):
        @contextlib.contextmanager
        def local(port):
            self.local_route("127.0.0.1:" + str(port), break_ws=break_ws)
            yield ORIGIN, self.child

        with (
            patch.object(pilot, "quick_tunnel", local),
            patch("builtins.input", return_value=choice),
        ):
            pilot.main()

    def test_check_never_uses_account_or_desk(self):
        self.run_command()
        self.hidden.assert_not_called()
        self.browser.assert_not_called()
        self.assertFalse(self.slot.exists())
        self.assertEqual(len(self.synthetic_databases), 1)
        self.assertFalse(self.synthetic_databases[0].exists())
        printed = str(self.output.call_args_list)
        self.assertNotIn(ORIGIN, printed)
        self.assertIn("CONNECTION CHECK PASSED", printed)

    def test_broken_websocket_blocks_credential_entry(self):
        with self.assertRaisesRegex(ValueError, "Leave Twilio disconnected") as error:
            self.run_command("PILOT", break_ws=True)
        self.assertNotIn("private detail", str(error.exception))
        self.hidden.assert_not_called()
        self.browser.assert_not_called()
        self.assertFalse(self.synthetic_databases[0].exists())
        self.assertNotIn("CONNECTION CHECK PASSED", str(self.output.call_args_list))
        pilot.unused(self.slot)

    def test_disconnected_child_never_sends_a_probe(self):
        self.child.poll.return_value = 1
        with patch.object(pilot, "check_order", AsyncMock()) as send, self.assertRaises(ValueError):
            self.run_command()
        send.assert_not_awaited()
        self.assertFalse(self.slot.exists())

    def test_same_reserved_port_survives_app_change(self):
        with pilot.reserve() as voice:
            port = voice.getsockname()[1]
            self.local_route("127.0.0.1:" + str(port))
            for _ in range(2):
                pilot.run_preflight(voice, ORIGIN, self.child)
                self.assertEqual(voice.getsockname(), ("127.0.0.1", port))
        self.assertEqual(len(set(self.synthetic_databases)), 2)
        self.assertFalse(any(p.exists() for p in self.synthetic_databases))
        self.assertFalse(self.slot.exists())

    def test_bad_or_foreign_origin_rejected_before_connection(self):
        with pilot.reserve() as voice, patch.object(pilot, "probe") as probe:
            with self.assertRaises(ValueError):
                pilot.run_preflight(voice, "https://example.invalid", self.child)
            probe.assert_not_called()

    @unittest.skipUnless(test_loopback.shutil.which("openssl"), "Local TLS needs OpenSSL")
    def test_client_through_verified_tls(self):
        fixture = test_loopback.Loopback()
        # Reuse the fixture's temporary certificate and fully validated loopback server.
        from dataclasses import replace

        def mount(cfg):
            self.cfg = replace(cfg, origin=ORIGIN)
            self.app = pilot.create(self.cfg)
            return pilot.voice_only(self.app)

        async def exercise(cfg, host, client, repair, transcribe, trust):
            self.local_route(host, trust)
            await line_check.check_order(self.cfg, self.app.state.desk)
            return self.app.state.desk.snapshot()

        fixture.exercise = exercise
        with patch.object(test_loopback, "create", mount):
            state = fixture.run_session(tls=True, pilot=True)
        self.assertEqual([o["body"]["total"] for o in state["orders"]], [76100])
        self.assertFalse(self.slot.exists())
