import json
import re
from datetime import UTC, date, datetime

from pipeline import site
from pipeline.config import load_config
from pipeline.state import State
from pipeline.taxonomy import load_taxonomy

PLAN = """---
week: 2026-W49
focus: [calculation.candidate-moves]
daily:
  - {title: "Задачи", minutes: 10, url: "https://lichess.org/training/mix"}
minimum_day: "3 позиции"
---
Почему **так**.
"""


def test_front_matter_and_markdown():
    fm, body = site.split_front_matter(PLAN)
    assert fm["week"] == "2026-W49" and fm["daily"][0]["minutes"] == 10
    assert "<strong>так</strong>" in site.render_md(body)
    assert site.split_front_matter("no front matter") == ({}, "no front matter")


def test_latest_journal_prefers_weekly(tmp_path):
    assert site.latest_journal(tmp_path) is None
    (tmp_path / "baseline.md").write_text("# b")
    assert site.latest_journal(tmp_path).name == "baseline.md"
    (tmp_path / "2026-W49.md").write_text("# w")
    (tmp_path / "2026-W50.md").write_text("# w")
    assert site.latest_journal(tmp_path).name == "2026-W50.md"


def test_build_writes_static_site(tmp_path):
    out = site.build(load_config(), State(), date(2026, 11, 27), out=tmp_path / "dist")
    assert (out / "index.html").exists() and (out / "app.js").exists()
    data = json.loads((out / "dashboard.json").read_text())
    assert data["mainPerf"] == "rapid" and "activity" in data and "diagnosis" in data


def test_latest_game(tmp_path, monkeypatch):
    from pipeline.fetch import GAMES_PATH, iter_ndjson

    games = list(iter_ndjson(GAMES_PATH))
    one = next(g for g in games if g["id"] == "dJkzTqwS")
    short = next(g for g in games if g["id"] == "lriJnjHt")
    path = tmp_path / "games.ndjson"
    path.write_text(json.dumps(one) + "\n")
    monkeypatch.setattr(site, "GAMES_PATH", path)
    g = site.latest_game(load_config())
    assert g["id"] == "dJkzTqwS" and g["analysed"] and g["notAnalysed"] is None
    assert g["analysis"] == {"accuracy": 48.2, "blunders": 9, "mistakes": 1}
    assert g["result"] == "loss" and g["color"] == "white"
    assert set(g) >= {"opponent", "date", "perf", "rated", "url", "status"}
    assert "moments" not in g and "summary" not in g

    path.write_text(json.dumps(one) + "\n" + json.dumps(short) + "\n")
    g = site.latest_game(load_config())
    assert g["id"] == "lriJnjHt" and g["notAnalysed"] == "short" and g["analysis"] is None
    assert g["opponent"] == "Ser-russ" and g["opponentRating"] == 1500


def test_week_done_hides_the_note(tmp_path, monkeypatch):
    weekly = tmp_path / "weekly"
    weekly.mkdir()
    done = {"verdict": "Partial", "status": "complete", "energy": 3, "note": "личное"}
    (weekly / "2026-W49.json").write_text(json.dumps({"week": "2026-W49", "done": done}))
    (weekly / "2026-W48.json").write_text(json.dumps({"week": "2026-W48"}))  # before start_week
    monkeypatch.setattr(site, "WEEKLY_DIR", weekly)
    shown = site.week_done("2026-W49")
    assert shown["verdict"] == "Partial" and shown["energy"] == 3 and shown["week"] == "2026-W49"
    assert "note" not in shown
    assert site.week_done("2026-W48") is None and site.week_done("2026-W50") is None


def test_active_days_match_the_week_verdict(tmp_path, monkeypatch):
    def g(day, perf):
        return {
            "id": f"{perf}{day}",
            "perf": perf,
            "status": "resign",
            "moves": " ".join(["e4"] * 30),
            "createdAt": int(datetime(2026, 11, day, 12, tzinfo=UTC).timestamp() * 1000),
            "players": {"white": {"user": {"id": "netangel"}}, "black": {"user": {"id": "x"}}},
        }

    games = tmp_path / "games.ndjson"
    games.write_text("\n".join(json.dumps(x) for x in [g(26, "rapid"), g(27, "blitz")]))
    weeks = tmp_path / "weeks.jsonl"
    closed = int(datetime(2026, 11, 27, 9, tzinfo=UTC).timestamp() * 1000)
    row = {"week": "2026-W48", "trainingDays": ["2026-11-25"], "at": closed}
    weeks.write_text(json.dumps(row))
    monkeypatch.setattr(site, "GAMES_PATH", games)
    monkeypatch.setattr(site, "WEEKS_PATH", weeks)
    monkeypatch.setattr(site, "PUZZLES_PATH", tmp_path / "none.ndjson")
    monkeypatch.setattr(site, "REVIEWS_PATH", tmp_path / "none.jsonl")
    a = site.activity(load_config(), date(2026, 11, 27))
    # the blitz game on the 27th counts for the week, but doesn't make the day active
    assert a["gamesByPerf"] == {"rapid": 1, "blitz": 1}
    assert a["activeToday"] is False and a["streak"] == 2  # 26 (rapid) + 25 (self-reported)


def test_streak_counts_only_the_latest_close_of_a_check_in(tmp_path, monkeypatch):
    def ms(day, hour):
        return int(datetime(2026, 11, day, hour, tzinfo=UTC).timestamp() * 1000)

    # first close ticks 25–26; the re-close unticks the 25th
    rows = [
        {"week": "2026-W48", "trainingDays": ["2026-11-25", "2026-11-26"], "at": ms(26, 9)},
        {"week": "2026-W48", "trainingDays": ["2026-11-26"], "at": ms(26, 20)},
    ]
    weeks = tmp_path / "weeks.jsonl"
    weeks.write_text("\n".join(json.dumps(r) for r in rows))
    monkeypatch.setattr(site, "GAMES_PATH", tmp_path / "none.ndjson")
    monkeypatch.setattr(site, "WEEKS_PATH", weeks)
    monkeypatch.setattr(site, "PUZZLES_PATH", tmp_path / "none.ndjson")
    monkeypatch.setattr(site, "REVIEWS_PATH", tmp_path / "none.jsonl")
    assert site.activity(load_config(), date(2026, 11, 26))["streak"] == 1


def test_every_taxonomy_skill_has_a_russian_label():
    js = (site.SITE / "app.js").read_text(encoding="utf-8")
    block = js[js.index("const SKILL_RU") : js.index("};", js.index("const SKILL_RU"))]
    labelled = set(re.findall(r'"([a-z]+\.[A-Za-z0-9-]+)":', block))
    assert labelled == set(load_taxonomy())


def test_self_analysis_of_the_latest_game(tmp_path, monkeypatch):
    path = tmp_path / "self_analysis.json"
    rec = {
        "gameId": "le6QbAHJ",
        "reviewed": True,
        "marks": [{"ply": 8}, {"ply": 16}],
        "conclusion": "глупые ошибки",
        "chapterUrl": "https://lichess.org/study/IElg3khy/YjiUAww6",
        "engine": {"critical": 3, "found": 3, "missed": [], "unconfirmedMarks": []},
    }
    path.write_text(json.dumps({"games": [rec]}))
    monkeypatch.setattr(site, "SELF_PATH", path)
    assert site.self_analysis_of("le6QbAHJ") == {
        "reviewed": True,
        "marks": 2,
        "hasConclusion": True,
        "found": 3,
        "critical": 3,
        "chapterUrl": "https://lichess.org/study/IElg3khy/YjiUAww6",
    }
    assert site.self_analysis_of("dJkzTqwS") is None  # not in the study
    monkeypatch.setattr(site, "SELF_PATH", tmp_path / "missing.json")
    assert site.self_analysis_of("le6QbAHJ") is None
