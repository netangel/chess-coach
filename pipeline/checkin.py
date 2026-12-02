"""Weekly review check-in via a GitHub issue (DESIGN.md §7.3).

`render` writes the issue body: one item per position in the review study with two
checkboxes ("solved" / "missed"), then the week fields (issue #5): energy 1–5, the days with
training that Lichess can't see, and a free-text note. `apply` parses a closed issue back into
reviews.jsonl (moving positions between Leitner boxes) and weeks.jsonl (one row per close,
which also marks the check-in as done). Neither box ticked = not attempted (stays due).
Applying the same issue twice is a no-op; re-closing it after edits records what changed.
A check-in closed before its week starts is refused (the workflow reopens the issue).
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import chess

from .config import Config
from .fetch import iter_ndjson
from .metrics import REVIEWS_PATH, WEEKS_PATH
from .mistakes import MISTAKES_PATH, dump_line, load_mistakes
from .publish_study import COLOR_ACC, study_url
from .review import apply_result, latest_reviews
from .state import State, iso_week, now_ms
from .week import reported_days

WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
ENERGY = re.compile(r"^- \[[xX]\] (?P<n>[1-5])\b")
DAY = re.compile(r"^- \[[xX]\] \S+ (?P<d>\d{4}-\d{2}-\d{2})\b")
NOTE_START, NOTE_END = "<!-- note:start -->", "<!-- note:end -->"
NOTE_PLACEHOLDER = "_(замените эту строку своим текстом)_"
ITEM = re.compile(r"^- \*\*\d+\.\s+`(?P<id>[A-Za-z0-9]{8}-\d+)`")
BOX = re.compile(r"^\s+- \[(?P<mark>[ xX])\]\s+(?P<label>.+)$")
SOLVED, MISSED = "решил верно", "ошибся"


def render(cfg: Config, state: State, today: date, mistakes_path: Path = MISTAKES_PATH) -> str:
    mistakes = load_mistakes(mistakes_path)
    study_id = state.study.studyId or cfg.lichess.review_study_id
    week = iso_week(today + timedelta(days=1))  # issued on Sunday for the coming week
    study_link = study_url(study_id) if study_id else "#"
    lines = [
        f"Позиции недели **{week}** из [учебного разбора]({study_link}).",
        "",
        f"Отметьте для каждой позиции «{SOLVED}» или «{MISSED}» "
        "и закройте проверку кнопкой «Close issue».",
        "Если ничего не отмечено — позиция считается непросмотренной и вернётся снова.",
        "",
        f"<!-- chess-coach checkin week={week} -->",
        "",
    ]
    for i, (mid, chapter_id) in enumerate(state.study.chapters.items(), 1):
        m = mistakes.get(mid)
        if m is None:
            continue
        link = study_url(study_id, chapter_id) if study_id else m.url
        lines += [
            f"- **{i}. `{m.id}`** — ход {chess.Board(m.fen).fullmove_number} за "
            f"{COLOR_ACC[m.playerColor]} · "
            f"[позиция]({link}) · [партия]({m.url})",
            f"  - [ ] {SOLVED}",
            f"  - [ ] {MISSED}",
        ]
    if not state.study.chapters:
        lines.append("_На этой неделе в разборе нет позиций._")
    lines += week_fields(week)
    return "\n".join(lines) + "\n"


def week_fields(week: str) -> list[str]:
    """Energy, training days and a note: what the coach can't get from Lichess (issue #5)."""
    year, w = week.split("-W")
    monday = date.fromisocalendar(int(year), int(w), 1)
    return [
        "",
        "### Итоги недели",
        "",
        "Заполните и закройте в воскресенье до 16:00 UTC: в это время собирается следующая "
        "неделя, и позиции, отмеченные позже, в неё не попадут.",
        "",
        "**Энергия за неделю** (одна отметка; объясняет вердикт, но не меняет его):",
        "",
        "- [ ] 1 — сил не было",
        "- [ ] 2",
        "- [ ] 3",
        "- [ ] 4",
        "- [ ] 5 — полные силы",
        "",
        "**Дни с тренировкой**, отметьте все (включая разбор, «Практику» Lichess, книгу — "
        "то, чего Lichess не видит):",
        "",
        *[f"- [ ] {WEEKDAYS[i]} {(monday + timedelta(days=i)).isoformat()}" for i in range(7)],
        "",
        "**Комментарий** (одна-две строки; репозиторий публичный — личного не пишите):",
        "",
        NOTE_START,
        NOTE_PLACEHOLDER,
        NOTE_END,
    ]


def parse_week_fields(body: str) -> dict[str, Any]:
    """Issue body → {energy, trainingDays, note}; unfilled fields are None / [] / ""."""
    body = body.replace("\r\n", "\n")  # GitHub's web editor submits CRLF
    energy, days = None, []
    for line in body.splitlines():
        if (m := ENERGY.match(line)) and energy is None:
            energy = int(m["n"])  # several ticked: the first one counts
        elif m := DAY.match(line):
            days.append(m["d"])
    note = ""
    if NOTE_START in body and NOTE_END in body:
        raw = body.split(NOTE_START, 1)[1].split(NOTE_END, 1)[0]
        note = raw.replace(NOTE_PLACEHOLDER, "").strip()
    return {"energy": energy, "trainingDays": sorted(set(days)), "note": note}


def parse(body: str) -> dict[str, str]:
    """Issue body → {mistake id: correct | wrong | skipped}."""
    results: dict[str, str] = {}
    current = None
    marks: dict[str, set[str]] = {}
    for line in body.splitlines():
        if m := ITEM.match(line):
            current = m["id"]
            marks[current] = set()
            continue
        if current and (b := BOX.match(line)) and b["mark"].lower() == "x":
            marks[current].add(b["label"].strip())
    for mid, ticked in marks.items():
        if MISSED in ticked:
            results[mid] = "wrong"  # both ticked counts as wrong: be conservative
        elif SOLVED in ticked:
            results[mid] = "correct"
        else:
            results[mid] = "skipped"
    return results


def week_from_body(body: str) -> str | None:
    m = re.search(r"chess-coach checkin week=(\d{4}-W\d{2})", body)
    return m[1] if m else None


class CheckinTooEarly(Exception):
    """The check-in was closed before its week began: nothing about that week can be known."""

    def __init__(self, week: str, starts: date):
        super().__init__(f"check-in for {week} closed before the week starts ({starts})")
        self.week, self.starts = week, starts


def week_monday(week: str) -> date:
    year, w = week.split("-W")
    return date.fromisocalendar(int(year), int(w), 1)


def apply(
    body: str,
    issue: int,
    cfg: Config,
    today: date,
    *,
    mistakes_path: Path = MISTAKES_PATH,
    reviews_path: Path = REVIEWS_PATH,
    weeks_path: Path = WEEKS_PATH,
) -> dict[str, int]:
    """Record a closed check-in. Re-closing the same issue is safe:

    - a position whose result changed gets a new row (readers take the latest per
      (issue, id), see `review.latest_reviews`); an unchanged result is a no-op;
    - the Leitner box moves once per (issue, position): on the first row, and on the first
      answered result after a skip, never again on a later correction;
    - a position answered before is not downgraded back to skipped by an unticked box.

    Raises CheckinTooEarly (records nothing) if the issue is closed before its week starts.
    """
    week = week_from_body(body) or iso_week(today)
    if today < (monday := week_monday(week)):
        raise CheckinTooEarly(week, monday)
    history = [r for r in iter_ndjson(reviews_path) if r.get("issue") == issue]
    previous = {r["id"]: r["result"] for r in latest_reviews(history)}
    answered_before = {r["id"] for r in history if r["result"] in ("correct", "wrong")}
    results = parse(body)
    mistakes = load_mistakes(mistakes_path)
    rows = []
    for mid, result in results.items():
        prev = previous.get(mid)
        if mid not in mistakes or result == prev:
            continue
        if result == "skipped" and prev is not None:
            continue  # answered (or skipped) before; an unticked box doesn't undo that
        if prev is None or mid not in answered_before:
            m = mistakes[mid]
            mistakes[mid] = m.model_copy(
                update={"review": apply_result(m.review, result, today, cfg.review.boxes_days)}
            )
        rows.append({"id": mid, "result": result, "week": week, "issue": issue, "at": now_ms()})
    if rows:
        reviews_path.parent.mkdir(parents=True, exist_ok=True)
        with reviews_path.open("a", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        ordered = sorted(mistakes.values(), key=lambda m: (m.gameCreatedAt, m.ply))
        mistakes_path.write_text("".join(dump_line(m) + "\n" for m in ordered), encoding="utf-8")
    counts = {"correct": 0, "wrong": 0, "skipped": 0}
    for r in rows:
        counts[r["result"]] += 1
    week_row = record_week(body, issue, week, weeks_path, today=today)
    return {"recorded": len(rows), **counts, "week": int(week_row)}


def record_week(
    body: str,
    issue: int,
    week: str,
    weeks_path: Path = WEEKS_PATH,
    *,
    today: date | None = None,
) -> bool:
    """Append the week fields of a closed check-in; the row itself marks the check-in done.

    Re-closing the same issue appends a new row only if the fields changed (latest row wins);
    days the previous row listed before they happened count as a change.
    Training days after `today` are dropped: a day that hasn't happened can't be reported.
    """
    fields = parse_week_fields(body)
    if today is not None:
        fields["trainingDays"] = [d for d in fields["trainingDays"] if d <= today.isoformat()]
    previous = [r for r in iter_ndjson(weeks_path) if r["issue"] == issue]
    if previous:
        last = previous[-1]
        # compare with the days the old row counts: an early close may list days that hadn't
        # happened then (issue #14), and they count only once a later row reports them
        counted = sorted(d.isoformat() for d in reported_days(last))
        if {k: last.get(k) for k in fields} | {"trainingDays": counted} == fields:
            return False
    row = {"week": week, "issue": issue, **fields, "at": now_ms()}
    weeks_path.parent.mkdir(parents=True, exist_ok=True)
    with weeks_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return True
