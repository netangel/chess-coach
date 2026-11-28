from datetime import date

from pipeline import focus
from pipeline.config import Config
from pipeline.plan import Measure
from tests.test_metrics_diagnose import game, ply

MON_W49_MS = 1_796_256_000_000  # 2026-11-30 00:00 UTC
DAY = 86_400_000
SUNDAY_W51 = date(2026, 12, 20)
CFG = Config.model_validate({"lichess": {"username": "me"}})


def rapid(i, blunder):
    plies = [ply(1, True, "blunder" if blunder else "good"), ply(2, False)]
    g = game(f"g{i}", plies=plies)
    g["createdAt"] = MON_W49_MS + i * DAY
    return g


def measure(**kw):
    base = {
        "skill": "calculation.candidate-moves",
        "metric": "rapid.gamesWithBlunderShare",
        "since": "2026-W49",
        "target": {"op": "sub", "value": 0.15},
        "min_n": {"games": 5},
        "evaluate": "2026-W51",
    }
    return Measure.model_validate(base | kw)


def test_measuring_then_met():
    early = [rapid(i, blunder=True) for i in range(3)]
    s = focus.measure_status(measure(), date(2026, 12, 3), early, [])
    assert s["status"] == "measuring" and s["baseline"]["n"] == 3 and s["due"] is False

    # baseline: 4 of 5 games with a blunder (0.8) → target 0.65; then 1 of 5 (0.2)
    games = [rapid(i, blunder=i < 4) for i in range(5)] + [rapid(5 + i, i == 0) for i in range(5)]
    s = focus.measure_status(measure(), SUNDAY_W51, games, [])
    assert s["baseline"] == {"value": 0.8, "n": 5, "items": 5}
    assert s["current"] == {"value": 0.2, "n": 5, "items": 5}
    assert s["target"]["resolved"] == 0.65
    assert s["status"] == "met" and s["due"] is True


def test_insufficient_improving_no_change():
    base = [rapid(i, blunder=True) for i in range(5)]
    assert focus.measure_status(measure(), SUNDAY_W51, base + base[:2], [])["status"] == (
        "insufficient"
    )
    # 0.9 → target 0.75: 4 of 5 = 0.8 is better but short
    nine = [rapid(i, blunder=True) for i in range(5)]
    better = [rapid(10 + i, blunder=i < 4) for i in range(5)]
    tight = measure(target={"op": "sub", "value": 0.3})
    assert focus.measure_status(tight, SUNDAY_W51, nine + better, [])["status"] == "improving"
    same = [rapid(10 + i, blunder=True) for i in range(5)]
    assert focus.measure_status(measure(), SUNDAY_W51, nine + same, [])["status"] == "no-change"


def test_games_before_since_and_other_perfs_are_ignored():
    old = rapid(0, blunder=True)
    old["createdAt"] = MON_W49_MS - 30 * DAY
    blitz = rapid(1, blunder=True)
    blitz["perf"] = "blitz"
    s = focus.measure_status(measure(), SUNDAY_W51, [old, blitz], [])
    assert s["baseline"]["n"] == 0 and s["status"] == "measuring"


def test_winning_games_unit_and_higher_is_better():
    m = measure(
        skill="middlegame.conversion",
        metric="rapid.conversionRate",
        target={"op": "abs", "value": 0.5},
        min_n={"winning_games": 2},
    )
    games = [rapid(i, False) for i in range(5)]  # game 1 never reaches a winning position
    outcomes = [(90, "loss"), (60, "loss"), (90, "loss"), (90, "win"), (95, "win")]
    for g, (mx, res) in zip(games, outcomes, strict=True):
        g["summary"] |= {"maxAdvantageWin": mx, "result": res}
    s = focus.measure_status(m, SUNDAY_W51, games, [])
    assert s["baseline"] == {"value": 0.0, "n": 2, "items": 3}
    assert s["current"]["value"] == 1.0 and s["status"] == "met"


def test_review_retry_measure():
    m = measure(
        metric="reviews.retrySuccessRate",
        target={"op": "abs", "value": 0.7},
        min_n={"attempts": 2},
    )
    t = MON_W49_MS
    rows = [{"id": x, "result": "wrong", "at": t, "week": "2026-W49"} for x in "abcd"]
    rows += [
        {"id": "a", "result": "wrong", "at": t + 1},
        {"id": "b", "result": "correct", "at": t + 2},
        {"id": "c", "result": "correct", "at": t + 3},
        {"id": "d", "result": "correct", "at": t + 4},
    ]
    s = focus.measure_status(m, SUNDAY_W51, [], rows)
    assert s["baseline"] == {"value": 0.5, "n": 2, "items": 2}
    assert s["current"]["value"] == 1.0 and s["status"] == "met"


def test_build_reads_measures_from_the_plan():
    text = """---
week: 2026-W49
focus: [calculation.candidate-moves]
daily: [{title: "x", minutes: 5, url: "https://lichess.org"}]
minimum_day: "x"
measures:
  - {skill: calculation.candidate-moves, metric: rapid.gamesWithBlunderShare, since: 2026-W49,
     target: {op: sub, value: 0.15}, min_n: {games: 6}, evaluate: 2026-W51}
---
text
"""
    out = focus.build(CFG, text, date(2026, 11, 30), [], [])
    assert out["week"] == "2026-W49" and len(out["measures"]) == 1
    assert out["measures"][0]["status"] == "measuring" and out["invalid"] == []
    assert focus.build(CFG, "no plan", date(2026, 11, 30), [], [])["measures"] == []

    # schema-valid but failing plan-check: skipped and listed, never a crash in the bot
    for bad in ("since: W49", "min_n: {}"):
        broken = text.replace("since: 2026-W49" if "since" in bad else "min_n: {games: 6}", bad)
        out = focus.build(CFG, broken, date(2026, 11, 30), [], [])
        assert out["measures"] == [] and len(out["invalid"]) == 1, bad
