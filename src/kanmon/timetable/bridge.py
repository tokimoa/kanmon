"""Minimal stdio capabilities. Never give the client a web token or history."""

import json
from .planning import Invalid


def public(view):
    plan = view["plan"]
    return dict(
        revision=view["revision"]
        if "revision" in view
        else (view["log"][0]["id"] if view["log"] else 0),
        operation_id=view.get("operation_id"),
        board=view["board"],
        talks=view["talks"],
        rooms=view["rooms"],
        policy=view["policy"],
        plan={
            k: plan[k]
            for k in (
                "sequence",
                "state",
                "scope",
                "yaml",
                "issues",
                "effect",
                "summary",
                "reasons",
                "choices",
            )
            if k in plan
        }
        if plan
        else None,
    )


def serve(desk):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        raise SystemExit("Install the mcp extra: uv sync --frozen --extra mcp") from None

    app = FastMCP(
        "Kanmon",
        instructions="Schedule proposals only. Ask a human to open the desk to answer, approve or apply. Never infer approval.",
    )

    def submit(revision, **fields):
        try:
            return json.dumps(public(desk.submit(revision, **fields)), ensure_ascii=False)
        except Invalid as exc:
            raise ValueError(str(exc)) from None

    @app.tool()
    def inspect_schedule() -> str:
        """Read a snapshot. Times are JST minutes after midnight. Check state before proposing."""
        return json.dumps(
            public(desk.agent_view(desk.engine.inspect_agent())), ensure_ascii=False
        )

    @app.tool()
    def plan_group(
        revision: int,
        keys: list[str],
        shift: int,
        fixed_rooms: list[str] | None = None,
        exact_times: list[str] | None = None,
        tolerance: int = 15,
        per_target: dict[str, int] | None = None,
    ) -> str:
        """Save a proposal for 2-4 talks, shifting by +/-15, 30 or 45 minutes.
        Allow alternate rooms and up to 15 minutes deviation in the same direction.
        On question or review, stop for the human. No execution."""
        return submit(
            revision,
            keys=keys,
            shift=shift,
            priority="ask",
            constraints=dict(
                fixed_rooms=fixed_rooms or [],
                exact_times=exact_times or [],
                tolerance=tolerance,
                per_target=per_target or {},
            ),
        )

    @app.tool()
    def propose_yaml(revision: int, keys: list[str], yaml: str) -> str:
        """Propose 1-4 moves in key order. Format: moves:\n  - talk: orbit\n    room: A\n    start: '14:45'. Never applies."""
        return submit(revision, keys_yaml=keys, text=yaml)

    app.run(transport="stdio")
