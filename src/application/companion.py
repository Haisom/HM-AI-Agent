"""Two local roles, one independently authorized request at a time."""
from contextlib import closing, contextmanager
import json
import sqlite3
import time

from src.domain.companion import (MAX_TTL, PERMISSIONS, alias, check, envelope, identifier,
                                  message, validate)
from src.infrastructure.ai import lan
from src.infrastructure.tools.workspace import inspect


class Device:
    def __init__(self, name, *, create=False):
        self.name = alias(name)
        self.folder = lan.create_identity(name) if create else lan.profile(name)
        self.identity, _ = lan.certificate(self.folder / "device.crt")
        self.path = self.folder / "state.sqlite3"
        if create:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.executescript("""
                CREATE TABLE peers (name TEXT PRIMARY KEY, fingerprint TEXT UNIQUE, cert TEXT,
                                    status INTEGER, display INTEGER, active INTEGER);
                CREATE TABLE seen (peer TEXT, id TEXT, expires INTEGER, PRIMARY KEY(peer,id));
                CREATE TABLE outbox (id TEXT PRIMARY KEY, peer TEXT, state TEXT, expires INTEGER,
                                     request TEXT);
                CREATE TABLE inbox (peer TEXT, id TEXT, text TEXT, issued INTEGER,
                                    expires INTEGER, PRIMARY KEY(peer,id));
                CREATE TABLE updates (peer TEXT PRIMARY KEY, text TEXT, expires INTEGER);
                CREATE TABLE metadata (identity TEXT);
                """)
                db.execute("INSERT INTO metadata VALUES (?)", (self.identity,))
        with self.transaction():
            pass

    @contextmanager
    def transaction(self):
        lan.profile(self.name)
        for suffix in ("", "-shm", "-wal", "-journal"):
            try:
                inspect(self.path.with_name(self.path.name+suffix))
            except FileNotFoundError:
                if not suffix:
                    raise
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw", uri=True, timeout=3)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            check(db.execute("SELECT identity FROM metadata").fetchone()[0] == self.identity,
                  "Device identity changed. Create a new pairing.")
            now = int(time.time())
            db.execute("DELETE FROM seen WHERE expires<=?", (now,))
            db.execute("DELETE FROM inbox WHERE expires<=?", (now,))
            db.execute("DELETE FROM updates WHERE expires<=?", (now,))
            db.execute("UPDATE outbox SET state='expired',request=NULL "
                       "WHERE expires<=? AND state IN ('queued','sent')", (now,))
            db.execute("DELETE FROM outbox WHERE expires<?", (now-86400,))
            yield db

    def pair(self, name, cert, fingerprint, grants):
        alias(name)
        check(name != self.name and set(grants) <= PERMISSIONS, "Use a different alias and known permissions.")
        actual, pem = lan.certificate(cert)
        check(actual == identifier(fingerprint.lower(), 64) and actual != self.identity,
              "Compare the other device's fingerprint directly before pairing.")
        with self.transaction() as db:
            check(not db.execute("SELECT 1 FROM peers WHERE name=? OR fingerprint=?", (name, actual)).fetchone(),
                  "Known or revoked identity. Use a new name and certificate.")
            check(db.execute("SELECT count(*) FROM peers WHERE active").fetchone()[0] < 16,
                  "Revoke an unused pairing first.")
            db.execute("INSERT INTO peers VALUES (?,?,?,?,?,1)",
                       (name, actual, pem, "status" in grants, "display" in grants))

    @staticmethod
    def _peer(db, *, name=None, fingerprint=None):
        if name is not None:
            row = db.execute("SELECT * FROM peers WHERE active AND name=?", (alias(name),)).fetchone()
        else:
            row = db.execute("SELECT * FROM peers WHERE active AND fingerprint=?", (fingerprint,)).fetchone()
        check(row is not None, "Unknown or revoked device.")
        return row

    def paired(self):
        with self.transaction() as db:
            return [dict(r) for r in db.execute("SELECT name,fingerprint,status,display,active FROM peers")]

    def trust(self):
        with self.transaction() as db:
            return "".join(r[0] for r in db.execute("SELECT cert FROM peers WHERE active"))

    def revoke(self, name):
        with self.transaction() as db:
            fp = self._peer(db, name=name)["fingerprint"]
            db.execute("UPDATE peers SET active=0,status=0,display=0,cert=NULL WHERE name=?", (name,))
            db.execute("UPDATE outbox SET state='revoked',request=NULL "
                       "WHERE peer=? AND state IN ('sent','queued')", (fp,))
            db.execute("DELETE FROM inbox WHERE peer=?", (fp,))
            db.execute("DELETE FROM updates WHERE peer=?", (fp,))

    def publish(self, name, text, ttl):
        check(type(ttl) is int and 1 <= ttl <= MAX_TTL, "Choose 1 to 300 seconds.")
        with self.transaction() as db:
            peer = self._peer(db, name=name)
            check(peer["status"], "The device does not have status access.")
            db.execute("INSERT OR REPLACE INTO updates VALUES (?,?,?)",
                       (peer["fingerprint"], message(text), int(time.time()) + ttl))

    def queue(self, name, text, ttl):
        check(type(ttl) is int and 1 <= ttl <= MAX_TTL, "Choose 1 to 300 seconds.")
        with self.transaction() as db:
            fp = self._peer(db, name=name)["fingerprint"]
            count = db.execute("SELECT count(*) FROM outbox WHERE peer=? AND request IS NOT NULL", (fp,))
            check(count.fetchone()[0] < 32, "Queue full. Cancel or wait for pending messages.")
            item = envelope(self.identity, fp, "display", {"text": message(text)}, ttl)
            db.execute("INSERT INTO outbox VALUES (?,?,'queued',?,?)",
                       (item["id"], fp, item["expires"], json.dumps(item)))
        return item["id"]

    def cancel(self, request_id):
        with self.transaction() as db:
            cancelled = db.execute("UPDATE outbox SET state='cancelled',request=NULL "
                                   "WHERE id=? AND state='queued'", (identifier(request_id),))
            check(cancelled.rowcount == 1, "Only an unsent, unexpired display request can be cancelled.")

    def outbox(self):
        with self.transaction() as db:
            return [dict(r) for r in db.execute(
                "SELECT p.name,o.id,o.state,o.expires FROM outbox o JOIN peers p ON p.fingerprint=o.peer "
                "ORDER BY o.rowid DESC LIMIT 50")]

    def inbox(self):
        with self.transaction() as db:
            return [dict(r) for r in db.execute(
                "SELECT p.name,i.id,i.text FROM inbox i JOIN peers p ON p.fingerprint=i.peer "
                "WHERE p.active ORDER BY i.rowid DESC LIMIT 32")]

    @staticmethod
    def _record(db, peer, req):
        check(db.execute("SELECT count(*) FROM seen WHERE peer=?", (peer,)).fetchone()[0] < 512,
              "Request limit reached. Wait for older requests to expire.")
        inserted = db.execute("INSERT OR IGNORE INTO seen VALUES (?,?,?)", (peer, req["id"], req["expires"]))
        check(inserted.rowcount == 1, "Duplicate request refused.")

    def answer(self, fingerprint, req):
        """The TLS identity selects the permissions. Packet fields never grant access."""
        with self.transaction() as db:
            peer = self._peer(db, fingerprint=fingerprint)
            allowed = {"poll", "ack"}
            if peer["status"]:
                allowed.add("status")
            data = validate(req, fingerprint, self.identity, allowed)
            self._record(db, fingerprint, req)
            if req["action"] == "status":
                # Only a locally published, short-lived update for this specific peer.
                result = {"service": "hAIsom", "ready": True, "version": 1}
                update = db.execute("SELECT text FROM updates WHERE peer=?", (fingerprint,)).fetchone()
                if update:
                    result["update"] = update["text"]
            elif req["action"] == "poll":
                row = db.execute("SELECT id,request FROM outbox WHERE peer=? AND state IN ('queued','sent') "
                                 "ORDER BY rowid LIMIT 1", (fingerprint,)).fetchone()
                result = {"display": None}
                if row is not None:
                    db.execute("UPDATE outbox SET state='sent' WHERE id=?", (row["id"],))
                    result["display"] = json.loads(row["request"])
            else:
                acked = db.execute("UPDATE outbox SET state='acknowledged',request=NULL "
                                   "WHERE id=? AND peer=? AND state='sent'", (data["display_id"], fingerprint))
                check(acked.rowcount == 1, "Unknown or completed message.")
                result = {"accepted": data["display_id"]}
            return envelope(self.identity, fingerprint, "reply", {"for": req["id"], "result": result})

    def request(self, name, host, port, action, payload=None):
        with self.transaction() as db:
            peer = self._peer(db, name=name)
            check(action in ("status", "poll", "ack"))
            if action in ("poll", "ack"):
                check(peer["display"], "This device has not allowed display for that peer.")
            fp = peer["fingerprint"]
        req = envelope(self.identity, fp, action, payload or {})
        reply = lan.exchange(self.folder, host, port, fp, peer["cert"], req)
        with self.transaction() as db:
            self._peer(db, fingerprint=fp)
            data = validate(reply, fp, self.identity, {"reply"})
            check(set(data) == {"for", "result"} and data["for"] == req["id"]
                  and int(time.time()) < req["expires"], "Reply does not match a live request.")
            self._record(db, fp, reply)
            result = data["result"]
            check(type(result) is dict)
            if action == "status":
                if "update" in result:
                    message(result["update"])
                check(set(result) - {"update"} == {"service", "ready", "version"} and result["service"] == "hAIsom"
                      and result["ready"] is True and type(result["version"]) is int and result["version"] == 1)
            elif action == "poll":
                check(set(result) == {"display"})
            else:
                check(result == {"accepted": payload["display_id"]})
            return result

    def receive_display(self, name, item):
        """Persist one display per ID before acknowledging. Lost ACKs may be retried."""
        with self.transaction() as db:
            peer = self._peer(db, name=name)
            check(peer["display"], "Display permission denied.")
            fp = peer["fingerprint"]
            data = validate(item, fp, self.identity, {"display"})
            stored = db.execute("SELECT text,issued,expires FROM inbox WHERE peer=? AND id=?",
                                (fp, item["id"])).fetchone()
            if stored is not None:
                check((data["text"], item["issued"], item["expires"]) == tuple(stored),
                      "Changed duplicate display.")
                return False
            self._record(db, fp, item)
            db.execute("INSERT INTO inbox VALUES (?,?,?,?,?)",
                       (fp, item["id"], data["text"], item["issued"], item["expires"]))
        return True

    def sync(self, name, host, port, show):
        item = self.request(name, host, port, "poll")["display"]
        if item is None:
            return "empty"
        new = self.receive_display(name, item)
        if new:
            show(item["payload"]["text"])
        self.request(name, host, port, "ack", {"display_id": item["id"]})
        return "displayed" if new else "already received"
