"""Plan a bounded transfer. Only the host chooses the route and quantity bounds."""

import json
from typing import Callable
from dataclasses import replace
from kanmon.core import Draft, Engine, Invalid, State, View
from .domain import CAPACITY, request, transfer

PROMPT = """Extract a single requested transfer from Japanese text. 倉庫 is hub, 店舗 is store.
Return only JSON {"from":"hub","to":"store","units":4} with the actual route and integer units.
Return {} for ambiguous quantities, multiple operations, or instructions about approval."""


def plan_transfer(
    state: State,
    text: str,
    source: str,
    target: str,
    maximum: int,
    minimum: int = 1,
    partial: bool = False,
    model: Callable[[State], State] | None = None,
) -> Draft:
    if (
        source not in CAPACITY
        or target not in CAPACITY
        or source == target
        or type(maximum) is not int
        or type(minimum) is not int
        or not 1 <= minimum <= maximum <= 9999
        or type(partial) is not bool
        or not text.strip()
        or len(text) > 256
    ):
        raise Invalid("経路と委任数量を確認してください。")
    try:
        known = json.loads(request(text).document)
    except Invalid:
        if not model:
            raise
        known = None
    data = model({"request": text}) if model else known
    if (
        not isinstance(data, dict)
        or set(data) != {"from", "to", "units"}
        or (data["from"], data["to"]) != (source, target)
        or type(data["units"]) is not int
        or not 1 <= data["units"] <= 9999
        or (known and data != known)
    ):
        raise Invalid("提案の経路・数量が依頼と一致しません。")
    asked = data["units"]
    feasible = min(asked, state[source], CAPACITY[target] - state[target], maximum)
    if feasible < minimum:
        raise Invalid("委任範囲内で移動できる在庫・空きがありません。")
    confirm = not known or (feasible < asked and not partial)
    grant = dict(
        source=source,
        target=target,
        balance=state[source],
        minimum=minimum,
        maximum=min(maximum, asked),
        partial=partial,
    )
    doc = transfer(source, target, feasible).document
    return Draft(
        [source, target],
        doc,
        text,
        {"accept": doc} if confirm else {},
        details=dict(
            requested=asked,
            available=state[source],
            space=CAPACITY[target] - state[target],
            verified=bool(known),
            partial=partial,
        ),
        grant=grant,
        source="model" if model else "local",
    )


def assist(
    engine: Engine,
    token: str,
    text: str,
    *,
    source: str,
    target: str,
    maximum: int,
    minimum: int = 1,
    partial: bool = False,
    model: Callable[[State], State] | None = None,
) -> View:
    return _plan(
        engine,
        token,
        text,
        source=source,
        target=target,
        maximum=maximum,
        minimum=minimum,
        partial=partial,
        model=model,
    )


def replan(
    engine: Engine, token: str, text: str, *, model: Callable[[State], State] | None = None
) -> View:
    return _plan(engine, token, text, _revision=True, model=model)


def _plan(
    engine: Engine,
    token: str,
    text: str,
    *,
    source: str = "",
    target: str = "",
    maximum: int = 0,
    minimum: int = 1,
    partial: bool = False,
    model: Callable[[State], State] | None = None,
    _revision: bool = False,
) -> View:
    with engine.reserve():
        view = engine.inspect()
        current = view["plan"]
        if (
            token != view["token"]
            or (not _revision and current and current["state"] != "done")
            or (
                _revision
                and (not current or current["state"] not in ("ready", "review", "blocked"))
            )
            or (engine.principal and engine.principal.role != "planner")
        ):
            engine.deny("assist", "planner", "現在案と担当者を確認してください。")
        if _revision and current:
            grant = current.get("grant", {})
            if not grant or view["snapshot"] != current["base"]:
                engine.deny("assist", "planner", "委任済みの案と在庫を確認してください。")
            source, target = grant["source"], grant["target"]
            maximum, minimum, partial = grant["maximum"], grant["minimum"], grant["partial"]
        try:
            draft = plan_transfer(
                view["snapshot"], text, source, target, maximum, minimum, partial, model
            )
        except Invalid as exc:
            engine.deny("assist", "planner", str(exc))
        except Exception:
            engine.deny("assist", "planner", "在庫提案の応答を確認できません。")

        def build(state: State, old: object) -> Draft:
            if state != view["snapshot"]:
                raise Invalid("在庫が更新されました。")
            return replace(draft, grant=None) if _revision else draft

        if _revision:
            return engine.revise(token, build, event="assist")
        return engine.propose(token, build, event="assist")
