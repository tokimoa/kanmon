"""Local timetable UI and opt-in stdio server."""

import os
from .agent import OpenAI
from .policy import Policy
import argparse
import json
import secrets
import sqlite3
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .desk import Desk, Invalid

WEB = Path(__file__).with_name("web")
FILES = {
    "/": ("index.html", "text/html"),
    "/desk.js": ("desk.js", "text/javascript"),
    "/desk.css": ("desk.css", "text/css"),
}


def server(desk, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data, mime="application/json"):
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.route(False)

        def do_POST(self):
            self.route(True)

        def route(self, post):
            host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != host or (
                post and self.headers.get("Origin") != "http://" + host
            ):
                return self.send(403, {})
            if not post and self.path in FILES:
                name, mime = FILES[self.path]
                return self.send(200, (WEB / name).read_bytes(), mime)
            if not post and self.path == "/revision":
                try:
                    with desk.transaction() as db:
                        return self.send(
                            200,
                            db.execute(
                                "SELECT COALESCE(MAX(id),0) FROM journal WHERE outcome != 'denied'"
                            ).fetchone()[0],
                        )
                except sqlite3.Error:
                    return self.send(503, {})
            if self.path != "/desk":
                return self.send(404, {})
            try:
                payload = None
                if post:
                    size = int(self.headers.get("Content-Length", "0"))
                    if (
                        not 0 < size <= 8192
                        or self.headers.get_content_type() != "application/json"
                    ):
                        raise ValueError
                    payload = json.loads(self.rfile.read(size).decode())
                    if not isinstance(payload, dict):
                        raise ValueError
                    json.dumps(payload, ensure_ascii=False).encode()
                result = desk.handle(payload)
            except Invalid as exc:
                return self.send(409, {"error": str(exc)})
            except (ValueError, RecursionError):
                return self.send(400, {"error": "入力を確認してください。"})
            except sqlite3.Error:
                return self.send(
                    503, {"error": "DBの状態を確認できません。履歴を確認してください。"}
                )
            self.send(200, result)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["demo", "mcp"], nargs="?", default="demo")
    parser.add_argument("--new", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--openai-model", metavar="MODEL", help="Enable optional OpenAI planning")
    parser.add_argument("--policy", type=Path, help="JSON rules for a new desk")
    parser.add_argument("--desk", help="existing 12-character desk ID")
    parser.add_argument(
        "--root", type=Path, default=Path.cwd(), help="directory containing .kanmon-demo"
    )
    args = parser.parse_args()
    if args.mode == "mcp" and (
        not args.desk or args.new or args.policy or args.openai_model or args.port
    ):
        parser.error("mcp requires --desk ID and optionally --root DIR")
    if args.desk and args.new or args.policy and not args.new:
        parser.error("Use --policy with --new only")
    policy = None
    if args.policy:
        try:
            policy = Policy.parse(args.policy.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    model = None
    if args.openai_model:
        secret = os.getenv("OPENAI_API_KEY")
        if not secret:
            parser.error("OPENAI_API_KEY is required")
        model = OpenAI(args.openai_model, secret)
    root = args.root / ".kanmon-demo" / "kite"
    root.mkdir(parents=True, exist_ok=True)
    current = root / "current"
    key = args.desk or (
        secrets.token_hex(6) if args.new or not current.exists() else current.read_text().strip()
    )
    if len(key) != 12 or any(c not in "0123456789abcdef" for c in key):
        parser.error("Use --new")
    path = root / key / "desk.sqlite"
    if args.desk and not path.is_file():
        parser.error("Desk not found")
    desk = Desk(path, model, policy)
    if args.mode == "mcp":
        from .bridge import serve

        return serve(desk)
    with server(desk, args.port) as app:
        temp = root / (secrets.token_hex(8) + ".tmp")
        temp.write_text(key)
        temp.replace(current)
        print(f"Kanmon  http://127.0.0.1:{app.server_port}/  {key}  Ctrl-C", flush=True)
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
