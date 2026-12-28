# Security review · sandbox only

**Boundary.** Only synthetic transactions are appropriate. A four-digit demo PIN associates a caller with one fictional buyer. It cannot establish real customer identity. The spoken two-digit code is a version-bound acknowledgment, not a second factor or payment authorization. Caller ID is not trusted.

| Risk | Implemented control | Evidence or unresolved issue |
|---|---|---|
| Spoofed ingress | SDK RequestValidator with configured canonical origin, form fields and X-Twilio-Signature. Additional account, number and inbound checks | tests/test_transport.py verifies known vector, tampering, wrong account, number and direction. Live proxy unknown |
| Socket hijack | Signed handshake, single-use setup ticket valid 45 seconds, setup CallSid binding, one active socket, session match on reconnect | Protocol fixtures reject invalid, expired and duplicate use. Default account Auth Token signing only |
| Unauthorized changes | PIN via keypad, three failures lock a session. Explicit code after readback, 120-second TTL. No code reuse in a session | Tests cover expiry, plain yes, bad codes, interruption, stale data and cancellation. Real use requires enrolled identities, MFA, signed independent approval and rate limits across calls |
| Prompt or catalog manipulation | Small classifier has no write tools. Product grammar, stock, integer cents, tier and pack equivalence are server-controlled | Adversarial text tests in tests/examples.py. Natural-language ambiguity remains |
| Process or network failure | SQLite immediate write, conditional stock update, order uniqueness, transactional outbox, distinct reversals, request-key retries, fresh readback on reconnect | Tests cover concurrent buyers, restart, transport fixtures and rollback. No multi-node guarantee |
| Dashboard theft or XSS | Loopback default. Operator bearer token, no embedded public API secrets, escape variable content, CSP, no CORS grant, no-store, local tab session storage, lock control | Single operator only. Close tab and rotate keys after exposure. Add individual roles, SSO, monitored sessions and expiry before onboarding customers |
| Denial of service and spend | Signed webhook and operator request throttling, one active call socket per ID, ten-minute sessions, 90-second idle timeout, input length and frame limits, no outbound calling | Per-process limits can reset. Bad credentials always fail. These controls do not cap carrier charges. Add edge throttles, provider alerts and emergency account controls |
| Personal data | No persistent audio recording, PIN storage in session records or verbatim caller logs. Event text is normalized to limited fields. Raw provider numbers are excluded from persisted call events. Separate receipt channel | Providers still process audio and metadata. Agent readbacks contain demo codes and synthetic addresses. Verify provider settings, consent and retention. Do not use real data |
| Evidence tampering | SHA-256 link over prior digest, call, timestamp, kind, normalized info and reply. Protected endpoint verifies chain | No external seal, timing field protection or tail-deletion guarantee. A database writer can rebuild it. Export signed checkpoints outside the app before production |

No admin secret belongs in judge instructions. Restrict host logs and repository access. Separate demo project credentials, disable unused services and payment automation, and rotate secrets after the event. Keep local runtime folders on access-controlled encrypted storage. Review provider data use before accepting terms. Delete test data after the agreed retention period and judging, with owner approval. There is no automatic purge. No claim of PCI, SOC 2, HIPAA, privacy-law compliance or independent penetration testing.

**Incident steps.** Stop new transactions at the ingress, inform the operator, preserve a restricted copy of evidence, reconcile order IDs against inventory and outbox state, rotate exposed credentials, and reproduce the failure on synthetic inputs before re-enabling. Never retry a fulfillment action on a caller's word alone.

References: [Twilio webhook security](https://www.twilio.com/docs/usage/security), [Relay onboarding](https://www.twilio.com/docs/voice/conversationrelay/onboarding), [socket messages](https://www.twilio.com/docs/voice/conversationrelay/websocket-messages), [OWASP transaction authorization](https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html).

## Optional local microphone

Text and hosted modes deny microphone access and omit the transcribe endpoint. Voice practice enables same-origin capture for the private loopback UI. A bearer token, exact local origin, body size, type and rate checks protect the route. The decoder returns a draft and a low-contrast warning only. The app keeps PCM in memory for processing and does not write it to a database or send it to a cloud speech provider. Temporary memory, browser behavior and machine-level logging still matter. Use only fictional phrases and never enter an actual PIN or payment detail. The desktop rehearsal accepts typed approval syntax. For a Twilio call, only the separate keypad channel can commit a purchase or a cancellation.

A speech segment breaks pending keypad input, including a provisional speech event. A gap of eight seconds also clears partial digits. The separate public calculator never exposes catalog records outside its fixed synthetic example. Its hosted endpoint needs no operator credentials. Check account security, rotate any exposed credentials privately, and review recognized devices before enabling any live service.

## Version 0.3 review

A provisional speech event now suppresses numeric keypad input until the provider sends a final prompt. The 0.5.2 implementation keeps this protection across interruptions. Digits are discarded, never replayed. The star key can still reach the review queue. If a provider fails to finalize a segment, further numeric input may be ignored until a new utterance finishes. Test this with the actual carrier.

A side question retires a pending purchase or cancellation challenge. A disconnected call retires pending codes and proposals even before a reconnect. An explicit status request reads the order state. Re-entering a matching old code cannot authorize a revised order. A cap can only be applied from a revalidated proposal. The buyer must select a lower volume, confirm a pack change if present and approve the revised quote separately.

Local microphone checks withhold recordings with insufficient energy contrast. Dictated quantities similar to teen/tens pairs require user selection in the browser before an editable suggestion appears. These controls may reject legitimate input and cannot guarantee transcript accuracy. The private browser rehearsal uses sample stock in tab storage. Do not use it for live fulfillment.

## Version 0.4 review

The adapter now requests partial prompts and turn state in the [TwiML configuration](https://www.twilio.com/docs/voice/twiml/connect/conversationrelay). It suppresses partial speech on hangup. The adapter applies [WebSocket prompt semantics](https://www.twilio.com/docs/voice/conversationrelay/websocket-messages) to discard overlapping keypad digits and wait for the final turn. A local fixture sends a speech interruption, early speech and an old code before the buyer finishes the correction. Live event ordering, recognition, delays and call handling remain unmeasured.

A dropped-line question reads the current authenticated session's order when one exists. It has no authority to expose another call's order. For a different call the buyer should request staff review before ordering again. The review queue is local. There is no transfer or cross-call matching service. Treat questions as reads, never as permission to replay an order or cancel one.

The packaged audio is a synthetic listening test assembled with local voices. No microphone data, customer information, telephone number, random order ID, authorization code, private account ID or provider key is used in the playback. The generator rejects malformed references and unexpected numeric secrets in these fixed test responses. It is for the test fixture only. Do not feed it production calls.

## Phone authorization review · 0.5.2

On a signed local test call we sent just the approval phrase from the earlier readback as a final speech transcript. The earlier code accepted it for a purchase and a cancellation. This test models an echo. It provides no evidence of how often echoes occur on an actual call.

Vox now requests a keypad response on the telephone. The engine distinguishes the input channel before evaluating a code. A recognized spoken approval retires a pending challenge. Ask for a new review or a fresh cancellation and press the new digits. The telephone adapter preserves the [speech-only interruption setting](https://www.twilio.com/docs/voice/twiml/connect/conversationrelay) by omitting the optional [message override](https://www.twilio.com/docs/voice/conversationrelay/websocket-messages). A provisional speech segment continues to suppress digits if a separate interruption arrives before its final transcript. A missing final transcript may require the buyer to speak again.

The tests use a synthetic account. Keypad digits are evidence of the channel only. No identity, physical key press or receipt of the complete readback is proven by a fixture. Test speakerphone feedback, delayed prompt events, phone networks and overlapping speech on a real call before relying on the demonstration.

## Version 0.5 review

- Quantity correction has its own 30-second input window, readback and next-turn consent. The app rejects expired, overlapping, malformed, leading-zero or out-of-range entries. Prior codes and stale proposals cannot be applied. Pound terminates the field. Ask for keypad mode and wait for the prompt first.
- Admission counts are stored in the same SQLite database as signed call tickets. Twenty-four competing requests with different synthetic identifiers admitted exactly three at the pilot default. A successful admission consumes a slot even if setup fails. Retain storage and monitor actual provider usage.
- The optional read-only pricing preview does not register the phone transport or business API. It ignores supplied account values, has a separate ephemeral database and cannot establish live-call performance.
- Two experimental noise filters sometimes agreed on wrong numbers. They are confined to the diagnostic tools. The local microphone still withholds low-contrast audio. This guard has no control over Twilio speech recognition.

## First-call controls

The optional private pilot checks the caller number only after Twilio request validation. It matches the source, destination and direction again in [the setup event](https://www.twilio.com/docs/voice/conversationrelay/websocket-messages). It uses the same demo PIN and current-quote keypad challenge as the ordinary phone service. A caller ID can be spoofed. Keep the allowlisted number private. The application leaves it out of the SQLite database and the desk. The hosting platform and provider may have their own logs.

The pilot requires a fixed UTC deadline and allows at most one admission on the retained database. Both initial setup and reconnect are checked against the cutoff. The session limit is four minutes in pilot mode. Each queued approval is checked again after the database writer lock is acquired. Expiry stops the application from processing further turns. This is not a billing guarantee. Keep the database, monitor usage, and review the number's renewal separately.

## Phone retries and reconnects

Twilio can [retry a webhook](https://www.twilio.com/docs/usage/webhooks/webhooks-connection-overrides). Vox checks the signature, destination, account and inbound direction on every attempt. Pilot callers must also match the permitted caller. An admission starts a fixed 45-second setup window. Identical requests arriving at a running instance or a restarted instance with the same database and configuration return identical TwiML. They never replace a live ticket, extend the window or add a second admission. Used and expired admissions return HTTP 409. Keep a persistent database and use a single worker.

For a pending setup, SQLite holds a random nonce and a digest of the call identifier. Vox uses HMAC-SHA256 with a domain label, the operator secret, the service and caller scope, the original call identifier and the nonce to reconstruct the one-time ticket. Do not rotate the operator key or change the service origin during a test. Neither the nonce alone nor a copied database gives a caller the ticket. Treat provider request and response logs as sensitive. A pre-upgrade pending ticket stored only as a digest can still bind before expiry, but a duplicate POST cannot regenerate it.

Binding replaces the nonce with a ticket digest and writes the provider session binding, synthetic inventory, call row and first audit event in one transaction. An aborted transaction rolls all of these back. The same valid ticket can then be tried again within its original window. Once bound, only a matching reconnect may resume the same call. A zero-slot process rejects new sockets, including reconnects. Closing an application socket does not guarantee that a provider's billing stops at a particular instant.

ConversationRelay can [replay buffered events](https://www.twilio.com/docs/voice/conversationrelay/best-practices) after a disconnect. The adapter accepts up to 500 extra provisional speech events during the first ten seconds of a verified reconnect. The normal rolling limit of 65 events per ten seconds still applies to keypad, interrupts, final speech and all other messages. Additional provisional events use that normal allowance too. A burst of too many actionable events ends the session deliberately. Overlapping keypad digits are discarded, and only a final speech prompt can change quantities. Timing and actual carrier replay remain unmeasured.


## Phone approval privacy

The operator dashboard returns a pending flag for each phone session. Both the current and earlier Twilio prompts omit the keypad digits in the dashboard and its session export. The caller receives the full challenge over the voice channel. Desktop practice keeps its separate approval control. The original SQLite event record still contains the prompt so the full audit can be checked on the server. The downloadable session is a filtered view. Keep it private. This display filter does not cover the caller’s speaker, the terminal, local files, provider logs or the address bar.
