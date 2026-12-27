"""State machine shared by the test bench and Conversation Relay."""

import hmac
import json
import secrets
import statistics
import time

from .catalog import (
    ACCOUNT,
    SupplyError,
    explain,
    fit_budget,
    full_volume_floor,
    money,
    plan,
    split_key,
    summary,
    tomorrow,
)
from .language import Frame, parse
from .store import encode, inventory, record, seed, store_event

HELLO = "Hi, I'm Vox, an AI demo for Harbor Kitchen. Use fictional orders only. What do you need for tomorrow?"
PIN = "Please key in your four digit demo PIN. Don't say it aloud."
HELP = "Try fifty cases of still water, twenty boxes of cooking oil or a hundred kilos of rice. You can ask for stock, change a quantity or say representative."
FINAL = {"Closed", "Cancelled", "Locked", "Expired", "Resolved"}
ACTIVE = 600
QUOTE_TTL = 120


def initial():
    return dict(
        phase="Collect",
        preview=None,
        pending_check=None,
        budget_offer=None,
        limit=None,
        auth=False,
        failed=0,
        cart={},
        water="",
        delivery=False,
        split=[],
        plan=None,
        revision=0,
        code="",
        used=[],
        deadline=0,
        order="",
        wrong=0,
        turns=0,
        issues=0,
        changed="",
        interrupts=0,
    )


def public(s):
    # Challenge is part of a synthetic readback. No PIN or partial keypad sequence is persisted.
    return {
        k: v
        for k, v in s.items()
        if k
        not in ("used", "failed", "deadline", "wrong", "split", "pending_check", "budget_offer")
    }


def transcript(f):
    if f.kind == "keypad":
        return "Keypad correction for " + f.lines[0][0]
    if f.kind == "quantity_key":
        return "Quantity entered by keypad"
    if f.kind == "preserve":
        return "Keep full volume within " + money(f.limit)
    if f.line_lost:
        return "Check order after lost connection"
    if f.kind in ("order", "context", "compare", "estimate", "correction"):
        units = {"water": "cases", "oil": "boxes", "rice": "kg"}
        text = ", ".join(f"{v} {units[k]} {k}" for k, v in f.lines)
        if f.water:
            text += " · " + ("still" if f.water == "ST" else "sparkling")
        prefix = {
            "estimate": "Price and stock check · ",
            "compare": "Compare draft · ",
            "correction": "Correction requested · ",
        }.get(f.kind, "")
        return prefix + text + (" · tomorrow morning, previous address" if f.delivery else "")
    if f.kind == "drop":
        return "Remove " + f.lines[0][0]
    if f.kind == "budget":
        return "Check oil options within " + money(f.limit)
    if f.kind == "water":
        return "Still water" if f.water == "ST" else "Sparkling water"
    return {
        "pin": "Keypad · hidden",
        "approve": "Approval attempt · digits hidden",
        "spoken_approval": "Phone approval withheld · keypad required",
        "yes": "Yes",
        "interrupt": "Speech interrupted",
        "unknown": "Unclear input · withheld",
        "blocked": "Restricted request · withheld",
        "clarify": "Unresolved item · withheld",
        "quantity": "Unsupported quantity",
        "cancel": "Request cancellation",
        "pause": "Hold",
        "reject_split": "Declined alternative packs",
        "swap_consent": "Requested alternative packs",
        "dock_consent": "Requested previous address",
        "staff": "Request staff review",
        "use_budget": "Use budget option",
        "clear_budget": "Remove draft spending limit",
    }.get(f.kind, f.kind.title())


def invalidate(s):
    s["code"] = ""
    s["deadline"] = 0


def challenge(s, now, phase, source):
    options = [str(i) for i in range(11, 100) if str(i) not in s["used"]]
    if not options:
        s["phase"] = "Locked"
        return "Session limit reached."
    code = secrets.choice(options)
    s.update(phase=phase, code=code, deadline=now + QUOTE_TTL, revision=s["revision"] + 1, wrong=0)
    s["used"].append(code)
    if source == "Twilio":
        return f"To approve, press {code[0]} then {code[1]} on your keypad."
    return f"To approve, press {code[0]} then {code[1]}, or say approve {code[0]} {code[1]}."


def quote(db, row, s, now):
    dock = db.execute("SELECT last_dock FROM accounts WHERE name=?", (ACCOUNT,)).fetchone()[0]
    p = plan(s["cart"], s["water"], inventory(db, row["scope"]), tomorrow(now), s.get("limit"))
    p["address"] = dock
    return p


def preview(db, row, s, now, request):
    """Answer a hypothetical from a snapshot. No reservation, approval or changes to the draft."""
    invalidate(s)
    s["phase"] = "Paused" if s["cart"] else "Collect"
    compare = request["kind"] == "compare"
    if compare and not s["cart"]:
        return "There's no draft to compare. Ask for a price, or tell me what you'd like to order."
    cart = s["cart"].copy() if compare else {}
    cart.update(request["items"])
    water = request["water"] or (s["water"] if compare else "")
    if "water" in cart and not water:
        return (
            "Please repeat the question with still or sparkling water. I kept your draft unchanged."
        )
    day = tomorrow(now)
    stock = inventory(db, row["scope"])
    try:
        p = plan(cart, water, stock, day, s.get("limit") if compare else None)
    except SupplyError as error:
        return str(error) + " Your draft is unchanged."
    delta = None
    baseline = ""
    if compare and s["plan"]:
        try:
            base = quote(db, row, s, now)
        except SupplyError:
            base = None
        if base != s["plan"]:
            baseline = " Stock or terms changed. Say review to refresh the original."
        else:
            delta = p["total"] - base["total"]
            baseline = (
                " Same total as your draft."
                if not delta
                else (
                    f" That's {money(abs(delta))} {'less' if delta < 0 else 'more'} than your draft."
                )
            )
    s["preview"] = dict(
        kind=request["kind"],
        total=p["total"],
        delta=delta,
        lines=p["lines"],
        liters=p["liters"],
        small=p["small"],
        big=p["big"],
    )
    label = "The revised basket would be" if compare else "Those items alone would cost"
    volume = ""
    if p["liters"]:
        volume = f" {p['liters']} liters of oil"
        if p["small"]:
            volume += f" would need {p['big']} ten-liter and {p['small']} five-liter boxes"
        volume += "."
    next_step = "Tell me what to order."
    if s["cart"]:
        next_step = "Say review or give a new total quantity."
    if s["revision"]:
        next_step = "Old code retired. " + next_step
    return f"{label} {money(p['total'])}.{baseline}{volume} Draft unchanged. {next_step}"


def budget_quote(db, row, s, now, limit):
    if not s["cart"].get("oil"):
        raise SupplyError("Add oil first. This comparison only changes oil packs.")
    if "water" in s["cart"] and not s["water"]:
        raise SupplyError("Choose still or sparkling water before comparing a budget.")
    if s.get("limit") and limit > s["limit"]:
        raise SupplyError("A lower spending limit is active. Say clear budget to remove it first.")
    result = fit_budget(s["cart"], s["water"], inventory(db, row["scope"]), tomorrow(now), limit)
    result["address"] = db.execute(
        "SELECT last_dock FROM accounts WHERE name=?", (ACCOUNT,)
    ).fetchone()[0]
    return result


def budget_turn(db, row, s, now, f, offer):
    invalidate(s)
    if not s["auth"]:
        s["phase"] = "Verify"
        return PIN
    s["phase"] = "Paused"
    if f.kind in {"preserve", "minimum"}:
        liters = s["cart"].get("oil", 0) * 10
        if f.liters and f.liters != liters:
            return f"I have {liters} liters of oil in the draft. Say review before changing it."
        try:
            floor = full_volume_floor(
                s["cart"], s["water"], inventory(db, row["scope"]), tomorrow(now)
            )
        except SupplyError as exc:
            return str(exc) + " Draft unchanged."
        ceiling = f.limit or floor["total"]
        if s.get("limit"):
            ceiling = min(ceiling, s["limit"])
        if floor["total"] > ceiling:
            gap = floor["total"] - ceiling
            return (
                f"Keeping all {liters} liters costs at least {money(floor['total'])} for the order. "
                f"That's {money(gap)} over the limit. I kept every quantity. "
                "Say review or give a different budget."
            )
        # The optimizer below prefers fewest changes. Prove exact volume again
        # before offering a result, including when stock or the ceiling changes.
        f = Frame(f.kind, limit=ceiling, liters=liters)
    if f.kind == "clear_budget":
        if s.get("limit") is None:
            return "There is no active budget. Say review."
        s.update(limit=None, split=[], changed="Budget removed")
        return "Budget removed. " + advance(db, row, s, now)
    applying = f.kind == "use_budget"
    if applying and (not offer or not 0 < offer["expires"] - now <= QUOTE_TTL):
        return "No current budget option. Say your budget again. Draft unchanged."
    limit = offer["plan"]["limit"] if applying else f.limit
    try:
        p = budget_quote(db, row, s, now, limit)
    except SupplyError as e:
        return str(e) + " Draft unchanged."
    if f.kind in {"preserve", "minimum"} and p["liters"] != f.liters:
        return "I can't keep the full volume. Draft unchanged. Say review."
    if applying:
        if offer["plan"] != p:
            return "Stock or terms changed. Draft unchanged. Ask for the budget option again."
        before = s["cart"]["oil"] * 10
        s["cart"]["oil"] = p["liters"] // 10
        s.update(
            split=[], limit=limit, changed=f"Oil {before} → {p['liters']} L · limit {money(limit)}"
        )
        return "Draft updated. " + advance(db, row, s, now)
    # Only an explicit next-turn selection may apply this proposal.
    s["budget_offer"] = {"plan": p, "expires": now + QUOTE_TTL}
    s["preview"] = {**p, "kind": "budget", "delta": None}
    lost = s["cart"]["oil"] * 10 - p["liters"]
    change = f"{lost} liters less oil" if lost else "the same oil volume"
    if f.kind in {"minimum", "preserve"}:
        packs = " and ".join(
            f"{p[key]} {size}-liter" for key, size in (("big", "ten"), ("small", "five")) if p[key]
        )
        lead = "Lowest total" if f.kind == "minimum" else "Full order"
        return (
            f"{lead} {money(p['total'])}. All {p['liters']} liters with {packs} boxes. "
            "Draft unchanged. Say use budget option or review."
        )
    return (
        f"For {money(p['total'])}, I can supply {p['liters']} liters, {change}, "
        f"with {p['big']} ten-liter and {p['small']} five-liter boxes. Other items stay the same. "
        "Draft unchanged. Say use budget option or review."
    )


def advance(db, row, s, now):
    invalidate(s)
    s["plan"] = None
    if not s["auth"]:
        s["phase"] = "Verify"
        return PIN
    if not s["cart"]:
        s["phase"] = "Collect"
        return "Verified. What should I put on your order?"
    if "water" in s["cart"] and not s["water"]:
        s["phase"] = "Water"
        return "We carry still and sparkling water. Which one would you like?"
    try:
        s["plan"] = p = quote(db, row, s, now)
    except SupplyError as e:
        s["phase"] = "Shortage"
        s["issues"] += 1
        return str(e)
    if p["small"] and s["split"] != split_key(p):
        s["phase"] = "Substitute"
        s["issues"] += 1
        return explain(p) + " Can I use this split?"
    if not s["delivery"]:
        s["phase"] = "Delivery"
        return f"Tomorrow, eight to ten in the morning, at {p['address']}, like last time. Does that work?"
    cap = f" Limit {money(p['limit'])}." if "limit" in p else ""
    return summary(p, spoken=True) + cap + " " + challenge(s, now, "Approve", row["source"])


def complete(db, row, s, now, code):
    """Runs under the same BEGIN IMMEDIATE as the state read and inventory recheck."""
    if not s["auth"] or not s["code"] or s["phase"] not in ("Approve", "Cancel approval"):
        return "No active approval. Say review to hear the latest details."
    cancelling = s["phase"] == "Cancel approval"
    if now >= s["deadline"]:
        invalidate(s)
        if cancelling:
            s["phase"] = "Placed"
            return "Cancellation expired. Your order is still placed."
        return "That approval expired. " + advance(db, row, s, now)
    if not hmac.compare_digest(code, s["code"]):
        s["wrong"] += 1
        if s["wrong"] >= 3:
            invalidate(s)
            s["phase"] = "Placed" if s["order"] else "Paused"
        return "That code doesn't match. Nothing changed. Say review."
    invalidate(s)
    if cancelling:
        updated = db.execute(
            "UPDATE orders SET status='Cancelled' WHERE id=? AND call=? AND status='Placed'",
            (s["order"], row["id"]),
        ).rowcount
        if updated != 1:
            raise RuntimeError("Order transition conflict")
        for x in s["plan"]["lines"]:
            db.execute(
                "UPDATE stock SET qty=qty+? WHERE scope=? AND sku=?",
                (x["n"], row["scope"], x["sku"]),
            )
        s["phase"] = "Cancelled"
        store_event(db, s["order"], "cancelled", s["plan"])
        return f"Order {s['order']} cancelled. Inventory restored. Cancellation saved in the demo inbox."
    try:
        fresh = quote(db, row, s, now)
    except SupplyError:
        fresh = None
    if (
        not fresh
        or fresh != s["plan"]
        or not s["delivery"]
        or (fresh["small"] and s["split"] != split_key(fresh))
    ):
        s["split"] = []
        return "Stock or terms changed. I didn't place it. " + advance(db, row, s, now)
    for x in fresh["lines"]:
        n = x["n"]
        changed = db.execute(
            "UPDATE stock SET qty=qty-? WHERE scope=? AND sku=? AND qty>=?",
            (n, row["scope"], x["sku"], n),
        ).rowcount
        if changed != 1:
            raise RuntimeError("Stock conflict")
    oid = "VX-" + secrets.token_hex(4).upper()
    db.execute(
        "INSERT INTO orders VALUES(?,?,?,?,?)", (oid, row["id"], now, encode(fresh), "Placed")
    )
    store_event(db, oid, "placed", fresh)
    s.update(order=oid, phase="Placed")
    return f"Demo order {oid} placed for {money(fresh['total'])}. Receipt saved in your demo inbox. You can ask for status or cancel on this call."


def decide(db, row, s, f, now, pin):
    k = f.kind
    phase = s["phase"]
    if phase in FINAL:
        return (
            "Order cancelled. Inventory restored."
            if phase == "Cancelled"
            else "That session is closed."
        )
    if now - row["started"] >= ACTIVE or s["turns"] > 90:
        invalidate(s)
        s["phase"] = "Expired"
        return "This session expired. No further changes."
    if phase in ("Review queue", "Assigned"):
        return "This case is with the review queue. Ordering is paused."
    # Only a verified PIN may resume a pending inquiry. Store normalized slots only.
    if k != "pin":
        s["pending_check"] = None
    offer = s.pop("budget_offer", None)
    keyed = s.pop("keypad", None)
    candidate = s.pop("pending_amount", None)
    s["preview"] = None
    if k in {"quantity_key", "keypad", "use_amount"} and not s["order"]:
        invalidate(s)
        if not s["auth"]:
            s["phase"] = "Verify"
            return PIN
        s["phase"] = phase = "Paused"
        if k == "keypad":
            item = f.lines[0][0]
            if not s["cart"].get(item):
                return "That item isn't on this order. Say review."
            s["keypad"] = {"item": item, "until": now + 30}
            unit = {
                "oil": "ten-liter oil boxes",
                "rice": "kilos of rice",
                "water": "cases of water",
            }[item]
            return f"For {unit}, enter the new quantity followed by pound. Say review to exit."
        if k == "quantity_key":
            if not keyed or not 0 < keyed["until"] - now <= 30:
                return "No active quantity request. Draft unchanged. Say review."
            item = keyed["item"]
            n = (
                int(f.digits)
                if f.digits.isascii()
                and f.digits.isdigit()
                and 1 <= len(f.digits) <= 3
                and not f.digits.startswith("0")
                else 0
            )
            if not 1 <= n <= 500 or item == "rice" and n % 25:
                return "I couldn't use that quantity. Draft unchanged. Ask for the keypad again."
            label = {
                "oil": f"oil boxes, {n * 10} liters",
                "water": "water cases",
                "rice": "kilos of rice",
            }[item]
            s["pending_amount"] = {"item": item, "qty": n, "until": now + 30}
            return f"I heard {n} {label}. Say use this amount to edit or review to keep the draft."
        if not candidate or not 0 < candidate["until"] - now <= 30:
            return "No current quantity to apply. Say review."
        f = Frame("correction", lines=((candidate["item"], candidate["qty"]),))
        k = f.kind
    # A side question can arrive even if no separate interrupt packet was sent.
    # Tie approval to an uninterrupted readback, including for a cancellation.
    inquiry = k in {"status", "stock", "delivery", "help", "why"}
    if inquiry and s["code"]:
        invalidate(s)
        s["phase"] = phase = "Placed" if s["order"] else "Paused"
    if k == "staff":
        invalidate(s)
        s["phase"] = "Review queue"
        s["issues"] += 1
        return "I've flagged this for the demo team. No live transfer is available. Ordering is paused."
    if k == "interrupt":
        s["interrupts"] += 1
        if s["code"]:
            invalidate(s)
            s["phase"] = "Placed" if s["order"] else "Paused"
        return ""
    if k == "pin":
        if s["auth"]:
            return "Already verified."
        if not hmac.compare_digest(f.digits, pin):
            s["failed"] += 1
            if s["failed"] >= 3:
                s["phase"] = "Locked"
                return "Verification locked. Start a new call."
            return "That didn't match. " + PIN
        s["auth"] = True
        pending = s.get("pending_check")
        s["pending_check"] = None
        if pending:
            return preview(db, row, s, now, pending)
        return advance(db, row, s, now)
    if k == "blocked":
        invalidate(s)
        if phase in ("Approve", "Cancel approval"):
            s["phase"] = "Placed" if s["order"] else "Paused"
        return "I can't do that. I only use the account catalog and approved prices. Say review or ask for help."
    if k == "spoken_approval":
        if not s["code"]:
            return "No active approval. Say review or ask for order status."
        invalidate(s)
        if s["order"]:
            s["phase"] = "Placed"
            return "The order stays in place. Say cancel again, then use your keypad to confirm."
        s["phase"] = "Paused"
        return "Nothing placed. Say review for a new code, then use your keypad to confirm."
    if k == "approve":
        return complete(db, row, s, now, f.digits)
    if k == "cancel":
        invalidate(s)
        if s["order"]:
            return f"Cancel {s['order']} for {money(s['plan']['total'])}? " + challenge(
                s, now, "Cancel approval", row["source"]
            )
        s.update(phase="Closed", cart={}, plan=None)
        return "Draft discarded. No order placed."
    if k in {"pause", "reject_split"}:
        invalidate(s)
        if s["order"]:
            s["phase"] = "Placed"
            return "The order stays in place."
        s["phase"] = "Paused"
        if k == "reject_split" and s["auth"] and "oil" in s["cart"]:
            s["split"] = []
            return "Split declined. Say a new box count, review the offer, or cancel the draft."
        return "Paused. Change an item, say review, or cancel the draft."
    if k == "help":
        if s["order"]:
            return "Say status to hear the order number, or cancel to request a reversal."
        if not s["auth"] and s["cart"]:
            return PIN
        return {
            "Water": "Say still water or sparkling water.",
            "Substitute": "Say accept the split to keep the same volume, or give a new box count.",
            "Delivery": "Say same address to accept tomorrow morning at your usual dock, or ask for a representative.",
            "Paused": "Say review for your draft, change a quantity, or say representative.",
        }.get(phase, HELP)
    if k == "status":
        if f.line_lost:
            if s["order"]:
                return f"Order {s['order']} is placed on this call. Don't order again."
            return (
                "No order on this call. I can't verify a previous call. "
                "Say representative for a check before ordering again."
            )
        return (
            f"Order {s['order']} is placed."
            if s["order"]
            else "No order has been placed on this call."
        )
    if s["order"]:
        if phase == "Cancel approval" and k == "review":
            return f"Cancel {s['order']}? " + challenge(s, now, "Cancel approval", row["source"])
        if phase == "Cancel approval":
            invalidate(s)
            s["phase"] = "Placed"
        return (
            f"Order {s['order']} already placed. "
            + summary(s["plan"])
            + " To reverse it, say cancel."
        )
    if k in {"budget", "use_budget", "clear_budget", "preserve", "minimum"}:
        return budget_turn(db, row, s, now, f, offer)
    if k in ("estimate", "compare"):
        check = dict(kind=k, items=dict(f.lines), water=f.water)
        if not s["auth"]:
            s.update(phase="Verify", pending_check=check)
            return "I can check that without adding any items. " + PIN
        return preview(db, row, s, now, check)
    if k == "correction":
        invalidate(s)
        item, qty = f.lines[0]
        s["phase"] = "Paused" if s["auth"] else "Verify"
        if not s["auth"]:
            return PIN + " Then repeat the change."
        old = s["cart"].get(item)
        if not old or (f.prior and old != f.prior):
            return (
                "That doesn't match the draft. Nothing changed. Say review to check the quantities."
            )
        if old == qty:
            return "That quantity is already on the draft. Say review."
        if "water" in s["cart"] and not s["water"]:
            s["phase"] = "Water"
            return "Choose still or sparkling water first. Then repeat the change."
        # Check the proposed basket under the same stock lock. Do not orphan a
        # usable draft if a repair fails the price limit or the available stock.
        trial = {**s, "cart": {**s["cart"], item: qty}}
        try:
            quote(db, row, trial, now)
        except SupplyError as error:
            return f"{error} Draft unchanged."
        s["cart"] = trial["cart"]
        s["changed"] = f"{item} {old} → {qty}"
        if item == "oil":
            s["split"] = []
        what = {"oil": "standard oil boxes", "water": "water cases", "rice": "kilos of rice"}[item]
        response = advance(db, row, s, now)
        if item == "oil" and s["phase"] == "Substitute":
            p = s["plan"]
            response = (
                f"For {p['liters']} liters, use {p['big']} ten-liter and {p['small']} five-liter boxes. "
                f"New total {money(p['total'])}. Can I use this split?"
            )
        return f"Changed from {old} to {qty} {what}. " + response
    if k == "context":
        item, qty = f.lines[0]
        if item not in s["cart"] or qty > 500 or (item == "rice" and qty % 25):
            invalidate(s)
            s["phase"] = "Paused" if s["auth"] else "Verify"
            return "Please say the item, amount and unit together."
        k = "order"
    if k == "order":
        if f.additive and any(key in s["cart"] for key, _ in f.lines):
            invalidate(s)
            s["phase"] = "Paused" if s["auth"] else "Verify"
            return "I kept the draft unchanged. Please say the new total quantity, with product and unit."
        old = s["cart"].copy()
        s["cart"].update(dict(f.lines))
        if f.water:
            s["water"] = f.water
        s["delivery"] |= f.delivery
        s["changed"] = ", ".join(
            f"{key} {old[key]} → {n}" for key, n in f.lines if key in old and old[key] != n
        )
        if old.get("oil") != s["cart"].get("oil"):
            s["split"] = []
        return advance(db, row, s, now)
    if k == "drop":
        key = f.lines[0][0]
        s["cart"].pop(key, None)
        if key == "water":
            s["water"] = ""
        if key == "oil":
            s["split"] = []
        return advance(db, row, s, now)
    if not s["auth"]:
        s["phase"] = "Verify"
        if k in {"clarify", "quantity", "unknown"}:
            return "I couldn't match that. " + PIN + " Then repeat your items."
        return PIN
    if k == "stock":
        inv = inventory(db, row["scope"])
        return (
            f"{inv['ST']['qty']} still and {inv['SP']['qty']} sparkling cases, "
            f"{inv['O10']['qty']} ten-liter and {inv['O5']['qty']} five-liter canola boxes, "
            f"and {inv['R25']['qty']} bags of rice at 25 kilos each."
        )
    if k == "delivery":
        dock = db.execute("SELECT last_dock FROM accounts WHERE name=?", (ACCOUNT,)).fetchone()[0]
        return f"Your last delivery went to {dock}. Tomorrow's demo window is eight to ten in the morning Central."
    if k == "why" and s["plan"]:
        return explain(s["plan"]) + (" Can I use this split?" if phase == "Substitute" else "")
    if k == "water" and "water" in s["cart"]:
        s["water"] = f.water
        return advance(db, row, s, now)
    if phase == "Water" and k in {"clarify", "unknown"}:
        return "I kept your quantities. Say still water or sparkling water."
    if k == "review":
        return advance(db, row, s, now)
    if k in {"yes", "swap_consent"} and phase == "Substitute":
        s["split"] = split_key(s["plan"])
        return advance(db, row, s, now)
    if k in {"yes", "dock_consent"} and phase == "Delivery":
        s["delivery"] = True
        return advance(db, row, s, now)
    if k == "yes" and phase == "Approve":
        return "A simple yes can't place this. " + advance(db, row, s, now)
    # An unresolved correction must never leave a previous acceptance code live.
    invalidate(s)
    s["phase"] = "Paused"
    if phase == "Substitute" and k in {"clarify", "unknown"}:
        return "I haven't applied the split. Say review to hear the offer or give a new box count."
    if k == "quantity":
        return "Use 1 to 500 whole units. Rice comes in 25 kilo bags. Please restate the line."
    return "I didn't change the draft. Say a product with quantity and unit, like 18 boxes of oil. Say review or representative for help."


class Desk:
    def __init__(self, store, pin="4826", clock=time.time):
        self.store, self.pin, self.clock = store, pin, clock

    def start(self, source="Bench", cid=None):
        cid = cid or secrets.token_hex(8)
        with self.store.db() as db:
            self.start_in(db, source, cid, self.clock())
        return cid

    @staticmethod
    def start_in(db, source, cid, now):
        """Create the call inside the caller's transaction, including its first audit event."""
        scope = cid if source == "Twilio" else "desk"
        seed(db, scope)
        db.execute(
            "INSERT INTO calls VALUES(?,?,?,?,?,?)",
            (cid, source, scope, now, now, encode(initial())),
        )
        record(db, cid, now, "start", source, HELLO)

    def turn(self, cid, kind, text="", key=None, source="Bench", *, deadline=None):
        start = time.perf_counter()
        if kind == "say":
            f = parse(text)
            # A speech transcript can come from an echo of our own readback.
            # Only the distinct DTMF event path may authorize a phone transaction.
            if source == "Twilio" and f.kind == "approve":
                f = Frame("spoken_approval")
        elif kind in {"pin", "approve", "interrupt", "quantity_key"}:
            f = Frame(kind, digits=text)
        else:
            raise ValueError("Invalid event")
        with self.store.db() as db:
            row = db.execute(
                "SELECT * FROM calls WHERE id=? AND source=?", (cid, source)
            ).fetchone()
            if not row:
                raise KeyError(cid)
            if key:
                prev = db.execute(
                    "SELECT reply FROM requests WHERE call=? AND key=?", (cid, key)
                ).fetchone()
                if prev:
                    return json.loads(prev[0])
            now = self.clock()
            # Recheck after acquiring the SQLite write lock, even if a keypad
            # approval was queued while this call was still in its test window.
            if deadline is not None and now >= deadline:
                raise TimeoutError
            s = json.loads(row["state"])
            s["turns"] += 1
            original = s["phase"]
            old_code = bool(s["code"])
            reply = decide(db, row, s, f, now, self.pin)
            if (
                old_code
                and f.kind in {"status", "stock", "delivery", "help", "why"}
                and not s["code"]
            ):
                if s["phase"] == "Paused" and f.line_lost:
                    reply += " Old code retired."
                elif s["phase"] == "Paused":
                    reply += " Old code retired. Say review for a new one."
                elif s["phase"] == "Placed":
                    reply += " Cancellation paused. Say cancel to restart it."
            db.execute("UPDATE calls SET updated=?,state=? WHERE id=?", (now, encode(s), cid))
            info = transcript(f)
            if original != s["phase"]:
                info += f" · {original} → {s['phase']}"
            record(
                db, cid, now, f.kind, info, reply, round(1000 * (time.perf_counter() - start), 3)
            )
            result = {"id": cid, "reply": reply, "state": public(s)}
            if key and s["turns"] <= 91:
                db.execute("INSERT INTO requests VALUES(?,?,?)", (cid, key, encode(result)))
            return result

    def disconnect(self, cid):
        """Retire authorization immediately, even if the carrier never reconnects."""
        with self.store.db() as db:
            row = db.execute(
                "SELECT state FROM calls WHERE id=? AND source='Twilio'", (cid,)
            ).fetchone()
            if not row:
                return
            s = json.loads(row["state"])
            if any(
                s.get(key)
                for key in ("code", "budget_offer", "pending_check", "keypad", "pending_amount")
            ):
                invalidate(s)
                s.pop("keypad", None)
                s.pop("pending_amount", None)
                s.update(preview=None, budget_offer=None, pending_check=None)
                if s["phase"] in {"Approve", "Cancel approval"}:
                    s["phase"] = "Placed" if s["order"] else "Paused"
                db.execute(
                    "UPDATE calls SET updated=?,state=? WHERE id=?", (self.clock(), encode(s), cid)
                )
            record(db, cid, self.clock(), "disconnect", "Relay link closed")

    def action(self, cid, action):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM calls WHERE id=?", (cid,)).fetchone()
            if not row:
                raise KeyError(cid)
            s = json.loads(row["state"])
            now = self.clock()
            if action == "compete" and row["source"] == "Bench" and s["phase"] == "Approve":
                if not db.execute(
                    "UPDATE stock SET qty=qty-1 WHERE scope='desk' AND sku='O10' AND qty>0"
                ).rowcount:
                    raise ValueError("No 10 L boxes remain")
                record(db, cid, now, "inventory", "Bench operator reserved one 10 L box")
                return
            if action == "assign" and s["phase"] == "Review queue":
                s["phase"] = "Assigned"
            elif action == "resolve" and s["phase"] == "Assigned":
                s["phase"] = "Resolved"
            elif action == "end" and s["phase"] not in FINAL | {"Assigned", "Review queue"}:
                s["phase"] = "Closed"
            else:
                raise ValueError("Action unavailable")
            invalidate(s)
            db.execute("UPDATE calls SET updated=?,state=? WHERE id=?", (now, encode(s), cid))
            record(db, cid, now, action, "Desk · " + s["phase"])

    def snapshot(self, cid=""):
        with self.store.db(False) as db:
            now = self.clock()
            calls = []
            for r in db.execute("SELECT * FROM calls ORDER BY updated DESC,rowid DESC LIMIT 80"):
                s = public(json.loads(r["state"]))
                if (
                    s["phase"] not in FINAL | {"Assigned", "Review queue"}
                    and now - r["started"] >= ACTIVE
                ):
                    s["phase"] = "Expired"
                    s["code"] = ""
                calls.append(dict(id=r["id"], source=r["source"], at=r["started"], state=s))
            chosen = next((x for x in calls if x["id"] == cid), None) or (
                calls[0] if calls else None
            )
            cid = chosen["id"] if chosen else ""
            scope = cid if chosen and chosen["source"] == "Twilio" else "desk"
            events = [
                dict(x)
                for x in db.execute(
                    "SELECT * FROM events WHERE call=? ORDER BY id DESC LIMIT 110", (cid,)
                )
            ][::-1]
            orders = [
                dict(x, body=json.loads(x["body"]))
                for x in db.execute(
                    "SELECT o.*,c.source,b.status AS receipt FROM orders o JOIN calls c ON c.id=o.call JOIN outbox b ON b.order_id=o.id AND b.topic=lower(o.status) ORDER BY created DESC LIMIT 80"
                )
            ]
            metrics = {}
            for src in ("Bench", "Twilio"):
                times = [
                    r[0]
                    for r in db.execute(
                        "SELECT ms FROM events JOIN calls ON calls.id=events.call WHERE source=? AND ms IS NOT NULL ORDER BY ms",
                        (src,),
                    )
                ]
                metrics[src] = dict(
                    turns=len(times),
                    p50=round(statistics.median(times), 3) if times else None,
                    p95=times[(len(times) * 95 - 1) // 100] if times else None,
                )
            return dict(
                calls=calls,
                orders=orders,
                events=events,
                chosen=cid,
                inventory=list(inventory(db, scope).values()),
                customer=dict(db.execute("SELECT * FROM accounts").fetchone()),
                metrics=metrics,
            )
