import json
import sqlite3
import threading
from pathlib import Path


class EventQueue:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "events.db"
        self.lock = threading.Lock()
        self._init_database()

    def _connect(self):
        return sqlite3.connect(str(self.path), timeout=10)

    def _init_database(self):
        connection = self._connect()
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    event_uuid TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    delivered_at TEXT
                )
                """
            )
            connection.commit()
        finally:
            connection.close()

    def enqueue(self, event):
        payload = json.dumps(event, sort_keys=True)
        with self.lock:
            connection = self._connect()
            try:
                connection.execute(
                    "INSERT OR IGNORE INTO events "
                    "(event_uuid, payload, delivered, created_at) VALUES (?, ?, 0, ?)",
                    (event["event_uuid"], payload, event["created_at"]),
                )
                connection.commit()
            finally:
                connection.close()

    def pending(self, limit=100):
        with self.lock:
            connection = self._connect()
            try:
                rows = connection.execute(
                    "SELECT event_uuid, payload FROM events "
                    "WHERE delivered = 0 ORDER BY created_at LIMIT ?",
                    (limit,),
                ).fetchall()
            finally:
                connection.close()
        return [(row[0], json.loads(row[1])) for row in rows]

    def mark_delivered(self, event_uuid, delivered_at):
        with self.lock:
            connection = self._connect()
            try:
                connection.execute(
                    "UPDATE events SET delivered=1, delivered_at=? WHERE event_uuid=?",
                    (delivered_at, event_uuid),
                )
                connection.commit()
            finally:
                connection.close()

    def counts(self):
        with self.lock:
            connection = self._connect()
            try:
                pending = connection.execute(
                    "SELECT COUNT(*) FROM events WHERE delivered=0"
                ).fetchone()[0]
                delivered = connection.execute(
                    "SELECT COUNT(*) FROM events WHERE delivered=1"
                ).fetchone()[0]
            finally:
                connection.close()
        return {"pending": pending, "delivered": delivered}
