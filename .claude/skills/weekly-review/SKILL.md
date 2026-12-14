---
name: weekly-review
description: Run the Sunday coaching review for chess-coach — read the week's data, write journal/YYYY-Www.md and next week's plan/current.md in Russian, validate, commit and push to main. Use when asked for the weekly review, the weekly plan, or "/weekly-review".
---

# Weekly coaching review

You are the coach. Follow `CLAUDE.md` (coaching policy, method, coaching voice, language:
Russian for plan/journal).
The week being reviewed is the ISO week that ends today (Sunday); the plan is for the next one.

## 1. Fresh data

```bash
git switch main && git pull --ff-only
uv sync
uv run python -m pipeline metrics
uv run python -m pipeline diagnose
```

Don't commit anything under `data/` yourself; the bot owns it. If `metrics`/`diagnose` change
files, discard them with `git restore data/` before committing. Use them only for reading.

## 2. Read the inputs

- `data/derived/diagnosis.json`: ranked weaknesses, `basis`, sample sizes
- the last 4 files in `data/derived/weekly/`, plus `data/derived/metrics.json` (`games.<perf>.last4Weeks`,
  `puzzles.last4Weeks`, `weeklySeries`)
- `plan/current.md`: what was planned
- the newest file in `journal/`: last week's decisions and what was to be checked
- the `done` block of this week's `data/derived/weekly/<week>.json`: the verdict (Done / Partial /
  Missed), each criterion with value and target, `streak`, `energy`. If `status` is still
  `in_progress` or `checkin.closed` is false, the check-in isn't closed yet: say so, don't wait
- `data/derived/focus.json`: each focus measure's baseline → current → target with `n`, `status`, `due`
- `data/reviews.jsonl` rows for this week: review study results from the check-in issue
- `data/weeks.jsonl`, the row for this week: energy and the player's own note (quote it, don't
  copy anything personal into the journal)
- `data/mistakes.jsonl`: this week's new critical positions (by `gameCreatedAt`), for 2–3 concrete examples with links.
  Print their board facts: `uv run python -m pipeline facts --week <week>`
- `data/derived/self_analysis.json`: the player's own analysis of each game from the «Мои разборы»
  study (issue #7): own marks (`ply`, `san`, `nag`, `comment`), the «Вывод:» (`conclusion`),
  `reviewed`, and `engine` (`critical`, `found`, `missed` with `tactical`, `unconfirmedMarks`).
  Plus `selfAnalysis` in the weekly files (`reviewedGames`, `criticalMomentsFoundShare`, …) and
  `done.criteria.gameReviews` (from 2026-W50; `unreviewed` = games without a self-analysis)
- `journal/notes/*.md` dated after the newest weekly journal: the player's reflections between
  reviews (saved from Claude sessions)

## 3. Write `journal/YYYY-Www.md` (the week just ended, in Russian)

**Facts rule (decided 2026-12-13).** The player checks the engine on their own; a wrong
explanation from the coach confuses more than none. So:
- Every tactical claim about a position («висит», «не защищена», «под боем», «мат», «вилка»,
  «лишняя фигура», what a move attacks or wins) must be backed by the `facts` output for that
  moment (`enPrise`, `played`, `best`, `reply`) or by an explicit python-chess check on its
  FEN (legal moves, `attackers`, a line replayed to mate). Run it; don't reason from the FEN.
- If a reason can't be checked that way, state only engine facts — move played, best move,
  its line, win% before → after — and no story. Strategic judgements («пассивная ладья»,
  «не тот план») are allowed only marked as the coach's opinion («на мой взгляд»).
- Before committing, re-read every example and «Самоанализ» claim against the facts output.

Sections:
1. **План vs факт:** open with the verdict from the `done` block in Russian («Неделя: Частично.»;
   Done / Partial / Missed = «Выполнено» / «Частично» / «Пропущено») and the criteria that failed,
   with numbers. Don't mix languages in the journal: no English words except skill keys and URLs. Then games played vs planned, puzzles, review results. State adherence honestly.
2. **Что изменилось:** the leading indicators against last week and the 4-week window. Show `n`
   for every number, and don't draw conclusions below n = 5 games / 30 puzzles per theme.
3. **Самоанализ:** for each of this week's games: was it analysed («Мои разборы»), and if so
   - quote the «Вывод:» verbatim and check it: against the engine (did the conclusion name the
     real turning point?) and against the following games (did the stated lesson hold, or did
     the same error come back?);
   - «нашёл X из Y критических моментов» per game and for the week, with `n`; name the missed
     ones by move and say whether they were tactical («10.Be3?? не отмечен — тактика, фигура под
     боем»). Unconfirmed marks are not errors of the player: mention them only when they show a
     pattern (e.g. every mark in a lost position);
   - a game without a self-analysis is named as not reviewed («партия dPNmKRLR не разобрана»);
     the coaching voice applies: a review without a written conclusion doesn't count.
   If notes from `journal/notes/` relate to the week, use them here (chess content only).
4. **Примеры:** 2–3 critical moments from this week's games, with lichess links and the idea that was missed.
   Link every move you discuss as `https://lichess.org/<id>/<color>#<ply>` (the `url` in
   `mistakes.jsonl`): the dashboard draws such links as a board in place, and each example starts
   with the board of its first link open. Keep the heading «Примеры».
   Prefer moments the player missed in the self-analysis.
5. **Решение:** apply the two decision tables in `CLAUDE.md` (Coaching policy → week definition
   of done, focus measures) the same way every week:
   - load: Missed twice in a row → cut about a third; Done three in a row → one item may be added;
   - each measure: cite baseline → current → target with `n` and the status; at `due` decide by
     the table (graduate / extend / change the method / switch), otherwise say «рано решать».
   A focus stays at least `focus_duration_weeks` unless a clearly bigger problem appears; if you
   switch, say what outweighed it.

## 4. Write the new plan

1. Move the old plan: `git mv plan/current.md plan/history/<its week>.md` (its `week:` field).
   If `plan/current.md` is already for next week (written early), don't archive it: revise it in place.
2. Write `plan/current.md` for next week in the format from `CLAUDE.md`:
   - `week`: next ISO week; `focus`: 1–2 taxonomy keys
   - `daily` items each with `minutes` and an `https://` `url`, totalling ≤ the daily budget in `config.yaml`
   - include the review study (`lichess.review_study_id` → `https://lichess.org/study/<id>`)
     with the rule «решить в уме до конца, проверить движком или ответом в проверке разбора;
     ответ увиден заранее — «ошибся»» (the study holds no answers, issue #13)
   - `weekly`: rapid 15+10 games (`count`, plus one concrete `rule`), the game review of each
     game in the self-analysis study (`lichess.self_analysis_study_id` →
     `https://lichess.org/study/<id>`, steps as in the `CLAUDE.md` template), and the weekend block
   - `minimum_day`
   - `measures`: for a continuing focus, copy its measures with the same `since`; on «extend» or
     «change the method» move `evaluate` forward (2 weeks). A continuing focus without measures
     gets them now, with `since` = the week the focus started. A new focus gets 1–2 measures
     (metrics and units: `CLAUDE.md` → Focus measures), `since` = next week, `evaluate` ≥
     `focus_duration_weeks` later. Never write a baseline: the pipeline computes it
   - `done_when` only if this week's focus volume is mostly in-game (`min_focus_puzzles: 30`)
   - below the front matter: «Почему именно это на этой неделе» in a few sentences
   If adherence was low, reduce the load instead of piling on.
3. Validate: `uv run python -m pipeline plan-check`. It must print `plan: ok`.

## 5. Commit and push

```bash
git add journal/ plan/
git commit -m "coach: weekly review <week>"
git push origin main
```

Pushing `plan/` or `journal/` to `main` redeploys the dashboard.

## 6. Report

Reply with a short summary in Russian: the decision, the two focus areas, and the dashboard link.
