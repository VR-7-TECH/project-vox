# Project Vox

**A wholesale ordering agent for stock shortages** · Twilio Voice AI Hackathon · Track 1 · MIT

[Try a synthetic order in your browser](https://vr-7-tech.github.io/project-vox/desk/) · [Instructions](docs/BROWSER.md) · [Small price calculator](https://vr-7-tech.github.io/project-vox/)

Choose **Use sample request**, **Enter demo PIN**, **Still** and **Accept split**. Check the price before approving. Choose **Change to 18 boxes** to retire the first approval. This typed test runs the Python order engine with SQLite in one tab. Reload to reset. No calls, payments or shipments.

You can also type **The still one** or **The sparkling one** at the water choice, then **I accept the split** to see the quote. Try **I don't accept the split** before placing the order. After **Review**, Vox must ask again before offering an approval code.

A restaurant orders 200 liters of oil. Only twelve of its usual 10 L boxes remain. Vox checks which packs of the same oil can supply the balance, computes the total with other goods, asks whether the change is acceptable and retires approval when the buyer interrupts.

With the sample 50 water cases and 100 kg of rice, the first offer is **$796**. Keeping all the oil costs at least **$790**. The **$778.50** option includes ten liters less and requires a separate choice. A verified buyer can also request a keypad correction. No call takes payment or ships goods.

**Windows phone preparation** · Extract the ZIP and double-click **Check-Pilot.cmd** to check the laptop without an account or a tunnel. [Private test instructions](docs/PILOT.md) cover the separate, opt-in Windows launcher and its temporary address. For a temporary connection test with fictional data, open **Check-Connection.cmd** and type **CHECK**. This launcher can only test a synthetic order. It waits up to 75 seconds for HTTPS readiness and shows a short error code on failure. The check uses HTTPS, WebSockets and fictional keypad events. It cannot verify carrier audio or real Twilio credentials.

For an existing, unused pilot, [Open-Vox.cmd](docs/PILOT.md#resume-in-the-windows-form) offers **Connect for one call**. Only that button requests a temporary change to the dedicated number’s primary incoming voice URL. Vox checks the saved setting and attempts to clear it after the test. Verify cleanup in Twilio after any interruption.

**Start-Pilot.cmd** is the separate Windows phone launcher. It pauses before connecting. With permission it checks the selected number in US1 using authenticated read-only requests. Follow [the setup and removal instructions](docs/PILOT.md#start-the-private-pilot) to set and clear the temporary webhook yourself. Wait for the route check before dialing.

For a private phone test, [pilot mode](docs/DEPLOY.md#private-first-call) restricts admissions to one designated caller ID, one call per database and a short time window. Caller ID is a filter. The buyer still needs the demo PIN and must approve the current quote.

If the signed setup is retried, Vox returns the same ticket until the original deadline. A failed local session write rolls back the ticket claim. See [recovery limits](docs/SECURITY.md#phone-retries-and-reconnects).

On a phone, use the keypad for the final two digits of each purchase or cancellation. Spoken codes cannot commit changes. The signed HTTPS and secure WebSocket exchange has been tested on loopback using a temporary certificate. Live voice service, carrier latency and external delivery are unverified. For synthetic data only. The internal receipt inbox is local. English, one fictional account and five products.

![Phone architecture, approval and commit flow](docs/voice-architecture.svg)

[Architecture](docs/ARCHITECTURE.md) · [Phone setup](docs/DEPLOY.md) · [Security](docs/SECURITY.md) · [Testing](docs/LIVE-TEST.md) · [Measured local results](reports/EVALUATION.md) · [MIT license](LICENSE)

**Try without installing** · Save and open Vox-Pack-Check.html in your browser for an offline, read-only price check. Use the Python service below for order flow and the operator dashboard. Render's optional blueprint is a read-only calculator. It does not deploy a phone line.

## Start on Windows 11

1. Save the ZIP. In File Explorer open Downloads, right-click the ZIP and choose **Extract All**. Open the extracted folder containing **Start-Vox.cmd** and **run.py**.
2. Open Start → Terminal → PowerShell. Run `py -3.12 --version`. If you see Python 3.12.x, go to step 3. Otherwise open [Python downloads](https://www.python.org/downloads/), choose the **Python install manager** for Windows, open the MSIX, click **Install**, reopen Terminal and run `py install 3.12` using that manager. If a legacy launcher overrides it, try `pymanager install 3.12`. Verify with `py -3.12 --version`. See [Python on Windows](https://docs.python.org/3/using/windows.html).
3. For voice practice double-click **Start-Voice.cmd**. Choose **Start-Vox.cmd** for text only. It creates a private Python environment, installs dependencies from PyPI, runs the tests and starts a local server. No Docker, GPU, Twilio or AI key is required. Only run code you have reviewed. If Windows blocks the launcher, use the commands below after reviewing them.
4. Wait for **OK** and **Uvicorn running**. During tests a short-lived test server also starts and stops. The launcher opens the desk in your default browser on an available local port. If it prints a private link instead, paste the whole link into Chrome or Edge. Keep the link private. Leave the terminal open. Press Ctrl+C there to stop.
5. The first screen should say **Call desk**, **Local server** and **New rehearsal**. See the walkthrough below.

### PowerShell alternative

In File Explorer open the folder with run.py. Click the address bar, type `powershell`, press Enter, then paste these commands one at a time. Stop on errors. No execution-policy changes are needed.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m unittest discover
.\.venv\Scripts\python.exe -m tools.evaluate
$env:VOX_MODE = "local"
.\.venv\Scripts\python.exe run.py
```

The test summary should end in OK. Two decoder tests skip without the optional speech package. For dictation replace requirements.lock with requirements-voice.lock and run `$env:VOX_MIC = "1"` before starting run.py. When using the manual command, open the private local link printed in the terminal. The evaluation prints local measurements. Later runs only need the last two lines. For a fresh demo with original stock without deleting anything, stop the server and run the following in the same folder.

```powershell
$env:VOX_DB = "runtime/rehearsal-$(Get-Date -Format yyyyMMddHHmmss).db"
.\.venv\Scripts\python.exe run.py
```

### First rehearsal · about two minutes

Use a fresh local database. Each button sends a real event to the order engine. The PIN and the account are fictional.

1. Click **New rehearsal** → **Use sample request**. Check that the three quantities are 50 cases, 20 boxes and 100 kg. No prices or delivery address are spoken before verification.
2. Click **Enter demo PIN · 4826** → **Still**. Vox should offer 12 large and 16 small boxes. Click **Explain the math** and then **Accept split**. The quote is $796.00.
3. Try **Compare 18 boxes**. This quotes $761 for 180 L while preserving the $796 draft and retiring its approval. Click **Read back** for a new approval on the original basket. Click **Interrupt**, then **Change to 18 boxes** → **Accept split**. Check 180 L, 12 large boxes plus 12 small ones, and $761.00. The old approval no longer works.
4. Click **Approve** with the new two digits. Open **Orders** → **View receipt**. Download an email copy with **Save email copy**. The .eml is local. No email leaves this computer.
5. Open **Inventory** to see real deductions. Click **Audit trail** → **Verify full event chain**. Return to **Call desk**, click **Request cancellation** → **Approve cancellation**. The quantities are restored.
6. In a new rehearsal repeat steps 1–2. Click **Test a competing 10 L reservation**, then **Approve**. The test deliberately consumes one box. Expect a fresh proposal and zero new orders until you accept and approve again. This is a local stress test.
7. Try typing “check stock”, “read that back”, “make that eighteen boxes”, “remove rice”, “why the substitution” or “representative”. Staff can assign or resolve a flagged case. The **Read aloud** option needs an installed local English voice and is optional. It is not Twilio audio.

If the PIN prompt appears, use the keypad shortcut. A plain yes never places an order. A demo session lasts ten minutes and a quote lasts two. If a code expires, request a review. Demo stock persists across local rehearsals. Phone sessions use separate stock for equal judge access.

### Protect all 200 liters

Stop after **Still** on the fresh sample. Select **Keep volume at $780**. Vox should explain the $10 gap and keep all quantities. Select **Lowest full price** → **Use budget option**. Check 40 × 5 L, then **Accept split** to review the $790 total. No order is posted until explicit approval. Contrast this with **Try $780 limit**, which offers 190 L for $778.50. The buyer must decide whether taking less oil is acceptable.

For a misheard quantity, choose **Correct oil by keypad** → **Enter 18 #**. The echo says 180 liters. Choose **Use this amount** to edit the draft or **Read back** to leave it alone. Editing requires another pack review and a fresh approval. On a telephone, request the keypad first, wait for the quantity prompt, then press 1, 8 and pound. Try “Correct rice by keypad” and enter 75 for three 25 kg bags. The keypad proposal expires after 30 seconds.

### Try a spending limit

1. Start a fresh rehearsal and follow steps 1–2 above. Choose **Try $792 limit**. The preview shows 4 large and 32 small boxes, 200 L and $792. The draft still says $796. No inventory moved.
2. Select **Use budget option** while the preview is current. Check the new mix, then choose **Accept split**. Only a new approval code can place it. The limit applies until you clear it.
3. On another fresh sample, try **Try $780 limit**. Vox should offer 190 L for $778.50. The buyer would receive 10 L less. Say “review” or click **Read back** to keep the original draft. With original quantities you can type “what fits within $792?” or “my budget is seven hundred and ninety two dollars”.

Type “is it all confirmed?” before approval to check that no order exists. Ask “can I get the reference number?” after approval. Compare it with the receipt. Status checks retire any pending code. A fresh review is required before a new approval.

For cases or boxes on the current draft, “make that one eight boxes” corrects a count to 18. This is supported for typed turns and final phone transcripts. The optional local microphone has a narrower vocabulary. Use its quantity dialog to correct similar-sounding numbers before pressing Send.

### Local microphone practice

Use the voice launcher. Click **Dictate** → allow microphone for this visit → wait for **Listening**. Use a short phrase such as “Do you have twenty boxes of oil?” or “What if I changed the oil to eighteen boxes?” Click **Stop**, check the proposed text and click **Send**. Escape discards capture. The voice input never submits a turn automatically. Use buttons for the synthetic PIN and final approval. For a stock question on an empty cart enter the demo PIN when prompted. Expect the price for the requested items only, with an empty basket.

This optional desktop exercise runs a constrained [PocketSphinx](https://pypi.org/project/pocketsphinx/5.0.4/) English grammar locally. The voice launcher adds four dependencies and no GPU requirement. The browser sends up to 15 seconds of PCM to the local Python process on Stop or time limit. Speech can be misheard, especially numbers and unrelated input. Check every word and quantity. Use the text launcher if the mic is unavailable. No offline recognizer is used on the phone path. Only an actual working Twilio call qualifies as telephone evidence.

If the speech sounds too flat or noisy, the desktop discards the proposed transcript. Speak in a quieter place or type. If **Check spoken numbers** appears, select the intended value for each flagged quantity, click **Review text**, then check the full sentence. **Discard** makes no changes.

### Troubleshooting

- **py is not recognized** — restart Terminal after installing the manager. Run `py list` and confirm a 3.12 runtime.
- **No module named fastapi** — use the explicit .venv Python path from the commands above. Run `.\.venv\Scripts\python.exe -m pip check`.
- **Network timeout installing packages** — check internet access and retry the pip command with `--timeout 90`. Do not disable TLS.
- **Address already in use** — stop the old server with Ctrl+C or set `$env:PORT = "8790"` then run run.py again. Open the newest full link only.
- **Locked / stale screen** — use the private link from the current terminal. Never send a screenshot containing that link, a token, a PIN for the hosted app, or a telephone number. Share only the error name and redacted final lines.
- **Wrong total** — check whether you chose sparkling or already used stock. Start a separate database using the command above.

## Reproduce on macOS or Linux

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m unittest discover
.venv/bin/python -m tools.evaluate
.venv/bin/python run.py
```

For speech use `requirements-voice.lock` instead of the base lock and start with `VOX_MIC=1 .venv/bin/python run.py`. Run `python -m tools.offline_demo` to rebuild the standalone calculator from the current sample catalog. Use `python -m tools.acoustic` for synthetic audio, with FFmpeg and its flite filter installed.


## Reproducing the tests

The public test suite includes 2,400 price-floor cases and 2,400 budget cases inside two tests. Use requirements-voice.lock for all optional speech tests. The tests run against temporary synthetic databases. The optional encrypted loopback test needs the OpenSSL command-line tool and skips if that tool is absent. Vox recognized 35 of 42 questions in a new synthetic text set. The previous published version recognized 33 on those same questions. The 48 completed scripted transactions are local. See [evaluation](reports/EVALUATION.md) and [synthetic speech diagnostics](reports/ACOUSTIC.md) for limitations.

The separate browser tests use Playwright and Chromium in a development environment. Use `python -m tools.browser_check` and `python -m tools.browser_demo`. Set VOX_BROWSER to an installed Chromium executable if needed. The optional `python -m tools.browser_voice` also uses FFmpeg with flite and the speech dependencies.

## Development and licensing

The wholesale use case, buyer constraints and safety requirements came from the entrant. OpenAI Codex assisted with implementation, evaluation, fault analysis and documentation. The runtime uses a local text classifier, constrained parsers and deterministic business rules. The telephone adapter uses Twilio ConversationRelay. No general-purpose model API key is required.

The MIT license applies to the project source. Third-party dependencies and hosted services remain under their own licenses and terms. No account credentials, live call data or audio assets are required for the local typed demonstration.
