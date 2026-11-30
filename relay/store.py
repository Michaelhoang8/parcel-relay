from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from .contract import (
    Conflict,
    Rejected,
    canonical,
    key,
    review,
    sha,
    specification,
    utc,
)

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, specification TEXT NOT NULL,
 source_id TEXT NOT NULL, method TEXT NOT NULL, state TEXT NOT NULL,
 token TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 0, classification TEXT NOT NULL DEFAULT 'investigating', note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS deliveries(
 run_id TEXT NOT NULL REFERENCES runs(id), uid TEXT NOT NULL, ordinal INTEGER NOT NULL,
 acknowledged INTEGER NOT NULL DEFAULT 0, accepted_file TEXT,
 PRIMARY KEY(run_id,uid), UNIQUE(run_id,ordinal)
);
CREATE TABLE IF NOT EXISTS attempts(
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), uid TEXT NOT NULL,
 ordinal INTEGER NOT NULL, token TEXT NOT NULL, state TEXT NOT NULL, fault TEXT NOT NULL,
 started TEXT NOT NULL, ended TEXT, result TEXT
);
CREATE TABLE IF NOT EXISTS receipts(
 run_id TEXT NOT NULL REFERENCES runs(id), file TEXT NOT NULL, uid TEXT,
 classification TEXT NOT NULL, detail TEXT NOT NULL, observed TEXT NOT NULL,
 PRIMARY KEY(run_id,file)
);
CREATE TABLE IF NOT EXISTS events(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES runs(id),
 at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews(
 run_id TEXT NOT NULL REFERENCES runs(id), revision INTEGER NOT NULL, at TEXT NOT NULL,
 classification TEXT NOT NULL, note TEXT NOT NULL, PRIMARY KEY(run_id,revision)
);
"""


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "relay.sqlite"
        with self.connect() as db:
            db.executescript(SCHEMA)

    def connect(self):
        db = sqlite3.connect(
            self.path, timeout=5, isolation_level=None, factory=ClosingConnection
        )
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @contextmanager
    def transaction(self):
        db = self.connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def event(db, run, kind, detail):
        count = db.execute(
            "SELECT count(*) FROM events WHERE run_id=?", (run,)
        ).fetchone()[0]
        if count >= 500:
            raise Conflict("Run event budget exhausted")
        db.execute(
            "INSERT INTO events(run_id,at,kind,detail) VALUES(?,?,?,?)",
            (run, utc(), kind, canonical(detail).decode()),
        )

    @staticmethod
    def owned(db, run, token):
        row = db.execute("SELECT * FROM runs WHERE id=?", (run,)).fetchone()
        if row is None or row["state"] != "running" or row["token"] != token:
            raise Conflict("Stale worker generation")
        return row

    def create(self, request_key, spec, catalog, method):
        request_key, spec = key(request_key), specification(spec)
        encoded = canonical(spec).decode()
        with self.transaction() as db:
            existing = db.execute(
                "SELECT * FROM runs WHERE request_key=?", (request_key,)
            ).fetchone()
            if existing:
                if (
                    existing["specification"] != encoded
                    or existing["source_id"] != catalog.source_id
                    or existing["method"] != canonical(method).decode()
                ):
                    raise Conflict(
                        "Request key is bound to different inputs, source or implementation"
                    )
                return existing["id"], True
            if db.execute("SELECT count(*) FROM runs").fetchone()[0] >= 100:
                raise Conflict("Workspace is limited to 100 retained runs")
            if (
                db.execute(
                    "SELECT count(*) FROM runs WHERE state IN ('queued','running')"
                ).fetchone()[0]
                >= 4
            ):
                raise Conflict(
                    "Four active or queued runs already occupy the bounded queue"
                )
            ident = uuid.uuid4().hex
            now = utc()
            db.execute(
                "INSERT INTO runs(id,request_key,specification,source_id,method,state,created,updated) VALUES(?,?,?,?,?,'queued',?,?)",
                (
                    ident,
                    request_key,
                    encoded,
                    catalog.source_id,
                    canonical(method).decode(),
                    now,
                    now,
                ),
            )
            db.executemany(
                "INSERT INTO deliveries(run_id,uid,ordinal) VALUES(?,?,?)",
                [
                    (ident, item["sop_instance_uid"], item["instance_number"])
                    for item in catalog.items
                ],
            )
            self.event(db, ident, "queued", {"specification": spec})
            return ident, False

    def recover(self):
        with self.transaction() as db:
            for row in db.execute(
                "SELECT id FROM runs WHERE state='running'"
            ).fetchall():
                ident = row["id"]
                db.execute(
                    "UPDATE attempts SET state='unknown',ended=? WHERE run_id=? AND state='running'",
                    (utc(), ident),
                )
                db.execute(
                    "UPDATE runs SET state='interrupted',token=NULL,updated=? WHERE id=?",
                    (utc(), ident),
                )
                self.event(
                    db,
                    ident,
                    "owner-interrupted",
                    {
                        "meaning": "Native outcomes may be unknown; resume scans durable received files before retransmission."
                    },
                )

    def claim(self, method):
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM runs WHERE state='queued' ORDER BY created,id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            if row["method"] != canonical(method).decode():
                db.execute(
                    "UPDATE runs SET state='interrupted',updated=? WHERE id=?",
                    (utc(), row["id"]),
                )
                self.event(db, row["id"], "method-changed", {})
                return None
            token = uuid.uuid4().hex
            db.execute(
                "UPDATE runs SET state='running',token=?,updated=? WHERE id=?",
                (token, utc(), row["id"]),
            )
            self.event(db, row["id"], "worker-claimed", {"token": token})
            return row["id"], token

    def retry(self, ident, method):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (ident,)).fetchone()
            if row is None:
                raise Rejected("Unknown run")
            if (
                row["state"] not in ("interrupted", "needs_review")
                or row["cancel_requested"]
            ):
                raise Conflict("Only interrupted or review-required runs can resume")
            if row["method"] != canonical(method).decode():
                raise Conflict("Frozen method differs; create a new run")
            if (
                db.execute(
                    "SELECT count(*) FROM runs WHERE state IN ('queued','running')"
                ).fetchone()[0]
                >= 4
            ):
                raise Conflict(
                    "Four active or queued runs already occupy the bounded queue"
                )
            if (
                db.execute(
                    "SELECT count(*) FROM attempts WHERE run_id=?", (ident,)
                ).fetchone()[0]
                >= 60
            ):
                raise Conflict("Run attempt budget exhausted")
            db.execute(
                "UPDATE runs SET state='queued',updated=? WHERE id=?", (utc(), ident)
            )
            self.event(db, ident, "resume-requested", {})

    def cancel(self, ident):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (ident,)).fetchone()
            if row is None:
                raise Rejected("Unknown run")
            if row["state"] not in ("queued", "running") or row["cancel_requested"]:
                raise Conflict("Run is not cancellable")
            state = "cancelled" if row["state"] == "queued" else "running"
            db.execute(
                "UPDATE runs SET cancel_requested=1,state=?,updated=? WHERE id=?",
                (state, utc(), ident),
            )
            self.event(db, ident, "cancel-requested", {})

    def begin_attempt(self, ident, token, uid, fault):
        with self.transaction() as db:
            row = self.owned(db, ident, token)
            if row["cancel_requested"]:
                raise Conflict("Cancellation requested")
            delivery = db.execute(
                "SELECT * FROM deliveries WHERE run_id=? AND uid=?", (ident, uid)
            ).fetchone()
            if delivery is None or delivery["acknowledged"]:
                raise Conflict("Unknown or already acknowledged instance")
            number = (
                db.execute(
                    "SELECT count(*) FROM attempts WHERE run_id=? AND uid=?",
                    (ident, uid),
                ).fetchone()[0]
                + 1
            )
            if number > 5:
                raise Conflict("Instance attempt budget exhausted")
            attempt = uuid.uuid4().hex
            db.execute(
                "INSERT INTO attempts(id,run_id,uid,ordinal,token,state,fault,started) VALUES(?,?,?,?,?,'running',?,?)",
                (attempt, ident, uid, number, token, fault, utc()),
            )
            self.event(
                db,
                ident,
                "association-started",
                {"attempt": attempt, "uid": uid, "fault": fault},
            )
            return attempt

    def reconcile(self, ident, token, files):
        with self.transaction() as db:
            self.owned(db, ident, token)
            for filename, detail in files:
                existing = db.execute(
                    "SELECT detail FROM receipts WHERE run_id=? AND file=?",
                    (ident, filename),
                ).fetchone()
                if existing:
                    old = json.loads(existing["detail"])
                    if old["sha256"] != detail["sha256"]:
                        raise Conflict("Previously reconciled file bytes changed")
                    continue
                if (
                    db.execute(
                        "SELECT count(*) FROM receipts WHERE run_id=?", (ident,)
                    ).fetchone()[0]
                    >= 60
                ):
                    raise Conflict("Physical receipt budget exhausted")
                uid = detail.get("sop_instance_uid")
                classification = detail["classification"]
                if classification == "valid":
                    delivery = db.execute(
                        "SELECT accepted_file FROM deliveries WHERE run_id=? AND uid=?",
                        (ident, uid),
                    ).fetchone()
                    if delivery is None:
                        raise Rejected("Classified UID is not a selected delivery")
                    classification = (
                        "duplicate" if delivery["accepted_file"] else "accepted"
                    )
                    if classification == "accepted":
                        db.execute(
                            "UPDATE deliveries SET accepted_file=? WHERE run_id=? AND uid=?",
                            (filename, ident, uid),
                        )
                saved = {**detail, "classification": classification}
                db.execute(
                    "INSERT INTO receipts VALUES(?,?,?,?,?,?)",
                    (
                        ident,
                        filename,
                        uid,
                        classification,
                        canonical(saved).decode(),
                        utc(),
                    ),
                )
                self.event(
                    db,
                    ident,
                    "object-reconciled",
                    {"file": filename, "classification": classification, "uid": uid},
                )

    def end_attempt(self, ident, token, attempt, result):
        with self.transaction() as db:
            self.owned(db, ident, token)
            row = db.execute(
                "SELECT * FROM attempts WHERE id=? AND run_id=? AND token=? AND state='running'",
                (attempt, ident, token),
            ).fetchone()
            if row is None:
                raise Conflict("Attempt is not owned")
            ack = (
                result["returncode"] == 0
                and result["response_forwarded"] is True
                and result["status"] == 0
            )
            state = (
                "acknowledged"
                if ack
                else "unknown"
                if result["response_observed"]
                else "failed"
            )
            accepted = db.execute(
                "SELECT accepted_file FROM deliveries WHERE run_id=? AND uid=?",
                (ident, row["uid"]),
            ).fetchone()[0]
            if ack and accepted:
                db.execute(
                    "UPDATE deliveries SET acknowledged=1 WHERE run_id=? AND uid=?",
                    (ident, row["uid"]),
                )
            elif ack:
                state = "quarantined"
            db.execute(
                "UPDATE attempts SET state=?,ended=?,result=? WHERE id=?",
                (state, utc(), canonical(result).decode(), attempt),
            )
            self.event(
                db,
                ident,
                "association-ended",
                {"attempt": attempt, "state": state, "native_acknowledged": ack},
            )
            return state

    def finish(self, ident, token, error=None):
        with self.transaction() as db:
            row = self.owned(db, ident, token)
            missing = db.execute(
                "SELECT count(*) FROM deliveries WHERE run_id=? AND (acknowledged=0 OR accepted_file IS NULL)",
                (ident,),
            ).fetchone()[0]
            state = (
                "cancelled"
                if row["cancel_requested"]
                else "needs_review"
                if missing or error
                else "completed"
            )
            db.execute(
                "UPDATE attempts SET state='unknown',ended=? WHERE run_id=? AND state='running'",
                (utc(), ident),
            )
            db.execute(
                "UPDATE runs SET state=?,token=NULL,updated=? WHERE id=?",
                (state, utc(), ident),
            )
            self.event(
                db,
                ident,
                "run-finished",
                {"state": state, "unacknowledged_or_missing": missing, "error": error},
            )

    def save_review(self, ident, value):
        value = review(value)
        with self.transaction() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (ident,)).fetchone()
            if row is None:
                raise Rejected("Unknown run")
            if row["revision"] != value["revision"]:
                raise Conflict(
                    "Review changed in another session; reload before saving"
                )
            revision = row["revision"] + 1
            db.execute(
                "UPDATE runs SET revision=?,classification=?,note=? WHERE id=?",
                (revision, value["classification"], value["note"], ident),
            )
            db.execute(
                "INSERT INTO reviews VALUES(?,?,?,?,?)",
                (ident, revision, utc(), value["classification"], value["note"]),
            )
            self.event(
                db,
                ident,
                "incident-reviewed",
                {"revision": revision, "classification": value["classification"]},
            )
            return revision

    def list(self):
        with self.connect() as db:
            return [
                {**dict(row), "specification": json.loads(row["specification"])}
                for row in db.execute(
                    "SELECT id,specification,state,created,updated,revision,classification FROM runs ORDER BY created DESC,id DESC"
                )
            ]

    def snapshot(self, ident):
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM runs WHERE id=?", (ident,)).fetchone()
            if row is None:
                raise Rejected("Unknown run")
            run = dict(row)
            run["specification"], run["method"] = (
                json.loads(run["specification"]),
                json.loads(run["method"]),
            )
            out = {"schema": 1, "run": run}
            for table, order in (
                ("deliveries", "ordinal"),
                ("attempts", "started,id"),
                ("receipts", "observed,file"),
                ("events", "sequence"),
                ("reviews", "revision"),
            ):
                values = [
                    dict(item)
                    for item in db.execute(
                        f"SELECT * FROM {table} WHERE run_id=? ORDER BY {order}",
                        (ident,),
                    )
                ]
                for item in values:
                    for field in ("detail", "result"):
                        if field in item and item[field] is not None:
                            item[field] = json.loads(item[field])
                out[table] = values
            out["reconciliation"] = [
                dict(item)
                for item in db.execute(
                    """SELECT d.ordinal,d.uid,d.acknowledged,d.accepted_file,
                (SELECT count(*) FROM attempts a WHERE a.run_id=d.run_id AND a.uid=d.uid) AS attempts,
                (SELECT count(*) FROM receipts r WHERE r.run_id=d.run_id AND r.uid=d.uid AND r.classification='duplicate') AS duplicates,
                (SELECT count(*) FROM receipts r WHERE r.run_id=d.run_id AND r.uid=d.uid AND r.classification='quarantined') AS quarantined
                FROM deliveries d WHERE d.run_id=? ORDER BY d.ordinal""",
                    (ident,),
                )
            ]
            return out
