# Test service and phone deployment

Use a dedicated, authorized synthetic test account. Check hardware and software compatibility, legal terms, number rental, usage charges and ongoing hosting costs before enabling external services. Never paste account secrets into a source file, a chat or a screenshot. The host reads environment variables directly. Keep the local dashboard bound to loopback.

## 1. Account

Review [Twilio account limitations](https://www.twilio.com/docs/usage/trials) and [ConversationRelay onboarding](https://www.twilio.com/docs/voice/conversationrelay/onboarding). Confirm the account can use ConversationRelay and that you have permission and sufficient budget for the phone, application, storage and usage.

## 2. Source and preview

Use the reviewed MIT competition source only. Never upload the working bundle, private plans, test results from real calls, runtime databases or secrets. Check that the public repository shows MIT in its About section. Verify the install in a clean checkout.

The included render.yaml describes an optional read-only calculator using [Render Blueprints](https://render.com/docs/blueprint-spec). It selects the free web plan and disables automatic deploys. In this mode, the app exposes /health, /, /demo, /demo/quote and two static files. No dashboard, microphone, order or telephony routes are registered. No API keys are needed. If a preview is authorized, use **New → Blueprint**, select the reviewed repo, inspect the plan and stop if asked for a paid service. The YAML was parsed locally. Render has not validated or deployed it. Use a separate persistent service for calls.

## 3. Host one small service after approval

[Render web services](https://render.com/docs/web-services) support web apps and WebSockets. [Free instances](https://render.com/docs/free) can sleep and lose data. A sleeping service or ephemeral SQLite database is unsuitable for the final entry. [Paid disk instructions](https://render.com/docs/disks) and [pricing](https://render.com/pricing) should be checked immediately before approval. A listed $7/month service plus a 1 GB disk at $0.25/GB-month is one starting estimate. Other charges, paid workspace choices and taxes may apply. Use an already authorized persistent host if available.

1. From [Render Dashboard](https://dashboard.render.com/) select **New → Web Service**, select the authorized competition repository, branch main and Docker runtime. Inspect the auto-generated host name. Choose one instance. Under **Advanced** set health check path to `/health` and attach a writable persistent disk at `/data`. Provisioning can be billable. Obtain separate approval before creating resources. The image runs as UID 10001, so verify mount permissions. The free preview built the image on Render. The phone deployment and its disk permissions still need separate checks.
2. In the environment settings supply these values directly through the host's secret controls. Do not put them in a repo, chat, screenshots, slides or shell history. Copy .env.example as a field reference only. If a final URL is unavailable until first deploy, create a unique draft service name and confirm the assigned origin before activating calls. Avoid exposing local mode through port forwarding.

| Variable | Exact meaning |
|---|---|
| VOX_MODE | pilot for the private test below. Use twilio only for authorized wider access |
| VOX_CALL_SLOTS | 1 for the private test. Use 0 to pause new calls. The count is cumulative per database |
| VOX_ORIGIN | The public HTTPS origin only, no path, trailing slash, query or port |
| VOX_DB | /data/desk.db |
| VOX_OPERATOR | Random operator secret, at least 32 visible ASCII characters without spaces. Keep stable across restarts |
| VOX_PIN | Four fictional digits different from 4826, shared only in judge instructions |
| TWILIO_ACCOUNT_SID | AC… from the intended dedicated Twilio account |
| TWILIO_AUTH_TOKEN | Primary Auth Token of that account. Check for hidden whitespace or pasted line breaks |
| TWILIO_NUMBER | Approved dedicated inbound voice number, plus sign and country code included |
| PORT | Keep the host-assigned value. Default 8787 |

Generate the operator value on your own computer with `py -3.12 -c "import secrets; print(secrets.token_urlsafe(32))"`. Store it in a password manager. Never share that secret with judges. The phone is the intended test surface. If the hosted dashboard becomes a required part of testing, first add a separate limited judge role and give credentials privately.

3. After spending and deployment approval click **Deploy Web Service**. Verify the build, health check, WSS upgrade support and restart persistence. In a browser check your host followed by /health for {"ok":true}. At the root enter the operator secret. The top line should show Private phone test or Phone workspace, according to mode. The local test buttons are disabled. Unsigned requests to the phone path must fail. Do not connect a real number if anything is unclear.
4. If the service shows an import failure, verify main, the Dockerfile and lockfile. For a health failure check PORT, VOX_ORIGIN, directory permissions and secret names. Never paste tokens in debug output.

### Before routing a number

Use the [encrypted loopback test](LIVE-TEST.md) before connecting the carrier. Verify the actual host independently. For each purchase or cancellation the buyer must use their phone keypad. Speaking the digits never completes a phone transaction. If the caller is unable to use a keypad, offer the review queue with star or “representative”. The queue is a local record and cannot transfer a live call.

### Private first call

For a temporary Windows laptop test use the [separate pilot launcher](PILOT.md) in place of the hosted setup below. Check-Pilot.cmd runs local tests. Check-Connection.cmd runs only the temporary connection check after you type CHECK. Start-Pilot.cmd offers CHECK for a disposable synthetic test or PILOT for a separately authorized call. Both check the two-way path before any account input. The public preview stays isolated.

Choose a dedicated account, a persistent database and a single server process. Start routing only after authorization for phone use and charges. Complete the account's compliance checks before renting a number. Keep secrets in the host's environment settings. No website form can enable calls.

1. Set `VOX_MODE=pilot`, `VOX_CALL_SLOTS=1` and the other required fields in the table. Put the consenting test phone's number, including + and country code, in `VOX_PILOT_FROM`. Keep the dedicated Twilio destination in `TWILIO_NUMBER`.
2. Just before the test, open Windows PowerShell and run `[DateTimeOffset]::UtcNow.AddMinutes(20).ToUnixTimeSeconds()`. Copy the ten digits into `VOX_PILOT_UNTIL`. This absolute deadline must be no more than 30 minutes away at startup. An expired value keeps the service closed. Restarting it does not reset that timestamp.
3. Check that the unlocked desk shows **Private phone test** and the expected local closing time. Use synthetic data. A signed call from a different number gets a busy response. The admitted caller has up to four minutes from socket setup, or less if the window closes sooner. They still enter a demo PIN and a fresh keypad approval. Reconnecting keeps the original deadline.
4. With one call admitted, the operator sees **New calls paused**. Keep the database even if setup fails. Review the test before any wider access. Set the slot limit to zero to pause new calls. A new test requires explicit planning. Removing the caller and deadline values and choosing `twilio` enables broader access, so do so only with a separately approved plan.

The restriction reduces unwanted traffic. Caller ID can be spoofed. Losing the database resets the slot count. Application timestamps cannot guarantee a provider billing cutoff. Rental, taxes, routing and provider charges may apply independently. Private pilot mode cannot serve as the judge's public test line.

### Wider call limit

The authenticated dashboard shows remaining test calls. In ordinary twilio mode, three distinct signed inbound CallSids can request a Relay session by default, including failed setup attempts. Retries of one call do not consume a second slot. Further new calls receive [Reject](https://www.twilio.com/docs/voice/twiml/reject) as the first TwiML verb. Set VOX_CALL_SLOTS to 0 and redeploy to pause new admissions. Existing calls may continue. Database loss resets the counter. It cannot protect against all provider, hosting or phone-number charges.

Before judge access, arrange approved, monitored capacity through the last day of judging. Review remaining slots, balance and persistent storage. Choose an adequate cumulative limit and check it daily. A small exhausted pilot is unusable for judging. Re-test access on an independent telephone after any change. Do not reset the counter by deleting order data.

## 4. Twilio phone connection

1. After explicit spending approval use a dedicated voice-capable number in [Twilio Console](https://console.twilio.com/). Check the rate, any verification requirements and renewal before buying. No outbound calling, forwarding or SMS is needed. Set TWILIO_NUMBER on the host to match.
2. Follow [Conversation Relay onboarding](https://www.twilio.com/docs/voice/conversationrelay/onboarding). In the current console open **Communications → Voice → Settings → Privacy & Security**. Have the account owner review and accept the predictive and generative AI/ML addendum for Relay if appropriate, then **Save**. Legacy UI uses Voice → Settings → General.
3. In **Phone Numbers → Manage → Active numbers**, select the number. Under **Voice Configuration**, configure **A call comes in → Webhook** with the exact VOX_ORIGIN followed by `/voice`, method **HTTP POST**. Save configuration. An alternative is a TwiML app with the same Voice URL assigned to the number. Use one routing method. See [Twilio's number guide](https://help.twilio.com/articles/223135027-Configure-a-Twilio-Phone-Number-to-Receive-and-Respond-to-Voice-Calls).
4. Confirm the public origin, number and account match. The application returns a secure socket URL ending in /relay automatically. If the call fails, use the Twilio call log and debugger. HTTP 403 usually requires checking exact URL, number, direction, account and signature. For WebSocket failures check TLS, no path rewriting, case-insensitive signature forwarding, and proxy timeouts. Never bypass verification. If reconnect tickets are missing or the session identifier changes, fail closed and inspect a redacted fixture.
5. After approval call from an unrelated device, then follow LIVE-TEST.md. Preserve judge access from submission through Feb 16 at 7 pm Central. Monitor usage and balance throughout. After judging obtain approval for number release, retention and decommissioning. Disabling a webhook alone does not cancel rental.

## 5. External adapters remain disabled

The inbox in the dashboard is a local record and .eml export. The application never automatically sends email. The separate module vox.dispatch has three opt-in destinations. After written authorization for a **synthetic sandbox only**, configure either VOX_ERP_URL and VOX_ERP_TOKEN, VOX_CRM_URL and VOX_CRM_TOKEN, or VOX_SMTP_HOST, VOX_SMTP_USER, VOX_SMTP_PASSWORD, VOX_SENDER and VOX_SANDBOX_RECIPIENT. The same VOX_DB must be mounted. Always use an empty dedicated integration-test database first.

A separately approved operator may invoke `python -m vox.dispatch mail --send-approved` in the host's secure shell. Substitute erp or crm for mail if that connector was specifically authorized. Each invocation sends **all pending events** for that channel. Email uses verified TLS on port 465. Use a fixed owned test inbox. Never take destinations from callers. Webhooks use Bearer credentials and a stable Idempotency-Key. The receiver must deduplicate, accept the documented synthetic payload, preserve event order and return 2xx only on durable acceptance. See vox/dispatch.py and tests/test_dispatch.py. HTTP retry is deliberate. A mail timeout or interrupted worker requires manual reconciliation with the receiving system before changing any row. Acceptance does not establish inbox delivery. No vendor-specific ERP synchronization, external SMTP, SMS or external customer data was tested.

## Working demo link

After approved deployment, visit the assigned HTTPS origin followed by `/demo` from a signed-out browser. Verify the price changes from $796 to $761 for 20 versus 18 boxes at 12 large boxes available. Verify the root desk stays locked. This is a read-only companion to the required phone call. Provide the functioning agent's tested number and a working demo or test-build link. Make the test instructions describe both surfaces. Never use a local address or private operator link in Devpost.
