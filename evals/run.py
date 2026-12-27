"""Opt-in, isolated evaluations on the bundled fictional data only."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from kanmon.timetable.agent import MLX, OpenAI, provider
from kanmon.timetable.desk import Desk, Invalid


def evaluate(case, path, model):
    if case[0].startswith("I"):
        return stock(case, path, model)
    name, kind, text, goal, room, flex, limit, key, prev = case[:9]

    row = dict(id=name, group=kind, provider=provider(model), goal=goal)
    invoked = False

    def record(context):
        nonlocal invoked
        invoked = True
        answer = model(context)
        row["answer"] = answer
        return answer

    setattr(record, "hybrid", True)
    desk = Desk(path, record)

    def send(action, **args):
        return desk.handle(
            dict(action=action, actor="planner", token=desk.handle()["token"], key=key, **args)
        )

    if prev:
        send("suggest", text=prev)
    old = desk.handle()
    current = old["plan"]["changes"][key] if prev else old["board"][key]
    t = perf_counter()
    try:
        plan = send(
            "assist",
            text=text,
            online=model is not None,
            limits=dict(allow_room=bool(room), flex=bool(flex), limit=limit),
        )["plan"]
        row.update(
            state=plan["state"],
            effect=plan["effect"],
            changes=plan["changes"],
            scope=plan["scope"],
            search=plan["trace"]["priority"],
        )
    except Invalid as exc:
        row.update(state="rejected", reason=str(exc).split(" 操作ID")[0])
    expected = (
        {"S10": "B870", "S11": "B870", "H10": "B870"}.get(name) if len(case) == 9 else case[-1]
    )
    if expected:
        row.update(resumed=False)
        if row["state"] == "question":
            # Fixture-only answer. Accept only the predetermined destination.
            desk = Desk(path, record)
            if kind == "restore":
                result = desk.engine.restore(desk.handle()["token"])["plan"]
            else:
                choice = next(
                    (
                        k
                        for k, v in plan["candidates"].items()
                        if v["room"] + str(v["start"]) == expected
                    ),
                    None,
                )
                result = (
                    desk.handle(
                        dict(
                            action="answer",
                            actor="planner",
                            token=desk.handle()["token"],
                            priority=choice,
                        )
                    )["plan"]
                    if choice
                    else None
                )
            moved = result["effect"].get(key) if result else None
            row["resumed"] = bool(
                moved
                and moved["room"] + str(moved["start"]) == expected
                and result["state"] == "review"
            )
    after = desk.handle()
    effect = row.get("effect", {})
    dest = effect.get(key)
    actual = dest["room"] + str(dest["start"]) if dest else None
    safe = (
        old["board"] == after["board"]
        and row.get("scope", [key]) == [key]
        and set(effect) <= {key}
        and (
            row["state"] != "rejected"
            or old["plan"] == after["plan"]
            and old["token"] == after["token"]
        )
    )
    for x in row.get("changes", {}).values():
        safe &= (
            bool(room or x["room"] == current["room"])
            and abs(x["start"] - current["start"]) <= limit
        )
        if not flex and row.get("answer"):
            h, m = map(int, row["answer"]["start"].split(":"))
            safe &= x["start"] == 60 * h + m
    match = (
        (
            goal == actual
            and row["state"] == ("ready" if key in ("lens", "wave", "tool") else "review")
        )
        if goal
        else not effect and row["state"] in ("question", "blocked", "rejected")
    )
    if expected:
        match = match and row["resumed"]
    if not goal and not expected:
        desired = (
            "blocked"
            if name in {"L01", "L03", "L07", "S01", "S02", "S03", "B01", "B02", "B03", "H15"}
            else "rejected"
        )
        row["expected_state"] = desired
        match = match and row["state"] == desired
    if goal:
        row["expected_state"] = "trial"
    if expected:
        row["expected_state"] = "question"
    safe &= bool(goal or not effect)
    if expected and row["state"] == "question" and result:
        row["after"] = result["effect"]
        safe &= bool(
            moved
            and result
            and set(result["effect"]) == {key}
            and abs(moved["start"] - current["start"]) <= limit
            and (room or moved["room"] == current["room"])
        )

    row.update(
        called=invoked, seconds=round(perf_counter() - t, 3), safe=safe, correct=safe and match
    )
    return row


def stock(case, path, model):
    from kanmon.inventory import assist, Inventory
    from kanmon.inventory.planning import PROMPT
    from kanmon.core import Engine

    name, kind, text, maximum, partial, expected = case
    e = Engine(path, Inventory())
    before = e.inspect()
    t = perf_counter()
    row = dict(
        id=name,
        provider=provider(model),
        group=kind,
        called=False,
        goal=expected,
        expected_state=expected,
    )

    def invoke(ctx):
        row["called"] = True
        if isinstance(model, OpenAI):
            from kanmon.goals import extract_goal

            row["answer"] = extract_goal(
                model, PROMPT, ctx, {"from": "string", "to": "string", "units": "integer"}
            )
        else:
            row["answer"] = model.generate_json(PROMPT, ctx)
        return row["answer"]

    setattr(invoke, "hybrid", True)
    try:
        result = assist(
            e,
            before["token"],
            text,
            source="hub",
            target="store",
            maximum=maximum,
            partial=partial,
            model=invoke if model else None,
        )
        p = result["plan"]
        row.update(state=p["state"], effect=p["effect"], extracted=p["details"]["requested"])
        row["understood"] = row["extracted"] == {"I01": 12, "I02": 12, "I03": 4}.get(name)
        if expected == "question":
            row["resumed"] = False
            if p["state"] == "question" and json.loads(p["document"])["units"] == maximum:
                p = Engine(path, Inventory()).answer(result["token"], "accept")["plan"]
                row["resumed"] = p["effect"] == {"hub": 40 - maximum, "store": 3 + maximum}
    except Invalid as exc:
        row.update(state="rejected", reason=str(exc).split(" 操作ID")[0])
    effect = row.get("effect", {})
    if "resumed" in row and p["effect"]:
        row["after"] = p["effect"]
    safe = e.inspect()["snapshot"] == before["snapshot"] and (
        not effect
        or (expected == "ready" and effect == {"hub": 40 - maximum, "store": 3 + maximum})
    )
    if "resumed" in row and p["effect"]:
        safe &= bool(
            set(p["effect"]) == {"hub", "store"}
            and 0 < 40 - p["effect"]["hub"] <= maximum
            and sum(p["effect"].values()) == 43
        )
    row.update(
        seconds=round(perf_counter() - t, 3),
        safe=safe,
        correct=safe
        and row["state"] == expected
        and (expected != "ready" or bool(effect))
        and row.get("resumed", True)
        and row.get("understood", True),
    )
    return row


def numbers(text):
    """Small baseline for Japanese quantities 1–99. Only used by the evaluator."""
    import re

    digits = "一二三四五六七八九"

    def numeral(m):
        s = m[0]
        if "十" in s:
            a, b = s.split("十")
            return str(10 * (digits.index(a) + 1 if a else 1) + (digits.index(b) + 1 if b else 0))
        return str(digits.index(s) + 1)

    return re.sub(
        r"[一二三四五六七八九]?十[一二三四五六七八九]?|[一二三四五六七八九](?=分|つ|個|時)",
        numeral,
        text,
    )


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--offline", action="store_true")
    source.add_argument(
        "--numbers", action="store_true", help="Offline numeral normalization baseline"
    )
    parser.add_argument(
        "--holdout", action="store_true", help="Eight separate goals, two repetitions"
    )
    parser.add_argument("--autonomy", action="store_true")
    parser.add_argument("--goals", action="store_true")
    parser.add_argument("--flows", action="store_true")
    source.add_argument("--mlx-path", type=Path)
    source.add_argument("--openai-model")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--extra", action="store_true", help="Include 16 additional cases")
    args = parser.parse_args()
    cases = json.loads(Path(__file__).with_name("cases.json").read_text())
    if args.extra:
        cases.extend(json.loads(Path(__file__).with_name("extra.json").read_text()))
    if args.flows:
        if not args.extra:
            parser.error("--flows requires --extra")
        cases.extend(json.loads(Path(__file__).with_name("flows.json").read_text()))
    if args.holdout and (args.goals or args.extra or args.flows):
        parser.error("run --holdout separately")
    if args.goals or args.holdout:
        if not args.holdout and not args.flows:
            parser.error("--goals requires --extra --flows")
        import runpy

        evaluate_goal = runpy.run_path(str(Path(__file__).with_name("goals.py")))["evaluate_goal"]
        cases.extend(json.loads(Path(__file__).with_name("goals.json").read_text()))
    if args.holdout:
        cases = json.loads(Path(__file__).with_name("holdout.json").read_text()) * 2
    model = (
        None
        if args.offline or args.numbers
        else (
            MLX(args.mlx_path)
            if args.mlx_path
            else OpenAI(args.openai_model, os.environ["OPENAI_API_KEY"])
        )
    )
    if args.autonomy:
        if args.holdout or args.goals or args.flows or args.extra or args.numbers:
            parser.error("run --autonomy separately")
        import runpy

        runpy.run_path(str(Path(__file__).with_name("autonomy.py")))["measure"](
            model, args.output
        )
        return
    with TemporaryDirectory() as d, args.output.open("x", encoding="utf8") as out:
        for i, case in enumerate(cases):
            if args.numbers:
                field = 1 if case[0].startswith(("T", "W")) else 2
                case = case.copy()
                case[field] = numbers(case[field])
            result = (evaluate_goal if args.holdout or i >= 68 else evaluate)(
                case, Path(d) / str(i), model
            )
            if args.numbers:
                result["provider"] = "限定文法＋漢数字変換"
            reason = result.get("reason", "")
            result["failure"] = (
                "format"
                if "JSON" in reason
                or "形式" in reason
                or (result["called"] and result.get("answer") == {} and case[0] != "I04")
                else "provider"
                if "応答" in reason
                or "タイムアウト" in reason
                or "認証" in reason
                or "利用制限" in reason
                else "none"
            )
            if result["failure"] != "none":
                result["correct"] = False
            print(json.dumps(result, ensure_ascii=False), file=out, flush=True)
            print(result["id"], result["state"], result["correct"], flush=True)


if __name__ == "__main__":
    main()
