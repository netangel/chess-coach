import chess

from pipeline import facts
from pipeline.mistakes import facts_report, mistake_facts
from pipeline.models import Mistake

# 7y2463Fl after 33...Kf7: the d8 rook is defended by the g8 queen; f6 is covered by e7
QF6 = "3r2q1/2p1pkB1/2Q5/p1p1P3/2P5/8/P1P2P2/1R1R2K1 w - - 10 34"
# HCLbWrSU before 18.Rxf5: the e3 knight is attacked twice (Qg5, Re8), defended once (Qd3)
RXF5 = "r1b1r1k1/p1p2ppp/2pp4/5bq1/3P4/2PQN3/PP4PP/R4RK1 w - - 0 18"


def test_queen_left_under_a_pawn():
    f = facts.moment_facts(QF6, "c6f6", ["d1d8", "g8g7"], ["e7f6", "d1d8"])
    assert f["played"] == {"san": "Qf6+", "check": True, "mate": False, "captures": None}
    assert f["enPrise"] == [
        {
            "piece": "Qf6",
            "attackers": ["Kf7", "Pe7"],
            "defenders": ["Bg7", "Pe5"],
            "loses": 8,
        }
    ]
    # the g7 bishop is attacked twice, but Black is in check: Qxg7 is not legal now
    assert f["reply"]["san"] == "exf6" and f["reply"]["captures"] == "Qf6"
    assert f["reply"]["material"] == -4  # queen for a rook over the two-move line
    # Rxd8 only trades: the queen recaptures, so the rook was not "free"
    assert f["best"]["captures"] == "Rd8" and f["best"]["line"] == ["Rxd8", "Qxg7+"]
    assert f["best"]["material"] == 2


def test_attacked_twice_defended_once_and_san_input():
    f = facts.moment_facts(RXF5, "Rxf5", ["Nxf5", "g6", "Rf3"])
    pieces = {p["piece"]: p for p in f["enPrise"]}
    assert pieces["Ne3"]["loses"] == 3 and pieces["Ne3"]["defenders"] == ["Qd3"]
    assert f["best"]["material"] == 3 and f["reply"] is None


def test_missed_mate_and_describe():
    fen = "4k1q1/2p1p1B1/4PQ2/2p5/p1P5/8/P1P2P2/3R2K1 w - - 0 37"
    f = facts.moment_facts(fen, "Rd7", ["Qg6+", "Qf7", "exf7#"])
    assert f["best"]["endsInMate"] and f["best"]["check"]
    lines = facts.describe(f)
    assert lines[0] == "played: Rd7"
    assert "Qf6 attacked by Pe7" in lines[1]
    assert lines[-1].startswith("best instead: Qg6+, check;") and "ends in mate" in lines[-1]


def test_exchange_gain_stops_when_recapture_loses():
    # a knight defended by a pawn and attacked by a rook: taking loses material, so no gain
    board = chess.Board("4k3/8/8/3n4/4p3/8/8/3RK3 w - - 0 1")
    assert facts.exchange_gain(board, chess.D5) == 3  # undefended (e4 pawn defends d3/f3)
    board = chess.Board("4k3/8/4p3/3n4/8/8/8/3RK3 w - - 0 1")
    assert facts.exchange_gain(board, chess.D5) == 0
    # the king cannot take a defended piece
    board = chess.Board("8/8/8/8/8/2p5/1n6/K7 w - - 0 1")
    assert facts.exchange_gain(board, chess.B2) == 0


def test_report_from_a_record_without_stored_facts(tmp_path):
    m = Mistake.model_validate(
        {
            "id": "7y2463Fl-67",
            "gameId": "7y2463Fl",
            "perf": "rapid",
            "ply": 67,
            "url": "https://lichess.org/7y2463Fl/white#67",
            "fen": QF6,
            "playerColor": "white",
            "played": "Qf6+",
            "best": "Rxd8",
            "pv": ["Rxd8", "Qxg7+"],
            "class": "blunder",
            "winBefore": 100.0,
            "winDrop": 69.99,
            "phase": "endgame",
            "timePressure": False,
            "missedWin": False,
            "tags": [],
            "gameCreatedAt": 1797026751241,
            "createdAt": 1797067209823,
            "review": {"box": 0, "due": "2026-12-13", "attempts": 0},
        }
    )
    assert mistake_facts(m)["reply"] is None
    path = tmp_path / "mistakes.jsonl"
    path.write_text(m.model_dump_json(by_alias=True) + "\n", encoding="utf-8")
    report = facts_report(path, week="2026-W50")
    assert report.startswith("7y2463Fl 34.Qf6+ (blunder, win% 100 → 30)")
    assert "Qf6 attacked by Kf7, Pe7" in report
    assert facts_report(path, games=["other"]) == "no critical moments match"
