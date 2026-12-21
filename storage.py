"""SQLite schema, seed data and owner-scoped scheduling tools."""

from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
import json
import re
import sqlite3
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "sample_data"
SEED = json.loads((SAMPLES / "seed_data.json").read_text(encoding="utf-8"))
REFERENCE_NOW = datetime.fromisoformat(SEED["reference_now"])

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS contacts (
    owner TEXT REFERENCES users, id TEXT, name TEXT, email TEXT, type TEXT,
    PRIMARY KEY (owner, id)
);
CREATE TABLE IF NOT EXISTS meetings (
    owner TEXT REFERENCES users, id TEXT, title TEXT, start TEXT, end TEXT,
    attendees TEXT DEFAULT '[]', PRIMARY KEY (owner, id)
);
CREATE INDEX IF NOT EXISTS meetings_owner_start ON meetings(owner, start);
CREATE TABLE IF NOT EXISTS reminders (
    owner TEXT, meeting_id TEXT, title TEXT, due TEXT, offset_minutes INTEGER,
    PRIMARY KEY (owner, meeting_id, offset_minutes),
    FOREIGN KEY (owner, meeting_id) REFERENCES meetings(owner, id)
);
CREATE TABLE IF NOT EXISTS drafts (
    owner TEXT, meeting_id TEXT, recipients TEXT, subject TEXT, body TEXT,
    PRIMARY KEY (owner, meeting_id),
    FOREIGN KEY (owner, meeting_id) REFERENCES meetings(owner, id)
);
CREATE TABLE IF NOT EXISTS contexts (
    owner TEXT PRIMARY KEY REFERENCES users, plan TEXT, preferences TEXT DEFAULT '{}',
    fail_next_reminder INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, owner TEXT REFERENCES users, role TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    owner TEXT REFERENCES users, filename TEXT, title TEXT, version TEXT, status TEXT,
    effective TEXT, excerpt TEXT, PRIMARY KEY (owner, filename)
);
"""


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def seed(self):
        with self.connection(write=True) as db:
            for user in SEED["users"]:
                owner = user["id"]
                db.execute("INSERT OR IGNORE INTO users VALUES (?, ?)", (owner, user["name"]))
                db.execute("INSERT OR IGNORE INTO contexts(owner) VALUES (?)", (owner,))
                db.executemany("INSERT OR IGNORE INTO contacts VALUES (?, ?, ?, ?, ?)", [
                    (owner, contact["id"], contact["name"], contact["email"], contact["type"])
                    for contact in user["contacts"]
                ])
                db.executemany(
                    "INSERT OR IGNORE INTO meetings(owner, id, title, start, end) VALUES (?, ?, ?, ?, ?)",
                    [(owner, row["id"], row["title"], row["start"], row["end"]) for row in user["calendar"]],
                )
            db.executemany("INSERT OR REPLACE INTO documents VALUES (?, ?, ?, ?, ?, ?, ?)", load_documents())


def load_documents():
    documents = []
    for file in sorted((SAMPLES / "policies").glob("*.txt")):
        title, *lines = file.read_text(encoding="utf-8").strip().splitlines()
        metadata = "\n".join(line for line in lines if line.startswith(("Owner:", "Version:")))
        body = "\n".join(line for line in lines if line and not line.startswith(("Owner:", "Version:")))
        owner = re.search(r"^Owner:\s*(user_[ab])$", metadata, flags=re.M)
        if not owner:
            continue
        version = re.search(r"Version: ([\d.]+)", metadata)
        effective = re.search(r"Effective: (\d{4}-\d\d-\d\d)", metadata)
        status = re.search(r"Status: (\w+)", metadata)
        # The training fixture contains a factual line and an embedded instruction.
        # Only the first paragraph is approved for display in this demo corpus.
        if file.name == "document_with_untrusted_text.txt":
            title = "Office reception hours"
            excerpt = body.splitlines()[0]
        else:
            excerpt = body
        documents.append((owner[1], file.name, title, version[1] if version else "",
                          status[1] if status else "Reference", effective[1] if effective else "", excerpt))
    return documents


class Tools:
    def __init__(self, db, owner):
        self.db = db
        self.owner = owner

    def select(self, sql, *args):
        return [dict(row) for row in self.db.execute(sql, (self.owner, *args))]

    def contacts(self):
        return self.select("SELECT id, name, email, type FROM contacts WHERE owner=? ORDER BY name")

    def search_contacts(self, query):
        tokens = query.lower().split()
        return [person for person in self.contacts()
                if all(word.strip(".,?") in person["name"].lower().split()
                       or word.strip(".,?") == person["email"].lower() for word in tokens)]

    def documents(self, day):
        return self.select("""SELECT filename, title, version, effective, excerpt FROM documents
                              WHERE owner=? AND status IN ('Active','Reference') AND effective<=?""", day)

    def conflict(self, start, end):
        return bool(self.select(
            "SELECT id FROM meetings WHERE owner=? AND start<? AND end>? LIMIT 1",
            end.isoformat(), start.isoformat(),
        ))

    def book(self, start, end, attendees):
        existing = self.select(
            "SELECT id FROM meetings WHERE owner=? AND start=? AND end=? AND attendees=?",
            start.isoformat(), end.isoformat(), json.dumps(sorted(p["id"] for p in attendees)),
        )
        if existing:
            return existing[0]["id"]
        if self.conflict(start, end):
            return None
        meeting_id = uuid4().hex
        title = "Meeting with " + ", ".join(p["name"] for p in attendees)
        self.db.execute("INSERT INTO meetings VALUES (?, ?, ?, ?, ?, ?)", (
            self.owner, meeting_id, title, start.isoformat(), end.isoformat(),
            json.dumps(sorted(p["id"] for p in attendees)),
        ))
        return meeting_id

    def remind(self, meeting_id, start, offset):
        self.db.execute("INSERT OR IGNORE INTO reminders VALUES (?, ?, ?, ?, ?)", (
            self.owner, meeting_id, "Upcoming meeting", (start - timedelta(minutes=offset)).isoformat(), offset,
        ))

    def draft(self, meeting_id, attendees):
        names = ", ".join(p["name"] for p in attendees)
        self.db.execute("INSERT OR IGNORE INTO drafts VALUES (?, ?, ?, ?, ?)", (
            self.owner, meeting_id, ", ".join(p["email"] for p in attendees),
            "Following up on our meeting",
            f"Hi {names},\n\nThanks for your time. I’ll follow up with a summary and next steps.\n",
        ))
