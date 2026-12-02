from datetime import UTC, date, datetime

from pipeline import metrics, week
from pipeline.config import Config

CFG = Config.model_validate({"lichess": {"username": "me"}, "coach": {"start_week": "2026-W47"}})
MON_W48 = date(2026, 11, 23)
MOVES = " ".join(["e4"] * 30)


def ms(d: date, hour: int = 12) -> int:
    return int(datetime(d.year, d.month, d.day, hour, tzinfo=UTC).timestamp() * 1000)


def raw_game(d, *, perf="rapid", status="resign", moves=MOVES, user="me"):
    return {
        "id": f"g{d.day}{perf}{status}",
        "perf": perf,
        "status": status,
        "moves": moves,
        "createdAt": ms(d),
        "players": {"white": {"user": {"id": user}}, "black": {"user": {"id": "opp"}}},
    }


def puzzle(d, themes=("fork",), win=True):
    return {"date": ms(d), "win": win, "puzzle": {"themes": list(themes)}}


def review(mid, result, at, wk="2026-W48"):
    return {"id": mid, "result": result, "week": wk, "at": at, "issue": 1}


def test_weeks_between_crosses_year():
    # 2026 has 53 ISO weeks
    assert week.weeks_between("2026-W52", "2027-W02") == [
        "2026-W52",
        "2026-W53",
        "2027-W01",
        "2027-W02",
    ]
    assert week.weeks_between("2026-W48", "2026-W50") == ["2026-W48", "2026-W49", "2026-W50"]
    assert week.week_start("2026-W49") == date(2026, 11, 30)


def test_counted_games_main_perf_finished_and_long_enough():
    games = [
        raw_game(MON_W48),
        raw_game(MON_W48, perf="blitz"),
        raw_game(MON_W48, perf="correspondence"),
        raw_game(MON_W48, status="aborted"),
        raw_game(MON_W48, status="outoftime", moves="e4 e5"),
        raw_game(MON_W48, user="someone"),
    ]
    assert [g["id"] for g in week.counted_games(games, CFG)] == ["g23rapidresign"]


def test_focus_themes_from_taxonomy():
    assert week.focus_themes(["middlegame.conversion"]) == {"advantage"}
    # a focus without a puzzle theme is trained with mixed puzzles: every puzzle counts
    assert week.focus_themes(["calculation.candidate-moves", "middlegame.conversion"]) is None
    assert week.is_focus_puzzle(puzzle(MON_W48, ["advantage"]), {"advantage"})
    assert not week.is_focus_puzzle(puzzle(MON_W48, ["fork"]), {"advantage"})


def test_retry_attempts_only_after_a_miss():
    rows = [
        review("a", "wrong", 1),
        review("a", "skipped", 2),
        review("a", "correct", 3),  # retry, solved
        review("a", "correct", 4),  # retry again (was missed once), solved
        review("b", "correct", 1),  # never missed: not a retry
        review("c", "wrong", 1),
        review("c", "wrong", 2),  # retry, missed again
    ]
    got = [(r["id"], r["at"], ok) for r, ok in week.retry_attempts(rows)]
    assert got == [("c", 2, False), ("a", 3, True), ("a", 4, True)]
    assert metrics.review_metrics(rows)["retrySuccessRate"] == {"value": 0.667, "k": 2, "n": 3}


def _done(games=0, days=0, puzzles_per_day=0, reviews=(), today=date(2026, 12, 7)):
    day_list = [date(2026, 11, 23 + i) for i in range(days)]
    return week.week_done(
        "2026-W48",
        CFG,
        today,
        games=[raw_game(MON_W48) for _ in range(games)],
        puzzles=[puzzle(d) for d in day_list for _ in range(puzzles_per_day)],
        reviews=list(reviews),
        focus=["tactics.fork"],
    )


def test_week_verdicts():
    answered = [review("a", "correct", 1), review("b", "wrong", 2)]
    done = _done(games=3, days=6, puzzles_per_day=10, reviews=answered)
    assert done["verdict"] == "Done" and done["status"] == "complete"
    assert done["criteria"]["games"] == {"value": 3, "target": 2, "met": True, "planned": 3}
    assert done["criteria"]["focusPuzzles"]["themes"] == ["fork"]
    assert done["criteria"]["gameReviews"]["tracked"] is False

    # games done, puzzles short and one position skipped → Partial, not a failure
    partial = _done(
        games=2, days=4, puzzles_per_day=5, reviews=[*answered, review("c", "skipped", 3)]
    )
    assert partial["verdict"] == "Partial"
    assert partial["criteria"]["checkin"] == {
        "closed": True,
        "answered": 2,
        "skipped": 1,
        "met": False,
    }

    assert _done(games=1, days=7, puzzles_per_day=10, reviews=answered)["verdict"] == "Missed"
    assert _done(games=3, days=2, puzzles_per_day=40, reviews=answered)["verdict"] == "Missed"
    # the game day counts as a training day too
    assert _done(games=2, days=0)["criteria"]["trainingDays"]["value"] == 1
    assert _done(today=date(2026, 11, 28))["status"] == "in_progress"  # Saturday
    assert _done(today=date(2026, 11, 29))["status"] == "complete"  # Sunday: review day


def test_game_reviews_count_self_analysed_games_from_the_start_week():
    cfg = CFG.model_copy(deep=True)
    cfg.lichess.self_analysis_study_id = "SELF0001"
    cfg.week_done.reviewed_games_from = "2026-W48"
    games = [raw_game(MON_W48), raw_game(MON_W48, status="mate"), raw_game(MON_W48, status="draw")]
    ids = [g["id"] for g in games]
    answered = [review("a", "correct", 1)]
    kw = dict(puzzles=[puzzle(date(2026, 11, 23 + i)) for i in range(7) for _ in range(9)])
    kw |= dict(reviews=answered, focus=["tactics.fork"], games=games)
    sa = [
        {"gameId": ids[0], "reviewed": True},
        {"gameId": ids[1], "reviewed": True},
        {"gameId": ids[2], "reviewed": False},  # marks but no «Вывод:»
        {"gameId": "otherwk1", "reviewed": True},
    ]
    done = week.week_done("2026-W48", cfg, date(2026, 12, 7), self_analysis=sa, **kw)
    assert done["criteria"]["gameReviews"] == {
        "value": 2,
        "target": 2,
        "met": True,
        "games": 3,
        "unreviewed": [ids[2]],
    }
    assert done["verdict"] == "Done"
    one = week.week_done("2026-W48", cfg, date(2026, 12, 7), self_analysis=sa[1:], **kw)
    assert one["criteria"]["gameReviews"]["met"] is False and one["verdict"] == "Partial"
    # before the start week, or without a self-analysis study: not tracked, verdict unaffected
    cfg.week_done.reviewed_games_from = "2026-W50"
    early = week.week_done("2026-W48", cfg, date(2026, 12, 7), self_analysis=[], **kw)
    assert early["criteria"]["gameReviews"] == {"tracked": False, "from": "2026-W50"}
    assert early["verdict"] == "Done"
    cfg.week_done.reviewed_games_from = "2026-W48"
    cfg.lichess.self_analysis_study_id = None
    no_study = week.week_done("2026-W48", cfg, date(2026, 12, 7), self_analysis=[], **kw)
    assert no_study["criteria"]["gameReviews"]["tracked"] is False


def test_streaks_skip_in_progress_weeks():
    weeks = {
        "2026-W47": {"verdict": "Missed", "status": "complete"},
        "2026-W48": {"verdict": "Missed", "status": "complete"},
        "2026-W49": {"verdict": "Done", "status": "complete"},
        "2026-W50": {"verdict": "Missed", "status": "in_progress"},
    }
    week.add_streaks(weeks)
    assert weeks["2026-W48"]["streak"] == {"verdict": "Missed", "weeks": 2}
    assert weeks["2026-W49"]["streak"] == {"verdict": "Done", "weeks": 1}
    assert weeks["2026-W50"]["streak"] is None


def test_build_gives_every_coached_week_a_verdict():
    today = date(2026, 11, 27)  # Friday of W48
    raw = [raw_game(MON_W48), raw_game(MON_W48, perf="blitz")]
    m, weekly = metrics.build(
        CFG,
        today,
        [],
        [puzzle(MON_W48)],
        [],
        [],
        {"n": 0},
        raw_games=raw,
        plans={"2026-W48": {"focus": ["tactics.fork"], "done_when": {}}},
    )
    assert set(weekly) == {"2026-W47", "2026-W48"}  # W47 had no activity at all
    assert weekly["2026-W47"]["done"]["verdict"] == "Missed"
    w48 = weekly["2026-W48"]["done"]
    assert w48["status"] == "in_progress" and w48["focus"] == ["tactics.fork"]
    assert w48["criteria"]["games"]["value"] == 1  # blitz doesn't count
    assert [v["week"] for v in m["weekVerdicts"]] == ["2026-W47", "2026-W48"]


def test_sunday_review_sees_the_streak_of_the_week_under_review():
    sunday = date(2026, 11, 29)  # Sunday of W48, no games in W47 or W48
    m, weekly = metrics.build(CFG, sunday, [], [], [], [], {"n": 0})
    assert weekly["2026-W48"]["done"]["streak"] == {"verdict": "Missed", "weeks": 2}
    assert m["weekVerdicts"][-1]["status"] == "complete"


def test_build_without_start_week_has_no_verdicts():
    cfg = Config.model_validate({"lichess": {"username": "me"}})
    m, weekly = metrics.build(cfg, date(2026, 11, 27), [], [], [], [], {"n": 0})
    assert m["weekVerdicts"] == [] and weekly == {}


def test_load_plans(tmp_path):
    (tmp_path / "history").mkdir()
    (tmp_path / "history" / "2026-W49.md").write_text(
        "---\nweek: 2026-W49\nfocus: [tactics.fork]\n---\nтекст\n", encoding="utf-8"
    )
    (tmp_path / "current.md").write_text(
        "---\nweek: 2026-W50\nfocus: [tactics.pin, middlegame.conversion]\n"
        "done_when: {min_focus_puzzles: 30}\n---\n",
        encoding="utf-8",
    )
    assert week.load_plans(tmp_path) == {
        "2026-W49": {"focus": ["tactics.fork"], "done_when": {}},
        "2026-W50": {
            "focus": ["tactics.pin", "middlegame.conversion"],
            "done_when": {"min_focus_puzzles": 30},
        },
    }


def test_done_when_overrides_config_thresholds():
    kw = dict(games=[raw_game(MON_W48)] * 2, puzzles=[puzzle(MON_W48)] * 30, reviews=[])
    base = week.week_done("2026-W48", CFG, date(2026, 12, 7), focus=None, **kw)
    assert base["criteria"]["focusPuzzles"] | {"themes": None} == {
        "value": 30,
        "target": 60,
        "met": False,
        "themes": None,
    }
    lower = week.week_done(
        "2026-W48", CFG, date(2026, 12, 7), focus=None, done_when={"min_focus_puzzles": 30}, **kw
    )
    assert lower["criteria"]["focusPuzzles"]["met"] is True


def test_week_log_adds_days_closes_checkin_and_explains():
    log = {
        "week": "2026-W48",
        "energy": 2,
        "note": "болел",
        # Mon is already a game day; Sat is new; a date from another week is ignored
        "trainingDays": ["2026-11-23", "2026-11-28", "2026-12-01"],
    }
    kw = dict(games=[raw_game(MON_W48)] * 2, puzzles=[], reviews=[], focus=None)
    d = week.week_done("2026-W48", CFG, date(2026, 12, 7), log=log, **kw)
    assert d["criteria"]["trainingDays"] | {} == {
        "value": 2,
        "target": 5,
        "met": False,
        "selfReported": 2,
    }
    # a closed check-in with no positions counts as done
    assert d["criteria"]["checkin"] == {"closed": True, "answered": 0, "skipped": 0, "met": True}
    assert d["energy"] == 2 and d["note"] == "болел" and d["verdict"] == "Missed"
    without = week.week_done("2026-W48", CFG, date(2026, 12, 7), **kw)
    assert without["criteria"]["checkin"]["closed"] is False and without["energy"] is None


def test_build_uses_the_latest_log_row_per_week():
    rows = [
        {"week": "2026-W48", "issue": 3, "energy": 1, "trainingDays": [], "note": "", "at": 1},
        {"week": "2026-W48", "issue": 3, "energy": 4, "trainingDays": [], "note": "", "at": 2},
    ]
    _, weekly = metrics.build(
        CFG, date(2026, 11, 29), [], [], [], [], {"n": 0}, week_log=reversed(rows)
    )
    assert weekly["2026-W48"]["done"]["energy"] == 4


def test_reported_days_after_the_close_are_ignored():
    # issue #14: closed on Sunday 2026-11-29 with Fri–Sun of the coming week ticked
    log = {
        "week": "2026-W49",
        "trainingDays": ["2026-11-30", "2026-12-04"],
        "at": ms(date(2026, 11, 29)),
    }
    assert week.reported_days(log) == set()
    log["at"] = ms(date(2026, 12, 4), hour=20)
    assert week.reported_days(log) == {date(2026, 11, 30), date(2026, 12, 4)}
    assert week.reported_days({"trainingDays": ["2026-12-04"]}) == {date(2026, 12, 4)}  # no `at`


def test_build_takes_the_latest_review_row_after_a_re_close():
    # first close: one position skipped → check-in not met; re-close: now solved → met
    rows = [
        review("a-1", "correct", ms(MON_W48)),
        review("b-2", "skipped", ms(MON_W48)),
        review("b-2", "correct", ms(date(2026, 11, 29))),
    ]
    _, weekly = metrics.build(CFG, date(2026, 11, 30), [], [], [], rows, {"n": 0})
    checkin = weekly["2026-W48"]["done"]["criteria"]["checkin"]
    assert checkin == {"closed": True, "answered": 2, "skipped": 0, "met": True}
    assert weekly["2026-W48"]["reviews"]["successRate"]["n"] == 2


def test_a_corrected_answer_is_one_retry_not_two():
    # missed in W47; in W48 first ticked "wrong" by mistake, then corrected to "correct"
    rows = [
        review("a-1", "wrong", ms(date(2026, 11, 16)), wk="2026-W47") | {"issue": 0},
        review("a-1", "wrong", ms(MON_W48)),
        review("a-1", "correct", ms(date(2026, 11, 29))),
    ]
    metrics_, _ = metrics.build(CFG, date(2026, 11, 30), [], [], [], rows, {"n": 0})
    assert metrics_["reviews"]["retrySuccessRate"]["n"] == 1
    assert metrics_["reviews"]["retrySuccessRate"]["value"] == 1.0
