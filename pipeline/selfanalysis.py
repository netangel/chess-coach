"""The player's own game analysis from a private Lichess study (issue #7, DESIGN.md §7.6).

Workflow: after a game, the player adds it to the self-analysis study as a chapter, marks the
critical moments of their own moves with `?`, `??`, `?!` or `!?` (+ a comment) *before* turning
the engine on, and ends with a comment starting «Вывод:».

- `sync` exports the study (with comments) and writes each chapter, exactly as exported, to
  `data/raw/self_analysis/{gameId}.pgn`. The player may edit annotations, so a re-export
  overwrites that game's file: the one exception to the append-only rule for `data/raw/`.
  Chapters are matched to games by the `GameId` header (fallback: `Site`); chapters without
  a synced game are logged and skipped.
- `parse_chapter` reads the player's marks (own moves only, main line only; side lines are
  suggestions) and the conclusion.
- `compare` checks the marks against the engine: a critical moment (the same set as
  mistakes.jsonl) is *found* if the player marked one of their moves within one own move of it;
  a mark is *unconfirmed* if no engine inaccuracy-or-worse is that close. Unconfirmed marks are
  information, not a target: once a game is lost, win% hardly moves, so sensible marks there
  rarely register as engine errors.
- `run` writes the per-game records to `data/derived/self_analysis.json`.

A game counts as reviewed when it has ≥ 1 mark and a «Вывод:».
"""

from __future__ import annotations

import io
import json
import logging
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import chess
import chess.pgn

from .analyze import ANALYSIS_DIR
from .config import Config
from .fetch import GAMES_PATH, RAW, SyncResult, iter_ndjson
from .lichess_client import LichessClient
from .mistakes import MISTAKES_PATH, is_critical, load_mistakes
from .state import DATA, iso_week, to_date

log = logging.getLogger(__name__)

SELF_DIR = RAW / "self_analysis"
SELF_PATH = DATA / "derived" / "self_analysis.json"
MARK_NAGS = {
    chess.pgn.NAG_MISTAKE: "?",
    chess.pgn.NAG_BLUNDER: "??",
    chess.pgn.NAG_SPECULATIVE_MOVE: "!?",
    chess.pgn.NAG_DUBIOUS_MOVE: "?!",
}
TOLERANCE_PLIES = 2  # one own move either side
ENGINE_ERRORS = ("inaccuracy", "mistake", "blunder")
CONCLUSION = re.compile(r"вывод\s*:\s*", re.IGNORECASE)
# text Lichess writes when a chapter is created from an analysed game: not the player's.
# A chapter can carry it together with the player's own words in the same comment.
ENGINE_TEXT = re.compile(
    r"(\([^)]*\)\s*)?"
    r"(Inaccuracy|Mistake|Blunder|Checkmate is now unavoidable|Lost forced checkmate sequence)\."
    r"(\s*\S+ was best\.)?"
)
COMMAND = re.compile(r"\[%[^\]]*\]")  # [%eval …], [%clk …], [%csl …]: not text


def own_text(comment: str) -> tuple[str, bool]:
    """(the player's own words in a comment, whether it also had engine text)."""
    text, n = ENGINE_TEXT.subn("", COMMAND.sub("", comment))
    return "\n".join(" ".join(line.split()) for line in text.strip().splitlines()), n > 0


GAME_ID = re.compile(r'^\[GameId "([A-Za-z0-9]{8})"\]', re.MULTILINE)
SITE_ID = re.compile(r'^\[Site "https://lichess\.org/(?:game/)?([A-Za-z0-9]{8})', re.MULTILINE)
CHAPTER_URL = re.compile(r'^\[ChapterURL "([^"]+)"\]', re.MULTILINE)


# -- export ---------------------------------------------------------------------


def split_chapters(text: str) -> list[str]:
    """A study export → one PGN text per chapter, as exported."""
    parts = re.split(r"\n\s*\n(?=\[Event )", text.strip())
    return [p.strip() + "\n" for p in parts if p.strip()]


def chapter_game_id(chapter: str) -> str | None:
    m = GAME_ID.search(chapter) or SITE_ID.search(chapter)
    return m[1] if m else None


def sync(
    client: LichessClient,
    cfg: Config,
    *,
    games_path: Path = GAMES_PATH,
    directory: Path = SELF_DIR,
) -> SyncResult:
    study_id = cfg.lichess.self_analysis_study_id
    if not study_id:
        return SyncResult("self", 0, skipped="lichess.self_analysis_study_id not set")
    text = client.get_text(
        f"/api/study/{study_id}.pgn", {"clocks": False, "comments": True, "variations": True}
    )
    games = {g["id"] for g in iter_ndjson(games_path)}
    by_game: dict[str, str] = {}
    unmatched = 0
    chapters = split_chapters(text)
    for chapter in chapters:
        gid = chapter_game_id(chapter)
        if gid is None or gid not in games:
            unmatched += 1
            url = CHAPTER_URL.search(chapter)
            log.warning("self-analysis chapter without a synced game: %s", url and url[1])
            continue
        if gid in by_game:
            log.warning("several chapters for game %s: the last one counts", gid)
        by_game[gid] = chapter
    written = 0
    for gid, chapter in by_game.items():
        path = directory / f"{gid}.pgn"
        if path.exists() and path.read_text(encoding="utf-8") == chapter:
            continue
        directory.mkdir(parents=True, exist_ok=True)
        path.write_text(chapter, encoding="utf-8")
        written += 1
    note = f"{len(chapters)} chapters, {len(by_game)} games, {written} updated"
    if unmatched:
        note += f", {unmatched} without a game"
    return SyncResult("self", written, note=note)


# -- parsing ----------------------------------------------------------------------


def _conclusion(comment: str) -> tuple[str, str | None]:
    """Split a comment into (text before «Вывод:», the conclusion or None)."""
    m = CONCLUSION.search(comment)
    if not m:
        return comment, None
    return comment[: m.start()].strip(), comment[m.end() :].strip() or None


def parse_chapter(text: str, username: str) -> dict:
    game = chess.pgn.read_game(io.StringIO(text))
    if game is None:
        raise ValueError("empty chapter")
    user = username.lower()
    color = {
        game.headers.get("White", "").lower(): "white",
        game.headers.get("Black", "").lower(): "black",
    }.get(user)
    marks, conclusion, engine_comments = [], None, 0
    _, conclusion = _conclusion(game.comment)
    for node in game.mainline():
        comment, engine = own_text(node.comment)
        engine_comments += engine
        comment, found = _conclusion(comment)
        conclusion = conclusion or found
        mover = "white" if node.parent.board().turn == chess.WHITE else "black"
        nags = [MARK_NAGS[n] for n in sorted(node.nags) if n in MARK_NAGS]
        # a mark is the player's only with their own comment: a bare NAG may come from Lichess
        # analysis (agreed with the player 2026-12-13)
        if mover == color and nags and comment:
            marks.append({"ply": node.ply(), "san": node.san(), "nag": nags[0], "comment": comment})
    return {
        "playerColor": color,
        "chapterUrl": game.headers.get("ChapterURL"),
        "marks": marks,
        "conclusion": conclusion,
        "engineComments": engine_comments,
        "reviewed": bool(marks) and bool(conclusion),
    }


# -- comparison with the engine ---------------------------------------------------


def compare(marks: list[dict], analysis: dict, tags: dict[int, list[str]]) -> dict:
    """Player's marks vs the engine. `tags`: mistake tags by ply (mistakes.jsonl)."""
    plies = analysis["plies"]
    critical = [p for p in plies if is_critical(p)]
    errors = [
        p["ply"]
        for p in plies
        if p["byPlayer"] and (p["class"] in ENGINE_ERRORS or p.get("missedWin"))
    ]

    def near(ply: int, others) -> bool:
        return any(abs(ply - o) <= TOLERANCE_PLIES for o in others)

    marked = [m["ply"] for m in marks]
    missed = [
        {
            "ply": p["ply"],
            "san": p["san"],
            "class": p["class"],
            "tags": tags.get(p["ply"], []),
            "tactical": any(t.startswith("tactics.") for t in tags.get(p["ply"], [])),
        }
        for p in critical
        if not near(p["ply"], marked)
    ]
    return {
        "critical": len(critical),
        "found": len(critical) - len(missed),
        "missed": missed,
        "unconfirmedMarks": [m["ply"] for m in marks if not near(m["ply"], errors)],
    }


# -- records ------------------------------------------------------------------------


def build_records(
    cfg: Config,
    *,
    directory: Path = SELF_DIR,
    games_path: Path = GAMES_PATH,
    analysis_dir: Path = ANALYSIS_DIR,
    mistakes_path: Path = MISTAKES_PATH,
) -> list[dict]:
    """One record per self-analysed game, oldest first. Pure function of raw + analysis."""
    files = sorted(directory.glob("*.pgn")) if directory.exists() else []
    if not files:
        return []
    games = {g["id"]: g for g in iter_ndjson(games_path)}
    tags: dict[str, dict[int, list[str]]] = {}
    for m in load_mistakes(mistakes_path).values():
        tags.setdefault(m.gameId, {})[m.ply] = m.tags
    out = []
    for path in files:
        gid = path.stem
        game = games.get(gid)
        if game is None:
            continue
        rec = {
            "gameId": gid,
            "perf": game.get("perf"),
            "createdAt": game["createdAt"],
            "week": iso_week(to_date(game["createdAt"])),
            **parse_chapter(path.read_text(encoding="utf-8"), cfg.lichess.username),
        }
        analysis_path = analysis_dir / f"{gid}.json"
        rec["engine"] = None
        if analysis_path.exists():
            analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
            rec["engine"] = compare(rec["marks"], analysis, tags.get(gid, {}))
        out.append(rec)
    return sorted(out, key=lambda r: r["createdAt"])


def reviewed_game_ids(directory: Path = SELF_DIR, username: str = "") -> set[str]:
    if not directory.exists():
        return set()
    return {
        p.stem
        for p in directory.glob("*.pgn")
        if parse_chapter(p.read_text(encoding="utf-8"), username)["reviewed"]
    }


def released(game_created_at: int, game_id: str, reviewed: set[str], today: date, days: int):
    """May a game's positions enter the review study? After its self-analysis, or `days` days
    after the game (so a game nobody analyses still gets drilled). Botvinnik: own analysis
    first; the study would otherwise show where the errors were before the player looked."""
    if game_id in reviewed:
        return True
    played = datetime.fromtimestamp(game_created_at / 1000, UTC).date()
    return today >= played + timedelta(days=days)


def run(cfg: Config, path: Path = SELF_PATH) -> dict[str, int]:
    records = build_records(cfg)
    text = json.dumps({"games": records}, indent=1, ensure_ascii=False) + "\n"
    changed = not path.exists() or path.read_text(encoding="utf-8") != text
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return {
        "games": len(records),
        "reviewed": sum(r["reviewed"] for r in records),
        "written": int(changed),
    }
