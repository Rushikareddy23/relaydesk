"""Loopback-only demo server and persisted review queue."""
import json
import os
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from triage import RUNBOOKS, triage

ROOT = Path(__file__).resolve().parent
DECISIONS = ("approved", "escalated", "info_requested")
DATABASE = Path(os.environ.get("RELAYDESK_DB", ROOT / "relaydesk.db"))


@contextmanager
def database():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS cases (
                id INTEGER PRIMARY KEY, ticket TEXT NOT NULL, result TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '',
                created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reviewed TEXT
            )""")
            yield connection
    finally:
        connection.close()


class Handler(BaseHTTPRequestHandler):
    def send_content(self, data, media, status=200):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def respond(self, data, status=200):
        self.send_content(json.dumps(data).encode(), "application/json", status)

    def do_GET(self):
        assets = {
            "/": ("index.html", "text/html"),
            "/app.js": ("app.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
        }
        if self.path in assets:
            name, media = assets[self.path]
            return self.send_content((ROOT / "static" / name).read_bytes(), media + "; charset=utf-8")
        if self.path == "/api/health":
            return self.respond({"status": "ok", "model_enabled": bool(
                os.environ.get("OPENAI_API_KEY") and os.environ.get("RELAYDESK_MODEL"))})
        if self.path == "/api/runbooks":
            return self.respond(RUNBOOKS)
        if self.path == "/api/cases":
            with database() as db:
                rows = db.execute("SELECT * FROM cases ORDER BY id DESC LIMIT 200").fetchall()
            return self.respond([dict(row, result=json.loads(row["result"])) for row in rows])
        return self.respond({"error": "Route not found."}, 404)

    def do_POST(self):
        if self.headers.get_content_type() != "application/json":
            return self.respond({"error": "Send JSON."}, 415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384:
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError()
        except (ValueError, UnicodeError):
            return self.respond({"error": "Invalid or oversized JSON request."}, 400)
        if self.path == "/api/cases":
            ticket = data.get("ticket")
            if not isinstance(ticket, str) or not 10 <= len(ticket.strip()) <= 2400:
                return self.respond({"error": "Enter 10 to 2,400 characters."}, 400)
            ticket = ticket.strip()
            result = triage(ticket, use_model=data.get("use_model") is True)
            with database() as db:
                cursor = db.execute("INSERT INTO cases (ticket, result) VALUES (?, ?)",
                                    (ticket, json.dumps(result)))
                case_id = cursor.lastrowid
            return self.respond({"id": case_id}, 201)
        if self.path == "/api/review":
            case_id, decision, note = (data.get(key) for key in ("id", "decision", "note"))
            if (type(case_id) is not int or not 0 < case_id < 2**63 or
                    decision not in DECISIONS or
                    not isinstance(note, str) or not 1 <= len(note.strip()) <= 500):
                return self.respond({"error": "Enter a valid decision and reviewer note."}, 400)
            with database() as db:
                cursor = db.execute("""
                    UPDATE cases SET status=?, note=?, reviewed=CURRENT_TIMESTAMP
                    WHERE id=? AND status='pending'
                    AND (?!='approved' OR json_extract(result, '$.runbook.id') IS NOT NULL)
                """, (decision, note.strip(), case_id, decision))
            if not cursor.rowcount:
                return self.respond({"error": "Case unavailable or decision is invalid for its state."}, 409)
            return self.respond({"status": decision})
        if self.path == "/api/reopen":
            case_id = data.get("id")
            if type(case_id) is not int or not 0 < case_id < 2**63:
                return self.respond({"error": "Enter a valid case ID."}, 400)
            with database() as db:
                cursor = db.execute("""
                    UPDATE cases SET status='pending', note='', reviewed=NULL
                    WHERE id=? AND status!='pending'
                """, (case_id,))
            if not cursor.rowcount:
                return self.respond({"error": "Only decided cases can be reopened."}, 409)
            return self.respond({"status": "pending"})
        return self.respond({"error": "Route not found."}, 404)


if __name__ == "__main__":
    port = int(os.environ.get("RELAYDESK_PORT", "8000"))
    print(f"RelayDesk is running at http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
