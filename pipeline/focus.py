"""Focus status: baseline → current → target for each measure in plan/current.md (issue #5).

The baseline is never written into the plan (the plan is coach-authored, the bot only commits
data/). It is computed here from the measure definition:

- baseline = the first sample from `since` that reaches `min_n` (e.g. the first 6 rapid games);
- current  = everything after the baseline window, judged once it reaches `min_n` too.

Status: measuring (baseline not complete) → insufficient (current n < min_n) → met / improving /
no-change. `due` turns true on the Sunday of the `evaluate` week, when the coach decides.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from . import week
from .config import Config
from .fetch import iter_ndjson
from .frontmatter import split_front_matter
from .measures import Resolved, resolve, target_value
from .metrics import (
    DERIVED,
    REVIEWS_PATH,
    _write_json_if_changed,
    game_metrics,
    load_analyses,
    review_metrics,
)
from .plan import PLAN_PATH, Measure, Plan, measure_problems
from .review import latest_reviews

FOCUS_PATH = DERIVED / "focus.json"


def _week_start_ms(wk: str) -> int:
    d = week.week_start(wk)
    return int(datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp() * 1000)


def _value_n(resolved: Resolved) -> Callable[[list], tuple[float | None, int]]:
    """Function from a sample (games or retry attempts) to (metric value, n in its unit)."""
    key, sub = resolved.metric.value_key

    if resolved.source == "games":

        def f(games: list[dict]) -> tuple[float | None, int]:
            m = game_metrics(games)
            entry = m[key]
            n = entry["n"] if "n" in entry else m["n"]  # per-game metrics are counted in games
            return entry[sub], n

        return f

    def g(attempts: list[tuple[dict, bool]]) -> tuple[float | None, int]:
        entry = review_metrics([], attempts)[key]
        return entry[sub], entry["n"]

    return g


def split_baseline(
    sample: list, value_n: Callable[[list], tuple[float | None, int]], min_n: int
) -> tuple[list, list]:
    """Shortest prefix whose n reaches min_n (the baseline), and the rest (current)."""
    for k in range(1, len(sample) + 1):
        if value_n(sample[:k])[1] >= min_n:
            return sample[:k], sample[k:]
    return sample, []


def status(
    baseline: tuple[float | None, int],
    current: tuple[float | None, int],
    target: float | None,
    better: str,
    min_n: int,
) -> str:
    (b, bn), (c, cn) = baseline, current
    if bn < min_n or b is None:
        return "measuring"
    if cn < min_n or c is None or target is None:
        return "insufficient"

    def at_least_as_good(x: float, y: float) -> bool:
        return x <= y if better == "lower" else x >= y

    if at_least_as_good(c, target):
        return "met"
    if c != b and at_least_as_good(c, b):
        return "improving"
    return "no-change"


def measure_status(
    m: Measure, today: date, analyses: list[dict], reviews: list[dict]
) -> dict | None:
    resolved = resolve(m.metric)
    if resolved is None:
        return None
    since_ms = _week_start_ms(m.since)
    if resolved.source == "games":
        sample: list = [
            a for a in analyses if a["perf"] == resolved.perf and a["createdAt"] >= since_ms
        ]
        sample.sort(key=lambda a: a["createdAt"])
    else:
        sample = [(r, ok) for r, ok in week.retry_attempts(reviews) if r["at"] >= since_ms]
    min_n = next(iter(m.min_n.values()))
    value_n = _value_n(resolved)
    base_part, cur_part = split_baseline(sample, value_n, min_n)
    base, cur = value_n(base_part), value_n(cur_part)
    target = target_value(m.target.op, m.target.value, base[0])
    due_on = week.week_start(m.evaluate) + timedelta(days=6)
    return {
        "skill": m.skill,
        "metric": m.metric,
        "better": resolved.metric.better,
        "since": m.since,
        "evaluate": m.evaluate,
        "due": today >= due_on,
        "minN": m.min_n,
        "baseline": {"value": base[0], "n": base[1], "items": len(base_part)},
        "current": {"value": cur[0], "n": cur[1], "items": len(cur_part)},
        "target": {
            "op": m.target.op,
            "value": m.target.value,
            "resolved": round(target, 3) if target is not None else None,
        },
        "status": status(base, cur, target, resolved.metric.better, min_n),
    }


def build(
    cfg: Config, plan_text: str, today: date, analyses: list[dict], reviews: list[dict]
) -> dict:
    """Status of every valid measure. Never raises on a bad plan: this runs inside the bot's
    `metrics` step, and a crash there would drop that run's data commit. Measures that fail
    plan-check are listed under `invalid` instead."""
    reviews = latest_reviews(reviews)  # re-closed check-ins: latest row per position wins
    fm, _ = split_front_matter(plan_text)
    try:
        plan = Plan.model_validate(fm)
    except ValidationError:
        return {"asOf": today.isoformat(), "week": fm.get("week"), "measures": [], "error": True}
    measures, invalid = [], []
    for m in plan.measures:
        if problems := measure_problems(m, plan, cfg):
            invalid.append({"metric": m.metric, "skill": m.skill, "problems": problems})
        elif status := measure_status(m, today, analyses, reviews):
            measures.append(status)
    return {
        "asOf": today.isoformat(),
        "week": plan.week,
        "focus": plan.focus,
        "measures": measures,
        "invalid": invalid,
    }


def run(cfg: Config, today: date | None = None, plan_path: Path = PLAN_PATH) -> dict[str, int]:
    today = today or datetime.now(UTC).date()
    text = plan_path.read_text(encoding="utf-8") if plan_path.exists() else ""
    result = build(cfg, text, today, load_analyses(), list(iter_ndjson(REVIEWS_PATH)))
    written = int(_write_json_if_changed(FOCUS_PATH, result))
    return {
        "measures": len(result["measures"]),
        "invalid": len(result.get("invalid", [])),
        "written": written,
    }
