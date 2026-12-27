"""Bounded, read-only replanning for trusted domain code."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Generic, TypeVar
from .contracts import Invalid, State

T = TypeVar("T")


@dataclass(frozen=True)
class SearchResult(Generic[T]):
    candidate: T | None
    attempts: list[State]


def search(
    initial: T,
    inspect: Callable[[T], list[str]],
    replan: Callable[[T, list[str]], Iterable[T]],
    *,
    budget: int = 8,
) -> SearchResult[T]:
    """Check the original goal, then ordered repairs. Stop at the first fit."""
    if type(budget) is not int or not 1 <= budget <= 64:
        raise Invalid("探索上限が不正です。")
    attempts: list[State] = []
    seen: list[T] = []
    generated = 0

    def visit(item: T, remaining: int) -> T | None:
        nonlocal generated
        if remaining <= 0 or item in seen:
            return None
        seen.append(item)
        reasons = inspect(item)
        attempts.append({"step": len(attempts) + 1, "reasons": list(reasons)})
        if not reasons:
            return item
        if remaining > 1:
            options = iter(replan(item, reasons.copy()))
            while generated < budget * 4 and len(seen) < budget:
                try:
                    option = next(options)
                except StopIteration:
                    break
                generated += 1
                if option in seen:
                    continue
                found = visit(option, budget - len(seen))
                if found is not None:
                    return found
        return None

    return SearchResult(visit(initial, budget), attempts)
