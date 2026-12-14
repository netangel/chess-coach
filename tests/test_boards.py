import json
import xml.etree.ElementTree as ET
from datetime import date

import chess

from pipeline import boards, site
from pipeline.config import load_config
from pipeline.fetch import GAMES_PATH, iter_ndjson
from pipeline.mistakes import load_mistakes
from pipeline.state import State

BLUNDER = "[34.Qf6+??](https://lichess.org/7y2463Fl/white#67)"


def build(*texts):
    return boards.build_boards(texts, iter_ndjson(GAMES_PATH))


def test_only_move_links_count():
    text = f"""{BLUNDER} и ещё раз {BLUNDER}, [партия](https://lichess.org/HCLbWrSU),
    [без цвета](https://lichess.org/HCLbWrSU#33), [тема](https://lichess.org/training/mix),
    [глава](https://lichess.org/study/IElg3khy/Nq0TVzvS#5)"""
    assert boards.linked_moments(text) == [("7y2463Fl", 67), ("HCLbWrSU", 33)]


def test_the_move_under_discussion_is_the_ply_in_the_link():
    """`#67` is the position after ply 67; the player had the one after ply 66 to solve."""
    built = build(BLUNDER)
    game = built["games"]["7y2463Fl"]
    mistake = load_mistakes()["7y2463Fl-67"]
    assert game["moves"][65]["fen"] == mistake.fen.split()[0]
    assert game["moves"][66]["label"] == "34.Qf6+" and game["moves"][66]["uci"] == "c6f6"
    assert game["moves"][67]["label"] == "34…Ke8"
    assert game["start"] == chess.STARTING_BOARD_FEN


def test_engine_lines_start_from_the_right_side_of_the_move():
    moment = build(BLUNDER)["moments"]["7y2463Fl#67"]
    assert moment["best"][0]["label"] == "34.Rxd8"  # instead of the move
    assert moment["reply"][0]["label"] == "34…exf6"  # after the move, though it was not played
    assert moment["class"] == "blunder"
    assert round(moment["winBefore"]) == 100 and round(moment["winAfter"]) == 30


def test_links_without_a_position_get_no_board():
    built = build(
        "https://lichess.org/AAAAAAAA/white#10 https://lichess.org/7y2463Fl/white#0 "
        "https://lichess.org/7y2463Fl/white#999"
    )
    assert built == {"games": {}, "moments": {}}


def test_a_game_without_analysis_still_gets_its_board(monkeypatch):
    monkeypatch.setattr(boards, "load_cached", lambda game_id: None)
    built = build(BLUNDER)
    assert built["moments"]["7y2463Fl#67"] == {"best": [], "reply": []}
    assert len(built["games"]["7y2463Fl"]["moves"]) >= 67


def test_a_broken_engine_line_is_cut_where_it_stops_replaying():
    moves = [chess.Move.from_uci(m) for m in ("e2e4", "e7e5", "e4e5")]
    assert [s["label"] for s in boards.steps(chess.Board(), moves)] == ["1.e4", "1…e5"]


def test_site_ships_the_pieces_and_the_boards(tmp_path, monkeypatch):
    journal = tmp_path / "2026-W50.md"
    journal.write_text(BLUNDER, encoding="utf-8")
    monkeypatch.setattr(site, "latest_journal", lambda: journal)
    out = site.build(load_config(), State(), date(2026, 12, 14), out=tmp_path / "dist")
    root = ET.fromstring((out / "pieces.svg").read_text(encoding="utf-8"))
    ids = {s.get("id") for s in root.iter("{http://www.w3.org/2000/svg}symbol")}
    assert ids == {c + p for c in "wb" for p in "KQRBNP"}
    assert (out / "board.js").exists()
    data = json.loads((out / "dashboard.json").read_text(encoding="utf-8"))
    assert "7y2463Fl#67" in data["boards"]["moments"]
