"""Optional Playwright check. Uses a temporary database and a random loopback port."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright


def check(url, key):
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.getenv("VOX_BROWSER") or None)
        q = b.new_page(viewport={"width": 1360, "height": 890})
        errors = []
        q.on("pageerror", lambda e: errors.append(str(e)))
        q.set_default_timeout(5500)
        q.goto(url + "/#key=" + key)
        q.wait_for_selector("#start")

        def tap(css):
            q.locator(css).first.click()
            q.locator("#submit:enabled").wait_for(state="attached")

        def action(which):
            tap("[data-do=" + which + "]")

        def tab(name):
            tap("[data-page=" + name + "]")

        tap("#start")
        for x in ["sample", "pin", "still", "yes"]:
            action(x)
        assert "$796.00" in q.locator("#right").inner_text()
        action("compare")
        assert "$761.00" in q.locator(".estimate").inner_text()
        assert "$35.00 less" in q.locator(".estimate").inner_text()
        assert "200 → 180 L" in q.locator(".estimate").inner_text()
        assert "Old code retired" in q.locator(".estimate").inner_text()
        assert "$796.00" in q.locator("#right .tally").inner_text()
        assert not q.locator('[data-do="approve"]').count()
        q.set_viewport_size({"width": 390, "height": 844})
        assert q.evaluate("document.documentElement.scrollWidth") == 390
        q.set_viewport_size({"width": 1360, "height": 890})
        action("review")
        assert not q.locator(".estimate").count()
        for x in ["interrupt", "revise", "yes", "approve", "receipt"]:
            action(x)
        assert "$761.00" in q.locator("#detail").inner_text()
        with q.expect_download() as download:
            action("email")
        assert b"$761.00" in download.value.path().read_bytes()
        tab("audit")
        action("check")
        assert "verified" in q.locator("#notice").inner_text()
        tab("desk")
        action("cancel")
        action("approve")
        assert "Cancelled" in q.locator("#phase").inner_text()
        tap("#start")
        action("sample")
        action("pin")
        action("staff")
        action("assign")
        action("resolve")
        assert "Resolved" in q.locator("#phase").inner_text()
        tap("#start")
        for x in ["sample", "pin", "still", "yes", "noCut"]:
            action(x)
        assert "$10.00 over" in q.locator("body").inner_text()
        assert not q.locator('[data-do="useBudget"]').count()
        assert not q.locator('[data-do="approve"]').count()
        action("minCost")
        assert "$790.00" in q.locator(".estimate").inner_text()
        action("useBudget")
        action("yes")
        assert "$790.00" in q.locator("#right .tally").inner_text()
        action("useKeys")
        action("keyExample")
        assert "180 liters" in q.locator("body").inner_text()
        assert not q.locator('[data-do="approve"]').count()
        action("useAmount")
        action("yes")
        assert "$761.00" in q.locator("#right .tally").inner_text()
        q.set_viewport_size({"width": 390, "height": 844})
        for x in ["orders", "stock", "analytics", "audit", "desk"]:
            tab(x)
            assert q.evaluate("document.documentElement.scrollWidth") == 390
        tap("#lock")
        q.wait_for_selector("#auth")
        assert not errors, errors
        print(
            "PASS · order, price comparison, interruption, receipt download, audit, cancellation, staff queue, price floor, volume protection, keypad edit, five views at mobile width, lock"
        )
        b.close()


@contextmanager
def serve(mic=False):
    with tempfile.TemporaryDirectory() as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        key = secrets.token_urlsafe(32)
        env = dict(
            os.environ,
            VOX_MODE="local",
            VOX_OPEN="0",
            VOX_MIC="1" if mic else "0",
            VOX_DB=str(Path(tmp) / "test.db"),
            VOX_OPERATOR=key,
            PORT=port,
        )
        url = "http://127.0.0.1:" + port
        app = subprocess.Popen(
            [os.getenv("VOX_PYTHON", sys.executable), "run.py"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for i in range(75):
                try:
                    with urllib.request.urlopen(url + "/health", timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Local demo server failed to start")
            yield url, key
        finally:
            app.terminate()
            app.wait(timeout=10)


if __name__ == "__main__":
    with serve() as (base, secret):
        check(base, secret)
