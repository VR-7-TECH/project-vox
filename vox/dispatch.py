"""One-shot, opt-in delivery to a fixed sandbox endpoint or mailbox. Never called by server."""

import argparse
import json
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from urllib.parse import urlsplit

import httpx

from .catalog import money, summary
from .store import Store, record


def message(event, sender, recipient):
    body = json.loads(event["body"])
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = f"Vox sandbox | {event['order_id']} {event['topic']}"
    msg["Message-ID"] = f"<{event['id']}@vox.invalid>"
    lines = [
        f"{x['n']} x {x['name']} ({x['pack']}) = {money(x['subtotal'])}" for x in body["lines"]
    ]
    msg.set_content(
        "\n".join(
            [
                msg["Subject"],
                "Synthetic transaction. No shipment or payment.",
                summary(body),
                *lines,
            ]
        )
    )
    return msg


def payload(event, channel):
    p = json.loads(event["body"])
    basic = {
        "event": event["id"],
        "order": event["order_id"],
        "status": event["topic"],
        "sandbox": True,
        "customer": p["account"],
        "currency": "USD",
        "total_cents": p["total"],
    }
    if channel == "erp":
        basic.update(items=p["lines"], address=p["address"], date=p["date"], window=p["window"])
    return basic


def connector(channel):
    # Never use destinations, headers or credentials from the call transcript.
    if channel == "mail":
        host = os.environ["VOX_SMTP_HOST"]
        sender = os.environ["VOX_SENDER"]
        to = os.environ["VOX_SANDBOX_RECIPIENT"]
        user = os.environ["VOX_SMTP_USER"]
        password = os.environ["VOX_SMTP_PASSWORD"]

        def deliver(event):
            with smtplib.SMTP_SSL(
                host, 465, timeout=8, context=ssl.create_default_context()
            ) as smtp:
                smtp.login(user, password)
                if smtp.send_message(message(event, sender, to)):
                    raise RuntimeError("Recipient rejected")

        return deliver
    url = os.environ[f"VOX_{channel.upper()}_URL"]
    token = os.environ[f"VOX_{channel.upper()}_TOKEN"]
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username
        or u.password
        or u.fragment
        or u.query
        or not token
    ):
        raise ValueError("Use a fixed, authorized HTTPS sandbox URL and token")

    def deliver(event):
        res = httpx.post(
            url,
            json=payload(event, channel),
            headers={"Authorization": "Bearer " + token, "Idempotency-Key": event["id"]},
            timeout=8,
            follow_redirects=False,
            trust_env=False,
        )
        res.raise_for_status()

    return deliver


def dispatch(store, channel, deliver):
    """Stop at the first uncertain delivery. Never auto-redeliver an uncertain email."""
    if channel not in {"mail", "erp", "crm"}:
        raise ValueError("Unknown channel")
    count = 0
    while True:
        with store.db() as db:
            row = db.execute(
                """SELECT b.*,o.call,d.state FROM outbox b
              JOIN orders o ON o.id=b.order_id
              LEFT JOIN deliveries d ON d.event=b.id AND d.channel=?
              WHERE d.state IS NULL OR d.state!='accepted' ORDER BY b.rowid LIMIT 1""",
                (channel,),
            ).fetchone()
            if not row:
                return count
            if row["state"] in ("sending", "uncertain"):
                raise RuntimeError("Reconcile delivery with the receiving system before retrying")
            db.execute(
                "INSERT OR REPLACE INTO deliveries VALUES(?,?,'sending')", (row["id"], channel)
            )
        try:
            deliver(dict(row))
        except Exception:
            state = "uncertain" if channel == "mail" else "retry"
        else:
            state = "accepted"
        with store.db() as db:
            db.execute(
                "UPDATE deliveries SET state=? WHERE event=? AND channel=?",
                (state, row["id"], channel),
            )
            record(db, row["call"], time.time(), "dispatch", f"{row['id']} · {channel} · {state}")
        if state != "accepted":
            raise RuntimeError("Delivery unconfirmed. Check the receiver and the audit trail.")
        count += 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel", choices=["erp", "crm", "mail"])
    parser.add_argument(
        "--send-approved",
        action="store_true",
        help="Send ALL pending synthetic events for this channel",
    )
    args = parser.parse_args()
    if not args.send_approved:
        parser.error("No delivery attempted. Separate approval required.")
    result = dispatch(
        Store(os.getenv("VOX_DB", "runtime/desk.db")), args.channel, connector(args.channel)
    )
    print(result, "events accepted by the sandbox receiver")
