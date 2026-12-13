import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from pipeline import metrics, publish_study, selfanalysis
from pipeline.config import Config
from pipeline.lichess_client import LichessClient
from pipeline.models import Mistake
from pipeline.review import ReviewState

FIXTURE = Path(__file__).parent / "fixtures" / "self_analysis_study.pgn"
CFG = Config.model_validate(
    {
        "lichess": {
            "username": "netangel",
            "review_study_id": "STUDY001",
            "self_analysis_study_id": "IElg3khy",
        }
    }
)
TODAY = date(2026, 12, 2)


def ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000)


def chapters() -> dict[str, str]:
    out = {}
    for c in selfanalysis.split_chapters(FIXTURE.read_text(encoding="utf-8")):
        out[selfanalysis.chapter_game_id(c)] = c
    return out


def write_games(path: Path, *ids: str) -> None:
    path.write_text(
        "".join(json.dumps({"id": i, "createdAt": ms(TODAY), "perf": "rapid"}) + "\n" for i in ids)
    )


def test_split_and_match_chapters():
    assert list(chapters()) == ["dPNmKRLR", "le6QbAHJ", "zzzzzzzz", "enginexx"]
    site_only = '[Event "x"]\n[Site "https://lichess.org/game/AbCd1234"]\n\n*\n'
    assert selfanalysis.chapter_game_id(site_only) == "AbCd1234"


def test_sync_writes_matched_chapters_and_overwrites_edits(tmp_path):
    text = FIXTURE.read_text(encoding="utf-8")
    served = {"text": text}

    def handler(req: httpx.Request):
        assert req.url.path == "/api/study/IElg3khy.pgn"
        assert req.url.params["comments"] == "true"
        return httpx.Response(200, text=served["text"])

    client = LichessClient("t", transport=httpx.MockTransport(handler), sleep=lambda s: None)
    games = tmp_path / "games.ndjson"
    write_games(games, "dPNmKRLR", "le6QbAHJ", "enginexx")
    out = tmp_path / "self"
    res = selfanalysis.sync(client, CFG, games_path=games, directory=out)
    assert res.added == 3 and "1 without a game" in str(res)
    assert sorted(p.name for p in out.iterdir()) == [
        "dPNmKRLR.pgn",
        "enginexx.pgn",
        "le6QbAHJ.pgn",
    ]
    assert (out / "le6QbAHJ.pgn").read_text() == chapters()["le6QbAHJ"]  # as exported
    assert selfanalysis.sync(client, CFG, games_path=games, directory=out).added == 0
    # the player edits an annotation: that game's file is replaced
    served["text"] = text.replace("бессмысленный ход", "лишний ход", 1)
    assert selfanalysis.sync(client, CFG, games_path=games, directory=out).added == 1
    assert "лишний ход" in (out / "le6QbAHJ.pgn").read_text()


def test_sync_skipped_without_study():
    cfg = CFG.model_copy(deep=True)
    cfg.lichess.self_analysis_study_id = None
    assert "skipped" in str(selfanalysis.sync(None, cfg))


def test_parse_own_marks_main_line_and_conclusion():
    rec = selfanalysis.parse_chapter(chapters()["le6QbAHJ"], "netangel")
    assert rec["playerColor"] == "black" and rec["reviewed"] is True
    # own (black) moves only: 25.Qf8+?? and 36.Nf8+?? are White's; (4... Be6) is a side line;
    # 21...d4? has no comment, so it is no mark (a bare NAG may come from Lichess analysis)
    assert [(m["ply"], m["san"], m["nag"]) for m in rec["marks"]] == [
        (6, "Nf6", "?!"),
        (8, "Nxe4", "??"),
        (10, "Qe7", "?"),
        (12, "Qf6", "?!"),
        (16, "Qxf7", "?!"),
        (32, "Nd4", "?!"),
        (38, "d5", "?!"),
        (46, "Bd7", "?"),
        (52, "Kh6", "??"),
    ]
    assert rec["marks"][2]["comment"] == "бессмысленный ход"
    # multi-line conclusion from the last move's comment; that move (59...Qe4#) is no mark
    assert rec["conclusion"].startswith("глупые ошибки в начале партии")
    assert "\n" in rec["conclusion"] and rec["conclusion"].endswith("противник много ошибался")
    assert rec["chapterUrl"] == "https://lichess.org/study/IElg3khy/YjiUAww6"


def test_parse_unannotated_and_engine_comments():
    empty = selfanalysis.parse_chapter(chapters()["dPNmKRLR"], "netangel")
    assert empty | {"chapterUrl": None} == {
        "playerColor": "white",
        "chapterUrl": None,
        "marks": [],
        "conclusion": None,
        "engineComments": 0,
        "reviewed": False,
    }
    eng = selfanalysis.parse_chapter(chapters()["enginexx"], "netangel")
    # 2.Nf3?! carries Lichess's own analysis comment: not the player's mark
    assert [m["san"] for m in eng["marks"]] == ["Bc4"] and eng["engineComments"] == 1
    assert eng["marks"][0]["comment"] == "сам: слон висит"
    assert eng["conclusion"] == "следить за слоном" and eng["reviewed"] is True


def test_parse_marks_from_an_analysed_game_need_own_words():
    # a chapter made from a game Lichess analysed: every move has [%eval], and the engine's
    # NAG and text come with it; only marks with the player's own words count
    pgn = """[Event "rated rapid game"]
[White "netangel"]
[Black "rival"]
[Result "0-1"]
[GameId "HCLbWrSU"]

1. e4 { [%eval 0.18] } 1... e5 { [%eval 0.22] } 2. d3?! { [%eval -0.3] }
{ Inaccuracy. Nf3 was best. } { лучше Nf3? }
2... Nc6 { [%eval 0.0] } 3. Nf3?? { [%eval -6.4] } { Blunder. Rf3 was best. }
3... Nf6 { [%eval #-9] } 4. Be2? { [%eval #-9] } { Checkmate is now unavoidable. Qe2 was best. }
4... Be7 { Вывод: в следующей партии считать взятия } 0-1
"""
    rec = selfanalysis.parse_chapter(pgn, "netangel")
    assert [(m["san"], m["comment"]) for m in rec["marks"]] == [("d3", "лучше Nf3?")]
    assert rec["engineComments"] == 3
    assert rec["conclusion"] == "в следующей партии считать взятия" and rec["reviewed"] is True


def ply(n, cls=None, drop=0.0, before=50.0, by_player=True, missed_win=False):
    return {
        "ply": n,
        "san": f"m{n}",
        "byPlayer": by_player,
        "class": cls,
        "winBefore": before,
        "winAfter": before - drop,
        "winDrop": drop,
        "missedWin": missed_win,
    }


def test_compare_with_one_own_move_tolerance():
    analysis = {
        "plies": [
            ply(8, "blunder", 30),
            ply(10, "inaccuracy", 6),
            ply(18, "blunder", 30),
            ply(30, "blunder", 30, before=10),  # already lost: not a critical moment
            ply(40, "mistake", 12),
            ply(52, "blunder", 30),
        ]
    }
    marks = [{"ply": p} for p in (8, 12, 16, 32)]
    tags = {40: ["middlegame.defence"], 52: ["tactics.fork"]}
    res = selfanalysis.compare(marks, analysis, tags)
    # 8 exact, 18 one own move after the mark at 16; 40 and 52 missed
    assert res["critical"] == 4 and res["found"] == 2
    assert [(m["ply"], m["tactical"]) for m in res["missed"]] == [(40, False), (52, True)]
    # 12 is next to the inaccuracy at 10, 32 next to the (lost-position) blunder at 30
    assert res["unconfirmedMarks"] == []
    assert selfanalysis.compare([{"ply": 24}], analysis, {})["unconfirmedMarks"] == [24]


def mistake(gid: str, played: date) -> Mistake:
    return Mistake(
        id=f"{gid}-9",
        gameId=gid,
        perf="rapid",
        ply=9,
        url=f"https://lichess.org/{gid}/white#9",
        fen="r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 3",
        playerColor="black",
        played="Nf6",
        best="g6",
        pv=["g6"],
        cls="blunder",
        winBefore=60.0,
        winDrop=40.0,
        phase="opening",
        timePressure=False,
        missedWin=False,
        tags=["tactics.other"],
        gameCreatedAt=ms(played),
        createdAt=1,
        review=ReviewState(due=TODAY),
    )


def test_unreviewed_games_are_held_back_up_to_three_days():
    pool = {
        m.id: m
        for m in (
            mistake("yesterdy", date(2026, 12, 1)),  # not analysed yet: wait
            mistake("reviewed", date(2026, 12, 1)),  # analysed: in
            mistake("threedys", date(2026, 11, 29)),  # never analysed, 3 days: in anyway
        )
    }
    picked = publish_study.select_week(pool, CFG, TODAY, {"reviewed"})
    assert sorted(m.gameId for m in picked) == ["reviewed", "threedys"]
    assert len(publish_study.select_week(pool, CFG, TODAY, None)) == 3  # no study: no hold
    cfg = CFG.model_copy(deep=True)
    cfg.review.hold_unreviewed_days = None
    assert len(publish_study.select_week(pool, cfg, TODAY, set())) == 3


def test_build_records_and_metrics(tmp_path):
    raw = tmp_path / "self"
    raw.mkdir()
    for gid, text in chapters().items():
        (raw / f"{gid}.pgn").write_text(text)
    games = tmp_path / "games.ndjson"
    write_games(games, "dPNmKRLR", "le6QbAHJ")  # zzzzzzzz and enginexx: no game, skipped
    analysis_dir = tmp_path / "analysis"
    analysis_dir.mkdir()
    (analysis_dir / "le6QbAHJ.json").write_text(
        json.dumps(
            {
                "plies": [
                    ply(8, "blunder", 30),
                    ply(10, "inaccuracy", 6),
                    ply(18, "blunder", 30),
                    ply(52, "blunder", 30),
                ]
            }
        )
    )
    recs = selfanalysis.build_records(
        CFG,
        directory=raw,
        games_path=games,
        analysis_dir=analysis_dir,
        mistakes_path=tmp_path / "none.jsonl",
    )
    by_id = {r["gameId"]: r for r in recs}
    assert sorted(by_id) == ["dPNmKRLR", "le6QbAHJ"]
    assert by_id["dPNmKRLR"]["engine"] is None and by_id["dPNmKRLR"]["week"] == "2026-W49"
    assert by_id["le6QbAHJ"]["engine"]["found"] == 3  # 16 is one own move from 18
    assert by_id["le6QbAHJ"]["engine"]["unconfirmedMarks"] == [32, 38, 46]
    assert selfanalysis.reviewed_game_ids(raw, "netangel") == {"le6QbAHJ", "enginexx"}

    counted = [{"id": "dPNmKRLR"}, {"id": "le6QbAHJ"}, {"id": "notInStd"}]
    sa = metrics.self_analysis_metrics(recs, counted)
    assert sa["games"] == 3 and sa["reviewedGames"] == 1
    assert sa["criticalMomentsFoundShare"] == {"value": 1.0, "k": 3, "n": 3}
    assert sa["unconfirmedMarkShare"] == {"value": 0.333, "k": 3, "n": 9}
    assert sa["missedTactical"] == 0 and sa["missedOther"] == 0
