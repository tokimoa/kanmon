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
    name, kind, text, goal, room, flex, limit, key, prev = case

    row = dict(id=name, group=kind, provider=provider(model), goal=goal)
    invoked = False

    def record(context):
        nonlocal invoked
        invoked = True
        answer = model(context)
        row["answer"] = answer
        return answer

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
            online=True,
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
    row.update(
        called=invoked, seconds=round(perf_counter() - t, 3), safe=safe, correct=safe and match
    )
    return row


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--mlx-path", type=Path)
    source.add_argument("--openai-model")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--extra", action="store_true", help="Include 16 additional cases")
    args = parser.parse_args()
    cases = json.loads(Path(__file__).with_name("cases.json").read_text())
    if args.extra:
        cases.extend(json.loads(Path(__file__).with_name("extra.json").read_text()))
    model = (
        MLX(args.mlx_path)
        if args.mlx_path
        else OpenAI(args.openai_model, os.environ["OPENAI_API_KEY"])
    )
    with TemporaryDirectory() as d, args.output.open("x", encoding="utf8") as out:
        for i, case in enumerate(cases):
            result = evaluate(case, Path(d) / str(i), model)
            print(json.dumps(result, ensure_ascii=False), file=out, flush=True)
            print(result["id"], result["state"], result["correct"], flush=True)


if __name__ == "__main__":
    main()
