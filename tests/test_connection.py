"""No external connections. Test the new diagnostic path on delayed and unsafe responses."""

import asyncio
import socket
import ssl
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from tools import connection as net
from tools import line_check, private_pilot

ORIGIN = "https://example-connection.trycloudflare.com"


class SafeCheck(unittest.TestCase):
    def setUp(self):
        self.child = Mock()
        self.child.poll.return_value = None
        self.child.vox_link = "up"
        self.task = Mock()
        self.task.done.return_value = False
        self.output = self.enterContext(patch("builtins.print"))
        self.sleep = self.enterContext(patch.object(net.asyncio, "sleep", AsyncMock()))

    def run_wait(self, request):
        asyncio.run(net.wait_edge(request, ORIGIN, "marker", self.child, self.task))

    def test_slow_start_after_old_limit(self):
        request = Mock(side_effect=[net.CheckIssue("PENDING")] * 12 + [True])
        self.run_wait(request)
        self.assertEqual(request.call_count, 13)
        self.assertEqual(self.sleep.await_count, 12)

    def test_name_lookup_in_wrapped_error(self):
        error = httpx.ConnectError(ORIGIN)
        error.__cause__ = socket.gaierror("private")
        request = Mock(side_effect=error)
        with self.assertRaisesRegex(net.CheckIssue, "VOX-DNS") as raised:
            self.run_wait(request)
        self.assertGreater(request.call_count, 1)
        for text in (ORIGIN, "private"):
            self.assertNotIn(text, str(raised.exception))
            self.assertNotIn(text, str(self.output.call_args_list))

    def test_recoverable_gateway_then_timeout_then_ready(self):
        request = Mock(side_effect=[net.CheckIssue("GATEWAY"), httpx.ReadTimeout("hidden"), True])
        self.run_wait(request)
        self.assertEqual(request.call_count, 3)

    def test_tls_rejection_is_final(self):
        error = httpx.ConnectError(ORIGIN)
        error.__cause__ = ssl.SSLCertVerificationError("hidden")
        request = Mock(side_effect=error)
        with self.assertRaisesRegex(net.CheckIssue, "VOX-TLS"):
            self.run_wait(request)
        request.assert_called_once()
        self.sleep.assert_not_awaited()

    def test_access_denial_or_wrong_instance_never_retried(self):
        for code in ["PRIVACY", "MARKER", "GUARD", "ACCESS", "REDIRECT", "LIMIT"]:
            request = Mock(side_effect=net.CheckIssue(code))
            with self.subTest(code=code), self.assertRaisesRegex(net.CheckIssue, "VOX-" + code):
                self.run_wait(request)
            request.assert_called_once()
            self.sleep.assert_not_awaited()

    def test_denied_before_request_if_connector_disappears(self):
        self.child.poll.return_value = 2
        request = Mock()
        with self.assertRaisesRegex(net.CheckIssue, "VOX-EXIT"):
            self.run_wait(request)
        request.assert_not_called()

    def test_stop_when_server_dies(self):
        self.task.done.return_value = True
        request = Mock()
        with self.assertRaisesRegex(net.CheckIssue, "VOX-LOCAL"):
            self.run_wait(request)
        request.assert_not_called()

    def test_timeout_is_bounded(self):
        async def delayed(*args):
            await asyncio.Event().wait()

        with (
            patch.object(net, "EDGE_SECONDS", 0),
            patch.object(net.asyncio, "to_thread", side_effect=delayed) as send,
            self.assertRaisesRegex(net.CheckIssue, "VOX-TIMEOUT"),
        ):
            self.run_wait(Mock())
        send.assert_called_once()

    def test_check_only_has_no_account_path(self):
        with (
            patch("builtins.input", side_effect=["PILOT", "", "CHECK"]),
            patch.object(private_pilot, "check_connection") as check,
            patch.object(private_pilot, "read_secret") as read,
            patch.object(private_pilot, "prepare_client") as prepare,
        ):
            private_pilot.check_only()
            private_pilot.check_only()
            prepare.assert_not_called()
            private_pilot.check_only()
            prepare.assert_called_once()
            check.assert_called_once()
            read.assert_not_called()

    def test_probes_do_not_send_to_wrong_site(self):
        for status, code in [
            (200, "PRIVACY"),
            (302, "REDIRECT"),
            (403, "ACCESS"),
            (404, "MARKER"),
            (429, "LIMIT"),
            (502, "ORIGIN"),
            (503, "GATEWAY"),
            (530, "PENDING"),
        ]:
            client = Mock()
            client.get.return_value = httpx.Response(status, headers={"X-Vox-Instance": "wrong"})
            with self.subTest(status=status), self.assertRaisesRegex(net.CheckIssue, "VOX-" + code):
                net.inspect_edge(client, ORIGIN, "private")
            client.post.assert_not_called()

    def test_spoofed_forbidden_response(self):
        client = Mock()
        client.get.return_value = httpx.Response(404, headers={"X-Vox-Instance": "real"})
        client.post.return_value = httpx.Response(403, content=b"blocked by a proxy")
        with self.assertRaisesRegex(net.CheckIssue, "VOX-GUARD"):
            net.inspect_edge(client, ORIGIN, "real")

    def test_local_error_is_distinct(self):
        with (
            patch.object(net, "inspect_edge", side_effect=httpx.ConnectError("private")),
            self.assertRaisesRegex(net.CheckIssue, "VOX-LOCAL"),
        ):
            net.check_local(4040, "session")

    def test_unknown_error_is_private(self):
        with (
            patch("builtins.input", return_value="CHECK"),
            patch.object(private_pilot, "prepare_client", side_effect=ValueError("private data")),
            self.assertRaisesRegex(ValueError, "VOX-CLIENT") as err,
        ):
            private_pilot.check_only()
        self.assertNotIn("private data", str(err.exception))

    def test_tls_verifies_peer_and_name(self):
        ctx = net.client_tls()
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)

    def test_no_ws_redirect(self):
        failure = RuntimeError("private")
        self.assertIs(line_check.connect.process_redirect(None, failure), failure)
