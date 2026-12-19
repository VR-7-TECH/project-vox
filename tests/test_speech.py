"""The optional dictation path can only produce an editable proposal."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from vox.config import Settings
from vox.server import create
from vox.speech import MAX_BYTES, MIN_BYTES, Recognizer, low_contrast

BASE = "http://127.0.0.1:8787"
TEST_KEY = "x" * 36


class Access(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = str(Path(folder.name) / "data.db")
        self.headers = {
            "Authorization": "Bearer " + TEST_KEY,
            "Content-Type": "application/octet-stream",
            "Origin": BASE,
        }

    def use(self, enabled=True):
        decoder = patch("vox.server.Recognizer")
        self.fake = decoder.start().return_value
        self.addCleanup(decoder.stop)
        self.fake.transcribe.return_value = "still water"
        self.client = TestClient(create(Settings(self.db, TEST_KEY, mic=enabled)), base_url=BASE)
        self.addCleanup(self.client.close)

    def send(self, body=bytes(MIN_BYTES), headers=None):
        return self.client.post(
            "/api/transcribe", content=body, headers=self.headers if headers is None else headers
        )

    def test_off_by_default(self):
        self.use(False)
        self.assertEqual(self.send(b"xyz").status_code, 404)
        self.assertEqual(self.send().status_code, 413)
        self.fake.transcribe.assert_not_called()
        self.assertIn("microphone=()", self.client.get("/").headers["permissions-policy"])

    def test_hosted_cannot_enable_microphone(self):
        with self.assertRaisesRegex(ValueError, "local mode"):
            Settings(self.db, TEST_KEY, origin="https://example.com", mic=True)

    def test_proposed_transcript_does_not_write(self):
        self.use()
        self.assertIn("microphone=(self)", self.client.get("/").headers["permissions-policy"])
        self.assertEqual(
            self.send(bytes(MIN_BYTES) + bytes([18, 15, 10, 240]) * 3000).json(),
            {"draft": "still water", "low_contrast": False},
        )
        self.fake.transcribe.assert_called_once()
        with self.client.app.state.desk.store.db(False) as db:
            for tbl in ("calls", "events", "orders", "outbox", "requests"):
                self.assertEqual(db.execute(f"select count(*) from {tbl}").fetchone()[0], 0)

    def test_flat_recording_never_fills_the_input(self):
        self.use()
        pcm = bytes([18, 15, 10, 240]) * 4000
        self.assertEqual(self.send(pcm).json(), {"draft": "", "low_contrast": True})
        self.fake.transcribe.assert_not_called()

    def test_quantity_review_assets(self):
        self.use()
        self.assertIn("quantity-review.js", self.client.get("/").text)
        for ext in ["js", "css"]:
            self.assertEqual(self.client.get("/ui/quantity-review." + ext).status_code, 200)

    def test_reject_bad_origin_and_type(self):
        self.use()
        for change, code in [
            ({"Authorization": "invalid"}, 401),
            ({"Origin": "https://x.invalid"}, 403),
            ({"Origin": "null"}, 403),
            ({"Content-Type": "audio/wav"}, 415),
        ]:
            with self.subTest(change):
                self.assertEqual(self.send(headers={**self.headers, **change}).status_code, code)
        self.fake.transcribe.assert_not_called()

    def test_limit_lengths(self):
        self.use()
        for size, code in [(30, 400), (MIN_BYTES + 1, 400), (MAX_BYTES, 200), (MAX_BYTES + 2, 413)]:
            # Exercise a full-length recording with quiet frames and a signal.
            pcm = (
                bytes(size // 2) + bytes([18, 15]) * (size // 4)
                if size == MAX_BYTES
                else bytes(size)
            )
            self.assertEqual(self.send(pcm).status_code, code)
        self.fake.transcribe.assert_called_once()

    def test_rate_limit(self):
        self.use()
        for i in range(15):
            self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.send().status_code, 429)

    def test_contrast_warning(self):
        flat = bytes([18, 15, 10, 240]) * 4000
        self.assertTrue(low_contrast(flat))
        self.assertFalse(low_contrast(bytes(len(flat)) + flat))

    def test_session_limit_still_applies(self):
        self.use()
        self.assertEqual(
            self.client.post(
                "/api/turn", headers=self.headers, content=bytes(MIN_BYTES)
            ).status_code,
            413,
        )


@unittest.skipUnless(
    importlib.util.find_spec("pocketsphinx"), "Install requirements-voice.lock for decoder checks"
)
class Acoustic(unittest.TestCase):
    def test_silence(self):
        self.assertEqual(Recognizer().transcribe(bytes(32000)), "")

    def test_invalid_format(self):
        d = Recognizer()
        for length in [0, 1, MIN_BYTES - 2, MIN_BYTES + 1, MAX_BYTES + 2]:
            with self.assertRaises(ValueError):
                d.transcribe(bytes(length))
