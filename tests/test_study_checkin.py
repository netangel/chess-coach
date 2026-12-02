import json
from datetime import UTC, date, datetime

import chess
import httpx
import pytest

from pipeline import checkin, publish_study, week
from pipeline.config import Config
from pipeline.lichess_client import LichessClient
from pipeline.models import Mistake
from pipeline.review import ReviewState, latest_reviews
from pipeline.state import State

CFG = Config.model_validate({"lichess": {"username": "me", "review_study_id": "STUDY001"}})
TODAY = date(2026, 11, 27)
FEN_W = "1k1r1b1r/ppp4p/4Bqpn/6N1/nP1p1B2/5Q2/P1b2PPP/4RK1R w - - 1 19"
FEN_B = "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 3"


def mistake(mid, fen, color, played, pv, drop=30.0, due=TODAY, box=0):
    return Mistake(
        id=mid,
        gameId=mid.split("-")[0],
        perf="rapid",
        ply=int(mid.split("-")[1]),
        url=f"https://lichess.org/{mid.split('-')[0]}/{color}#1",
        fen=fen,
        playerColor=color,
        played=played,
        best=pv[0],
        pv=pv,
        cls="blunder",
        winBefore=80.0,
        winDrop=drop,
        phase="middlegame",
        timePressure=False,
        missedWin=False,
        tags=["tactics.other"],
        gameCreatedAt=1,
        createdAt=1,
        review=ReviewState(box=box, due=due),
    )


M1 = mistake("abcdefgh-37", FEN_W, "white", "g3", ["Bxc7+", "Kxc7", "Qxf6"], drop=80)
M2 = mistake("ijklmnop-6", FEN_B, "black", "Nf6", ["g6", "Qf3"], drop=60)
M3 = mistake("qrstuvwx-9", FEN_B, "black", "Nf6", ["g6"], due=date(2026, 12, 20))


def write_mistakes(path, *ms):
    path.write_text(
        "".join(json.dumps(m.model_dump(mode="json", by_alias=True)) + "\n" for m in ms)
    )


def test_select_week_horizon_and_order():
    sel = publish_study.select_week({m.id: m for m in (M1, M2, M3)}, CFG, TODAY)
    assert [m.id for m in sel] == ["abcdefgh-37", "ijklmnop-6"]


def ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000)


def test_select_week_scope_by_perf_and_date():
    cfg = CFG.model_copy(deep=True)
    cfg.review.perfs = ["rapid", "classical"]
    cfg.review.since = date(2026, 11, 23)
    on_since = M1.model_copy(update={"gameCreatedAt": ms(date(2026, 11, 23))})
    corr = M2.model_copy(update={"perf": "correspondence", "gameCreatedAt": ms(TODAY)})
    before = M3.model_copy(
        update={"gameCreatedAt": ms(date(2026, 11, 22)) + 1, "review": ReviewState(due=TODAY)}
    )
    pool = {m.id: m for m in (on_since, corr, before)}
    assert [m.id for m in publish_study.select_week(pool, cfg, TODAY)] == ["abcdefgh-37"]
    # no scope configured: everything due is drilled
    assert len(publish_study.select_week(pool, CFG, TODAY)) == 3


def test_chapter_pgn_is_position_only():
    pgn = publish_study.chapter_pgn(M1)
    game = publish_study._pgn_games(pgn)[0]
    assert game.headers["FEN"] == FEN_W and game.headers["SetUp"] == "1"
    assert game.variations == []  # no solution and no game move on the board
    assert "Bxc7" not in pgn  # the answer appears nowhere in the chapter
    assert "сыграно 19. g3 — это не ответ" in game.comment
    assert publish_study.chapter_name(M1) == "Ход 19, белые (зевок) · abcdefgh"
    assert publish_study.move_label(M2) == "3..."


def test_answer_line():
    assert publish_study.answer_line(M1) == (
        "**19. Bxc7+!** Kxc7 20. Qxf6 · в партии 19. g3 (зевок, −80% шансов)"
    )
    assert publish_study.answer_line(M2).startswith("**3... g6!** 4. Qf3 · в партии 3... Nf6")


class FakeLichess:
    def __init__(self, existing):
        self.chapters = list(existing)
        self.calls = []

    def __call__(self, req: httpx.Request):
        self.calls.append((req.method, req.url.path))
        if req.method == "GET":
            body = "\n\n".join(
                f'[ChapterURL "https://lichess.org/study/STUDY001/{c}"]\n\n*' for c in self.chapters
            )
            return httpx.Response(200, text=body)
        if req.method == "DELETE":
            self.chapters.remove(req.url.path.rsplit("/", 1)[1])
            return httpx.Response(204)
        form = dict(httpx.QueryParams(req.content.decode()))
        assert form["mode"] == "normal" and form["orientation"] in ("white", "black")
        assert len(self.chapters) < 64
        new = f"ch{len(self.calls):06d}"
        self.chapters.append(new)
        return httpx.Response(200, json={"chapters": [{"id": new, "name": form["name"]}]})


def test_publish_rebuilds_then_noops_then_increments(tmp_path):
    path = tmp_path / "mistakes.jsonl"
    write_mistakes(path, M1, M2, M3)
    fake = FakeLichess(["old00001", "old00002"])
    client = LichessClient("t", transport=httpx.MockTransport(fake), sleep=lambda s: None)
    state = State()
    res = publish_study.publish(client, CFG, state, TODAY, mistakes_path=path)
    assert res["changed"] and res["added"] == 2 and res["deleted"] == 2
    assert state.study.format == publish_study.CHAPTER_FORMAT
    assert list(state.study.chapters) == ["abcdefgh-37", "ijklmnop-6"]
    assert sorted(fake.chapters) == sorted(state.study.chapters.values())
    # the last old chapter is deleted only after the new ones exist
    assert [m for m, _ in fake.calls] == ["GET", "DELETE", "POST", "POST", "DELETE"]

    n = len(fake.calls)
    assert publish_study.publish(client, CFG, state, TODAY, mistakes_path=path)["changed"] is False
    assert len(fake.calls) == n

    # M1 solved (no longer due), M3 becomes due: only those two change, M2 keeps its chapter
    kept = state.study.chapters["ijklmnop-6"]
    m1 = M1.model_copy(update={"review": ReviewState(box=1, due=date(2026, 12, 30))})
    m3 = M3.model_copy(update={"review": ReviewState(due=TODAY)})
    write_mistakes(path, m1, M2, m3)
    res = publish_study.publish(client, CFG, state, TODAY, mistakes_path=path)
    assert res["added"] == 1 and res["deleted"] == 1
    assert state.study.chapters["ijklmnop-6"] == kept
    assert set(state.study.chapters) == {"ijklmnop-6", "qrstuvwx-9"}
    assert sorted(fake.chapters) == sorted(state.study.chapters.values())


def test_save_study_id(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("lichess:\n  username: me\n  review_study_id: null       # TODO\n")
    publish_study.save_study_id("AbCd1234", cfg)
    assert "review_study_id: AbCd1234       # TODO" in cfg.read_text()


def test_checkin_render_parse_apply(tmp_path):
    path = tmp_path / "mistakes.jsonl"
    reviews = tmp_path / "reviews.jsonl"
    write_mistakes(path, M1, M2, M3)
    state = State()
    state.study.studyId = "STUDY001"
    state.study.chapters = {"abcdefgh-37": "ch1", "ijklmnop-6": "ch2", "qrstuvwx-9": "ch3"}
    body = checkin.render(CFG, state, TODAY, mistakes_path=path)
    assert "https://lichess.org/study/STUDY001/ch1" in body and "week=2026-W48" in body
    assert "ход 19 за белых" in body

    body = body.replace("- [ ] решил верно", "- [x] решил верно", 1)  # first: solved
    lines = body.splitlines()
    i = lines.index(next(line for line in lines if "`ijklmnop-6`" in line))
    lines[i + 2] = lines[i + 2].replace("[ ]", "[x]")  # second: missed; third: untouched
    body = "\n".join(lines)
    assert checkin.parse(body) == {
        "abcdefgh-37": "correct",
        "ijklmnop-6": "wrong",
        "qrstuvwx-9": "skipped",
    }

    weeks = tmp_path / "weeks.jsonl"
    paths = dict(mistakes_path=path, reviews_path=reviews, weeks_path=weeks)
    res = checkin.apply(body, 7, CFG, TODAY, **paths)
    assert res == {"recorded": 3, "correct": 1, "wrong": 1, "skipped": 1, "removed": 0, "week": 1}
    rows = {json.loads(line)["id"]: json.loads(line) for line in path.read_text().splitlines()}
    assert rows["abcdefgh-37"]["review"]["box"] == 1
    assert rows["ijklmnop-6"]["review"]["box"] == 0
    assert rows["qrstuvwx-9"]["review"]["due"] == TODAY.isoformat()
    assert json.loads(reviews.read_text().splitlines()[0])["week"] == "2026-W48"
    # applying the same issue again changes nothing
    again = checkin.apply(body, 7, CFG, TODAY, **paths)
    assert again["recorded"] == 0 and again["week"] == 0
    (row,) = [json.loads(line) for line in weeks.read_text().splitlines()]
    assert row | {"at": 0} == {
        "week": "2026-W48",
        "issue": 7,
        "energy": None,
        "trainingDays": [],
        "note": "",
        "at": 0,
    }


def test_week_fields_render_and_parse(tmp_path):
    body = checkin.render(CFG, State(), TODAY, mistakes_path=tmp_path / "none.jsonl")
    assert "нет позиций" in body and "- [ ] пн 2026-11-23" in body and "- [ ] вс 2026-11-29" in body
    assert checkin.parse_week_fields(body) == {"energy": None, "trainingDays": [], "note": ""}
    filled = (
        body.replace("- [ ] 2", "- [x] 2")
        .replace("- [ ] 4", "- [X] 4")  # two ticked: the first counts
        .replace("- [ ] вт 2026-11-24", "- [x] вт 2026-11-24")
        .replace("- [ ] сб 2026-11-28", "- [x] сб 2026-11-28")
        .replace(checkin.NOTE_PLACEHOLDER, "Простудился, играл мало.")
    )
    assert checkin.parse_week_fields(filled) == {
        "energy": 2,
        "trainingDays": ["2026-11-24", "2026-11-28"],
        "note": "Простудился, играл мало.",
    }
    assert checkin.parse(filled) == {}  # week fields never look like review positions
    two_lines = filled.replace("Простудился, играл мало.", "Простудился.\nИграл мало.")
    crlf = checkin.parse_week_fields(two_lines.replace("\n", "\r\n"))
    assert crlf["note"] == "Простудился.\nИграл мало." and crlf["energy"] == 2
    assert crlf["trainingDays"] == ["2026-11-24", "2026-11-28"]

    weeks = tmp_path / "weeks.jsonl"
    assert checkin.record_week(filled, 9, "2026-W48", weeks) is True
    assert checkin.record_week(filled, 9, "2026-W48", weeks) is False  # unchanged re-close
    edited = filled.replace("- [ ] пт 2026-11-27", "- [x] пт 2026-11-27")
    assert checkin.record_week(edited, 9, "2026-W48", weeks) is True  # latest row wins
    assert len(weeks.read_text().splitlines()) == 2


def test_board_side_matches_player_color():
    assert chess.Board(M1.fen).turn == chess.WHITE and chess.Board(M2.fen).turn == chess.BLACK


def _checkin_fixture(tmp_path, today=TODAY):
    path = tmp_path / "mistakes.jsonl"
    write_mistakes(path, M1, M2, M3)
    state = State()
    state.study.studyId = "STUDY001"
    state.study.chapters = {"abcdefgh-37": "ch1", "ijklmnop-6": "ch2", "qrstuvwx-9": "ch3"}
    body = checkin.render(CFG, state, today, mistakes_path=path)
    paths = dict(
        mistakes_path=path,
        reviews_path=tmp_path / "reviews.jsonl",
        weeks_path=tmp_path / "weeks.jsonl",
    )
    return body, paths


def _tick(body, mid, label):
    lines = body.splitlines()
    i = lines.index(next(line for line in lines if f"`{mid}`" in line))
    j = next(k for k in range(i + 1, i + 3) if label in lines[k])
    lines[j] = lines[j].replace("[ ]", "[x]")
    return "\n".join(lines) + "\n"


def _boxes(paths):
    return {
        json.loads(line)["id"]: json.loads(line)["review"]
        for line in paths["mistakes_path"].read_text().splitlines()
    }


def test_re_close_records_changed_results_and_moves_leitner_once(tmp_path):
    body, paths = _checkin_fixture(tmp_path)
    first = _tick(body, "abcdefgh-37", checkin.SOLVED)  # the other two: skipped
    assert checkin.apply(first, 7, CFG, TODAY, **paths)["recorded"] == 3
    assert _boxes(paths)["ijklmnop-6"]["attempts"] == 0

    # end of the week: the skipped ones are answered, the first is unchanged
    later = date(2026, 11, 29)
    second = _tick(_tick(first, "ijklmnop-6", checkin.SOLVED), "qrstuvwx-9", checkin.MISSED)
    res = checkin.apply(second, 7, CFG, later, **paths)
    assert res | {"week": 0} == {
        "recorded": 2,
        "correct": 1,
        "wrong": 1,
        "skipped": 0,
        "removed": 0,
        "week": 0,
    }
    boxes = _boxes(paths)
    assert boxes["abcdefgh-37"]["attempts"] == 1 and boxes["abcdefgh-37"]["box"] == 1
    assert boxes["ijklmnop-6"]["attempts"] == 1 and boxes["ijklmnop-6"]["box"] == 1
    assert boxes["qrstuvwx-9"]["attempts"] == 1 and boxes["qrstuvwx-9"]["box"] == 0

    # a correction after an answer: new row (latest wins), but no second Leitner move
    third = second.replace(
        f"- [x] {checkin.SOLVED}", f"- [ ] {checkin.SOLVED}", 1
    )  # untick the first position's "solved" …
    third = _tick(third, "abcdefgh-37", checkin.MISSED)  # … and mark it missed
    res = checkin.apply(third, 7, CFG, later, **paths)
    assert res["recorded"] == 1 and res["wrong"] == 1
    assert _boxes(paths)["abcdefgh-37"] == boxes["abcdefgh-37"]

    # unticking everything doesn't downgrade answered positions to skipped
    blank = third.replace("- [x]", "- [ ]")
    assert checkin.apply(blank, 7, CFG, later, **paths)["recorded"] == 0
    # the same body again is a no-op
    assert checkin.apply(third, 7, CFG, later, **paths)["recorded"] == 0

    rows = [json.loads(line) for line in paths["reviews_path"].read_text().splitlines()]
    assert len(rows) == 6
    latest = {r["id"]: r["result"] for r in latest_reviews(rows)}
    assert latest == {"abcdefgh-37": "wrong", "ijklmnop-6": "correct", "qrstuvwx-9": "wrong"}


def test_latest_reviews_keeps_one_row_per_issue_and_position():
    rows = [
        {"id": "a", "issue": 1, "result": "skipped", "at": 1},
        {"id": "a", "issue": 2, "result": "wrong", "at": 2},  # another week's check-in
        {"id": "a", "issue": 1, "result": "correct", "at": 3},
    ]
    assert [(r["issue"], r["result"]) for r in latest_reviews(reversed(rows))] == [
        (2, "wrong"),
        (1, "correct"),
    ]


def test_close_before_the_week_starts_is_refused(tmp_path):
    sunday = date(2026, 11, 29)  # issue #14: rendered and closed the same Sunday
    body, paths = _checkin_fixture(tmp_path, today=sunday)
    assert "week=2026-W49" in body
    body = _tick(body, "abcdefgh-37", checkin.SOLVED).replace(
        "- [ ] пт 2026-12-04", "- [x] пт 2026-12-04"
    )
    before = paths["mistakes_path"].read_text()
    with pytest.raises(checkin.CheckinTooEarly) as e:
        checkin.apply(body, 14, CFG, sunday, **paths)
    assert e.value.starts == date(2026, 11, 30)
    assert not paths["reviews_path"].exists() and not paths["weeks_path"].exists()
    assert paths["mistakes_path"].read_text() == before
    # from Monday on it is accepted
    assert checkin.apply(body, 14, CFG, date(2026, 11, 30), **paths)["recorded"] == 3


def test_future_training_days_are_not_recorded(tmp_path):
    body, paths = _checkin_fixture(tmp_path)  # W48, closed on Friday 2026-11-27
    for d in ("ср 2026-11-25", "пт 2026-11-27", "сб 2026-11-28"):
        body = body.replace(f"- [ ] {d}", f"- [x] {d}")
    checkin.apply(body, 7, CFG, TODAY, **paths)
    (row,) = [json.loads(line) for line in paths["weeks_path"].read_text().splitlines()]
    assert row["trainingDays"] == ["2026-11-25", "2026-11-27"]


def test_re_close_counts_days_an_early_row_listed_too_soon(tmp_path, monkeypatch):
    # issue #14: closed on 2026-11-29 (before closes were refused) with 12-04 ticked, then
    # re-closed on Sunday 12-06 with the same answers; 12-04 has happened by then and counts
    def ms(*ymdh):
        return int(datetime(*ymdh, tzinfo=UTC).timestamp() * 1000)

    weeks = tmp_path / "weeks.jsonl"
    early = {"week": "2026-W49", "issue": 14, "energy": 4, "trainingDays": ["2026-12-04"]}
    weeks.write_text(json.dumps(early | {"note": "", "at": ms(2026, 11, 29, 12)}) + "\n")
    assert week.reported_days(json.loads(weeks.read_text())) == set()
    monkeypatch.setattr(checkin, "now_ms", lambda: ms(2026, 12, 6, 12))
    body = "\n".join(checkin.week_fields("2026-W49"))
    body = body.replace("- [ ] 4", "- [x] 4").replace("- [ ] пт 2026-12-04", "- [x] пт 2026-12-04")
    sunday = date(2026, 12, 6)
    assert checkin.record_week(body, 14, "2026-W49", weeks, today=sunday)
    last = json.loads(weeks.read_text().splitlines()[-1])
    assert week.reported_days(last) == {date(2026, 12, 4)}
    # closing again with the same answers is still a no-op
    assert not checkin.record_week(body, 14, "2026-W49", weeks, today=sunday)


def test_publish_rebuilds_once_when_the_chapter_format_changes(tmp_path):
    path = tmp_path / "mistakes.jsonl"
    write_mistakes(path, M1, M2, M3)
    fake = FakeLichess(["gb000001", "gb000002"])
    client = LichessClient("t", transport=httpx.MockTransport(fake), sleep=lambda s: None)
    state = State()  # as saved before issue #13: format 1, same positions, gamebook chapters
    state.study.studyId = "STUDY001"
    state.study.chapters = {"abcdefgh-37": "gb000001", "ijklmnop-6": "gb000002"}
    res = publish_study.publish(client, CFG, state, TODAY, mistakes_path=path)
    assert res["changed"] and res["added"] == 2 and res["deleted"] == 2
    assert not set(state.study.chapters.values()) & {"gb000001", "gb000002"}
    assert publish_study.publish(client, CFG, state, TODAY, mistakes_path=path)["changed"] is False


def test_checkin_answer_is_collapsed_and_ignored_by_the_parser(tmp_path):
    body, _ = _checkin_fixture(tmp_path)
    assert "<details><summary>Ответ</summary>" in body
    assert "**19. Bxc7+!** Kxc7 20. Qxf6" in body
    ticked = _tick(_tick(body, "abcdefgh-37", checkin.SOLVED), "ijklmnop-6", checkin.MISSED)
    assert checkin.parse(ticked) == {
        "abcdefgh-37": "correct",
        "ijklmnop-6": "wrong",
        "qrstuvwx-9": "skipped",
    }


def test_refresh_keeps_ticks_across_a_study_change(tmp_path):
    body, paths = _checkin_fixture(tmp_path)  # issued for 2026-W48
    old = _tick(_tick(body, "abcdefgh-37", checkin.SOLVED), "ijklmnop-6", checkin.MISSED)
    old = (
        old.replace("- [ ] 4", "- [x] 4")
        .replace("- [ ] пн 2026-11-23", "- [x] пн 2026-11-23")
        .replace(checkin.NOTE_PLACEHOLDER, "Мало сна.")
    ).replace("\n", "\r\n")
    # mid-week the study is rebuilt: new chapter IDs, M1 and M3 dropped from it
    state = State()
    state.study.studyId = "STUDY001"
    state.study.chapters = {"ijklmnop-6": "new00002"}
    new = checkin.refresh(old, CFG, state, date(2026, 11, 25), paths["mistakes_path"])
    assert "week=2026-W48" in new and "STUDY001/new00002" in new and "/ch1)" not in new
    # answered M1 stays listed (closing records it); unanswered M3 is gone
    assert checkin.parse(new) == {"ijklmnop-6": "wrong", "abcdefgh-37": "correct"}
    assert "позиция убрана из разбора" in new
    assert checkin.parse_week_fields(new) == checkin.parse_week_fields(old)
    assert checkin.parse_week_fields(new)["note"] == "Мало сна."


def test_refresh_then_re_close_clears_stale_skips(tmp_path):
    body, paths = _checkin_fixture(tmp_path, today=date(2026, 11, 22))  # issued for W48
    # an early close: M1 answered, M2 and M3 recorded as skipped
    first = _tick(body, "abcdefgh-37", checkin.SOLVED)
    checkin.apply(first, 7, CFG, date(2026, 11, 23), **paths)
    # mid-week the study keeps only M2; the refreshed body drops unanswered M3
    state = State()
    state.study.studyId = "STUDY001"
    state.study.chapters = {"ijklmnop-6": "new00002"}
    new = checkin.refresh(first, CFG, state, date(2026, 11, 25), paths["mistakes_path"])
    assert "qrstuvwx-9" not in new
    closed = _tick(new, "ijklmnop-6", checkin.SOLVED)
    res = checkin.apply(closed, 7, CFG, date(2026, 11, 29), **paths)
    assert res["correct"] == 1 and res["removed"] == 1
    rows = latest_reviews(json.loads(x) for x in paths["reviews_path"].read_text().splitlines())
    assert {r["id"]: r["result"] for r in rows} == {
        "abcdefgh-37": "correct",
        "ijklmnop-6": "correct",
        "qrstuvwx-9": "removed",
    }
    assert _boxes(paths)["qrstuvwx-9"]["attempts"] == 0  # no Leitner move for a removal
    log = {"week": "2026-W48", "issue": 7, "trainingDays": [], "at": 0}
    done = week.week_done(
        "2026-W48",
        CFG,
        date(2026, 11, 29),
        games=[],
        puzzles=[],
        reviews=rows,
        focus=None,
        log=log,
    )
    assert done["criteria"]["checkin"] | {"closed": True} == {
        "closed": True,
        "answered": 2,
        "skipped": 0,
        "met": True,
    }
    # closing again changes nothing
    assert checkin.apply(closed, 7, CFG, date(2026, 11, 29), **paths)["recorded"] == 0
