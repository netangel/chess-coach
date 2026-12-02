"""Due review positions → one private Lichess study (DESIGN.md §7.3).

The study holds the positions due within the coming week (≤ max_due_per_day × 7, capped at
max_chapters), drawn only from the games in the review scope (`review.perfs`, `review.since`).
Each chapter is the bare position in normal analysis mode: no moves, no solution (issue #13 —
Lichess shows a gamebook's full move list to the study owner). The answer is in the check-in
issue, collapsed under each position. The study is only rewritten when the selected set or
the chapter format changes, so most nightly runs make no API writes.
"""

from __future__ import annotations

import io
import logging
import re
from datetime import UTC, date, datetime, timedelta

import chess
import chess.pgn

from . import selfanalysis
from .config import ROOT, Config
from .lichess_client import LichessClient
from .mistakes import MISTAKES_PATH, load_mistakes
from .models import Mistake
from .review import select_due
from .state import State, now_ms

log = logging.getLogger(__name__)

WEEK_DAYS = 7
ANSWER_PLIES = 4
CHAPTER_FORMAT = 2  # 1: gamebook with the solution; 2: position only (issue #13)
STUDY_NAME = "chess-coach: разбор своих ошибок"
CLASS_RU = {"blunder": "зевок", "mistake": "ошибка", "inaccuracy": "неточность"}
COLOR_RU = {"white": "белые", "black": "чёрные"}
COLOR_ACC = {"white": "белых", "black": "чёрных"}
CHAPTER_URL = re.compile(r'\[ChapterURL "https://lichess\.org/study/\w+/(\w+)"\]')


# -- selection --------------------------------------------------------------------


def in_scope(m: Mistake, cfg: Config) -> bool:
    """Is the position's game one the review study drills (`review.perfs`, `review.since`)?"""
    if cfg.review.perfs is not None and m.perf not in cfg.review.perfs:
        return False
    if cfg.review.since is not None:
        played = datetime.fromtimestamp(m.gameCreatedAt / 1000, UTC).date()
        if played < cfg.review.since:
            return False
    return True


def select_week(
    mistakes: dict[str, Mistake],
    cfg: Config,
    today: date,
    reviewed: set[str] | None = None,
) -> list[Mistake]:
    """`reviewed`: self-analysed game ids; None = don't hold any game back."""
    limit = min(cfg.review.max_due_per_day * WEEK_DAYS, cfg.review.max_chapters)
    horizon = today + timedelta(days=WEEK_DAYS - 1)
    hold = cfg.review.hold_unreviewed_days
    items = [
        (m.id, m.review, m.winDrop)
        for m in mistakes.values()
        if in_scope(m, cfg)
        and (
            reviewed is None
            or hold is None
            or selfanalysis.released(m.gameCreatedAt, m.gameId, reviewed, today, hold)
        )
    ]
    return [mistakes[i] for i in select_due(items, horizon, limit)]


# -- PGN ------------------------------------------------------------------------


def move_label(m: Mistake) -> str:
    board = chess.Board(m.fen)
    dots = "." if board.turn == chess.WHITE else "..."
    return f"{board.fullmove_number}{dots}"


def chapter_name(m: Mistake) -> str:
    board = chess.Board(m.fen)
    return (
        f"Ход {board.fullmove_number}, {COLOR_RU[m.playerColor]} "
        f"({CLASS_RU.get(m.cls, m.cls)}) · {m.gameId}"
    )[:100]


def chapter_pgn(m: Mistake) -> str:
    """The position only: no moves and no variations, so the owner's view shows no answer."""
    game = chess.pgn.Game()
    game.setup(chess.Board(m.fen))
    game.headers["Event"] = chapter_name(m)
    game.headers["Site"] = m.url
    game.headers["Annotator"] = "chess-coach"
    game.comment = (
        f"Найдите лучший ход за {COLOR_ACC[m.playerColor]}. Решите до конца в уме, затем "
        "проверьте движком (кнопка анализа или клавиша L) или ответом в проверке разбора. "
        f"В партии {m.url} было сыграно {move_label(m)} {m.played} — это не ответ."
    )
    exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=True)
    return game.accept(exporter)


def answer_line(m: Mistake) -> str:
    """The solution for the check-in issue: best move in bold, then the engine line in SAN."""
    board = chess.Board(m.fen)
    parts = []
    for i, san in enumerate(m.pv[:ANSWER_PLIES]):
        number = ""
        if board.turn == chess.WHITE:
            number = f"{board.fullmove_number}. "
        elif i == 0:
            number = f"{board.fullmove_number}... "
        parts.append(f"**{number}{san}!**" if i == 0 else f"{number}{san}")
        board.push_san(san)
    return (
        " ".join(parts)
        + f" · в партии {move_label(m)} {m.played} "
        + f"({CLASS_RU.get(m.cls, m.cls)}, −{m.winDrop:.0f}% шансов)"
    )


def build_pgns(selected: list[Mistake]) -> list[tuple[Mistake, str, str]]:
    """(mistake, chapter name, PGN) in selection order."""
    return [(m, chapter_name(m), chapter_pgn(m)) for m in selected]


# -- Lichess --------------------------------------------------------------------


def list_chapter_ids(client: LichessClient, study_id: str) -> list[str]:
    pgn = client.get_text(f"/api/study/{study_id}.pgn", {"clocks": False, "comments": False})
    return CHAPTER_URL.findall(pgn)


def create_study(client: LichessClient) -> str:
    resp = client.post_form(
        "/api/study",
        {
            "name": STUDY_NAME,
            "visibility": "private",
            "computer": "owner",
            "explorer": "owner",
            "cloneable": "nobody",
            "shareable": "owner",  # "nobody" also blocks the owner's own PGN export
            "chat": "nobody",
            "sticky": False,
        },
    )
    return resp["id"]


def save_study_id(study_id: str, path=ROOT / "config.yaml") -> None:
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(r"(review_study_id:\s*)null", rf"\g<1>{study_id}", text, count=1)
    if n != 1:
        raise RuntimeError("could not find `review_study_id: null` in config.yaml")
    path.write_text(new, encoding="utf-8")


def publish(
    client: LichessClient,
    cfg: Config,
    state: State,
    today: date,
    *,
    dry_run: bool = False,
    force: bool = False,
    mistakes_path=MISTAKES_PATH,
    self_dir=selfanalysis.SELF_DIR,
) -> dict:
    mistakes = load_mistakes(mistakes_path)
    reviewed = None
    if cfg.lichess.self_analysis_study_id:
        reviewed = selfanalysis.reviewed_game_ids(self_dir, cfg.lichess.username)
    selected = select_week(mistakes, cfg, today, reviewed)
    chapters_pgn = build_pgns(selected)
    if dry_run:
        for m, name, pgn in chapters_pgn:
            print(f"--- {name} (orientation={m.playerColor})\n{pgn}\n")
        return {"selected": len(selected), "dryRun": True}

    study_id = cfg.lichess.review_study_id
    if not study_id:
        raise RuntimeError("lichess.review_study_id is not set (run `study --init`)")
    wanted = [m.id for m in selected]
    # a new chapter format rebuilds every chapter once (issue #13), like --force
    force = force or state.study.format != CHAPTER_FORMAT
    same_study = state.study.studyId == study_id
    if not force and same_study and set(state.study.chapters) == set(wanted):
        return {"selected": len(selected), "changed": False}

    # Incremental: positions that stay keep their chapter (links in the open check-in issue
    # keep working); removed ones are deleted, new ones imported.
    existing = list_chapter_ids(client, study_id)
    tracked = (
        {mid: cid for mid, cid in state.study.chapters.items() if cid in existing}
        if same_study and not force
        else {}
    )
    keep = {mid: tracked[mid] for mid in wanted if mid in tracked}
    remove = [cid for cid in existing if cid not in keep.values()]
    # a study can never be empty: if nothing is kept, delete the last old chapter at the end
    held_back = remove[-1:] if not keep else []
    for cid in remove:
        if cid not in held_back:
            client.delete(f"/api/study/{study_id}/{cid}")
    chapters = dict(keep)
    by_id = {m.id: (m, name, pgn) for m, name, pgn in chapters_pgn}
    added = 0
    for mid in wanted:
        if mid in chapters:
            continue
        m, name, pgn = by_id[mid]
        resp = client.post_form(
            f"/api/study/{study_id}/import-pgn",
            {"pgn": pgn, "name": name, "orientation": m.playerColor, "mode": "normal"},
        )
        created = (resp or {}).get("chapters") or []
        if (resp or {}).get("error") or len(created) != 1:
            raise RuntimeError(f"import of {m.id} failed: {resp}")
        chapters[mid] = created[0]["id"]
        added += 1
    if chapters:
        for cid in held_back:
            client.delete(f"/api/study/{study_id}/{cid}")

    state.study.studyId = study_id
    state.study.chapters = {mid: chapters[mid] for mid in wanted}
    state.study.publishedAt = now_ms()
    state.study.format = CHAPTER_FORMAT
    return {
        "selected": len(selected),
        "changed": True,
        "added": added,
        "deleted": len(remove) if chapters else len(remove) - len(held_back),
    }


def study_url(study_id: str, chapter_id: str | None = None) -> str:
    return f"https://lichess.org/study/{study_id}" + (f"/{chapter_id}" if chapter_id else "")


def _pgn_games(text: str) -> list[chess.pgn.Game]:  # used by tests
    stream = io.StringIO(text)
    games = []
    while (g := chess.pgn.read_game(stream)) is not None:
        games.append(g)
    return games
