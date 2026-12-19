"""A read-only pack calculator. No calls, database handles, or private settings."""

from .catalog import STOCK, plan


def sample(oil, large):
    """Fixed basket. Only the requested oil quantity and available large boxes vary."""
    if type(oil) is not int or type(large) is not int or not (1 <= oil <= 40 and 0 <= large <= 12):
        raise ValueError("Outside practice range")
    stock = {
        sku: dict(name=name, pack=pack, cents=cents, qty=large if sku == "O10" else qty)
        for sku, name, pack, cents, qty in STOCK
    }
    p = plan({"water": 50, "rice": 100, "oil": oil}, "ST", stock, "")
    subtotals = {line["sku"]: line["subtotal"] for line in p["lines"]}
    return dict(
        big=p["big"],
        small=p["small"],
        liters=p["liters"],
        saving=p["saving"],
        water=subtotals["ST"],
        rice=subtotals["R25"],
        oil=subtotals.get("O10", 0) + subtotals.get("O5", 0),
        total=p["total"],
    )
