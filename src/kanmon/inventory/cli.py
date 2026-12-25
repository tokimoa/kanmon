"""A human CLI and an optional, proposal-only MCP entry point."""

import argparse
import json
from pathlib import Path

from kanmon.core import Engine, Invalid
from .domain import Inventory, request, transfer, CAPACITY, REVIEW


def public(view):
    plan = view["plan"]
    return dict(
        revision=view["revision"],
        operation_id=view["operation_id"],
        balances=view["snapshot"],
        capacity=CAPACITY,
        review_at=REVIEW,
        plan={
            k: plan[k] for k in ("sequence", "state", "issues", "effect", "reasons", "document")
        }
        if plan
        else None,
    )


def serve(engine):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        raise SystemExit("Install the mcp extra: uv sync --frozen --extra mcp") from None
    app = FastMCP("Kanmon Inventory")

    @app.tool()
    def inspect_inventory() -> str:
        """Read balances, limits, revision and the pending transfer."""
        return json.dumps(public(engine.inspect_agent()), ensure_ascii=False)

    @app.tool()
    def propose_transfer(revision: int, source: str, target: str, units: int) -> str:
        """Propose moving stock between hub and store. A person must confirm in the CLI."""
        return json.dumps(
            public(engine.submit(revision, transfer(source, target, units))), ensure_ascii=False
        )

    app.run(transport="stdio")


def run(argv):
    parser = argparse.ArgumentParser(
        prog="kanmon inventory", description="在庫移動のローカルデモ"
    )
    parser.add_argument("--db", type=Path, default=Path(".kanmon-demo/inventory.sqlite"))
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("show", help="現在の在庫、提案、版を確認")
    commands.add_parser("history", help="直近の操作を確認")
    commands.add_parser("receipt", help="操作IDで結果を確認").add_argument("id")
    commands.add_parser("mcp", help="提案専用の stdio サーバーを起動")
    commands.add_parser("propose", help="例 倉庫から店舗へ12個").add_argument("text")
    edit = commands.add_parser("edit", help="編集済み JSON で再試行")
    edit.add_argument("file", type=Path)
    commit = commands.add_parser("commit", help="確認済みの版を反映")
    commit.add_argument("--actor", choices=["planner", "lead"], required=True)
    for command in (edit, commit, commands.add_parser("dismiss", help="取り下げ")):
        command.add_argument("--token", required=True, help="直前の表示にある版の token")
    args = parser.parse_args(argv)
    try:
        if args.operation == "mcp" and not args.db.is_file():
            parser.error("先に show で作成してください。")
        engine = Engine(args.db, Inventory())
        match args.operation:
            case "receipt":
                print(json.dumps(engine.receipt(args.id)))
                return
            case "mcp":
                return serve(engine)
            case "propose":
                result = engine.propose(
                    engine.inspect()["token"], lambda state, previous: request(args.text)
                )
            case "edit":
                result = engine.revise(args.token, args.file.read_text(encoding="utf-8"))
            case "commit":
                result = engine.commit(args.token, actor=args.actor)
            case "dismiss":
                result = engine.dismiss(args.token)
            case "history":
                print(json.dumps(engine.inspect()["log"], ensure_ascii=False, indent=2))
                return
            case "show":
                result = engine.inspect()
    except (Invalid, OSError, UnicodeError) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(public(result), token=result["token"]), ensure_ascii=False, indent=2))
