# System architecture and responsibilities

[Open the architecture diagram](voice-architecture.svg)

## Voice path

```mermaid
flowchart TD
  P["Buyer on telephone"] --> T["Twilio Programmable Voice"]
  T --> H["Signed POST /voice"]
  H --> R["Conversation Relay · speech and turns"]
  R <-->|"Signed WSS /relay"| S["FastAPI · session binding"]
  S --> N["Intent model and slot parser"]
  B["Local rehearsal · review and send"] --> N
  M["Optional microphone · local decoder"] --> B
  N --> W["Order state machine"]
  W --> C["Catalog and packing rules"]
  C --> D["SQLite transaction"]
  D --> O["Receipt and audit record"]
  O --> A["Operator dashboard"]
  O -.-> E["Optional authorized connectors"]
  W --> S
```

The inbound webhook returns connection instructions and a short-lived opaque capability for that call. Relay handles speech recognition, synthesis and interruption. The adapter rejects keypad digits during unfinished speech, buffers other digits in memory and sends one final text token per reply. It inherits the speech-only interruption setting from TwiML. Telephone speech can revise a draft, request cancellation or accept a pack mix. Only a complete keypad event can authorize the final stock change. It processes events in order. Interrupts invalidate approval. The submitted architecture should label the phone and integration paths according to their actual live-test status.

## Decision path

```mermaid
flowchart TD
  F["Identify products and units"] --> V["Verify synthetic buyer by keypad"]
  V --> A{"Ambiguous item?"}
  A -->|Yes| W["Ask still or sparkling"]
  W --> Q["Read stock and contract prices"]
  A -->|No| Q
  Q --> P{"Exact affordable mix?"}
  P -->|No| H["Change request or staff review"]
  P -->|Yes| U["Confirm any split and delivery"]
  U --> R["Read total and issue unique approval"]
  R -->|Correction or interruption| F
  R -->|Explicit approval| C{"Terms still match?"}
  C -->|No| Q
  C -->|Yes| D["Commit order, stock, receipt and audit"]
  D --> X["Optional separately approved cancellation"]
```

## Why this stack

- [Conversation Relay](https://www.twilio.com/docs/voice/twiml/connect/conversationrelay) plus Programmable Voice is the qualified path. [Agent Connect, Media Streams and SIP](https://twilio.devpost.com/resources) also qualify. An existing cross-channel agent could favor Agent Connect. Media Streams or SIP suit a direct audio model. [OpenAI Realtime](https://developers.openai.com/api/docs/guides/realtime) is a candidate if a funded experiment justifies extra model and audio costs. No paid model is needed in this build. Messaging can follow consent, sender and delivery checks. No SMS is sent.
- Python 3.12, FastAPI, Uvicorn and WebSockets share an event protocol and use the official Twilio SDK for signature checks. SQLite uses write-ahead logging and a short immediate transaction per event. One worker and one persistent volume. PostgreSQL, cross-node leases and a durable queue become useful with concurrent organizations or replicas. Never run multiple independent writable disk copies.
- Browser JavaScript and semantic HTML require no Node install on the buyer's laptop. React and TypeScript would become more useful with multiple roles, a design system or a larger operator team. Docker is optional on a host. A private Git repository precedes any approved public release.
- A local TF-IDF classifier fits synthetic utterances at startup, weights word, adjacent-word, character and domain features and votes across four neighboring examples. Low similarity falls back to clarification. It routes stock, address, status, explanation, help, review and escalation. A grammar resolves number words, numeric forms, pack units, context and corrections. Explicit phrases and keypad events alone approve. A score is similarity and is never a probability. No generated text supplies financial facts.
- A known limitation is that short or compound utterances can be misunderstood. A clear new total replaces the relevant line. Adding to an existing line requires restating its new total. A quantity question calculates a separate preview and retires approval. Only an explicit edit changes the draft. Unknown items and unsafe quantities should be restated, and a fresh readback gates changes. English only. Language expansion needs translated tests, currency formatting, authentic voices and operator support.

## Contract, fulfillment and storage

The synthetic buyer has one prior dock in the accounts table. Still water is 24 × 500 mL per case at $6.50, or $6 at 50+ cases. Sparkling is 24 × 330 mL at $8.60. Cooking oil means canola, 10 L at $18, with a 5 L pack at $8.75. Long grain rice uses 25 kg bags at $35. This is a closed catalog. In the demo, pricing is all-inclusive and there is no payment collection, sales-tax logic, route optimization or shipment. Delivery is the next Central calendar day, 8–10 am, to the previous dock. No holiday or location exceptions. The order cap is $3,000.

The solver keeps as many standard boxes as stock allows and replaces each missing one with two half packs. It requires equal liters, the same oil, enough units, a non-increasing price and affirmative consent before issuing an approval. It does not optimize for cheapest price across different products. For 20 boxes, 12 × $18 + 16 × $8.75 = $356. Add $300 water and $140 rice for $796. Changing to 18 needs 12 small boxes and yields $761.

Each call has one row and at most one order. The quote includes line quantities, SKU, unit prices, savings, date, window and address. The write transaction recomputes it and debits stock with a nonnegative condition. Outbox, audit and state are persisted before the caller receives a success response. A second approval cannot create another order on the same call. Cancellation restores inventory once and enqueues a distinct event. A new call is a separate sandbox. A real deployment needs purchase-order identifiers and cross-call duplicate detection.

## Code map

| Layer | Files | Responsibility |
|---|---|---|
| Entry | run.py, vox/config.py | Loopback default, public mode checks |
| Telephone | vox/relay.py | Signed webhook, signed socket, keypad, turns and reconnect |
| Language | vox/language.py | Classifier, unit grammar, correction and approval syntax |
| Rules | vox/catalog.py, vox/engine.py | Allocation, amounts, state changes, snapshots |
| Persistence | vox/store.py | Inventory, previous order reference, session state, receipt, audit and tickets |
| Operations | vox/server.py, vox/static | Protected API, five views, 2.3-second polling |
| External boundary | vox/dispatch.py | Optional email or generic ERP/CRM event push |
| Evidence | tests, tools, reports | Unit and integration fixtures, browser, evaluation, cost and call measures |

## Practice and judge access

A request for stock or price on specified quantities checks those items alone. A “what if” inquiry substitutes quantities in a copy of the current draft. Both paths require verification, consult the current stock, enforce the same pack and price rules, and leave inventory, receipts and orders untouched. A pending question retains only normalized slots. Changing stock invalidates comparison against a stale base. The preview expires on the next turn. The buyer must request a real edit or review and use a new approval.

The server offers a public calculator at `/demo`. It accesses only a synthetic catalog through `vox/demo.py`, accepts bounded inputs and has a separate rate limit. The offline export is generated from all 40 × 13 supported combinations. Neither calculator has a database handle. Keep the admin desk private.

Optional microphone practice uses a [browser audio worklet](https://developer.mozilla.org/en-US/docs/Web/API/AudioWorklet) and explicit [microphone permission](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia). The local route takes raw mono signed 16-bit samples at 16 kHz. A fixed English speech grammar yields an editable draft. Users explicitly send corrected text through the same state machine as typed turns. No local audio model is installed in the service container. The Python package and bundled data remain under their original licenses. Review the [upstream distribution](https://pypi.org/project/pocketsphinx/5.0.4/) and notices before any redistribution. No third-party model weights are copied into the source archive.

## Spending limit and spoken corrections

A price inquiry creates a read-only proposal. Water, rice, address and date stay fixed. The solver works in cents and pairs of 5 L boxes. It considers requested oil volume down to 10 L and, for each volume, uses the largest feasible number of standard boxes. When the 10 L box costs more than two 5 L boxes, the available budget divided by this premium bounds the large-box count. The solver rejects any mix above its equivalent standard price. "Under" excludes the exact limit by one cent. Accepted inputs are whole dollars from 1 to 999 in this demo.

```mermaid
flowchart TD
    A[Verified draft] --> B[Compare a limit]
    B --> C{Feasible mix}
    C -->|No| A
    C -->|Yes| D[State price and any volume loss]
    D -->|Review or interrupt| A
    D -->|Use budget option| E{Still valid}
    E -->|Changed or expired| A
    E -->|Yes| F[Update draft and retain cap]
    F --> G[Confirm any swap and delivery]
    G --> H[Read back and issue fresh code]
    H -->|Correction or inquiry| A
    H -->|Matching code| I{Terms still match}
    I -->|No| A
    I -->|Yes| J[Commit order and inventory together]
```

The server binds a proposed mix to the next explicit choice, valid for at most 120 seconds. It recomputes the terms on selection and again on approval. Removing a price limit preserves selected quantities. The preview in the private companion is computed from tab-local fixtures and never writes to the server.

Phone transcripts support a two-digit case or box edit for a line already in the cart. The approval readback spells easily confused requested counts separately. Pin entry and authorization use distinct state transitions. Neither the browser dialog nor the desktop acoustic check is part of the telephone path.

## Full-volume constraint and correction

The minimum uses the difference between one large box and a pair of small boxes of the same oil. If the pair saves money, take as many pairs as stock and the original volume allow. Otherwise prefer large boxes. Re-run all price, contract, inventory and order-limit checks. Never propose fewer liters when the caller makes volume mandatory. Hold any option for at most 120 seconds and the next explicit selection. A separate question about what fits a lower budget may offer less oil and must state the reduction.

The caller can name a product already on the verified draft to open quantity entry. Pound ends that field. Vox reads the candidate back and requires the next turn to opt in. An interruption, disconnect, failed validation or timeout retires the pending amount. Selection triggers the normal correction path. A later order needs its own approval.
