"""A human CLI and an optional, proposal-only MCP entry point."""

import argparse
import json
from pathlib import Path

from kanmon.core import Engine, Invalid
from .planning import assist, replan, PROMPT
from kanmon.local_model import LocalModel
from .domain import unique, Inventory, request, transfer, CAPACITY, REVIEW


def envelope(plan):
    return dict(
        sequence=plan["sequence"],
        request=plan["request"],
        delegation=plan.get("summary", {}),
        transfer=json.loads(plan["document"]),
    )


def edited(plan, text):
    try:
        data = json.loads(text, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise Invalid("JSON の形式を確認してください。") from None
    if isinstance(data, dict) and "transfer" in data:
        old = envelope(plan)
        old["transfer"] = data["transfer"]
        if json.dumps(old, sort_keys=True) != json.dumps(data, sort_keys=True):
            raise Invalid("版・依頼・委任条件は変更できません。")
        return json.dumps(data["transfer"])
    return text


def public(view):
    plan = view["plan"]
    return dict(
        revision=view["revision"],
        operation_id=view["operation_id"],
        balances=view["snapshot"],
        capacity=CAPACITY,
        review_at=REVIEW,
        plan={
            "limits": plan.get("summary", {}),
            "options": list(plan.get("options", {})),
            "answer": plan.get("selection"),
            "intent": plan.get("details", {}),
            **{
                k: plan[k]
                for k in ("sequence", "state", "issues", "effect", "reasons", "document")
            },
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
    auto = commands.add_parser("assist", help="数量を委任して試行")
    auto.add_argument("text")
    auto.add_argument("--mlx-path", type=Path, help="ローカル MLX モデルのディレクトリ")
    auto.add_argument("--source", choices=CAPACITY, required=True)
    auto.add_argument("--target", choices=CAPACITY, required=True)
    auto.add_argument("--maximum", type=int, required=True)
    auto.add_argument("--minimum", type=int, default=1)
    auto.add_argument("--partial", action="store_true", help="範囲内の減数を許可")
    again = commands.add_parser("replan", help="現在の委任条件内で再計画")
    again.add_argument("text")
    again.add_argument("--mlx-path", type=Path)
    restore = commands.add_parser("restore", help="直前の案から新しい版を作成")
    commands.add_parser("document", help="委任情報付きの編集用 JSON を表示")
    answer = commands.add_parser("answer", help="提案数量で試行")
    answer.add_argument("choice", choices=["accept"])
    edit = commands.add_parser("edit", help="編集済み JSON で再試行")
    edit.add_argument("file", type=Path)
    commit = commands.add_parser("commit", help="確認済みの版を反映")
    commit.add_argument("--actor", choices=["planner", "lead"], required=True)
    for command in (
        edit,
        again,
        restore,
        answer,
        commit,
        commands.add_parser("dismiss", help="取り下げ"),
    ):
        command.add_argument("--token", required=True, help="直前の表示にある版の token")
    args = parser.parse_args(argv)
    try:
        if args.operation == "mcp" and not args.db.is_file():
            parser.error("先に show で作成してください。")
        engine = Engine(args.db, Inventory(), require_context=True)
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
            case "assist" | "replan":
                model = None
                if args.mlx_path:
                    try:
                        local = LocalModel(args.mlx_path)
                    except Exception:
                        parser.error("MLX モデルの読み込みに失敗しました。")

                    def invoke(ctx):
                        return local.generate_json(PROMPT, ctx)

                    model = invoke
                if args.operation == "replan":
                    result = replan(engine, args.token, args.text, model=model)
                else:
                    result = assist(
                        engine,
                        engine.inspect()["token"],
                        args.text,
                        source=args.source,
                        target=args.target,
                        minimum=args.minimum,
                        maximum=args.maximum,
                        partial=args.partial,
                        model=model,
                    )
            case "restore":
                result = engine.restore(args.token)
            case "document":
                current = engine.inspect()["plan"]
                if not current:
                    parser.error("案がありません。")
                print(json.dumps(envelope(current), ensure_ascii=False, indent=2))
                return
            case "answer":
                result = engine.answer(args.token, args.choice)
            case "edit":
                view = engine.inspect()
                if not view["plan"] or view["token"] != args.token:
                    engine.deny("edit", "planner", "版を確認してください。")
                try:
                    text = edited(view["plan"], args.file.read_text(encoding="utf-8"))
                except Invalid as exc:
                    engine.deny("edit", "planner", str(exc))
                result = engine.revise(args.token, text)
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
