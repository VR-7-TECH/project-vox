"""Exercise the public read-only route and standalone equivalent on synthetic data."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tools.browser_check import serve


def main():
    path = Path(__file__).resolve().parents[1] / "Vox-Pack-Check.html"
    with serve() as (url, _), sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.getenv("VOX_BROWSER") or None)
        for source in (url + "/demo", path.as_uri()):
            q = b.new_page(viewport={"width": 1260, "height": 940})
            errors = []
            requested = []
            q.on("pageerror", lambda error: errors.append(str(error)))
            q.on("request", lambda r: requested.append(r.url))
            q.goto(source)
            expect(q.locator("#total")).to_have_text("$796.00")
            expect(q.locator("#liters")).to_have_text("200 L")
            q.click("#revised")
            expect(q.locator("#total")).to_have_text("$761.00")
            expect(q.locator("#liters")).to_have_text("180 L")
            q.locator("#large").press("Home")
            expect(q.locator("#total")).to_have_text("$755.00")
            expect(q.locator("#small")).to_have_text("36")
            q.locator("#oil").press("End")
            expect(q.locator("#total")).to_have_text("$1,140.00")
            q.locator("#oil").press("Home")
            expect(q.locator("#total")).to_have_text("$457.50")
            q.set_viewport_size({"width": 360, "height": 770})
            q.click("#reset")
            expect(q.locator("#total")).to_have_text("$796.00")
            assert q.evaluate("document.documentElement.scrollWidth") == 360
            assert not errors, errors
            assert not any("/api/" in x for x in requested)
            if source.startswith("file:"):
                assert all(x.startswith("file:") for x in requested)
                q.evaluate("""() => {
                    for(let n=1;n<=40;n++) for(let s=0;s<=12;s++) {
                        el("oil").value = n;
                        el("large").value = s;
                        update();
                        const target = usd(44000+1800*n-50*Math.max(0,n-s));
                        if(el("result").hidden || el("total").textContent!==target) throw Error("Bad total");
                    }
                }""")
            q.close()
        print(
            "PASS · unauthenticated calculator, range changes, 360px width, no account API, offline HTML with 520 prices and no network requests"
        )
        b.close()


if __name__ == "__main__":
    main()
