"""Chromium with explicitly synthetic microphone input. Never accesses real devices."""

import os
import tempfile
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

from tools.acoustic import synth
from tools.browser_check import serve


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        wav = Path(tmp) / "generated.wav"
        with wave.open(str(wav), "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            stream.writeframes(synth("do you have twenty boxes of oil", "slt") + bytes(32000 * 5))
        with serve(mic=True) as (url, key):
            b = p.chromium.launch(
                executable_path=os.getenv("VOX_BROWSER") or None,
                args=[
                    "--use-fake-device-for-media-stream",
                    "--use-fake-ui-for-media-stream",
                    "--use-file-for-fake-audio-capture=" + str(wav),
                ],
            )
            q = b.new_page(viewport={"width": 1360, "height": 890})
            q.set_default_timeout(6500)
            errors = []
            q.on("pageerror", lambda e: errors.append(str(e)))
            q.goto(url + "/#key=" + key)
            q.click("#start")
            q.wait_for_selector("#mic:visible")
            q.click("#mic")
            q.wait_for_selector("#micInfo.recording")
            q.wait_for_timeout(3700)
            with q.expect_response("**/api/transcribe") as response:
                q.click("#mic")
            assert response.value.status == 200, response.value.status
            q.wait_for_selector("#submit:enabled")
            text = q.input_value("#entry")
            assert text == "do you have twenty boxes of oil", (text, q.inner_text("#micInfo"))
            assert "Collect" in q.inner_text("#phase")
            assert "Waiting for items" in q.inner_text("#right")
            assert "Verify" not in q.inner_text("#phase")
            q.click("#submit")
            q.wait_for_selector('[data-do="pin"]')
            assert not q.is_visible("#mic")
            q.click('[data-do="pin"]')
            q.wait_for_selector(".estimate")
            assert "$356.00" in q.inner_text(".estimate")
            assert "Waiting for items" in q.inner_text("#right")
            q.set_viewport_size({"width": 390, "height": 844})
            assert q.evaluate("document.documentElement.scrollWidth") == 390
            q.click("#mic")
            q.wait_for_selector("#micInfo.recording")
            q.keyboard.press("Escape")
            assert q.get_attribute("#mic", "aria-pressed") == "false"
            assert not q.input_value("#entry")
            assert not errors, errors
            print(
                "PASS · synthetic audio through Chromium capture, local decoder, editable question, no implicit edit, PIN protection, mobile width and discard"
            )
            b.close()


if __name__ == "__main__":
    main()
