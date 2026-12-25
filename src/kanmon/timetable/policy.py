"""Declarative, additive restrictions, fixed when a desk is created."""

from dataclasses import dataclass
import json

from .venue import TALKS, ROOMS
from .planning import Invalid


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError
        result[key] = value
    return result


@dataclass(frozen=True)
class Policy:
    freeze: tuple[str, ...] = ()
    forbid_destinations: tuple[str, ...] = ()
    review_room_change: bool = False
    review_at_count: int = 11
    max_shift: int = 300

    @classmethod
    def parse(cls, raw):
        try:
            obj = json.loads(raw, object_pairs_hook=unique)
            if not isinstance(obj, dict) or set(obj) != set(cls.__dataclass_fields__):
                raise ValueError
            for k, source in [("freeze", set(TALKS)), ("forbid_destinations", set(ROOMS))]:
                values = obj[k]
                if (
                    type(values) is not list
                    or not all(v in source for v in values)
                    or len(set(values)) != len(values)
                ):
                    raise ValueError
                obj[k] = tuple(values)
            for k, limit in [("review_at_count", len(TALKS) + 1), ("max_shift", 300)]:
                if type(obj[k]) is not int or not 1 <= obj[k] <= limit:
                    raise ValueError
            if type(obj["review_room_change"]) is not bool:
                raise ValueError
            return cls(**obj)
        except (ValueError, TypeError, RecursionError):
            raise Invalid("ルールのキー・型・範囲・対象を確認してください。") from None

    def reasons(self, board, changes):
        result = []
        if any(TALKS[k].announced for k in changes):
            result.append("告知済み")
        if len(changes) >= self.review_at_count:
            result.append(f"{self.review_at_count}枠以上")
        if self.review_room_change and any(s.room != board[k].room for k, s in changes.items()):
            result.append("会場変更")
        return result

    def violations(self, key, old, new):
        if key in self.freeze:
            yield "移動禁止"
        if new.room != old.room and new.room in self.forbid_destinations:
            yield f"{new.room}室への移動禁止"
        if abs(old.start - new.start) > self.max_shift:
            yield f"移動幅の上限は{self.max_shift}分"
