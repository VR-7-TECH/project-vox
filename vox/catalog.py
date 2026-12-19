"""All prices are US cents. The optimizer must preserve product and volume."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

STOCK = [
    ("ST", "Still water", "24 × 500 mL", 650, 900),
    ("SP", "Sparkling water", "24 × 330 mL", 860, 90),
    ("O10", "Canola oil", "10 L box", 1800, 12),
    ("O5", "Canola oil", "5 L box", 875, 140),
    ("R25", "Long grain rice", "25 kg bag", 3500, 180),
]
ACCOUNT = "Harbor Kitchen"
DOCK = "Dock 2, 47 Sample Lane"
ZONE = ZoneInfo("America/Chicago")


def money(c):
    return f"\u0024{c // 100:,}.{c % 100:02d}"


def tomorrow(now):
    return (datetime.fromtimestamp(now, ZONE).date() + timedelta(days=1)).isoformat()


class SupplyError(Exception):
    pass


def plan(cart, water, stock, day, limit=None):
    lines = []

    def include(sku, n):
        if not n:
            return
        p = stock[sku]
        if n > p["qty"]:
            raise SupplyError(
                f"I have {p['qty']} packs of {p['name']} left. Change the quantity or say representative."
            )
        unit = p["cents"]
        if sku == "ST" and n >= 50:
            unit -= 50
        lines.append(
            dict(sku=sku, name=p["name"], pack=p["pack"], n=n, unit=unit, subtotal=n * unit)
        )

    if "water" in cart:
        include(water, cart["water"])
    oil = cart.get("oil", 0)
    big = min(oil, stock["O10"]["qty"])
    if limit is not None:
        if type(limit) is not int or not 0 < limit <= 300000:
            raise SupplyError("Invalid spending limit.")
        # Preserve the requested volume. Reduce the large-pack count only as
        # far as necessary. Water and rice cannot be traded against one another.
        fixed = (
            sum(x["subtotal"] for x in lines) + cart.get("rice", 0) // 25 * stock["R25"]["cents"]
        )
        pair = 2 * stock["O5"]["cents"]
        premium = stock["O10"]["cents"] - pair
        if premium > 0:
            big = min(big, (limit - fixed - oil * pair) // premium)
        if big < 0 or fixed + oil * pair + big * premium > limit:
            raise SupplyError("That exceeds your budget. Change a quantity or say clear budget.")
    small = 2 * (oil - big)
    saving = small // 2 * stock["O10"]["cents"] - small * stock["O5"]["cents"]
    if small > stock["O5"]["qty"] or saving < 0:
        raise SupplyError(
            "I can't cover that volume within the original oil price. Change the box count or ask for a representative."
        )
    include("O10", big)
    include("O5", small)
    if "rice" in cart:
        include("R25", cart["rice"] // 25)
    total = sum(p["subtotal"] for p in lines)
    if not lines or total > 300000:
        raise SupplyError(
            "That's outside the three thousand dollar demo order limit. Change the quantity or ask for a representative."
        )
    result = dict(
        lines=lines,
        total=total,
        liters=oil * 10,
        big=big,
        small=small,
        saving=saving,
        date=day,
        address=DOCK,
        window="8 to 10 AM Central",
        account=ACCOUNT,
    )
    if limit is not None:
        result["limit"] = limit
    return result


def full_volume_floor(cart, water, stock, day):
    """Cheapest legal pack mix, no reduction in oil, water, or rice.

    Only two pack sizes in a 2:1 ratio. If each pair of small boxes saves
    money, use as many pairs as stock permits. Otherwise prefer the large
    packs. Reuse plan() for price ceilings, stock and all non-oil items.
    """
    oil = cart.get("oil", 0)
    if not oil:
        raise SupplyError("Add oil first.")
    if "water" in cart and water not in ("ST", "SP"):
        raise SupplyError("Choose still or sparkling water first.")
    big, small = stock["O10"], stock["O5"]
    others = {key: n for key, n in cart.items() if key != "oil" and n}
    fixed = plan(others, water, stock, day)["total"] if others else 0
    saving = big["cents"] - 2 * small["cents"]
    pairs = min(oil, small["qty"] // 2) if saving > 0 else 0
    cost = fixed + oil * big["cents"] - pairs * saving
    if cost > 300000:
        raise SupplyError("The full order exceeds the demo order limit.")
    return plan(cart, water, stock, day, cost)


def fit_budget(cart, water, stock, day, limit):
    """Read-only search. Maximize original oil volume, then original pack count."""
    if not cart.get("oil"):
        raise SupplyError("Add oil first. This comparison only changes oil packs.")
    for qty in range(min(cart["oil"], stock["O10"]["qty"] + stock["O5"]["qty"] // 2), 0, -1):
        try:
            return plan({**cart, "oil": qty}, water, stock, day, limit)
        except SupplyError:
            continue
    raise SupplyError(
        "I can't keep the other items and supply even ten liters within that budget and available stock."
    )


def split_key(p):
    return [[x["sku"], x["n"], x["unit"]] for x in p["lines"] if x["sku"].startswith("O")] + [
        p["saving"]
    ]


def explain(p):
    if not p["small"]:
        return "All items fit their standard packs. No swap is needed."
    if "limit" in p:
        return (
            f"To fit your limit of {money(p['limit'])}, use {p['big']} ten-liter and "
            f"{p['small']} five-liter boxes. That's {p['liters']} liters of the same oil."
        )
    return (
        f"I have only {p['big']} ten-liter boxes. With {p['small']} five-liter boxes, "
        f"that's exactly {p['liters']} liters of the same canola oil, saving {money(p['saving'])}."
    )


def spoken_count(n):
    """Use separate digit words for quantities with similar sounding alternatives."""
    if not (13 <= n <= 19 or (30 <= n <= 90 and n % 10 == 0)):
        return ""
    digits = "zero one two three four five six seven eight nine".split()
    return f"{digits[n // 10]} {digits[n % 10]}"


def summary(p, *, spoken=False):
    parts = []
    for x in p["lines"]:
        sku, n = x["sku"], x["n"]
        if sku in ("ST", "SP"):
            check = spoken_count(n) if spoken else ""
            echo = f", that's {check} cases" if check else ""
            parts.append(f"{n} cases of {x['name'].lower()}" + echo)
        elif sku in ("O10", "O5") and spoken:
            # Quantities and sizes were just offered for consent. Recap them once
            # alongside the total volume, including standard-pack-only orders.
            continue
        elif sku == "O10":
            parts.append(f"{n} ten-liter oil boxes")
        elif sku == "O5":
            parts.append(f"{n} five-liter oil boxes")
        else:
            parts.append(f"{25 * n} kilos of rice" + ("" if spoken else f" in {n} bags"))
    if p["liters"]:
        parts.append(f"{p['liters']} liters of oil" + ("" if spoken else " in total"))
        if spoken:
            sizes = [f"{p['big']} ten-liter"] if p["big"] else []
            if p["small"]:
                sizes.append(f"{p['small']} five-liter")
            parts.append(" and ".join(sizes) + (" box" if p["big"] + p["small"] == 1 else " boxes"))
        check = spoken_count(p["liters"] // 10) if spoken else ""
        if check:
            parts.append(f"equivalent to {check} standard boxes")
    date = datetime.fromisoformat(p["date"]).strftime("%B %d")
    return ", ".join(parts) + f". {date}, {p['window']}, {p['address']}. Total {money(p['total'])}."
