"""Translate a controlled request into explicit slot assignments."""

import re
import unicodedata
from dataclasses import replace
from .venue import Slot, ROOMS, TALKS, STEP


class Invalid(ValueError):
    """A request that cannot safely describe an edit."""


def clock(t):
    return f"{t // 60:02d}:{t % 60:02d}"


def minutes(t):
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t):
        raise Invalid("時刻を HH:MM で指定してください。")
    return int(t[:2]) * 60 + int(t[-2:])


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).strip().rstrip("。")).casefold()


def interpret(text, selected, board):
    if selected not in board:
        raise Invalid("時間割から対象を選んでください。")
    query = compact(text)
    keys = [selected]
    for key, talk in TALKS.items():
        m = re.match(
            r"(?:「"
            + re.escape(compact(talk.title))
            + r"」|"
            + re.escape(compact(talk.title))
            + r")(?:を|の開始を)",
            query,
        )
        if m:
            keys = [key]
            query = query[m.end() :]
            break
    else:
        group = re.match(r"([abc])室の全枠を", query)
        if group:
            keys = [k for k, v in board.items() if v.room == group[1].upper()]
            query = query[group.end() :]
    shift = re.fullmatch(
        r"([1-9]\d{0,2})分(?:間)?(後ろにずらして|後ろへ|遅らせて|前へ|前にずらして|早めて)", query
    )
    if shift:
        delta = int(shift[1]) * (-1 if shift[2].startswith(("早", "前")) else 1)
        return {k: replace(board[k], start=board[k].start + delta) for k in keys}
    if len(keys) == 1:
        key = keys[0]
        time = re.fullmatch(r"(\d{1,2}):(\d\d)(?:開始)?に(?:変更して|して|移動して)", query)
        if time:
            return {key: replace(board[key], start=minutes(f"{time[1].zfill(2)}:{time[2]}"))}
        for rid, room in ROOMS.items():
            if re.fullmatch(
                r"(?:"
                + compact(room.name)
                + "|"
                + rid.lower()
                + r"室)(?:へ|に)(?:移動して|移して)",
                query,
            ):
                return {key: replace(board[key], room=rid)}
    raise Invalid("対象と移動内容を確認してください。例「15分遅らせて」「Hall Aに移動して」")


def dump(changes):
    return "moves:\n" + "".join(
        f"  - talk: {k}\n    room: {s.room}\n    start: '{clock(s.start)}'\n"
        for k, s in changes.items()
    )


def parse(text, scope):
    """Read only the emitted, fixed-order YAML subset. No implicit type coercion."""
    lines = text.splitlines()
    if len(lines) != 1 + 3 * len(scope) or lines[0] != "moves:":
        raise Invalid("moves の枠数とインデントを維持してください。")
    changes = {}
    for i, k in enumerate(scope):
        row = "\n".join(lines[1 + i * 3 : 4 + i * 3])
        m = re.fullmatch(
            r"  - talk: ([a-z]+)\n    room: ([A-Z])\n    start: '([0-9]{2}:[0-9]{2})'", row
        )
        if not m or m[1] != k or m[2] not in ROOMS:
            raise Invalid(
                f"{i + 1}枠目の対象・会場・書式を確認してください。時刻は '15:00' の形式です。"
            )
        changes[k] = Slot(m[2], minutes(m[3]))
    return changes


def validate_shape(board, changes):
    if not changes or not changes.keys() <= board.keys():
        raise Invalid("変更する枠がありません。")
    for k, v in changes.items():
        if v.room not in ROOMS or v.start % STEP or not 0 <= v.start < 1440:
            raise Invalid("開始時刻は当日の15分単位で指定してください。")
        if board[k] == v:
            raise Invalid("現在と同じ枠が含まれています。移動先を変えてください。")
