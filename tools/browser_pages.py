"""Run a real browser, the pinned Pyodide distribution and an in-tab SQLite DB.

Set VOX_PYODIDE to an unpacked npm pyodide@314.0.8 directory containing the
tzdata wheel from its lockfile to exercise the full flow without internet.
By default this test uses the official jsDelivr distribution.
"""

import hashlib
import json
import mimetypes
import os
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tools.build_pages import write

CDN = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {".mjs": "text/javascript", ".js": "text/javascript"}

    def log_message(self, *_):
        pass


def local_route(route):
    root = Path(os.environ["VOX_PYODIDE"])
    name = route.request.url.removeprefix(CDN)
    assert "/" not in name and name not in (".", "..")
    mime = {".mjs": "text/javascript", ".wasm": "application/wasm"}.get(Path(name).suffix)
    data = (root / name).read_bytes()
    if name.endswith(".whl"):
        spec = json.loads((root / "pyodide-lock.json").read_bytes())["packages"]["tzdata"]
        assert spec["file_name"] == name and hashlib.sha256(data).hexdigest() == spec["sha256"]
    route.fulfill(
        body=data,
        content_type=mime or mimetypes.guess_type(name)[0] or "application/octet-stream",
        headers={"Access-Control-Allow-Origin": "*"},
    )


def exercise(browser, url):
    page = browser.new_page(viewport={"width": 1360, "height": 900})
    errors, requests = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "console", lambda m: print(m.type, m.text[:280]) if m.type in ("warning", "error") else None
    )
    page.on("request", lambda r: requests.append((r.method, r.url)))
    if os.environ.get("VOX_PYODIDE"):
        page.context.route(CDN + "**", local_route)
    # The browser must remain functional if the device goes offline after boot.
    page.set_default_timeout(5000)
    page.goto(url)
    page.wait_for_selector("#workspace:not([hidden]), #retry:not([hidden])", timeout=64000)
    if page.locator("#retry").is_visible():
        raise RuntimeError(f"Boot failed. {errors} {requests}")
    assert not page.locator("#secret, #mic, #unlock").count()
    expect(page.locator("#link")).to_have_text("In this tab")
    initial = list(requests)
    page.context.set_offline(True)
    if os.environ.get("VOX_SCREENSHOT"):
        page.screenshot(path=os.environ["VOX_SCREENSHOT"])

    def tap(selector):
        page.locator(selector).first.click()
        page.locator("#submit:enabled").wait_for(state="attached")

    def action(key):
        tap("[data-do=" + key + "]")

    def tab(k):
        tap("[data-page=" + k + "]")

    def type_line(line):
        page.fill("#entry", line)
        tap("#submit")

    for key in ["sample", "pin", "still", "yes"]:
        action(key)
    expect(page.locator("#right")).to_contain_text("$796.00")
    old = page.locator('[data-do="approve"]').inner_text().strip()[-2:]
    assert old.isdigit()
    action("compare")
    expect(page.locator(".estimate")).to_contain_text("$761.00")
    expect(page.locator(".estimate")).to_contain_text("Old code retired")
    action("review")
    for key in ("interrupt", "revise", "yes"):
        action(key)
    expect(page.locator("#right")).to_contain_text("$761.00")
    type_line(old)
    expect(page.locator("#phase")).not_to_contain_text("Placed")
    if not page.locator('[data-do="approve"]').count():
        action("review")
    action("approve")
    expect(page.locator("#phase")).to_have_text("Placed")
    action("receipt")
    expect(page.locator("#detail")).to_contain_text("$761.00")
    with page.expect_download() as receipt:
        action("email")
    assert b"$761.00" in receipt.value.path().read_bytes()
    tab("audit")
    action("check")
    expect(page.locator("#notice")).to_contain_text("verified")
    tab("desk")
    action("cancel")
    action("approve")
    expect(page.locator("#phase")).to_have_text("Cancelled")
    tap("#start")
    for key in ("sample", "pin", "still", "yes", "noCut"):
        action(key)
    expect(page.locator("#thread")).to_contain_text("$10.00 over")
    assert not page.locator('[data-do="approve"]').count()
    for key in ("minCost", "useBudget", "yes"):
        action(key)
    expect(page.locator("#right")).to_contain_text("$790.00")
    for key in ("useKeys", "keyExample", "useAmount", "yes"):
        action(key)
    expect(page.locator("#right")).to_contain_text("$761.00")
    page.set_viewport_size({"width": 360, "height": 790})
    for name in ["orders", "stock", "analytics", "audit", "desk"]:
        tab(name)
        assert page.evaluate("document.documentElement.scrollWidth") == 360, name
    tap("#start")
    for k in ("sample", "pin", "staff", "assign", "resolve"):
        action(k)
    expect(page.locator("#phase")).to_have_text("Resolved")
    assert requests == initial, requests[len(initial) :]
    assert not errors, errors
    assert not page.evaluate("localStorage.length + sessionStorage.length")
    assert all(m == "GET" and (u.startswith(url) or u.startswith(CDN)) for m, u in initial)
    page.context.set_offline(False)
    page.reload()
    expect(page.locator("#count")).to_have_text("1", timeout=60000)
    tab("orders")
    assert "$761" not in page.locator("#detail").inner_text()
    assert not errors, errors
    page.close()
    offline = browser.new_page()
    offline.context.route(CDN + "**", lambda r: r.abort())
    offline.goto(url)
    expect(offline.locator("#retry")).to_be_visible(timeout=9000)
    offline.get_by_text("Open the small pack calculator").click()
    expect(offline.locator("#total")).to_have_text("$796.00")
    offline.close()
    print(
        "PASS · Python in a browser, no requests during offline turns, stale code rejected, correction, approval, receipt, audit, cancellation, budget, keypad, staff review, 360px, reload isolation and CDN failure recovery"
    )


def check():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        write(Path(tmp) / "project-vox")
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=tmp)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                b = pw.chromium.launch(executable_path=os.getenv("VOX_BROWSER") or None)
                exercise(b, f"http://127.0.0.1:{server.server_port}/project-vox/desk/")
                b.close()
            finally:
                server.shutdown()
                thread.join(3)


if __name__ == "__main__":
    check()
