"""Run a disposable, signed synthetic order through the test listener. No Twilio API calls."""

import asyncio
import json
import secrets
from xml.etree import ElementTree

import httpx
from twilio.request_validator import RequestValidator
from websockets.asyncio.client import connect as WebsocketClient
from websockets.exceptions import WebSocketException

from tools.connection import CheckIssue, classify, client_tls
from vox.store import verify

ORDER = (
    "I need 50 cases of bottled water, 20 boxes of cooking oil and 100 kilograms of rice "
    "delivered tomorrow morning. Use the same delivery address as my previous order."
)


class connect(WebsocketClient):
    """Keep the test signature on the original endpoint."""

    def process_redirect(self, exc):
        return exc


def require(ok):
    if not ok:
        raise ValueError("Synthetic call check failed.")


async def check_order(cfg, desk):
    try:
        await _exercise(cfg, desk)
    except CheckIssue:
        raise
    except (OSError, WebSocketException, httpx.HTTPError) as exc:
        raise CheckIssue(classify(exc, "SOCKET")) from None
    except Exception:
        raise CheckIssue("ORDER") from None


async def _exercise(cfg, desk):
    # cfg is generated solely for this check. No real account, phone data or operator key.
    signer = RequestValidator(cfg.token)
    sid = "CA" + secrets.token_hex(16)
    form = dict(
        AccountSid=cfg.account, CallSid=sid, From=cfg.pilot_from, To=cfg.number, Direction="inbound"
    )

    def signed(path, params):
        return {"X-Twilio-Signature": signer.compute_signature(cfg.origin + path, params)}

    try:
        async with httpx.AsyncClient(
            verify=client_tls(), trust_env=False, timeout=7, follow_redirects=False
        ) as client:
            reply = await client.post(
                cfg.origin + "/voice", data=form, headers=signed("/voice", form)
            )
            require(reply.status_code == 200 and len(reply.content) < 4096)
            node = ElementTree.fromstring(reply.content).find("Connect/ConversationRelay")
            url = cfg.origin.replace("https://", "wss://") + "/relay"
            require(node is not None and node.get("url") == url)
            ticket = node.find("Parameter[@name='ticket']")
            require(ticket is not None and ticket.get("value"))
            setup = {
                "type": "setup",
                "callSid": sid,
                "sessionId": "VX" + secrets.token_hex(16),
                "accountSid": cfg.account,
                "from": cfg.pilot_from,
                "to": cfg.number,
                "direction": "inbound",
                "customParameters": {"ticket": ticket.get("value")},
            }
    except Exception as exc:
        raise CheckIssue(classify(exc, "WEBHOOK")) from None
    async with connect(
        url,
        ssl=client_tls(),
        additional_headers=signed("/relay", {}),
        open_timeout=6,
        close_timeout=2,
        max_size=16384,
        proxy=None,
    ) as ws:
        print("Secure WebSocket connected. Verifying the correction...", flush=True)

        async def hear(phrase):
            message = json.loads(await asyncio.wait_for(ws.recv(), 5))
            require(message.get("type") == "text" and phrase in message["token"])

        async def say(words, expected):
            await ws.send(json.dumps({"type": "prompt", "voicePrompt": words, "last": True}))
            await hear(expected)

        async def press(digits, expected):
            for digit in digits:
                await ws.send(json.dumps({"type": "dtmf", "digit": digit}))
            await hear(expected)

        await ws.send(json.dumps(setup))
        await say(ORDER, "PIN")
        await press(cfg.pin, "sparkling")
        await say("still water", "200 liters")
        await say("I accept the split", "$796.00")
        old = desk.snapshot()["calls"][0]["state"]["code"]
        require(len(old) == 2)
        await ws.send(json.dumps({"type": "interrupt"}))
        await say(
            "Wait, make that eighteen boxes of oil instead, keep everything else the same.",
            "180 liters",
        )
        await say("I accept the split", "$761.00")
        await press(old, "doesn't match")
        state = desk.snapshot()
        code = state["calls"][0]["state"]["code"]
        require(not state["orders"] and code != old and len(code) == 2)
        await press(code, "placed")
        orders = desk.snapshot()["orders"]
        require(
            len(orders) == 1
            and orders[0]["body"]["total"] == 76100
            and orders[0]["body"]["liters"] == 180
            and orders[0]["receipt"] == "local"
        )
        with desk.store.db(False) as db:
            require(verify(db))
