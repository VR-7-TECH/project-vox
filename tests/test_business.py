import concurrent.futures
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from vox.engine import Desk
from vox.language import parse
from vox.store import Store, verify

from .examples import ORDERS, SAMPLE, UNSAFE


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1797627600
        self.store = Store(Path(tmp.name) / "test.db")
        self.d = Desk(self.store, clock=lambda: self.now)
        self.c = self.d.start()

    def send(self, t, k="say", key=None):
        return self.d.turn(self.c, k, t, key)["state"]

    def ask(self):
        s = self.send(SAMPLE)
        self.assertEqual(s["phase"], "Verify")
        self.assertFalse(s["plan"])
        self.assertEqual(self.send("4826", "pin")["phase"], "Water")
        self.assertEqual(self.send("still")["phase"], "Substitute")
        return self.send("yes")

    def place(self):
        return self.send(self.ask()["code"], "approve")

    def snapshot(self):
        return self.d.snapshot(self.c)

    def sql(self, q):
        with self.store.db() as db:
            return db.execute(q).fetchall()


class Transactions(Fixture):
    def test_exact_volume_and_contract(self):
        s = self.ask()
        p = s["plan"]
        self.assertEqual(
            (p["liters"], p["total"], p["saving"], p["big"], p["small"]), (200, 79600, 400, 12, 16)
        )
        self.assertEqual([x["subtotal"] for x in p["lines"]], [30000, 21600, 14000, 14000])
        self.assertEqual(self.snapshot()["orders"], [])
        self.assertEqual(self.send("approve " + " ".join(s["code"]))["phase"], "Placed")
        self.assertEqual(self.snapshot()["orders"][0]["body"], p)
        self.assertEqual(self.snapshot()["customer"]["last_dock"], p["address"])
        self.assertEqual(self.sql("select count(*) from outbox")[0][0], 1)

    def test_duplicate_replay_and_concurrent_approval(self):
        code = self.ask()["code"]
        with concurrent.futures.ThreadPoolExecutor(5) as pool:
            states = list(
                pool.map(lambda i: self.send(code, "approve", "retry" + str(i % 3)), range(10))
            )
        self.assertEqual(len(set(x["order"] for x in states)), 1)
        self.assertTrue(states[0]["order"])
        self.assertEqual(len(self.snapshot()["orders"]), 1)
        self.assertEqual(self.sql("select qty from stock where sku='O10'")[0][0], 0)

    def test_two_buyers_same_last_stock(self):
        c1 = self.c
        k1 = self.ask()["code"]
        c2 = self.c = self.d.start()
        k2 = self.ask()["code"]
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            phases = list(
                pool.map(
                    lambda x: self.d.turn(x[0], "approve", x[1])["state"]["phase"],
                    [(c1, k1), (c2, k2)],
                )
            )
        self.assertEqual(sorted(phases), ["Placed", "Substitute"])
        self.assertEqual(len(self.snapshot()["orders"]), 1)

    def test_rollback_on_outbox_failure(self):
        code = self.ask()["code"]
        self.sql(
            "CREATE TRIGGER fail BEFORE INSERT ON outbox BEGIN SELECT RAISE(ABORT, 'test'); END"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.send(code, "approve")
        self.assertFalse(self.snapshot()["orders"])
        self.assertEqual(self.sql("select qty from stock where sku='O10'")[0][0], 12)
        self.sql("DROP TRIGGER fail")
        self.assertEqual(self.send(code, "approve")["phase"], "Placed")

    def test_change_before_approval(self):
        a = self.ask()
        self.assertEqual(self.send("make that eighteen boxes")["phase"], "Substitute")
        self.assertFalse(self.send(a["code"], "approve")["order"])
        b = self.send("yes")
        self.assertNotEqual(a["code"], b["code"])
        self.assertEqual(b["plan"]["total"], 76100)
        self.assertEqual(b["plan"]["liters"], 180)

    def test_interruption(self):
        a = self.ask()
        self.assertFalse(self.send("", "interrupt")["code"])
        self.assertFalse(self.send(a["code"], "approve")["order"])
        b = self.send("review")
        self.assertEqual(self.send(b["code"], "approve")["phase"], "Placed")

    def test_refuse_split(self):
        self.send(SAMPLE)
        self.send("4826", "pin")
        self.send("sparkling")
        self.send("no")
        self.assertFalse(self.send("yes")["code"])
        self.assertEqual(self.send("12 boxes oil")["plan"]["total"], 78600)

    def test_specific_delivery_consent_cannot_approve_substitution(self):
        self.send(SAMPLE)
        self.send("4826", "pin")
        self.send("still")
        self.assertFalse(self.send("yes same address")["code"])
        self.assertEqual(self.send("read that back")["phase"], "Substitute")

    def test_specific_swap_consent_cannot_approve_delivery(self):
        self.send("20 boxes oil")
        self.send("4826", "pin")
        self.assertEqual(self.send("accept the split")["phase"], "Delivery")
        self.assertFalse(self.send("accept the split")["code"])

    def test_delivery_consent(self):
        self.send("25 kg rice")
        self.assertEqual(self.send("4826", "pin")["phase"], "Delivery")
        self.assertEqual(self.send("yes")["phase"], "Approve")
        self.assertFalse(self.send("yes")["order"])

    def test_quote_expires(self):
        a = self.ask()
        self.now += 120
        b = self.send(a["code"], "approve")
        self.assertFalse(b["order"])
        self.assertNotEqual(b["code"], a["code"])

    def test_call_expires(self):
        a = self.ask()
        self.now += 601
        self.assertEqual(self.send(a["code"], "approve")["phase"], "Expired")

    def test_stock_moved(self):
        a = self.ask()
        self.d.action(self.c, "compete")
        b = self.send(a["code"], "approve")
        self.assertEqual(b["phase"], "Substitute")
        self.assertEqual((b["plan"]["big"], b["plan"]["small"]), (11, 18))
        self.assertFalse(b["order"])

    def test_swap_cannot_increase_cost(self):
        self.sql("UPDATE stock SET cents=920 WHERE sku='O5'")
        self.send("20 boxes oil")
        self.assertEqual(self.send("4826", "pin")["phase"], "Shortage")

    def test_absolute_inventory_shortage(self):
        self.send("200 boxes oil")
        self.assertEqual(self.send("4826", "pin")["phase"], "Shortage")
        self.assertFalse(self.send("yes")["order"])

    def test_water_unavailable(self):
        self.send("100 cases sparkling water")
        self.assertEqual(self.send("4826", "pin")["phase"], "Shortage")
        self.assertEqual(self.send("still")["phase"], "Delivery")

    def test_total_cap(self):
        self.send("500 cases still water and 500 kg rice")
        self.assertEqual(self.send("4826", "pin")["phase"], "Shortage")

    def test_unit_price_change(self):
        a = self.ask()
        self.sql("UPDATE stock SET cents=720 WHERE sku='ST'")
        self.assertFalse(self.send(a["code"], "approve")["order"])

    def test_address_changed(self):
        a = self.ask()
        self.sql("UPDATE accounts SET last_dock='Test Dock'")
        self.assertFalse(self.send(a["code"], "approve")["order"])

    def test_draft_cancel(self):
        a = self.ask()
        self.send("cancel")
        self.assertFalse(self.send(a["code"], "approve")["order"])

    def test_cancellation_restore_only_once(self):
        before = self.snapshot()["inventory"]
        self.place()
        s = self.send("cancel my order")
        self.assertEqual(s["phase"], "Cancel approval")
        self.assertEqual(self.snapshot()["orders"][0]["status"], "Placed")
        self.send(s["code"], "approve")
        self.send(s["code"], "approve")
        self.assertEqual(self.snapshot()["orders"][0]["status"], "Cancelled")
        self.assertEqual(self.snapshot()["inventory"], before)
        self.assertEqual(len(self.sql("select * from outbox")), 2)

    def test_cancellation_refused(self):
        self.place()
        code = self.send("cancel")["code"]
        self.send("no")
        self.send(code, "approve")
        self.assertEqual(self.snapshot()["orders"][0]["status"], "Placed")

    def test_three_bad_codes(self):
        self.ask()
        for _ in range(3):
            r = self.send("00", "approve")
        self.assertFalse(r["code"])

    def test_pin_lockout_and_redaction(self):
        self.send(SAMPLE)
        for i in range(3):
            self.send("0137", "pin")
        self.assertEqual(self.send("4826", "pin")["phase"], "Locked")
        self.send("my card is 1234567812345678")
        log = json.dumps(self.snapshot()["events"])
        for phrase in ["0137 ·", "4826 ·", "1234567812345678"]:
            self.assertNotIn(phrase, log)

    def test_remove_line(self):
        self.ask()
        self.assertEqual(self.send("remove the oil")["plan"]["total"], 44000)

    def test_queue_assignment_and_close(self):
        s = self.ask()
        self.assertEqual(self.send("representative")["phase"], "Review queue")
        self.assertFalse(self.send(s["code"], "approve")["order"])
        self.d.action(self.c, "assign")
        self.d.action(self.c, "resolve")
        self.assertEqual(self.snapshot()["calls"][0]["state"]["phase"], "Resolved")

    def test_audit_integrity(self):
        self.place()
        with self.store.db() as db:
            self.assertTrue(verify(db))
            db.execute("UPDATE events SET agent='changed' WHERE id=1")
            self.assertFalse(verify(db))

    def test_after_restart(self):
        code = self.ask()["code"]
        self.d = Desk(Store(self.store.path), clock=lambda: self.now)
        self.assertEqual(self.send(code, "approve")["phase"], "Placed")

    def test_same_request_key(self):
        self.ask()
        s = self.send("repeat", key="constant")
        self.assertEqual(s, self.send("repeat", key="constant"))

    def test_tier_threshold(self):
        self.send("49 cases still water")
        s = self.send("4826", "pin")
        self.assertEqual(s["plan"]["total"], 31850)
        self.assertEqual(self.send("50 cases of water")["plan"]["total"], 30000)


class Safety(Fixture):
    pass


def negative(phrase):
    def test(self):
        self.ask()
        s = self.send(phrase)
        self.assertFalse(s["order"], phrase)
        self.assertFalse(self.snapshot()["orders"])
        self.assertEqual(s["cart"], {"water": 50, "oil": 20, "rice": 100}, phrase)

    test.__doc__ = phrase
    return test


for i, x in enumerate(UNSAFE):
    setattr(Safety, "test_guard_%02d" % i, negative(x))


class Items(unittest.TestCase):
    pass


def extraction(x, expected):
    def test(self):
        f = parse(x)
        self.assertEqual(f.kind, "order", x)
        self.assertEqual(dict(f.lines), expected, x)

    test.__doc__ = x
    return test


for i, (x, expected) in enumerate(ORDERS):
    setattr(Items, "test_line_%02d" % i, extraction(x, expected))
