"""site/glossary.json explains the keys the journal and plan quote; a missing one fails silently."""

import json
import re

from pipeline.config import ROOT
from pipeline.measures import GAME_METRICS, REVIEW_METRICS
from pipeline.taxonomy import load_taxonomy

GLOSSARY = json.loads((ROOT / "site" / "glossary.json").read_text(encoding="utf-8"))


def test_every_skill_is_explained_and_named():
    app = (ROOT / "site" / "app.js").read_text(encoding="utf-8")
    names = app[app.index("const SKILL_RU") : app.index("const CONF_RU")]
    assert set(GLOSSARY["skills"]) == set(load_taxonomy())
    assert set(re.findall(r'"([a-z]+\.[\w-]+)":', names)) == set(load_taxonomy())


def test_every_measure_metric_is_explained():
    assert set(GAME_METRICS) <= set(GLOSSARY["metrics"])
    assert {f"reviews.{m}" for m in REVIEW_METRICS} <= set(GLOSSARY["terms"])
