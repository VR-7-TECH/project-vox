"""Exercise the private phone listener over TLS on 127.0.0.1 only."""

import asyncio
import shutil
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import uvicorn
from twilio.request_validator import RequestValidator
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from tools import private_pilot

from . import test_loopback


class PrivateLoopback(unittest.TestCase):
    @unittest.skipUnless(shutil.which("openssl"), "The local TLS fixture needs OpenSSL")
    def test_only_phone_routes_reach_the_pilot(self):
        fixture = test_loopback.Loopback()
        order_flow = fixture.exercise
        desk_socket = private_pilot.reserve()
        self.addCleanup(desk_socket.close)
        desk_port = desk_socket.getsockname()[1]
        desk_host = f"127.0.0.1:{desk_port}"

        class TwoPorts(uvicorn.Server):
            def run(self, sockets):
                # Reuse the fixture's temporary certificate on both loopback sockets.
                (voice,) = sockets
                self.config.app = private_pilot.split_ports(
                    self.config.app, voice.getsockname()[1], desk_port
                )
                super().run(sockets=[voice, desk_socket])

        async def exercise(cfg, host, client, repair, transcribe, trust):
            async with httpx.AsyncClient(
                base_url="https://" + desk_host, verify=trust, trust_env=False, timeout=4
            ) as desk:
                await self.check_boundary(cfg, host, client, trust, desk, desk_host)
                # Route only the fixture's operator observations to the desk socket.
                clients = SimpleNamespace(get=desk.get, post=client.post)
                return await order_flow(cfg, host, clients, repair, transcribe, trust)

        fixture.exercise = exercise
        with patch.object(
            test_loopback, "uvicorn", SimpleNamespace(Config=uvicorn.Config, Server=TwoPorts)
        ):
            trace = fixture.run_session(repair=True, tls=True, pilot=True)
        self.assertTrue(trace["audit"])
        self.assertEqual([c["orders"] for c in trace["checks"]], [0, 0, 0, 1, 1])
        self.assertEqual(trace["checks"][-1]["total"], 76100)

    async def check_boundary(self, cfg, host, client, trust, desk, desk_host):
        def check_local_edge():
            with httpx.Client(verify=trust, trust_env=False, timeout=4) as probe:
                return private_pilot.check_edge(probe, "https://" + host)

        self.assertTrue(await asyncio.to_thread(check_local_edge))
        # Even a valid synthetic operator header cannot expose the desk to this listener.
        operator = {"Authorization": "Bearer " + cfg.operator}
        spoofed = {**operator, "Host": desk_host, "X-Forwarded-Host": desk_host}
        self.assertEqual((await client.get("/api/data", headers=spoofed)).status_code, 404)
        self.assertEqual((await desk.get("/", headers={"Host": host})).status_code, 404)
        self.assertEqual((await desk.post("/voice", data={"Probe": "unsigned"})).status_code, 404)
        self.assertEqual((await desk.get("/")).status_code, 200)
        for path in (
            "/",
            "/health",
            "/demo",
            "/ui/app.js",
            "/api/data",
            "/api/integrity",
            "/voice",
            "/relay",
        ):
            with self.subTest(method="GET", path=path):
                response = await client.get(path, headers=operator)
                self.assertEqual(response.status_code, 404)
        for path in ("/api/start", "/relay", "/voice/", "/vo%69ce", "/voice?probe=1"):
            with self.subTest(method="POST", path=path):
                response = await client.post(path, headers=operator)
                self.assertEqual(response.status_code, 404)

        signer = RequestValidator(cfg.token)
        signature = signer.compute_signature(cfg.origin + "/relay", {})
        signed = {"X-Twilio-Signature": signature}
        for target, path, headers in (
            (host, "/voice", signed),
            (host, "/relay/", signed),
            (host, "/r%65lay", signed),
            (host, "/relay?probe=1", signed),
            (host, "/relay", {}),
            (desk_host, "/relay", signed),
        ):
            with self.subTest(target=target, upgrade=path):
                with self.assertRaises(InvalidStatus) as rejected:
                    async with connect(
                        "wss://" + target + path,
                        ssl=trust,
                        additional_headers=headers,
                        open_timeout=4,
                        close_timeout=2,
                        proxy=None,
                    ):
                        self.fail("Unexpected WebSocket upgrade")
                self.assertIn(rejected.exception.response.status_code, (403, 404))
