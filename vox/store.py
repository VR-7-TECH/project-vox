"""Single-node persistence. One short SQLite writer transaction per input event."""

import contextlib
import hashlib
import json
import sqlite3
from pathlib import Path

from .catalog import ACCOUNT, DOCK, STOCK

SCHEMA = """
CREATE TABLE IF NOT EXISTS stock(
 scope TEXT, sku TEXT, name TEXT, pack TEXT, cents INTEGER NOT NULL CHECK(cents>0),
 qty INTEGER NOT NULL CHECK(qty>=0), PRIMARY KEY(scope,sku));
CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY,source TEXT,scope TEXT,started REAL,updated REAL,state TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,call TEXT,at REAL,kind TEXT,info TEXT,
 agent TEXT,ms REAL,prev TEXT,digest TEXT);
CREATE INDEX IF NOT EXISTS call_events ON events(call,id);
CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,call TEXT UNIQUE,created REAL,body TEXT,status TEXT);
CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,order_id TEXT,topic TEXT,body TEXT,status TEXT,attempts INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS deliveries(event TEXT,channel TEXT,state TEXT,PRIMARY KEY(event,channel));
CREATE TABLE IF NOT EXISTS tickets(sid TEXT PRIMARY KEY,secret TEXT,expires REAL,used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS requests(call TEXT,key TEXT,reply TEXT, PRIMARY KEY(call,key));
CREATE TABLE IF NOT EXISTS accounts(name TEXT PRIMARY KEY,last_dock TEXT,prior_order TEXT);
"""


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def inventory(db, scope):
    return {
        x["sku"]: dict(x)
        for x in db.execute("SELECT * FROM stock WHERE scope=? ORDER BY rowid", (scope,))
    }


def seed(db, scope):
    db.executemany("INSERT OR IGNORE INTO stock VALUES(?,?,?,?,?,?)", [(scope, *r) for r in STOCK])


def chain(prev, call, ts, kind, info, agent):
    return hashlib.sha256(encode([prev, call, float(ts), kind, info, agent]).encode()).hexdigest()


def record(db, cid, now, kind, info, agent="", ms=None):
    old = db.execute("SELECT digest FROM events ORDER BY id DESC LIMIT 1").fetchone()
    prev = old[0] if old else "0" * 64
    digest = chain(prev, cid, now, kind, info, agent)
    db.execute(
        "INSERT INTO events(call,at,kind,info,agent,ms,prev,digest) VALUES(?,?,?,?,?,?,?,?)",
        (cid, now, kind, info, agent, ms, prev, digest),
    )


def verify(db):
    prev = "0" * 64
    for e in db.execute("SELECT * FROM events ORDER BY id"):
        if e["prev"] != prev or e["digest"] != chain(
            prev, e["call"], e["at"], e["kind"], e["info"], e["agent"]
        ):
            return False
        prev = e["digest"]
    return True


def store_event(db, order, topic, body):
    db.execute(
        "INSERT INTO outbox(id,order_id,topic,body,status) VALUES(?,?,?,?,?)",
        (order + "." + topic, order, topic, encode(body), "local"),
    )


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with self.db(False) as db:
            db.commit()
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            seed(db, "desk")
            db.execute("INSERT OR IGNORE INTO accounts VALUES(?,?,?)", (ACCOUNT, DOCK, "SEED-1042"))

    @contextlib.contextmanager
    def db(self, write=True):
        db = sqlite3.connect(self.path, timeout=3, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
