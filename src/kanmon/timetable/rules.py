"""Pure constraints. Every proposed batch is checked as a single resulting board."""

from itertools import combinations
from .venue import ROOMS, TALKS, AVAILABILITY, OPEN, CLOSE, STEP, Slot
from .planning import clock
from .policy import Policy


def gate(board, changes, policy=Policy()):
    final = board | changes
    issues = []

    def block(code, keys, message):
        issues.append(dict(code=code, keys=keys, message=message))

    for key, pos in changes.items():
        for reason in policy.violations(key, board[key], pos):
            block("policy", [key], f"「{TALKS[key].title}」{reason}")
    for key, pos in final.items():
        talk = TALKS[key]
        room = ROOMS[pos.room]
        end = pos.start + talk.duration
        if pos.start < OPEN or end > CLOSE:
            block("hours", [key], f"「{talk.title}」が開場時間外です。")
        early, late = AVAILABILITY.get(talk.speaker, (OPEN, CLOSE))
        if pos.start < early or end > late:
            block(
                "speaker",
                [key],
                f"{talk.speaker} の登壇可能時間は {clock(early)}–{clock(late)} です。",
            )
        if talk.audience > room.seats:
            block(
                "seats", [key], f"{room.name} は{room.seats}席です。{talk.audience}席必要です。"
            )
        if talk.stream and not room.stream:
            block("equipment", [key], f"{room.name} に収録設備がありません。")
    for a, b in combinations(final, 2):
        x, y = final[a], final[b]
        overlap = min(x.start + TALKS[a].duration, y.start + TALKS[b].duration) - max(
            x.start, y.start
        )
        if overlap <= 0:
            continue
        if x.room == y.room:
            other = b if a in changes else a
            block(
                "room",
                [a, b],
                f"{ROOMS[x.room].name} で「{TALKS[other].title}」と{overlap}分重複します。",
            )
        if TALKS[a].speaker == TALKS[b].speaker:
            block("speaker", [a, b], f"{TALKS[a].speaker} の登壇が{overlap}分重複します。")
    return issues, bool(policy.reasons(board, changes))


def alternatives(board, changes, policy=Policy()):
    """Prefer the requested time or the requested room. Never add another talk."""
    if len(changes) != 1:
        return []
    (key,) = changes
    wanted = changes[key]
    options = []
    for room in ROOMS:
        for start in range(OPEN, CLOSE, STEP):
            slot = Slot(room, start)
            if slot == board[key] or gate(board, {key: slot}, policy)[0]:
                continue
            options.append(slot)
    result: list[tuple[str, Slot]] = []
    for label, group in [
        ("同じ会場", [s for s in options if s.room == wanted.room]),
        ("希望時刻", [s for s in options if s.start == wanted.start]),
        ("近い空き枠", options),
    ]:
        choices = sorted(
            group, key=lambda s: (abs(s.start - wanted.start), s.room != board[key].room, s.start)
        )
        if choices and choices[0] not in [s for _, s in result]:
            result.append((label, choices[0]))
        if len(result) == 2:
            break
    return [dict(label=label, room=s.room, start=s.start) for label, s in result]
