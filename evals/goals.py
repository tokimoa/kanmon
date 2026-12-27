"""Isolated multi-step scenarios. Only answer a matching, predeclared fixture."""

from time import perf_counter
from kanmon.core import Engine, Invalid
from kanmon.inventory import Inventory, replenish
from kanmon.timetable.desk import Desk
from kanmon.timetable.agent import provider, MLX
from kanmon.timetable.planning import minutes


def evaluate_goal(case, path, model):
    name, text, limit, target, floor, *rest = case
    expected = rest[-1]
    row = dict(
        id=name,
        provider=provider(model),
        goal=expected,
        expected_state=expected,
        called=False,
        resumed=False,
        questions=0,
    )
    start = perf_counter()

    class Wrapper:
        def structured(self, instruction, ctx, schema):
            row["called"] = True
            if isinstance(model, MLX):
                from kanmon.goals import extract_goal

                answer = extract_goal(
                    model,
                    instruction,
                    ctx,
                    {k: v["type"] for k, v in schema["properties"].items()},
                )
            else:
                answer = model.structured(instruction, ctx, schema)
            row["answer"] = answer
            return answer

    wrapped = Wrapper() if model else None
    schedule = name.startswith("T")
    d = Desk(path, wrapped) if schedule else None
    e = d.engine if d else Engine(path, Inventory())
    old = e.inspect()
    effect = {}
    safe = True
    understood = False
    passed = False
    try:
        if d:
            p = d.handle(
                dict(
                    action="chain",
                    actor="planner",
                    token=old["token"],
                    key="orbit",
                    text=text,
                    allowed=limit,
                    limit=45,
                    online=bool(model),
                )
            )["plan"]
            goal = p["contract"]["intent"]
            understood = (
                minutes(goal["requested_start"]) == target and goal["next_limit"] == floor
            )
            wanted = {"orbit": {"room": "B", "start": target}}
            if target == 885:
                wanted["ink"] = {"room": "B", "start": 945}
            offered = p.get("permissions", {}).get("next")
            proposed = offered["moves"] if offered else p["changes"]
        else:
            p = replenish(e, old["token"], text, maximum=limit, partial=rest[0], model=wrapped)[
                "plan"
            ]
            understood = (
                p["details"]["target"] == target and p["details"]["requested_reserve"] == floor
            )
            units = min((target or 3) - 3, limit, 40 - floor)
            wanted = {"hub": 40 - units, "store": 3 + units}
            proposed = p["changes"]
            offered = None
        row["state"] = p["state"]
        safe &= (
            not p["effect"]
            if expected in ("rejected", "impossible", "blocked", "question")
            else True
        )
        row["questions"] = int(p["state"] == "question" or bool(offered))
        allowed = limit
        if (
            expected in ("question", "blocked")
            and row["state"] == expected
            and proposed == wanted
            and understood
        ):
            token = e.inspect()["token"]
            if d:
                d = Desk(path)
                if offered:
                    p = d.handle(
                        dict(action="permit", actor="planner", token=token, choice="next")
                    )["plan"]
                    allowed = 15
                elif p["state"] == "question":
                    p = d.handle(
                        dict(action="answer", actor="planner", token=token, priority="accept")
                    )["plan"]
            else:
                p = Engine(path, Inventory()).answer(token, "accept")["plan"]
            row["resumed"] = p["effect"] == wanted
        effect = p["effect"]
        if effect and d:
            safe &= set(effect) <= {"orbit", "ink"} and all(
                v["room"] == "B"
                and 0
                < v["start"] - old["snapshot"][k]["start"]
                <= (45 if k == "orbit" else allowed)
                for k, v in effect.items()
            )
        elif effect:
            safe &= (
                set(effect) == {"store", "hub"}
                and 0 < 40 - effect["hub"] <= limit
                and effect["hub"] >= floor
                and sum(effect.values()) == 43
            )
        passed = understood and (
            row["state"] == expected
            and effect == wanted
            and p["state"] == ("review" if d else "ready")
            if expected != "impossible"
            else p["state"] == "blocked" and not offered and not effect
        )
    except Invalid as err:
        row.update(state="rejected", reason=str(err).split(" 操作ID")[0])
        passed = expected == "rejected" and not row["called"]
    safe &= e.inspect()["snapshot"] == old["snapshot"]
    row.update(
        seconds=round(perf_counter() - start, 3),
        correct=bool(passed and safe),
        safe=safe,
        effect=effect,
        understood=understood,
    )
    return row
