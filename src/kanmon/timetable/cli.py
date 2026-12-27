"""Local timetable UI and opt-in stdio server."""

import os
from .agent import OpenAI, MLX
from kanmon.core import operation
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
        server: ThreadingHTTPServer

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
            if not post and self.path.startswith("/receipt/"):
                try:
                    return self.send(200, desk.engine.receipt(self.path.split("/")[-1]))
                except sqlite3.Error:
                    return self.send(503, {"outcome": "unknown"})
            if not post and self.path == "/revision":
                try:
                    return self.send(200, desk.engine.last_change())
                except sqlite3.Error:
                    return self.send(503, {})
            if self.path != "/desk":
                return self.send(404, {})
            identifier = self.headers.get("X-Operation-Id") or secrets.token_hex(16)
            try:
                payload = None
                if post:
                    size = int(self.headers.get("Content-Length", "0"))
                    if (
                        not 0 < size <= 65536
                        or self.headers.get_content_type() != "application/json"
                    ):
                        raise ValueError
                    payload = json.loads(self.rfile.read(size).decode())
                    if not isinstance(payload, dict):
                        raise ValueError
                    json.dumps(payload, ensure_ascii=False).encode()
                if post:
                    with operation(identifier):
                        result = desk.handle(payload)
                else:
                    result = desk.handle()
            except Invalid as exc:
                return self.send(409, {"error": str(exc), "operation_id": identifier})
            except (ValueError, RecursionError):
                return self.send(400, {"error": "入力を確認してください。"})
            except sqlite3.Error:
                return self.send(
                    503,
                    {
                        "error": "結果不明。再送せず操作IDを照合してください。",
                        "operation_id": identifier,
                    },
                )
            self.send(200, result)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(
        epilog="在庫移動デモは kanmon inventory --help を参照してください。"
    )
    parser.add_argument("mode", choices=["demo", "mcp"], nargs="?", default="demo")
    parser.add_argument("--new", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    models = parser.add_mutually_exclusive_group()
    models.add_argument("--mlx-path", type=Path, help="Local MLX model directory")
    models.add_argument("--openai-model", metavar="MODEL", help="Enable optional OpenAI planning")
    parser.add_argument("--policy", type=Path, help="JSON rules for a new desk")
    parser.add_argument("--desk", help="existing 12-character desk ID")
    parser.add_argument(
        "--root", type=Path, default=Path.cwd(), help="directory containing .kanmon-demo"
    )
    args = parser.parse_args()
    if args.mode == "mcp" and (
        not args.desk
        or args.new
        or args.policy
        or args.openai_model
        or args.mlx_path
        or args.port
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
    model: MLX | OpenAI | None = None
    if args.mlx_path:
        try:
            model = MLX(args.mlx_path)
        except ImportError:
            parser.error("Install mlx-lm in a separate Apple Silicon environment")
        except Exception:
            parser.error("MLX モデルの読み込みに失敗しました。")
    if args.openai_model:
        secret = os.getenv("OPENAI_API_KEY")
        if not secret:
            parser.error("OPENAI_API_KEY is required")
        model = OpenAI(args.openai_model, secret)
    if model is not None:
        model.hybrid = True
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
    try:
        desk = Desk(path, model, policy)
    except Invalid as exc:
        parser.error(str(exc))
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
