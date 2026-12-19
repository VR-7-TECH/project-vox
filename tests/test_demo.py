import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vox.config import Settings
from vox.demo import sample
from vox.server import create


class PricingTool(unittest.TestCase):
    def test_all_520_scenarios(self):
        for o in range(1, 41):
            for stock in range(13):
                with self.subTest(oil=o, available=stock):
                    q = sample(o, stock)
                    small_pairs = max(0, o - stock)
                    self.assertEqual(q["small"], 2 * small_pairs)
                    self.assertEqual(q["liters"], 10 * o)
                    self.assertEqual(q["big"] * 10 + q["small"] * 5, 10 * o)
                    self.assertEqual(q["saving"], small_pairs * 50)
                    self.assertEqual(q["total"], 44000 + 1800 * o - 50 * small_pairs)

    def test_read_only_and_no_dashboard_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create(Settings(str(Path(tmp) / "fixture.db"), "t" * 36))
            with TestClient(app) as c:
                self.assertEqual(c.get("/demo").status_code, 200)
                q = c.get("/demo/quote?oil=20&large=12").json()
                self.assertEqual(q["total"], 79600)
                self.assertEqual(
                    set(q), {"water", "rice", "liters", "big", "small", "oil", "saving", "total"}
                )
                self.assertEqual(c.get("/demo/quote?oil=41&large=12").status_code, 422)
                self.assertEqual(c.get("/demo/quote?oil=20&large=-1").status_code, 422)
                self.assertEqual(c.post("/demo/quote?oil=20&large=12").status_code, 405)
                self.assertEqual(c.get("/api/data").status_code, 401)
                self.assertFalse(app.state.desk.snapshot()["calls"])
                self.assertFalse(app.state.desk.snapshot()["orders"])
