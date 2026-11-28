"""Validate plan/current.md against the coaching rules in CLAUDE.md (DESIGN.md §8.3)."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .config import ROOT, Config
from .frontmatter import split_front_matter
from .measures import MIN_N_FLOOR, Op, known_metrics, resolve
from .taxonomy import load_taxonomy

PLAN_PATH = ROOT / "plan" / "current.md"
WEEK = re.compile(r"^\d{4}-W\d{2}$")
MAX_FOCUS = 2


class Item(BaseModel):
    title: str
    minutes: int | None = None
    count: int | None = None
    url: str | None = None
    rule: str | None = None
    instead_of: str | None = None  # replaces that day's daily item with this title
    steps: list[str] = Field(default_factory=list)  # short how-to, shown as a list

    @field_validator("url")
    @classmethod
    def https(cls, v: str | None) -> str | None:
        if v is not None and not v.startswith("https://"):
            raise ValueError("url must start with https://")
        return v


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Op  # sub: baseline − value, add: baseline + value, mul: baseline × value, abs: value
    value: float


class Measure(BaseModel):
    """Outcome measure for a focus area, written when the focus is chosen (issue #5)."""

    model_config = ConfigDict(extra="forbid")
    skill: str
    metric: str  # rapid.gamesWithBlunderShare, reviews.retrySuccessRate, … (measures.py)
    since: str  # ISO week the focus was chosen; the baseline starts here
    target: Target
    min_n: dict[str, int]  # one key: the metric's sample unit, e.g. {games: 6}
    evaluate: str  # ISO week of the keep/extend/switch decision


class DoneWhen(BaseModel):
    """Per-plan override of `week_done` in config.yaml."""

    model_config = ConfigDict(extra="forbid")
    min_games: int | None = None
    min_training_days: int | None = None
    min_focus_puzzles: int | None = None


class Plan(BaseModel):
    week: str
    focus: list[str]
    daily: list[Item]
    weekly: list[Item] = Field(default_factory=list)
    minimum_day: str
    done_when: DoneWhen | None = None
    measures: list[Measure] = Field(default_factory=list)


def week_index(week: str) -> int:
    """Monotonic week number, for comparing ISO weeks across years."""
    year, w = week.split("-W")
    return date.fromisocalendar(int(year), int(w), 1).toordinal() // 7


def measure_problems(m: Measure, plan: Plan, cfg: Config) -> list[str]:
    where = f"measure {m.metric!r}"
    problems = []
    if m.skill not in plan.focus:
        problems.append(f"{where}: skill {m.skill!r} is not a focus of this plan")
    resolved = resolve(m.metric)
    if resolved is None:
        problems.append(f"{where}: unknown metric, expected one of {', '.join(known_metrics())}")
    elif set(m.min_n) != {resolved.metric.unit}:
        problems.append(f"{where}: min_n must have exactly one key, {resolved.metric.unit!r}")
    for unit, n in m.min_n.items():
        floor = MIN_N_FLOOR.get(unit, 1)
        if n < floor:
            problems.append(f"{where}: min_n {unit} is {n}, must be ≥ {floor}")
    bad_weeks = [w for w in (m.since, m.evaluate) if not WEEK.match(w)]
    problems += [f"{where}: {w!r} is not an ISO week like 2026-W49" for w in bad_weeks]
    if not bad_weeks:
        span = week_index(m.evaluate) - week_index(m.since)
        if span < cfg.training.focus_duration_weeks:
            problems.append(
                f"{where}: evaluate {m.evaluate} is less than "
                f"{cfg.training.focus_duration_weeks} weeks after since {m.since}"
            )
        if WEEK.match(plan.week) and week_index(m.since) > week_index(plan.week):
            problems.append(f"{where}: since {m.since} is after the plan week {plan.week}")
    return problems


def check(text: str, cfg: Config) -> list[str]:
    """Return a list of problems (empty = plan is valid)."""
    fm, body = split_front_matter(text)
    if not fm:
        return ["missing YAML front matter"]
    try:
        plan = Plan.model_validate(fm)
    except ValidationError as e:
        return [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
    problems = []
    if not WEEK.match(plan.week):
        problems.append(f"week {plan.week!r} is not an ISO week like 2026-W49")
    taxonomy = load_taxonomy()
    if not 1 <= len(plan.focus) <= MAX_FOCUS:
        problems.append(f"focus must have 1–{MAX_FOCUS} skills, has {len(plan.focus)}")
    problems += [f"focus {k!r} is not a taxonomy key" for k in plan.focus if k not in taxonomy]
    for item in plan.daily:
        if item.minutes is None:
            problems.append(f"daily item {item.title!r} has no minutes")
        if item.url is None:
            problems.append(f"daily item {item.title!r} has no url")
    daily_total = sum(i.minutes or 0 for i in plan.daily)
    budget = cfg.training.budget.daily_minutes
    if daily_total > budget:
        problems.append(f"daily items take {daily_total} min, budget is {budget}")
    daily_titles = {i.title for i in plan.daily}
    for item in plan.weekly:
        if item.minutes is None and item.count is None:
            problems.append(f"weekly item {item.title!r} needs minutes or count")
        if item.instead_of is not None and item.instead_of not in daily_titles:
            problems.append(
                f"weekly item {item.title!r}: instead_of {item.instead_of!r} is not a daily item"
            )
    # weekly load (games excluded: they have their own budget, games_per_week)
    extra = sum((i.minutes or 0) * (i.count or 1) for i in plan.weekly if i.instead_of is None)
    week_total = daily_total * 7 + extra
    week_budget = budget * 7 + cfg.training.budget.weekend_block_minutes
    if week_total > week_budget:
        problems.append(f"week takes {week_total} min, budget is {week_budget}")
    for m in plan.measures:
        problems += measure_problems(m, plan, cfg)
    if not body.strip():
        problems.append("plan has no explanation below the front matter")
    return problems


def check_file(cfg: Config, path: Path = PLAN_PATH) -> list[str]:
    if not path.exists():
        return [f"{path} does not exist"]
    return check(path.read_text(encoding="utf-8"), cfg)
