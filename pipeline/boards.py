"""Boards for the positions the coach links to (DESIGN.md §10).

The journal and the plan quote moves as `https://lichess.org/<id>/<color>#<ply>`. For every such
link the dashboard draws the position in place, so each one is replayed here and the page needs
no chess rules of its own. The lines come from the cached engine analysis; nothing is judged here.

Ply convention (as on Lichess): `#N` is the position *after* ply N, so the move under discussion
is ply N and the player had the position after ply N-1 in front of them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

import chess
import chess.svg

from .analyze import load_cached, replay

LINK = re.compile(r"https://lichess\.org/([A-Za-z0-9]{8})(?:/(?:white|black))?#(\d+)\b")


def linked_moments(*texts: str) -> list[tuple[str, int]]:
    """(game id, ply) of every move link in the texts, first mention first."""
    found = ((g, int(ply)) for text in texts for g, ply in LINK.findall(text))
    return list(dict.fromkeys(found))


def steps(board: chess.Board, moves: Iterable[chess.Move]) -> list[dict]:
    """One frame per move: label («34.Qf6+», «34…exf6»), UCI, piece placement after it."""
    board = board.copy(stack=False)
    out = []
    for move in moves:
        if move not in board.legal_moves:
            break  # a stored line that no longer replays: keep the part that does
        dots = "." if board.turn == chess.WHITE else "…"
        label = f"{board.fullmove_number}{dots}{board.san(move)}"
        board.push(move)
        out.append({"label": label, "uci": move.uci(), "fen": board.board_fen()})
    return out


def moment(start: chess.Board, moves: list[chess.Move], ply: int, analysis: dict | None) -> dict:
    """The engine's view of ply `ply`: class, win% and the two lines worth playing through.

    `best` starts from the position before the move, `reply` from the position after it.
    """
    out: dict = {"best": [], "reply": []}
    if analysis is None or len(analysis["positions"]) != len(moves) + 1:
        return out
    before = start.copy(stack=False)
    for move in moves[: ply - 1]:
        before.push(move)
    after = before.copy(stack=False)
    after.push(moves[ply - 1])

    def line(board: chess.Board, index: int) -> list[dict]:
        return steps(board, map(chess.Move.from_uci, analysis["positions"][index]["pv"]))

    out["reply"] = line(after, ply)
    best = line(before, ply - 1)
    if best and best[0]["uci"] != moves[ply - 1].uci():
        out["best"] = best
    p = analysis["plies"][ply - 1]
    if p["byPlayer"]:
        out |= {"class": p["class"], "winBefore": p["winBefore"], "winAfter": p["winAfter"]}
    return out


def build_boards(texts: Iterable[str], games: Iterable[dict]) -> dict:
    """`games`: each linked game move by move; `moments`: «<id>#<ply>» → engine lines.

    Links to unknown games or to plies outside the game get no board and stay plain links.
    """
    wanted = linked_moments(*texts)
    ids = {g for g, _ in wanted}
    by_id = {g["id"]: g for g in games if g["id"] in ids}
    out: dict = {"games": {}, "moments": {}}
    for game_id, ply in wanted:
        if game_id not in by_id:
            continue
        start, moves = replay(by_id[game_id])
        if not 1 <= ply <= len(moves):
            continue
        if game_id not in out["games"]:
            out["games"][game_id] = {"start": start.board_fen(), "moves": steps(start, moves)}
        out["moments"][f"{game_id}#{ply}"] = moment(start, moves, ply, load_cached(game_id))
    return out


def piece_sprite() -> str:
    """The Lichess default pieces as one SVG sprite: `#wN`, `#bQ`, …

    Generated from python-chess at build time, so the GPL artwork is not copied into this repo.
    """
    symbols = []
    for letter, svg in chess.svg.PIECES.items():
        name = ("w" if letter.isupper() else "b") + letter.upper()
        art = re.sub(r' id="[^"]*"', "", svg)
        symbols.append(f'<symbol id="{name}" viewBox="0 0 45 45">{art}</symbol>')
    credit = "<!-- Chess pieces by Colin M.L. Burnett (cburnett), GPL; via python-chess -->"
    return f'<svg xmlns="http://www.w3.org/2000/svg">{credit}{"".join(symbols)}</svg>\n'
