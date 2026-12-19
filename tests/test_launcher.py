"""An ephemeral loopback port must be listening before passing a private URL to the browser."""

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from run import VoxServer
from vox.config import Settings


class Startup(unittest.TestCase):
    def test_local_opens_bound_port(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"VOX_OPEN": "1"}):
            port_ready = threading.Event()
            seen = []

            def launch(url):
                seen.append(url)
                port_ready.set()
                return True

            server = VoxServer(Settings(str(Path(tmp) / "desk.db"), "Q" * 40), 0)
            server.config.log_level = "error"
            with patch("run.webbrowser.open_new_tab", launch), patch("builtins.print") as out:
                t = threading.Thread(target=server.run, daemon=True)
                t.start()
                try:
                    self.assertTrue(port_ready.wait(6))
                    self.assertEqual(len(seen), 1)
                    base, _, key = seen[0].partition("/#key=")
                    self.assertRegex(base, r"^http://127\.0\.0\.1:[1-9]\d+$")
                    with httpx.Client(trust_env=False, timeout=5) as c:
                        r = c.get(base + "/api/data", headers={"Authorization": "Bearer " + key})
                        self.assertEqual(r.json()["mode"], "Bench")
                    self.assertNotIn(key, str(out.call_args_list))
                finally:
                    server.should_exit = True
                    t.join(5)
                self.assertFalse(t.is_alive())
