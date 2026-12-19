"""Only local signed requests. No calls or live service URLs."""

import concurrent.futures
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from fastapi.testclient import TestClient

from vox.config import Settings
from vox.relay import issue
from vox.server import create

from . import test_transport


class PilotAdmissions(unittest.TestCase):
    def setUp(self):
        t = self.t = test_transport.Session()
        t.setUp()
        self.addCleanup(t.doCleanups)

    def call(self, client, n):
        form = dict(self.t.form, CallSid="CA" + format(n, "032x"))
        r = client.post("/voice", data=form, headers=self.t.signature(form=form))
        self.assertEqual(r.status_code, 200)
        return ET.fromstring(r.text)[0].tag

    def test_pause(self):
        with TestClient(create(replace(self.t.cfg, call_slots=0))) as c:
            self.assertEqual(self.call(c, 1), "Reject")
            self.assertEqual(c.post("/voice", data=self.t.form).status_code, 403)
            self.assertEqual(self.t.poll()["call_slots"], {"used": 0, "allowed": 3})

    def test_retries_do_not_consume_extra_slots_and_restart_preserves_limit(self):
        t = self.t
        for n in (1, 1, 2, 3, 2):
            self.assertEqual(self.call(t.c, n), "Connect")
        self.assertEqual(self.call(t.c, 4), "Reject")
        self.assertEqual(t.poll()["call_slots"], {"used": 3, "allowed": 3})
        with TestClient(create(t.cfg)) as c:
            self.assertEqual(self.call(c, 5), "Reject")
        with TestClient(create(replace(t.cfg, call_slots=4))) as c:
            self.assertEqual(self.call(c, 5), "Connect")
            self.assertEqual(self.call(c, 6), "Reject")

    def test_competing_requests_share_one_atomic_limit(self):
        def single(n):
            data = dict(self.t.form, CallSid="CA" + format(n, "032x"))
            xml = issue(self.t.app.state.desk, self.t.cfg, data)
            return ET.fromstring(xml)[0].tag

        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            accepted = list(pool.map(single, range(24)))
        self.assertEqual(accepted.count("Connect"), 3)
        self.assertEqual(accepted.count("Reject"), 21)

    def test_bad_slots_fail_closed(self):
        for n in (True, 10001, -1, "3", 0.01):
            with self.assertRaises(ValueError):
                replace(self.t.cfg, call_slots=n)
        for raw in ("", "01", "-1", "0.5", "1e3", "٥", "99999"):
            with patch.dict(
                os.environ,
                dict(
                    VOX_MODE="twilio",
                    VOX_ORIGIN="https://unit.example",
                    VOX_CALL_SLOTS=raw,
                    VOX_OPERATOR="Z" * 32,
                    VOX_PIN="1736",
                    TWILIO_ACCOUNT_SID="AC" + "1" * 32,
                    TWILIO_AUTH_TOKEN="T" * 32,
                    TWILIO_NUMBER="+12025550133",
                ),
                clear=True,
            ):
                with self.assertRaises(ValueError):
                    Settings.env()

    def test_fail_closed_on_empty_origin(self):
        with patch.dict(os.environ, dict(VOX_MODE="twilio", VOX_ORIGIN=""), clear=True):
            with self.assertRaises(ValueError):
                Settings.env()


class PublicPreview(unittest.TestCase):
    def test_preview_has_no_desk_relay_or_write_routes(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(
                os.environ,
                dict(
                    VOX_MODE="preview",
                    VOX_DB=str(Path(d) / "test.db"),
                    TWILIO_AUTH_TOKEN="ignored",
                    VOX_MIC="1",
                ),
                clear=True,
            ),
        ):
            cfg = Settings.env()
            self.assertTrue(cfg.preview)
            self.assertFalse(cfg.mic or cfg.token)
            with self.assertRaises(ValueError):
                replace(cfg, origin="https://unit.example")
            app = create(cfg)
            self.assertEqual(
                {r.path for r in app.routes}, {"/", "/demo", "/demo/quote", "/ui/{path}", "/health"}
            )
            with TestClient(app) as c:
                c.headers.update({"Authorization": "Bearer " + cfg.operator})
                self.assertEqual(c.get("/").content, c.get("/demo").content)
                self.assertTrue(c.get("/health").json()["ok"])
                self.assertEqual(c.get("/demo/quote?oil=20&large=12").json()["total"], 79600)
                self.assertEqual(c.get("/ui/app.js").status_code, 404)
                self.assertEqual(c.get("/api/data").status_code, 404)
                self.assertEqual(c.post("/voice").status_code, 404)
                self.assertEqual(c.post("/api/start", json={}).status_code, 404)
                self.assertEqual(c.get("/ui/demo.js").status_code, 200)
