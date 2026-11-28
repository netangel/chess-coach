"""YAML front matter in Markdown files (plans, journal)."""

from __future__ import annotations

import yaml


def split_front_matter(text: str) -> tuple[dict, str]:
    if text.startswith("---"):
        _, fm, body = text.split("---", 2)
        return yaml.safe_load(fm) or {}, body.lstrip()
    return {}, text
