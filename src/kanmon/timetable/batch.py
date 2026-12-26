"""Enumerate complete schedules before comparing time and room preferences."""

from itertools import product
from .venue import ROOMS, Slot, TALKS, STEP
from .planning import Invalid, dump, validate_shape
from .rules import gate


def check_group(contract, changes):
    d, c = contract["delegation"], contract["constraints"]
    if set(changes) != set(c["targets"]):
        raise Invalid("委任された対象が異なります。")
    for k, s in changes.items():
        goal = c["targets"][k]
        if "windows" in c:
            lo, hi = c["windows"][k]
            if not lo <= s.start <= hi or s.room != goal["room"]:
                raise Invalid("枠別の委任条件を超えています。")
            continue
        if (
            (s.start - goal["start"] + d["shift"]) * d["shift"] <= 0
            or abs(s.start - goal["start"])
            > min(d["tolerance"], c.get("per_target", {}).get(k, 15))
            or (k in c["fixed_rooms"] and s.room != goal["room"])
            or (k in c["exact_times"] and s.start != goal["start"])
        ):
            raise Invalid("複数枠の委任条件を超えています。")


def search(board, keys, shift, priority, policy, constraints=None):
    if (
        not isinstance(keys, list)
        or not 2 <= len(keys) <= 4
        or not all(isinstance(k, str) and k in TALKS for k in keys)
        or len(set(keys)) != len(keys)
        or type(shift) is not int
        or shift not in (-45, -30, -15, 15, 30, 45)
        or priority not in ("ask", "time", "room")
    ):
        raise Invalid("2〜4枠と移動幅、優先条件を指定してください。")
    wanted = {k: Slot(board[k].room, board[k].start + shift) for k in keys}
    validate_shape(board, wanted)
    rules: dict = {"fixed_rooms": [], "exact_times": [], "tolerance": 15, "per_target": {}}
    if constraints is not None:
        if not isinstance(constraints, dict) or not constraints.keys() <= rules.keys():
            raise Invalid("固定条件を確認してください。")
        rules.update(constraints)
    tol = rules.pop("tolerance")
    individual = rules.pop("per_target")
    if not isinstance(individual, dict) or any(
        k not in keys or type(v) is not int or v not in (0, 15) for k, v in individual.items()
    ):
        raise Invalid("枠別の許容幅を確認してください。")
    if (
        type(tol) is not int
        or tol not in (0, 15)
        or any(
            not isinstance(v, list)
            or not all(isinstance(k, str) and k in keys for k in v)
            or len(v) != len(set(v))
            for v in rules.values()
        )
    ):
        raise Invalid("固定条件を確認してください。")
    contract = dict(
        intent=dict(priority=priority),
        constraints=dict(
            **rules,
            per_target=individual,
            targets={k: dict(room=s.room, start=s.start) for k, s in wanted.items()},
        ),
        delegation=dict(shift=shift, tolerance=tol),
    )
    candidates = []
    for key in sorted(keys):
        target = wanted[key]
        candidates.append(
            [
                Slot(r, target.start + d)
                for r in ROOMS
                for d in (0, -STEP, STEP)
                if (shift + d) * shift > 0
                and abs(d) <= min(tol, individual.get(key, tol))
                and (not d or key not in rules["exact_times"])
                and (r == target.room or key not in rules["fixed_rooms"])
            ]
        )
    best: dict[str, tuple[tuple[int, int], dict[str, Slot], dict[str, object]]] = {}
    ties: dict[str, dict] = {}
    valid = 0
    checked = 0
    for slots in product(*candidates):
        checked += 1
        lookup = dict(zip(sorted(keys), slots, strict=True))
        moves = {k: lookup[k] for k in keys}
        if gate(board, moves, policy)[0]:
            continue
        valid += 1
        delay = sum(abs(s.start - wanted[k].start) for k, s in moves.items())
        rooms = sum(s.room != board[k].room for k, s in moves.items())
        for mode, score in [("time", (delay, rooms)), ("room", (rooms, delay))]:
            if mode in best and score == best[mode][0] and mode not in ties:
                first = best[mode][1]
                if any(s.start != first[k].start for k, s in moves.items()):
                    ties[mode] = dict(
                        mode="alternate",
                        delay=delay,
                        rooms=rooms,
                        yaml=dump(moves),
                        destinations={
                            k: dict(room=s.room, start=s.start) for k, s in moves.items()
                        },
                    )
            if mode not in best or score < best[mode][0]:
                ties.pop(mode, None)
                best[mode] = (
                    score,
                    moves,
                    dict(
                        mode=mode,
                        delay=delay,
                        rooms=rooms,
                        yaml=dump(moves),
                        destinations={
                            k: dict(room=s.room, start=s.start) for k, s in moves.items()
                        },
                    ),
                )
    trace = dict(
        contract=contract,
        keys=keys,
        shift=shift,
        priority=priority,
        checked=checked,
        valid=valid,
        requested=dump(wanted),
        options=[],
    )
    if not best:
        return wanted, trace
    if priority == "ask" and best["time"][1] != best["room"][1]:
        trace["options"] = [best[p][2] for p in ("time", "room")]
        return wanted, trace
    if priority == "ask" and "time" in ties:
        trace["options"] = [best["time"][2], ties["time"]]
        return wanted, trace
    return best["room" if priority == "room" else "time"][1], trace
