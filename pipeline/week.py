"""Week definition of done: process criteria and the Done / Partial / Missed verdict (issue #5).

A week is judged on process (what the player controls), not on outcome: with ~3 games a week
any outcome metric is mostly noise. Criteria and thresholds come from `week_done` in
config.yaml. Everything here is a pure function of raw data, reviews, the check-in week log
(data/weeks.jsonl) and the plan files.

Game reviews come from the self-analysis study (issue #7, selfanalysis.py): a game counts as
reviewed with ≥ 1 mark and a «Вывод:». The criterion is tracked from
`week_done.reviewed_games_from`; earlier weeks are judged without it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path

from .analyze import player_color
from .config import ROOT, Config
from .frontmatter import split_front_matter
from .state import iso_week, to_date, week_start
from .taxonomy import load_taxonomy

PLAN_DIR = ROOT / "plan"
UNFINISHED = {"created", "started", "aborted", "noStart"}
DONE, PARTIAL, MISSED = "Done", "Partial", "Missed"


def weeks_between(first: str, last: str) -> list[str]:
    """ISO weeks from `first` to `last`, inclusive."""
    out, d, end = [], week_start(first), week_start(last)
    while d <= end:
        out.append(iso_week(d))
        d += timedelta(days=7)
    return out


# -- inputs ---------------------------------------------------------------------


def counted_games(raw_games: Iterable[dict], cfg: Config) -> list[dict]:
    """Finished main-perf games of the player (aborted and very short games don't count)."""
    return [
        g
        for g in raw_games
        if g.get("perf") == cfg.training.main_perf
        and g.get("status") not in UNFINISHED
        and len(g.get("moves", "").split()) >= cfg.analysis.min_plies
        and player_color(g, cfg.lichess.username) is not None
    ]


def load_plans(plan_dir: Path = PLAN_DIR) -> dict[str, dict]:
    """{week: {focus, done_when}} from plan/current.md and plan/history/*.md."""
    out = {}
    for path in [*sorted((plan_dir / "history").glob("*.md")), plan_dir / "current.md"]:
        if not path.exists():
            continue
        fm, _ = split_front_matter(path.read_text(encoding="utf-8"))
        if fm.get("week"):
            out[str(fm["week"])] = {
                "focus": list(fm.get("focus") or []),
                "done_when": dict(fm.get("done_when") or {}),
            }
    return out


def focus_themes(focus: list[str]) -> set[str] | None:
    """Lichess puzzle themes that count as focus volume; None = every puzzle counts.

    A focus without a puzzle theme (e.g. calculation.candidate-moves) is trained with mixed
    puzzles, so then every puzzle counts toward the focus volume.
    """
    taxonomy = load_taxonomy()
    themes = set()
    for key in focus:
        skill = taxonomy.get(key)
        if skill is None or skill.lichess_theme is None:
            return None
        themes.add(skill.lichess_theme)
    return themes


def is_focus_puzzle(puzzle: dict, themes: set[str] | None) -> bool:
    return themes is None or bool(themes & set(puzzle["puzzle"].get("themes", [])))


def reported_days(log: dict) -> set[date]:
    """Self-reported training days of a weeks.jsonl row, minus days after it was closed.

    A check-in closed early (issue #14 for 2026-W49 was closed the day it was opened) could
    tick days that hadn't happened yet; those don't count.
    """
    closed_on = to_date(log["at"]) if log.get("at") else None
    days = {date.fromisoformat(d) for d in log.get("trainingDays", [])}
    return {d for d in days if closed_on is None or d <= closed_on}


def latest_logs(rows: Iterable[dict]) -> dict[str, dict]:
    """{week: its latest weeks.jsonl row}. A check-in may be re-closed after edits, and only the
    latest close counts (an unticked day must stop counting)."""
    return {r["week"]: r for r in sorted(rows, key=lambda r: r["at"])}


def retry_attempts(reviews: Iterable[dict]) -> list[tuple[dict, bool]]:
    """Review attempts on positions missed before: (row, solved this time).

    The fast signal for "do patterns stick": a position answered wrong once comes back;
    did the next attempt succeed? Skipped rows are not attempts.
    """
    missed_before: dict[str, bool] = defaultdict(bool)
    out = []
    for r in sorted(reviews, key=lambda r: r["at"]):
        if r.get("result") not in ("correct", "wrong"):
            continue
        if missed_before[r["id"]]:
            out.append((r, r["result"] == "correct"))
        if r["result"] == "wrong":
            missed_before[r["id"]] = True
    return out


# -- verdict --------------------------------------------------------------------


def criterion(value: int, target: int) -> dict:
    return {"value": value, "target": target, "met": value >= target}


def week_done(
    week: str,
    cfg: Config,
    today: date,
    *,
    games: list[dict],
    puzzles: list[dict],
    reviews: list[dict],
    focus: list[str] | None,
    done_when: dict | None = None,
    log: dict | None = None,
    self_analysis: Iterable[dict] = (),
) -> dict:
    """Process criteria and verdict for one week. Inputs are already limited to that week.

    `done_when` (from that week's plan) overrides the thresholds in config.yaml. `log` is the
    week's row from weeks.jsonl (closed check-in): self-reported training days, energy, note.
    `self_analysis`: the self-analysis records (selfanalysis.build_records), any week.
    """
    overrides = {k: v for k, v in (done_when or {}).items() if v is not None}
    wd = cfg.week_done.model_copy(update=overrides)
    monday = week_start(week)
    in_week = {(monday + timedelta(days=i)).isoformat() for i in range(7)}
    reported = {d for d in reported_days(log or {}) if d.isoformat() in in_week}
    days = (
        {to_date(g["createdAt"]) for g in games} | {to_date(p["date"]) for p in puzzles} | reported
    )
    themes = focus_themes(focus) if focus else None
    answered = [r for r in reviews if r.get("result") in ("correct", "wrong")]
    skipped = [r for r in reviews if r.get("result") == "skipped"]

    games_c = criterion(len(games), wd.min_games) | {"planned": cfg.training.budget.games_per_week}
    days_c = criterion(len(days), wd.min_training_days) | {"selfReported": len(reported)}
    puzzles_c = criterion(sum(is_focus_puzzle(p, themes) for p in puzzles), wd.min_focus_puzzles)
    puzzles_c["themes"] = sorted(themes) if themes is not None else "all"
    # closed = a weeks.jsonl row (written on every close, even with no positions); check-ins
    # opened before that row existed are recognised by their review rows
    closed = log is not None or bool(answered)
    checkin_c = {
        "closed": closed,
        "answered": len(answered),
        "skipped": len(skipped),
        "met": closed and not skipped,
    }
    criteria = {
        "games": games_c,
        "trainingDays": days_c,
        "focusPuzzles": puzzles_c,
        "checkin": checkin_c,
        "gameReviews": game_reviews(week, cfg, wd.min_reviewed_games, games, self_analysis),
    }
    if len(games) < wd.missed_below_games or len(days) < wd.missed_below_training_days:
        verdict = MISSED
    elif all(c["met"] for c in criteria.values() if c.get("tracked", True)):
        verdict = DONE
    else:
        verdict = PARTIAL
    # complete from the week's Sunday: the weekly review runs then and needs the streaks;
    # the next nightly run (Monday) recomputes it with the last hours of Sunday included
    over = today >= week_start(week) + timedelta(days=6)
    return {
        "verdict": verdict,
        "status": "complete" if over else "in_progress",
        "focus": focus,
        "criteria": criteria,
        # explains the verdict, never changes it
        "energy": (log or {}).get("energy"),
        "note": (log or {}).get("note") or None,
    }


def game_reviews(
    week: str, cfg: Config, target: int, games: list[dict], self_analysis: Iterable[dict]
) -> dict:
    """The week's counted games that have a self-analysis («Вывод:»), issue #7."""
    start = cfg.week_done.reviewed_games_from
    if not cfg.lichess.self_analysis_study_id or start is None or week < start:
        return {"tracked": False, "from": start}
    reviewed = {r["gameId"] for r in self_analysis if r.get("reviewed")}
    ids = [g["id"] for g in games]
    done = [i for i in ids if i in reviewed]
    return criterion(len(done), target) | {
        "games": len(ids),
        "unreviewed": [i for i in ids if i not in reviewed],
    }


def add_streaks(done_by_week: dict[str, dict]) -> None:
    """Annotate each week with how many weeks in a row (ending here) had the same verdict.

    Triggers the load rules: Missed twice in a row → cut load; Done three in a row → may add.
    In-progress weeks don't extend or break a streak.
    """
    prev_verdict, run = None, 0
    for week in sorted(done_by_week):
        d = done_by_week[week]
        if d["status"] != "complete":
            d["streak"] = None
            continue
        run = run + 1 if d["verdict"] == prev_verdict else 1
        prev_verdict = d["verdict"]
        d["streak"] = {"verdict": d["verdict"], "weeks": run}
