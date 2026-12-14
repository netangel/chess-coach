"""Build the static dashboard into dist/ (DESIGN.md §10).

Everything the page needs is assembled into one `dashboard.json`; Markdown (plan, journal)
is rendered to HTML here so the page has no runtime dependencies.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import markdown

from . import week as week_
from .boards import build_boards, piece_sprite
from .config import ROOT, Config
from .diagnose import DIAGNOSIS_PATH
from .fetch import GAMES_PATH, PUZZLES_PATH, iter_ndjson
from .focus import FOCUS_PATH
from .frontmatter import split_front_matter
from .metrics import METRICS_PATH, REVIEWS_PATH, WEEKLY_DIR, WEEKS_PATH
from .mistakes import MISTAKES_PATH, load_mistakes
from .plan import PLAN_PATH
from .publish_study import study_url
from .review import latest_reviews
from .selfanalysis import SELF_PATH
from .state import State, iso_week, to_date
from .taxonomy import load_taxonomy

SITE = ROOT / "site"
DIST = ROOT / "dist"
JOURNAL_DIR = ROOT / "journal"
STREAK_LOOKBACK = 120


def render_md(text: str) -> str:
    return markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])


def latest_journal(directory: Path = JOURNAL_DIR) -> Path | None:
    """Newest weekly journal (YYYY-Www.md); the baseline report until the first one exists."""
    weekly = sorted(directory.glob("[0-9][0-9][0-9][0-9]-W[0-9][0-9].md"))
    if weekly:
        return weekly[-1]
    baseline = directory / "baseline.md"
    return baseline if baseline.exists() else None


def activity(cfg: Config, today: date) -> dict:
    """Active days → current streak, plus this week's counts.

    A day is active on the same terms as the week verdict's training days (week.py): a
    main-perf game, a puzzle, or a day ticked in a closed check-in. Games of other perfs are
    still counted for the week, but don't make a day active.
    """
    games = list(iter_ndjson(GAMES_PATH))
    days: set[date] = {to_date(g["createdAt"]) for g in week_.counted_games(games, cfg)}
    week = iso_week(today)
    games_week: dict[str, int] = {}
    for g in games:
        if iso_week(to_date(g["createdAt"])) == week:
            games_week[g["perf"]] = games_week.get(g["perf"], 0) + 1
    for row in week_.latest_logs(iter_ndjson(WEEKS_PATH)).values():
        days |= week_.reported_days(row)
    puzzles_week = puzzle_wins = 0
    for p in iter_ndjson(PUZZLES_PATH):
        d = to_date(p["date"])
        days.add(d)
        if iso_week(d) == week:
            puzzles_week += 1
            puzzle_wins += p["win"]
    reviews_week = [r for r in latest_reviews(iter_ndjson(REVIEWS_PATH)) if r.get("week") == week]
    streak = 0
    d = today if today in days else today - timedelta(days=1)  # today may still come
    while d in days and streak < STREAK_LOOKBACK:
        streak += 1
        d -= timedelta(days=1)
    return {
        "streak": streak,
        "activeToday": today in days,
        "week": week,
        "gamesByPerf": games_week,
        "puzzles": puzzles_week,
        "puzzleWins": puzzle_wins,
        "reviews": {
            "correct": sum(r["result"] == "correct" for r in reviews_week),
            "wrong": sum(r["result"] == "wrong" for r in reviews_week),
        },
    }


def self_analysis_of(game_id: str, path: Path | None = None) -> dict | None:
    """The game's self-analysis summary (issue #7); None if it isn't in the study."""
    path = path or SELF_PATH
    if not path.exists():
        return None
    for r in json.loads(path.read_text(encoding="utf-8")).get("games", []):
        if r["gameId"] == game_id:
            engine = r.get("engine") or {}
            return {
                "reviewed": r["reviewed"],
                "marks": len(r["marks"]),
                "hasConclusion": bool(r["conclusion"]),
                "found": engine.get("found"),
                "critical": engine.get("critical"),
                "chapterUrl": r.get("chapterUrl"),
            }
    return None


def latest_game(cfg: Config) -> dict | None:
    """The most recent game: opponent, result, time control, and whether it gets analysed."""
    from .analyze import analysis_path, player_color

    games = [
        g for g in iter_ndjson(GAMES_PATH) if player_color(g, cfg.lichess.username) is not None
    ]
    if not games:
        return None
    g = max(games, key=lambda x: x["createdAt"])
    color = "white" if player_color(g, cfg.lichess.username) else "black"
    opp_side = g["players"]["black" if color == "white" else "white"]
    opponent = (opp_side.get("user") or {}).get("name") or (
        f"Stockfish {opp_side['aiLevel']}" if "aiLevel" in opp_side else "анонима"
    )
    winner = g.get("winner")
    result = "draw" if winner is None else ("win" if winner == color else "loss")
    clock = g.get("clock") or {}
    apath = analysis_path(g["id"])
    analysed = apath.exists()
    analysis = None
    if analysed:
        summary = json.loads(apath.read_text(encoding="utf-8"))["summary"]
        analysis = {
            "accuracy": summary["accuracy"],
            "blunders": summary["blunders"],
            "mistakes": summary["mistakes"],
        }
    not_analysed = None
    if not analysed:
        if g["perf"] not in cfg.analysis.only_perfs:
            not_analysed = "perf"
        elif len(g.get("moves", "").split()) < cfg.analysis.min_plies:
            not_analysed = "short"
        else:
            not_analysed = "pending"  # analysed by the next nightly run
    return {
        "id": g["id"],
        "url": f"https://lichess.org/{g['id']}/{color}",
        "date": to_date(g["createdAt"]).isoformat(),
        "perf": g["perf"],
        "rated": g.get("rated", False),
        "clock": f"{clock['initial'] // 60}+{clock['increment']}" if clock else None,
        "color": color,
        "opponent": opponent,
        "opponentRating": opp_side.get("rating"),
        "result": result,
        "status": g.get("status"),
        "analysed": analysed,
        "analysis": analysis,
        "notAnalysed": not_analysed,
        "selfAnalysis": self_analysis_of(g["id"]),
    }


def week_done(wk: str) -> dict | None:
    """The week's verdict block (week.py). The free-text note stays out of the dashboard."""
    path = WEEKLY_DIR / f"{wk}.json"
    if not path.exists():
        return None
    done = json.loads(path.read_text(encoding="utf-8")).get("done")
    if done is None:
        return None
    return {k: v for k, v in done.items() if k != "note"} | {"week": wk}


def build_dashboard(cfg: Config, state: State, today: date) -> dict:
    metrics = json.loads(METRICS_PATH.read_text()) if METRICS_PATH.exists() else {}
    diagnosis = json.loads(DIAGNOSIS_PATH.read_text()) if DIAGNOSIS_PATH.exists() else None

    prose = []  # Markdown the coach wrote; its move links get boards
    plan = None
    if PLAN_PATH.exists():
        fm, body = split_front_matter(PLAN_PATH.read_text(encoding="utf-8"))
        plan = {**fm, "html": render_md(body)}
        prose.append(body)

    journal = None
    if (jpath := latest_journal()) is not None:
        text = jpath.read_text(encoding="utf-8")
        journal = {"name": jpath.stem, "html": render_md(text)}
        prose.append(text)

    mistakes = load_mistakes(MISTAKES_PATH)
    study_id = state.study.studyId or cfg.lichess.review_study_id
    due_today = sum(1 for m in mistakes.values() if m.review.due <= today)

    main = cfg.training.main_perf
    return {
        "generatedAt": datetime.now(UTC).isoformat(timespec="minutes"),
        "today": today.isoformat(),
        "username": cfg.lichess.username,
        "mainPerf": main,
        "budget": cfg.training.budget.model_dump(),
        "plan": plan,
        "study": {
            "url": study_url(study_id) if study_id else None,
            "chapters": len(state.study.chapters),
            "dueToday": due_today,
            "perDay": cfg.review.max_due_per_day,
        },
        "selfAnalysisStudy": (
            study_url(cfg.lichess.self_analysis_study_id)
            if cfg.lichess.self_analysis_study_id
            else None
        ),
        "activity": activity(cfg, today),
        "weekDone": {
            "current": week_done(iso_week(today)),
            "previous": week_done(iso_week(today - timedelta(days=7))),
        },
        "focus": json.loads(FOCUS_PATH.read_text()) if FOCUS_PATH.exists() else None,
        "latestGame": latest_game(cfg),
        "games": metrics.get("games", {}),
        "puzzles": metrics.get("puzzles", {}),
        "ratings": metrics.get("ratings", {}),
        "storm": metrics.get("storm", {}),
        "weeklySeries": metrics.get("weeklySeries", []),
        "diagnosis": diagnosis,
        "journal": journal,
        "boards": build_boards(prose, iter_ndjson(GAMES_PATH)),
        # puzzle theme slug → skill key, for the tooltips on `fork`, `advantage`, …
        "themes": {s.lichess_theme: k for k, s in load_taxonomy().items() if s.lichess_theme},
        "sync": {
            "lastSyncAt": state.lastSyncAt,
            "tokenExpiresAt": state.token.expiresAt,
        },
    }


def build(cfg: Config, state: State, today: date | None = None, out: Path = DIST) -> Path:
    today = today or datetime.now(UTC).date()
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SITE, out)
    data = build_dashboard(cfg, state, today)
    (out / "dashboard.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (out / "pieces.svg").write_text(piece_sprite(), encoding="utf-8")
    (out / ".nojekyll").write_text("")
    return out
