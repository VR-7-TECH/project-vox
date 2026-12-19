# Try the order desk without installing Python

[Start the browser test](https://vr-7-tech.github.io/project-vox/desk/) · [Small price calculator](https://vr-7-tech.github.io/project-vox/) · [Server calculation](https://project-vox-vr7.onrender.com/)

The order desk runs the same intent classifier, rules, stock checks and SQLite transactions as the phone adapter. The input here is typed. This test cannot take a phone call, charge a card, ship goods, or send email. Use fictional inputs. No account, operator key, or real PIN is needed.

## Two-minute check

1. Wait for **In this tab**. Choose **Use sample request** and **Enter demo PIN**. Click **Still**. The restaurant orders 50 cases of water, 20 boxes of oil and 100 kg of rice for the previous dock.
2. Choose **Accept split**. Check 12 large plus 16 small oil boxes, 200 L total and $796 for all three products. An offer alone leaves inventory unchanged.
3. Choose **Compare 18 boxes**. Check the $761 preview and the original $796 draft. Choose **Read back**, then **Interrupt** and **Change to 18 boxes**. Accept the revised split. Confirm 180 L before choosing the current **Approve** button.
4. Open **Orders** to verify a single receipt. Look at **Inventory** and **Audit trail**. Go back to **Call desk**, request cancellation, and approve the cancellation separately. Check restored inventory.
5. For the budget case, reset the tab and repeat steps 1 and 2. Choose **Keep volume at $780**. The full order is $10 over that ceiling even at its lowest possible price. The buyer can choose a different quantity or budget explicitly.

The desktop controls work with a keyboard. The optional **Read aloud** switch relies on a local English voice. Microphone capture and all operator credentials are absent from the browser build. Resetting the tab clears its data. New rehearsals within the same tab share its synthetic inventory.

## Implementation and limitations

A module worker loads [Pyodide](https://pyodide.org/en/stable/) 314.0.8 and its tzdata package from jsDelivr. It installs five application modules in an in-memory filesystem. The small bridge sends structured messages to Python. Only a fixed adapter handles events. The client never interprets buyer text as source code. The dashboard uses a temporary SQLite database in the worker and has no interface to a real dispatcher. The synthetic approval challenge demonstrates workflow logic. People controlling their own browser can change its memory and are never trusted to authorize a server operation.

The first load requires network access, a modern browser with WebAssembly, and roughly 14 MB of uncompressed runtime files. GitHub and the CDN receive normal asset requests. Do not enter personal information. If the runtime fails to load, retry or use the calculator. That fallback can only quote prices. The Render preview can sleep and has no access to production accounts or telephone credentials.

## Reproduce

From a fresh checkout with Python 3.12 run the following in a terminal. Use a new output directory each time.

```powershell
py -3.12 -m tools.build_pages .\site-build
py -3.12 -m http.server 8800 --bind 127.0.0.1 --directory .\site-build
```

Open http://127.0.0.1:8800/desk/ and press Ctrl+C in the terminal when finished. Only the build output belongs on the static site. The generator takes an explicit set of source files and strips the server transport, login UI and recorder. The test configuration never changes the live server.

Use `python -m unittest tests.test_pages` for parity and isolation checks. With Playwright and Chromium installed run `python -m tools.browser_pages`. The automated browser test disconnects the network after startup, runs a complete transaction including a stale approval attempt, checks receipt contents, reverses the order, checks narrow layouts and tests recovery from a blocked runtime. It can use locally cached runtime files as described in the test module.

The project MIT license applies to our source. The runtime, Python standard library and bundled packages are provided separately under their respective licenses. Runtime references include [Pyodide license](https://github.com/pyodide/pyodide/blob/main/LICENSE) and [Python licenses](https://docs.python.org/3/license.html).
