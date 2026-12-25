"""Enumerate complete schedules before comparing time and room preferences."""

from itertools import product
from .venue import ROOMS, Slot, TALKS, STEP
from .planning import Invalid, dump, validate_shape
from .rules import gate


def search(board, keys, shift, priority, policy):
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
    candidates = []
    for key, target in wanted.items():
        candidates.append(
            [
                Slot(r, target.start + d)
                for r in ROOMS
                for d in (0, -STEP, STEP)
                if (shift + d) * shift > 0
            ]
        )
    best: dict[str, tuple[tuple[int, int], dict[str, Slot], dict[str, object]]] = {}
    valid = 0
    checked = 0
    for slots in product(*candidates):
        checked += 1
        moves = dict(zip(keys, slots, strict=True))
        if gate(board, moves, policy)[0]:
            continue
        valid += 1
        delay = sum(abs(s.start - wanted[k].start) for k, s in moves.items())
        rooms = sum(s.room != board[k].room for k, s in moves.items())
        for mode, score in [("time", (delay, rooms)), ("room", (rooms, delay))]:
            if mode not in best or score < best[mode][0]:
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
    return best["room" if priority == "room" else "time"][1], trace
