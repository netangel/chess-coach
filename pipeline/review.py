"""Leitner spaced-repetition scheduling (DESIGN.md §7.3).

Box index i is due `boxes_days[i]` days after the last review. New positions enter box 0.
Correct → next box (capped at the last); wrong → box 0; not attempted → same box, due again now.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

Result = Literal["correct", "wrong", "skipped"]
# reviews.jsonl rows may also say "removed": a skipped position dropped from an open check-in
# (checkin.refresh). Readers only count correct / wrong / skipped, so it closes the skip.


class ReviewState(BaseModel):
    box: int = 0
    due: date
    attempts: int = 0
    lastResult: Result | None = None
    chapterId: str | None = None


def new_review(today: date, boxes_days: list[int]) -> ReviewState:
    return ReviewState(box=0, due=today + timedelta(days=boxes_days[0]))


def apply_result(
    rs: ReviewState, result: Result, today: date, boxes_days: list[int]
) -> ReviewState:
    if result == "skipped":
        return rs.model_copy(update={"due": today, "lastResult": "skipped"})
    box = min(rs.box + 1, len(boxes_days) - 1) if result == "correct" else 0
    return rs.model_copy(
        update={
            "box": box,
            "due": today + timedelta(days=boxes_days[box]),
            "attempts": rs.attempts + 1,
            "lastResult": result,
        }
    )


def select_due(
    items: list[tuple[str, ReviewState, float]],
    today: date,
    limit: int,
) -> list[str]:
    """Pick up to `limit` due item ids: most overdue first, then biggest win% drop."""
    due = [(rs.due, -drop, item_id) for item_id, rs, drop in items if rs.due <= today]
    due.sort()
    return [item_id for _, _, item_id in due[:limit]]


def latest_reviews(rows: Iterable[dict]) -> list[dict]:
    """One row per (issue, position): the latest wins.

    reviews.jsonl is append-only, and re-closing a check-in appends a new row when a result
    changed (e.g. skipped → correct), so every reader must collapse the history first. Rows
    without an issue (none today) are kept as they are. Order: by `at`, then file order.
    """
    latest: dict[tuple, dict] = {}
    for i, r in enumerate(sorted(rows, key=lambda r: r.get("at", 0))):
        key = (r["issue"], r["id"]) if r.get("issue") is not None else ("row", i)
        latest.pop(key, None)  # re-insert: the dict keeps the order of the latest rows
        latest[key] = r
    return list(latest.values())
