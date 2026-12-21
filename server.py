"""Loopback-only browser demo. Run with python server.py."""

import argparse
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from secrets import compare_digest, token_urlsafe
import sqlite3
from threading import Lock
from time import monotonic

from assistant import Assistant
from model import OpenAIInterpreter
from storage import ROOT, SEED, Store

WEB = ROOT / "web"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/styles.css": ("styles.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
SESSION_SECONDS = 8 * 60 * 60


class DemoServer(ThreadingHTTPServer):
    def __init__(self, port, assistant):
        super().__init__(("127.0.0.1", port), Handler)
        self.assistant = assistant
        self.codes = {user["id"]: token_urlsafe(9) for user in SEED["users"]}
        self.sessions = {}
        self.session_lock = Lock()

    def session(self, cookie):
        with self.session_lock:
            value = self.sessions.get(cookie)
            return value[0] if value and value[1] > monotonic() else None

    def sign_in(self, user_id, code, previous):
        expected = self.codes.get(user_id)
        if expected is None or not code.isascii() or not compare_digest(expected, code):
            return None
        token = token_urlsafe(32)
        with self.session_lock:
            now = monotonic()
            self.sessions = {key: value for key, value in self.sessions.items()
                             if value[1] > now and key != previous}
            self.sessions[token] = (user_id, now + SESSION_SECONDS)
        return token


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, mime, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'")
        if cookie is not None:
            age = SESSION_SECONDS if cookie else 0
            self.send_header("Set-Cookie", f"desk_session={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={age}")
        self.end_headers()
        self.wfile.write(body)

    def json(self, data, status=HTTPStatus.OK, cookie=None):
        self.reply(status, json.dumps(data, ensure_ascii=False).encode(), "application/json", cookie)

    def cookie(self):
        cookies = SimpleCookie(self.headers.get("Cookie", ""))
        value = cookies.get("desk_session")
        return value.value if value else None

    def allowed_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self.allowed_host():
            return self.json({"error": "Open the app using its local address."}, HTTPStatus.FORBIDDEN)
        if self.path in ASSETS:
            filename, mime = ASSETS[self.path]
            return self.reply(HTTPStatus.OK, (WEB / filename).read_bytes(), mime)
        if self.path == "/api/state":
            owner = self.server.session(self.cookie())
            if owner:
                return self.json(self.server.assistant.state(owner))
            return self.json({"error": "Sign in to continue."}, HTTPStatus.UNAUTHORIZED)
        self.json({"error": "Page not found."}, HTTPStatus.NOT_FOUND)

    def do_POST(self):
        origin = self.headers.get("Origin")
        if (not self.allowed_host() or self.headers.get("Sec-Fetch-Site") == "cross-site"
                or (origin and origin != f"http://{self.headers['Host']}")):
            return self.json({"error": "Use the local app to make changes."}, HTTPStatus.FORBIDDEN)
        if self.headers.get_content_type() != "application/json":
            return self.json({"error": "Expected a JSON body."}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            return self.json({"error": "Invalid request body."}, HTTPStatus.BAD_REQUEST)
        current = self.cookie()
        if self.path == "/api/login":
            user_id, code = data.get("user_id"), data.get("code")
            token = self.server.sign_in(user_id, code, current) if isinstance(user_id, str) and isinstance(code, str) else None
            if token:
                return self.json({"ok": True}, cookie=token)
            return self.json({"error": "Use the matching demo code printed at startup."}, HTTPStatus.UNAUTHORIZED)
        owner = self.server.session(current)
        if not owner:
            return self.json({"error": "Sign in to continue."}, HTTPStatus.UNAUTHORIZED)
        if self.path == "/api/logout":
            with self.server.session_lock:
                self.server.sessions.pop(current, None)
            return self.json({"ok": True}, cookie="")
        if self.path != "/api/action":
            return self.json({"error": "Page not found."}, HTTPStatus.NOT_FOUND)
        operation, text, token = (data.get("operation"), data.get("message", ""), data.get("token", ""))
        if (operation not in ("chat", "approve", "retry", "simulate") or not isinstance(text, str)
                or not isinstance(token, str) or len(text) > 2000 or (operation == "chat" and not text.strip())):
            return self.json({"error": "Invalid action."}, HTTPStatus.BAD_REQUEST)
        try:
            result = self.server.assistant.handle(owner, operation, text.strip(), token)
        except sqlite3.Error:
            return self.json({"error": "Storage could not save this operation. Reload and try again."}, HTTPStatus.SERVICE_UNAVAILABLE)
        return self.json(result)


def main():
    parser = argparse.ArgumentParser(description="Run the local Desk Assistant assessment demo.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default=str(ROOT / "data" / "desk.sqlite3"))
    parser.add_argument("--reset", action="store_true", help="Clear and reseed this database, then exit.")
    parser.add_argument("--llm", action="store_true", help="Enable optional OpenAI interpretation for unsupported phrasing.")
    args = parser.parse_args()
    interpreter = None
    if args.llm:
        api_key, model = os.environ.get("OPENAI_API_KEY"), os.environ.get("OPENAI_MODEL")
        if not api_key or not model:
            parser.error("--llm requires OPENAI_API_KEY and OPENAI_MODEL.")
        interpreter = OpenAIInterpreter(api_key, model)
    store = Store(args.db)
    if args.reset:
        with store.connection(write=True) as db:
            for table in ("messages", "contexts", "drafts", "reminders", "meetings", "contacts", "documents", "users"):
                db.execute(f"DELETE FROM {table}")
        store.seed()
        print(f"Sample data reset in {store.path}.")
        return
    store.seed()
    with DemoServer(args.port, Assistant(store, interpreter=interpreter)) as server:
        print(f"Desk Assistant is running at http://127.0.0.1:{server.server_port}", flush=True)
        for user in SEED["users"]:
            print(f"{user['name']} ({user['id']}): {server.codes[user['id']]}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
