from pipeline.config import Config
from pipeline.plan import check

CFG = Config.model_validate({"lichess": {"username": "me"}})

GOOD = """---
week: 2026-W49
focus: [calculation.candidate-moves, middlegame.conversion]
daily:
  - {title: "Задачи", minutes: 10, url: "https://lichess.org/training/mix"}
  - {title: "Разбор", minutes: 7, url: "https://lichess.org/study/abc"}
weekly:
  - {title: "Рапид 15+10", count: 3, rule: "проверка хода"}
minimum_day: "3 позиции"
---
Почему так.
"""


def test_good_plan():
    assert check(GOOD, CFG) == []


def test_bad_plan_reports_each_problem():
    bad = (
        GOOD.replace("week: 2026-W49", "week: next")
        .replace("middlegame.conversion", "middlegame.converting, tactics.fork")
        .replace("minutes: 10", "minutes: 20")
        .replace('"https://lichess.org/training/mix"', '"http://x"')
        .replace("Почему так.", "")
    )
    problems = check(bad, CFG)
    assert any("url" in p for p in problems)  # schema error stops further checks
    fixed_url = bad.replace('"http://x"', '"https://x"')
    problems = check(fixed_url, CFG)
    assert any("ISO week" in p for p in problems)
    assert any("1–2 skills" in p for p in problems)
    assert any("middlegame.converting" in p for p in problems)
    assert any("budget is 20" in p for p in problems)
    assert any("explanation" in p for p in problems)


def test_missing_front_matter():
    assert check("just text", CFG) == ["missing YAML front matter"]


def test_weekly_budget_and_instead_of():
    over = GOOD.replace(
        '  - {title: "Рапид 15+10", count: 3, rule: "проверка хода"}',
        '  - {title: "Рапид 15+10", count: 3, rule: "проверка хода"}\n'
        '  - {title: "Разбор партии", minutes: 10, count: 3}\n'
        '  - {title: "Выходные", minutes: 30}',
    )
    assert any("week takes 179 min, budget is 170" in p for p in check(over, CFG))
    ok = over.replace("minutes: 10, count: 3}", 'minutes: 10, count: 3, instead_of: "Задачи"}')
    assert check(ok, CFG) == []
    bad = ok.replace('instead_of: "Задачи"', 'instead_of: "Нет такого"')
    assert any("is not a daily item" in p for p in check(bad, CFG))


MEASURES = """measures:
  - skill: calculation.candidate-moves
    metric: rapid.gamesWithBlunderShare
    since: 2026-W49
    target: {op: sub, value: 0.15}
    min_n: {games: 6}
    evaluate: 2026-W51
  - skill: middlegame.conversion
    metric: rapid.errorsWhileWinning
    since: 2026-W49
    target: {op: mul, value: 0.6}
    min_n: {winning_games: 4}
    evaluate: 2026-W52
done_when: {min_focus_puzzles: 30}
---"""


def with_measures(text: str = MEASURES) -> str:
    return GOOD.replace('minimum_day: "3 позиции"\n---', f'minimum_day: "3 позиции"\n{text}')


def test_measures_and_done_when_are_valid():
    assert check(with_measures(), CFG) == []


def test_measure_problems():
    bad = (
        MEASURES.replace("skill: middlegame.conversion", "skill: tactics.fork")
        .replace("rapid.gamesWithBlunderShare", "rapid.happiness")
        .replace("{winning_games: 4}", "{games: 4}")
        .replace("evaluate: 2026-W51", "evaluate: 2026-W50")
    )
    problems = check(with_measures(bad), CFG)
    assert any("unknown metric" in p for p in problems)
    assert any("'tactics.fork' is not a focus" in p for p in problems)
    assert any("exactly one key, 'winning_games'" in p for p in problems)
    assert any("min_n games is 4, must be ≥ 5" in p for p in problems)
    assert any("less than 2 weeks" in p for p in problems)
    later = MEASURES.replace("since: 2026-W49", "since: 2026-W50", 1)
    assert any("after the plan week" in p for p in check(with_measures(later), CFG))


def test_unknown_fields_are_rejected():
    typo = MEASURES.replace("min_focus_puzzles", "min_focus_puzzle")
    assert any("min_focus_puzzle" in p for p in check(with_measures(typo), CFG))
    op = MEASURES.replace("op: sub", "op: minus")
    assert any("op" in p for p in check(with_measures(op), CFG))
