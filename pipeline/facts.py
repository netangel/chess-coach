"""Checkable facts about a critical moment (issue: coach explanations must match the board).

The engine says *what* was best; these facts say *why*, but only what a board can prove:
which of the player's pieces stand en prise after the played move, whether a move checks,
captures or mates, and the material change along an engine line. The coach quotes these in
the journal instead of describing positions from memory. Pins, x-rays and deeper tactics are
not modelled: an empty `enPrise` does not mean nothing was lost.

All moves are accepted in UCI or SAN; output moves are SAN, squares are algebraic.
"""

from __future__ import annotations

import chess

from .tags import VALUE

LETTER = {chess.PAWN: "P", chess.KNIGHT: "N", chess.BISHOP: "B", chess.ROOK: "R", chess.QUEEN: "Q"}


def _parse(board: chess.Board, move: str) -> chess.Move:
    try:
        parsed = chess.Move.from_uci(move)
        if parsed in board.legal_moves:
            return parsed
    except ValueError:
        pass
    return board.parse_san(move)


def _piece(board: chess.Board, square: int) -> str:
    piece = board.piece_at(square)
    letter = "K" if piece.piece_type == chess.KING else LETTER[piece.piece_type]
    return f"{letter}{chess.square_name(square)}"


def material(board: chess.Board, color: chess.Color) -> int:
    """Material of `color` minus the opponent's, in pawns."""
    score = 0
    for piece_type, val in VALUE.items():
        score += val * len(board.pieces(piece_type, color))
        score -= val * len(board.pieces(piece_type, not color))
    return score


def move_facts(board: chess.Board, move: chess.Move) -> dict:
    """SAN, and whether the move checks, mates or captures (what) in `board`."""
    captured = None
    if board.is_capture(move):
        square = move.to_square
        if board.is_en_passant(move):
            square = move.to_square + (-8 if board.turn == chess.WHITE else 8)
        captured = _piece(board, square)
    after = board.copy(stack=False)
    after.push(move)
    return {
        "san": board.san(move),
        "check": after.is_check(),
        "mate": after.is_checkmate(),
        "captures": captured,
    }


def _value(board: chess.Board, square: int) -> int:
    piece_type = board.piece_type_at(square)
    return 100 if piece_type == chess.KING else VALUE[piece_type]


def _legal_capture(board: chess.Board, origin: int, square: int) -> bool:
    promotion = None
    if board.piece_type_at(origin) == chess.PAWN and chess.square_rank(square) in (0, 7):
        promotion = chess.QUEEN
    return board.is_legal(chess.Move(origin, square, promotion=promotion))


def exchange_gain(board: chess.Board, square: int) -> int:
    """What the side to move wins by capturing on `square` (static exchange, in pawns).

    Captures alternate cheapest-first and either side may stop; a king captures only last.
    The first capture must be legal; after it, x-rays and pins are ignored, so this is a
    simple count, not an engine verdict.
    """
    target = board.piece_at(square)
    if target is None or target.color == board.turn:
        return 0
    # the first capture must be legal (pins, a check to answer); later ones are only counted
    first = [s for s in board.attackers(board.turn, square) if _legal_capture(board, s, square)]
    sides = [
        sorted(_value(board, s) for s in first),
        sorted(_value(board, s) for s in board.attackers(not board.turn, square)),
    ]
    gains = [_value(board, square)]
    on_square = None
    side = 0
    while sides[side]:
        attacker = sides[side].pop(0)
        if attacker == 100 and sides[1 - side]:
            break  # the king cannot capture into a defended square
        if on_square is not None:
            gains.append(on_square - gains[-1])
        on_square = attacker
        side = 1 - side
    # gains[i]: balance after capture i+1 for the side that made it; resolve stop options
    while len(gains) > 1:
        last = gains.pop()
        gains[-1] = -max(-gains[-1], last)
    return max(gains[0], 0) if on_square is not None else 0


def en_prise(board: chess.Board, color: chess.Color) -> list[dict]:
    """Pieces of `color` (not the king) the side to move wins material on by a simple
    exchange of captures on that square (`exchange_gain` > 0)."""
    out = []
    for square, piece in board.piece_map().items():
        if piece.color != color or piece.piece_type == chess.KING:
            continue
        gain = exchange_gain(board, square)
        if gain <= 0:
            continue
        out.append(
            {
                "piece": _piece(board, square),
                "attackers": sorted(_piece(board, a) for a in board.attackers(not color, square)),
                "defenders": sorted(_piece(board, d) for d in board.attackers(color, square)),
                "loses": gain,
            }
        )
    return sorted(out, key=lambda p: p["piece"])


def line_facts(board: chess.Board, line: list[str], color: chess.Color) -> dict | None:
    """First move's facts, the line in SAN, and `color`'s material change over the line."""
    if not line:
        return None
    b = board.copy(stack=False)
    first = _parse(b, line[0])
    facts = move_facts(b, first)
    start = material(b, color)
    sans = []
    for move in line:
        try:
            parsed = _parse(b, move)
        except ValueError:
            break  # a stored line that no longer replays: keep the part that does
        sans.append(b.san(parsed))
        b.push(parsed)
    facts["line"] = sans
    facts["material"] = material(b, color) - start
    facts["endsInMate"] = b.is_checkmate()
    return facts


def moment_facts(
    fen: str, played: str, best_line: list[str], reply_line: list[str] | None = None
) -> dict:
    """Facts for the player's move `played` in `fen` (player to move).

    - `played`: the move's facts, and `enPrise`: the player's pieces en prise after it;
    - `best`: the engine's best line from `fen`;
    - `reply`: the engine's best line for the opponent after the played move (if known).
    `material` is always from the player's side: +3 = the player wins a piece over the line.
    """
    board = chess.Board(fen)
    me = board.turn
    move = _parse(board, played)
    after = board.copy(stack=False)
    after.push(move)
    return {
        "played": move_facts(board, move),
        "enPrise": en_prise(after, me),
        "best": line_facts(board, best_line, me),
        "reply": line_facts(after, reply_line or [], me),
    }


def describe(facts: dict) -> list[str]:
    """Plain lines for a reader (the coach); every line is a fact from `facts`."""

    def move(f: dict) -> str:
        bits = [f["san"]]
        if f["captures"]:
            bits.append(f"takes {f['captures']}")
        if f["mate"]:
            bits.append("mate")
        elif f["check"]:
            bits.append("check")
        return ", ".join(bits)

    out = [f"played: {move(facts['played'])}"]
    for p in facts["enPrise"]:
        defended = ", ".join(p["defenders"]) or "nothing"
        out.append(
            f"after it, en prise: {p['piece']} attacked by {', '.join(p['attackers'])}, "
            f"defended by {defended} (simple exchange loses {p['loses']})"
        )
    for key, label in (("reply", "opponent's best reply"), ("best", "best instead")):
        line = facts.get(key)
        if not line:
            continue
        tail = "ends in mate" if line["endsInMate"] else f"material {line['material']:+d}"
        out.append(f"{label}: {move(line)}; line {' '.join(line['line'])} ({tail})")
    return out
