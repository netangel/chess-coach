"""Metrics a focus can be measured by (plan `measures`, issue #5).

A measure names a metric as `<perf>.<gameMetric>` (e.g. `rapid.gamesWithBlunderShare`) or
`reviews.<reviewMetric>`. Each metric declares its sample unit (what `min_n` counts) and which
direction is better. Targets are structured (`{op, value}`), never evaluated as code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, get_args

from .config import Perf

Op = Literal["sub", "add", "mul", "abs"]
Unit = Literal["games", "winning_games", "errors", "attempts"]


@dataclass(frozen=True)
class Metric:
    unit: Unit
    better: Literal["lower", "higher"]
    value_key: tuple[str, str]  # path into the game_metrics / review_metrics result


GAME_METRICS = {
    "gamesWithBlunderShare": Metric("games", "lower", ("gamesWithBlunderShare", "value")),
    "blundersPerGame": Metric("games", "lower", ("blundersPerGame", "total")),
    "errorsWhileWinning": Metric("winning_games", "lower", ("errorsWhileWinning", "value")),
    "conversionRate": Metric("winning_games", "higher", ("conversionRate", "value")),
    "timePressureErrorShare": Metric("errors", "lower", ("timePressureErrorShare", "value")),
}
REVIEW_METRICS = {
    "retrySuccessRate": Metric("attempts", "higher", ("retrySuccessRate", "value")),
}
# CLAUDE.md: never draw conclusions from fewer than 5 games
MIN_N_FLOOR = {"games": 5}


@dataclass(frozen=True)
class Resolved:
    source: Literal["games", "reviews"]
    perf: str | None
    name: str
    metric: Metric


def resolve(full_name: str) -> Resolved | None:
    prefix, _, name = full_name.partition(".")
    if prefix == "reviews" and name in REVIEW_METRICS:
        return Resolved("reviews", None, name, REVIEW_METRICS[name])
    if prefix in get_args(Perf) and name in GAME_METRICS:
        return Resolved("games", prefix, name, GAME_METRICS[name])
    return None


def known_metrics() -> list[str]:
    return [f"<perf>.{m}" for m in GAME_METRICS] + [f"reviews.{m}" for m in REVIEW_METRICS]


def target_value(op: Op, value: float, baseline: float | None) -> float | None:
    """The target in metric units; None while the baseline is unknown."""
    if op == "abs":
        return value
    if baseline is None:
        return None
    return {"sub": baseline - value, "add": baseline + value, "mul": baseline * value}[op]
