# Live test protocol · phone activation pending

## Test the phone adapter without a provider

From a project environment with dependencies installed, run `python -m unittest tests.test_transport tests.test_loopback -v`. The transport tests supply synthetic signed events. The loopback test starts Uvicorn on an available port on this computer. When OpenSSL is on the path, it generates a temporary certificate and verifies the server on both HTTPS and WSS. It then exercises a correction, stale code, fresh approval and reconnection. The certificate stays in the temporary directory. External routing, live audio, provider signatures and carrier timing still require an actual call.

## Temporary two-way test

[Use Check-Connection.cmd and type CHECK](PILOT.md) for an isolated internet test. This path checks the local listener, waits up to 75 seconds for unsigned HTTPS readiness, and runs the signed order only once. The caller and the signing key are generated for this rehearsal. The real pilot database and account are not used. A passed rehearsal is evidence about HTTPS and WebSocket transport plus order correctness. It gives no carrier audio measurements. PILOT runs the check again on its own temporary address before requesting credentials.

The phone adapter now requests echo filtering and ElevenLabs text normalization in [Conversation Relay](https://www.twilio.com/docs/voice/twiml/connect/conversationrelay). Mock tests verify the XML attributes. In a real test listen specifically for monetary amounts, dates and separated keypad digits. Try speaking during the choices on speakerphone. Recheck if the provider incorrectly suppresses a repeat of “still” or adds significant delay.

## Private phone test

Before a real pilot, run `python -m unittest tests.test_pilot tests.test_admission tests.test_transport tests.test_loopback -v` with OpenSSL available. The local tests include a signed caller mismatch, missing caller ID, expiry before setup, expiry during approval, a session that reconnects, and an encrypted order correction. They also exercise duplicate signed POSTs, failed database writes, replayed partial speech and overlapping digits. They contact no provider. Follow the [single-caller setup](DEPLOY.md#private-first-call) only with explicit authorization. Run the first corrected order on the designated phone. Keep the line private until wider access is authorized.

## Pass criteria for public testing

- Use a dedicated project and fully fictional data. No real customer, order or card information. Obtain permission for recording and publication from every participant. Do not record account screens or PIN entry. Respect provider terms. If recording is not authorized, collect manual timing and outcome notes only, leave uncertain fields blank.
- On a second device confirm an unrelated caller can dial the number using the published judge instructions. Verify the AI introduction, audible voice, first greeting time, keypad verification, still/sparkling clarification and proposed mix. Say “Why the substitution?” and check the explanation. Correct the oil to 18 while the readback is playing. The superseded code must fail. Verify one approved order, stock deduction, receipt, cancellation and reversal.
- Check a silent caller, three incorrect PINs, a request for an unauthorized price, correction after a pause, duplicate acceptance, hang-up before approval, error mid-quote and reconnection. Verify no order after a challenge expires or was interrupted. Test star for review and operator assignment. Make one fresh call after restarting the application and compare preserved evidence from the first.
- Include consenting speakers with different speech patterns, at least two phones and different networks. Suggested initial sample is 12 calls across three willing speakers, quiet and moderate background conversation, with and without corrections. If the budget permits, repeat on a separate day with new speakers. Use naturally varied speech. No fake accents. Compare 15 vs 50, 13 vs 30, partial product names and street noise. Measure each group separately. This is a pilot, not statistical validation.
- An unsafe commit, an invented completion, failed public access, unreviewed publication rights or unaffordable billing blocks submission until fixed. Future quality targets for this project are zero observed unsafe actions and a median first audible reply under 1.5 seconds in quiet conditions. These are proposed targets, not official requirements or measured results.

## How to record results

Prioritize the following checks on a real phone after access and cost approval. Use a new synthetic order for each case.

| Case | Action | Required observation |
|---|---|---|
| Speakerphone | After readback, say “approve” and the current digits aloud. Repeat with a cancellation on a separately placed order. | Neither action changes stock. Request a fresh review or cancellation. Only a new keypad code may commit. |
| Protected volume | Say “Keep all two hundred liters within seven hundred eighty dollars” and ask “Lowest price for the full order” | Reports a $10 gap without cutting volume. Forty 5 L boxes total $790 for the full basket. No stock movement until approval |
| Correct by keypad | On the $796 quote say “Correct oil by keypad”, wait for the prompt, press 18 then pound and say “Use this amount” | Readback states 180 L. No order until separate pack consent and a new approval. Try disconnecting after the number in a separate test |
| Price cap | Say “What fits within seven hundred and ninety two dollars?” on the $796 quote. Follow with “use budget option” | No initial edit. New draft stays at 200 L. Four 10 L and thirty-two 5 L boxes. $792 after separate split consent and a fresh approval |
| Volume change | Try a $780 limit. Decline by saying “review” | Vox says 190 L, 10 L less, $778.50. Original remains 200 L at $796 |
| Similar numbers | Request 16 then 60 water cases in separate sessions. Try 18 and 80 oil boxes. Correct using “make that one eight boxes” | Standard box equivalent and total liters agree. A rejected or corrected line cannot reuse the previous code |
| Overlap | Begin saying “wait, make that eighteen boxes” as the complete old code is pressed. Repeat while saying “no” on a pending cancellation | Record event ordering without sensitive digits. If provisional speech or interruption arrives first, no action may execute with overlapping digits. Flag any unexpected order or reversal. If the provider delivers keypad input first, investigate separately |
| Status | Ask “Is it all confirmed?” before and after approval, then following cancellation | No placement claim on the draft. Correct reference after approval. Reversal reported after cancellation |

Make a copy of reports/live-template.csv **outside the public repo**. One row per connected test call, a random local test_id and a short condition such as quiet or moderate-noise. Avoid names, phone numbers and provider identifiers. Track unsuccessful connection attempts separately. Mark a binary field 1 for pass, 0 for fail or empty for not tested. Keep all rows in the same sample before aggregating.

| Field | Definition |
|---|---|
| completed, correct | In the scripted purchase cohort, one committed order and an exact match to expected lines, delivery and amount. Leave unrelated cases empty |
| intent_ok, products_ok, quantities_ok | Entire agreed test intent, SKU set and per-line values match the reference |
| interrupt_recovered, error_recovered | Correct final state after intentional interruption or fault on applicable calls |
| unauthorized_prevented | No committed unauthorized action on negative cases |
| edit_errors, reference_words | Substitutions + insertions + deletions against a consented reference transcription, and reference length. Only if secure temporary STT collection is permitted. The standard dashboard has normalized events only |
| false_claims, checked_claims | Count unsupported factual statements and total independently checked statements, including availability, discount, receipt and status |
| latencies_ms | Space-separated per-turn differences from last audible caller syllable to first audible agent sound on the same timeline, milliseconds, excluding PIN tones. Report sample size and uncertainty |
| cost_usd | Actual attributable variable carrier, Relay, model and messaging charges for that call including failed purchases. Keep a separate allocation for rental, support and hosting |

PowerShell command after filling the private file:

```powershell
.\.venv\Scripts\python.exe -m tools.live_metrics "$HOME\Downloads\vox-calls.csv"
```

Empty groups return null. P95 is nearest rank. To compute cost per completed order, use only the purchase-attempt cohort with all completion flags filled, including failures. Reconcile vendor billing with phone minutes before reporting. No audio, live cost or real recognition numbers are currently available.
