// Dashboard: renders dashboard.json (built by `python -m pipeline site`). No dependencies.

import { initBoards } from "./board.js";

const SKILL_RU = {
  "tactics.fork": "Вилка",
  "tactics.pin": "Связка",
  "tactics.skewer": "Сквозной удар",
  "tactics.discoveredAttack": "Вскрытое нападение",
  "tactics.doubleCheck": "Двойной шах",
  "tactics.hangingPiece": "Незащищённые фигуры",
  "tactics.backRankMate": "Мат по последней горизонтали",
  "tactics.mateIn1": "Мат в 1 ход",
  "tactics.mateIn2": "Мат в 2 хода",
  "tactics.mateIn3": "Мат в 3 хода",
  "tactics.deflection": "Отвлечение",
  "tactics.attraction": "Завлечение",
  "tactics.sacrifice": "Жертва",
  "tactics.zugzwang": "Цугцванг",
  "tactics.other": "Тактика (прочее)",
  "calculation.defensive-resources": "Защитные ресурсы",
  "calculation.candidate-moves": "Проверка ходов-кандидатов",
  "calculation.visualization": "Счёт вариантов",
  "strategy.pawn-structure": "Пешечная структура",
  "strategy.piece-activity": "Активность фигур",
  "strategy.weak-squares": "Слабые поля",
  "strategy.open-files": "Открытые линии",
  "strategy.prophylaxis": "Профилактика",
  "middlegame.conversion": "Реализация преимущества",
  "middlegame.defence": "Защита",
  "middlegame.attack-on-king": "Атака на короля",
  "middlegame.time-management": "Распределение времени",
  "endgame.pawn": "Пешечный эндшпиль",
  "endgame.rook": "Ладейный эндшпиль",
  "endgame.minor-piece": "Эндшпиль лёгких фигур",
  "endgame.queen": "Ферзевый эндшпиль",
  "endgame.theoretical-positions": "Теоретические позиции",
  "endgame.technique": "Техника эндшпиля",
  "opening.repertoire-white": "Дебютный репертуар белыми",
  "opening.repertoire-black": "Дебютный репертуар чёрными",
  "opening.early-deviations": "Ошибки в дебюте",
  "psychology.tilt": "Тильт",
  "psychology.rushing": "Спешка",
  "psychology.passivity": "Пассивность",
};
const CONF_RU = { low: "низкая уверенность", medium: "средняя", high: "высокая" };
const PERF_RU = { rapid: "рапид", classical: "классика", blitz: "блиц", correspondence: "переписка", puzzle: "задачи" };

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const safeUrl = (u) => (/^https:\/\//.test(u || "") ? u : "#");
const pct = (x) => (x == null ? "—" : `${Math.round(x * 100)}%`);
const skillName = (k) => SKILL_RU[k] || k;
const dayWord = (n) => (n % 10 === 1 && n % 100 !== 11 ? "день" : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? "дня" : "дней");

function taskItem({ title, minutes, url, note, count, steps }) {
  const badge = minutes ? `${minutes}′` : count ? `×${count}` : "•";
  const label = url ? `<a href="${esc(safeUrl(url))}" target="_blank" rel="noopener">${esc(title)}</a>` : `<b>${esc(title)}</b>`;
  const list = steps?.length ? `<ol class="steps">${steps.map((st) => `<li>${esc(st)}</li>`).join("")}</ol>` : "";
  return `<li><span class="min">${esc(badge)}</span><span>${label}${note ? `<span class="note">${esc(note)}</span>` : ""}${list}</span></li>`;
}

const RESULT_RU = { win: "победа", loss: "поражение", draw: "ничья" };
const STATUS_RU = { mate: "мат", resign: "сдача", outoftime: "по времени", timeout: "соперник покинул игру", draw: "ничья", stalemate: "пат", aborted: "отменена" };

const plural = (n, one, few, many) =>
  n % 10 === 1 && n % 100 !== 11 ? one : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? few : many;

function analysisLine(a) {
  if (!a) return "";
  const parts = [
    a.accuracy != null ? `точность ${Math.round(a.accuracy)}%` : null,
    `${a.blunders} ${plural(a.blunders, "зевок", "зевка", "зевков")}`,
    `${a.mistakes} ${plural(a.mistakes, "ошибка", "ошибки", "ошибок")}`,
  ].filter(Boolean);
  return `<p class="small">Анализ: ${esc(parts.join(" · "))}</p>`;
}

// Self-analysis of the game (issue #7): own marks + «Вывод:» in the «Мои разборы» study.
function selfAnalysisLine(sa, studyUrl) {
  if (!studyUrl) return "";
  if (!sa) {
    return `<p class="small">Самоанализ: <span class="result loss">нет</span> — <a href="${esc(safeUrl(studyUrl))}" target="_blank" rel="noopener">добавьте партию в «Мои разборы»</a>, отметьте свои ошибки и напишите «Вывод:».</p>`;
  }
  const link = sa.chapterUrl ? ` · <a href="${esc(safeUrl(sa.chapterUrl))}" target="_blank" rel="noopener">глава</a>` : "";
  if (!sa.reviewed) {
    const missing = sa.marks ? "нет «Вывода:»" : "нет отмеченных ходов";
    return `<p class="small">Самоанализ: <span class="result loss">не закончен</span> (${esc(missing)})${link}</p>`;
  }
  const found = sa.critical != null ? ` · нашёл ${esc(sa.found)} из ${esc(sa.critical)} ${plural(sa.critical, "критического момента", "критических моментов", "критических моментов")}` : "";
  return `<p class="small">Самоанализ: <span class="result win">есть</span>${found}${link}</p>`;
}

function renderLatest(d) {
  const g = d.latestGame;
  if (!g) { $("latest-body").innerHTML = `<p class="muted">Партий пока нет.</p>`; return; }
  const date = new Date(g.date + "T12:00:00").toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });
  const meta = [PERF_RU[g.perf] || g.perf, g.clock, g.rated ? "рейтинговая" : "товарищеская", date].filter(Boolean).join(" · ");
  const opp = `${esc(g.opponent)}${g.opponentRating ? ` (${esc(g.opponentRating)})` : ""}`;
  const result = `<span class="result ${esc(g.result)}">${esc(RESULT_RU[g.result])}</span>${g.status && STATUS_RU[g.status] ? ` <span class="muted small">(${esc(STATUS_RU[g.status])})</span>` : ""}`;
  const why = {
    perf: `Партии «${esc(PERF_RU[g.perf] || g.perf)}» не анализируются: конвейер разбирает рапид и классику.`,
    short: "Партия слишком короткая для анализа (меньше 10 ходов).",
    pending: "Анализ появится после ночного запуска конвейера (около 04:00 по Праге).",
  }[g.notAnalysed];
  $("latest-body").innerHTML = `
    <p><b>${g.color === "white" ? "Белыми" : "Чёрными"} против ${opp}</b> — ${result}</p>
    <p class="small muted">${esc(meta)}</p>
    ${why ? `<p class="small muted">${why}</p>` : ""}
    ${analysisLine(g.analysis)}
    ${selfAnalysisLine(g.selfAnalysis, d.selfAnalysisStudy)}
    <p class="small"><a href="${esc(safeUrl(g.url))}" target="_blank" rel="noopener">Открыть партию на Lichess →</a></p>`;
}

function renderToday(d) {
  const items = [];
  const plan = d.plan;
  const daily = plan?.daily || [];
  daily.forEach((t) => items.push(taskItem({ ...t, note: t.rule })));
  const hasStudy = daily.some((t) => (t.url || "").includes("/study/"));
  if (d.study.url && !hasStudy) {
    items.push(taskItem({
      title: "Разбор своих ошибок",
      minutes: 7,
      url: d.study.url,
      note: `${Math.min(d.study.perDay, d.study.chapters)} позиций в день · всего в разборе ${d.study.chapters}`,
    }));
  }
  const minimum = plan?.minimum_day || "3 позиции из разбора или 1 забег Storm";
  const streak = d.activity.streak;
  $("today-body").innerHTML = `
    ${plan ? "" : `<p class="muted small">План на неделю ещё не составлен — пока базовый набор.</p>`}
    <ul class="tasks">${items.join("")}</ul>
    <div class="fallback"><b>Минимальный день:</b> ${esc(minimum)}</div>
    <p class="small muted">${streak ? `Серия: ${streak} ${dayWord(streak)} подряд` : "Серии пока нет"}${d.activity.activeToday ? " · сегодня уже есть активность ✓" : ""}</p>
    ${plan?.focus?.length ? `<p class="small">Фокус недели: ${plan.focus.map((f) => `<span class="badge focus">${esc(skillName(f))}</span>`).join(" ")}</p>` : ""}
    ${plan?.html ? `<details><summary class="small">Почему такой план</summary><div class="prose small">${plan.html}</div></details>` : ""}`;
}

function renderWeek(d) {
  const a = d.activity;
  const weekly = d.plan?.weekly || [];
  const gamesPlanned = weekly.find((w) => w.count)?.count ?? d.budget.games_per_week;
  const main = a.gamesByPerf[d.mainPerf] || 0;
  const others = Object.entries(a.gamesByPerf).filter(([p]) => p !== d.mainPerf).map(([p, n]) => `${PERF_RU[p] || p}: ${n}`).join(", ");
  const rev = a.reviews.correct + a.reviews.wrong;
  $("week-body").innerHTML = `
    <div class="stats">
      <div class="stat"><div class="v">${main} / ${gamesPlanned}</div><div class="l">партий (${PERF_RU[d.mainPerf] || d.mainPerf})</div>${others ? `<div class="t">ещё ${esc(others)}</div>` : ""}</div>
      <div class="stat"><div class="v">${a.puzzles}</div><div class="l">задач решено</div><div class="t">${a.puzzles ? `верно ${pct(a.puzzleWins / a.puzzles)}` : "&nbsp;"}</div></div>
      <div class="stat"><div class="v">${rev ? `${a.reviews.correct} / ${rev}` : "—"}</div><div class="l">разбор: верно</div><div class="t">по итогам проверки</div></div>
    </div>
    ${verdictBlock(d.weekDone?.current, "Неделя")}
    ${verdictBlock(d.weekDone?.previous, "Прошлая неделя")}
    ${focusBlock(d.focus)}
    ${weekly.length ? `<ul class="tasks" style="margin-top:10px">${weekly.map((w) => taskItem({ ...w, note: w.rule })).join("")}</ul>` : ""}
    <p class="small muted">Неделя ${esc(a.week)}${d.plan?.week && d.plan.week !== a.week ? ` · план составлен на ${esc(d.plan.week)}` : ""}</p>`;
}

// Week definition of done (issue #5): data keeps English tokens, the page shows Russian.
const VERDICT_RU = { Done: "Выполнено", Partial: "Частично", Missed: "Пропущено" };
const CRIT_RU = {
  games: "партии",
  trainingDays: "дни с тренировкой",
  focusPuzzles: "задачи по фокусу",
  checkin: "проверка разбора закрыта",
  gameReviews: "партии с самоанализом",
};
const METRIC_RU = {
  gamesWithBlunderShare: "доля партий с зевком",
  blundersPerGame: "зевков за партию",
  errorsWhileWinning: "ошибок при перевесе, на партию",
  conversionRate: "реализация перевеса",
  timePressureErrorShare: "доля ошибок в цейтноте",
  retrySuccessRate: "повторное решение позиций разбора",
};
const MEASURE_STATUS_RU = {
  measuring: "собираю базу",
  insufficient: "мало новых данных",
  met: "цель достигнута",
  improving: "улучшение, цель не достигнута",
  "no-change": "без изменений",
};
const SHARE_METRICS = new Set(["gamesWithBlunderShare", "conversionRate", "timePressureErrorShare", "retrySuccessRate"]);

function criterionChip(key, c) {
  if (c.tracked === false) return `<span class="chip off">самоанализ партий — ${c.from ? `учитывается с ${esc(c.from)}` : "пока не учитывается"}</span>`;
  const label = CRIT_RU[key] || key;
  const value = key === "checkin" ? (c.closed ? (c.skipped ? `${c.skipped} без ответа` : "да") : "нет") : `${c.value} / ${c.target}`;
  return `<span class="chip ${c.met ? "ok" : "miss"}">${c.met ? "✓" : "✗"} ${esc(label)}: ${esc(value)}</span>`;
}

function verdictBlock(done, title) {
  if (!done) return "";
  const progress = done.status === "in_progress" ? ' <span class="muted small">(неделя идёт)</span>' : "";
  const streak = done.streak && done.streak.weeks > 1 ? ` · ${done.streak.weeks}-я неделя подряд` : "";
  const energy = done.energy ? ` · энергия ${esc(done.energy)}/5` : "";
  const chips = Object.entries(done.criteria).map(([k, c]) => criterionChip(k, c)).join(" ");
  return `<div class="verdict"><p><b>${esc(title)} ${esc(done.week)}:</b> <span class="v-${esc(done.verdict.toLowerCase())}">${esc(VERDICT_RU[done.verdict] || done.verdict)}</span>${progress}<span class="small muted">${streak}${energy}</span></p>
    <p class="chips">${chips}</p></div>`;
}

function measureValue(metric, v) {
  if (v == null) return "—";
  const name = metric.split(".").pop();
  return SHARE_METRICS.has(name) ? pct(v) : Number(v).toFixed(2);
}

function focusBlock(focus) {
  if (!focus?.measures?.length) return "";
  const rows = focus.measures.map((m) => {
    const name = m.metric.split(".").pop();
    const base = `${measureValue(m.metric, m.baseline.value)} <span class="muted">(n=${esc(m.baseline.n)})</span>`;
    const cur = `${measureValue(m.metric, m.current.value)} <span class="muted">(n=${esc(m.current.n)})</span>`;
    const target = measureValue(m.metric, m.target.resolved);
    return `<li><b>${esc(skillName(m.skill))}</b> — ${esc(METRIC_RU[name] || name)}<br>
      <span class="small">база ${base} → сейчас ${cur} → цель ${esc(target)} · <span class="m-${esc(m.status)}">${esc(MEASURE_STATUS_RU[m.status] || m.status)}</span> · решение ${esc(m.evaluate)}${m.due ? " (пора решать)" : ""}</span></li>`;
  }).join("");
  return `<h3 class="small">Фокус: измерения</h3><ul class="measures">${rows}</ul>`;
}

function lineChart(title, points, { fmt = (v) => v, note = "" } = {}) {
  const pts = points.filter((p) => p[1] != null);
  if (pts.length < 2) {
    return `<div class="chart"><h3>${esc(title)}</h3><p class="small muted">Мало данных${pts.length ? ` (${pts.length} точка)` : ""}. ${esc(note)}</p></div>`;
  }
  // one viewBox unit = one pixel, so the labels are not squeezed on narrow screens
  const W = document.getElementById("trends-body").clientWidth || 600, H = 120, P = 22, L = 46;
  const ys = pts.map((p) => p[1]);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  if (lo === hi) { lo -= 1; hi += 1; }
  const x = (i) => L + (i * (W - L - P)) / (pts.length - 1);
  const y = (v) => H - P - ((v - lo) * (H - 2 * P)) / (hi - lo);
  const path = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ");
  const last = pts[pts.length - 1];
  return `<div class="chart"><h3>${esc(title)} <span class="muted small">· сейчас ${esc(fmt(last[1]))}</span></h3>
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(title)}">
      <line class="axis" x1="${L}" x2="${W - P}" y1="${H - P}" y2="${H - P}"/>
      <path class="line" d="${path}" vector-effect="non-scaling-stroke"/>
      <circle class="dot" cx="${x(pts.length - 1)}" cy="${y(last[1])}" r="3"/>
      <text x="${L}" y="${H - 6}">${esc(pts[0][0])}</text>
      <text x="${W - P}" y="${H - 6}" text-anchor="end">${esc(last[0])}</text>
      <text x="2" y="${y(hi) + 4}">${esc(fmt(hi))}</text>
      <text x="2" y="${y(lo) + 4}">${esc(fmt(lo))}</text>
    </svg>${note ? `<p class="small muted">${esc(note)}</p>` : ""}</div>`;
}

function renderTrends(d) {
  const main = d.mainPerf;
  const series = d.weeklySeries || [];
  const charts = [];
  const rating = d.ratings[main] || [];
  charts.push(lineChart(`Рейтинг (${PERF_RU[main] || main})`, rating.map(([dt, r]) => [dt, r]), { note: rating.length ? "" : "Рейтинговых партий пока нет." }));
  charts.push(lineChart(`Зевки за партию (${PERF_RU[main] || main})`, series.map((s) => [s.week, s[`${main}.blundersPerGame`]]), { fmt: (v) => v.toFixed(1) }));
  charts.push(lineChart("Доля ошибок в цейтноте", series.map((s) => [s.week, s[`${main}.timePressureErrorShare`]]), { fmt: pct }));
  charts.push(lineChart("Самоанализ: доля партий с «Выводом»", series.map((s) => [s.week, s["selfAnalysis.games"] ? s["selfAnalysis.reviewedGames"] / s["selfAnalysis.games"] : null]), { fmt: pct, note: "Партии рапида недели, разобранные в «Мои разборы»." }));
  charts.push(lineChart("Самоанализ: найдено критических моментов", series.map((s) => [s.week, s["selfAnalysis.criticalMomentsFoundShare"]]), { fmt: pct, note: "Доля моментов движка, которые вы отметили сами (± один свой ход)." }));
  charts.push(lineChart("Задачи: решено верно (по неделям)", series.map((s) => [s.week, s["puzzles.winRate"]]), { fmt: pct }));
  charts.push(lineChart("Рейтинг задач", (d.ratings.puzzle || []).map(([dt, r]) => [dt, r])));
  if (d.storm?.n) charts.push(`<div class="chart"><h3>Storm</h3><p class="small">Лучший за 30 дней: <b>${esc(d.storm.best30d)}</b> · рекорд ${esc(d.storm.high ?? "—")}</p></div>`);
  $("trends-body").innerHTML = charts.join("");
}

function renderDiagnosis(d) {
  const diag = d.diagnosis;
  if (!diag) { $("diagnosis-body").innerHTML = `<p class="muted">Диагноз ещё не построен.</p>`; return; }
  const focus = new Set(d.plan?.focus || []);
  const rows = diag.weaknesses.slice(0, 6).map((w) => `
    <li>
      <div class="head"><span class="skill">${esc(skillName(w.skill))}</span>
        <span>${focus.has(w.skill) ? `<span class="badge focus">в фокусе</span> ` : ""}<span class="badge">${esc(CONF_RU[w.confidence] || w.confidence)}</span></span></div>
      <div class="bar"><span style="width:${Math.round(w.score * 100)}%"></span></div>
      <details><summary class="small">почему</summary><ul>${w.evidence.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></details>
      ${w.url ? `<a class="small" href="${esc(safeUrl(w.url))}" target="_blank" rel="noopener">тренировать на Lichess →</a>` : ""}
    </li>`).join("");
  $("diagnosis-body").innerHTML = `
    <p class="small muted">Основа: ${esc(diag.sampleSize.games)} партий, ${esc(diag.sampleSize.puzzles)} задач · ${esc(diag.asOf)}</p>
    <ul class="weak">${rows}</ul>`;
}

function renderJournal(d) {
  const j = d.journal;
  $("journal-body").innerHTML = j ? j.html : `<p class="muted">Записей пока нет.</p>`;
}

function renderFooter(d) {
  const sync = d.sync.lastSyncAt ? new Date(d.sync.lastSyncAt).toLocaleString("ru-RU") : "—";
  let token = "";
  if (d.sync.tokenExpiresAt) {
    const days = Math.round((d.sync.tokenExpiresAt - Date.now()) / 86400000);
    token = days < 30 ? ` · <span class="warn">токен Lichess истекает через ${days} дн.</span>` : ` · токен действует ещё ${days} дн.`;
  }
  $("footer").innerHTML = `Синхронизация: ${esc(sync)} · сборка ${esc(d.generatedAt)}${token} · фигуры: Colin M.L. Burnett, GPL`;
  $("subtitle").textContent = `${d.username} · ${PERF_RU[d.mainPerf] || d.mainPerf} 15+10${d.plan?.week ? ` · план ${d.plan.week}` : ""}`;
}

// Tooltips for the internal keys the coach quotes in the journal and plan (`rapid.conversionRate`,
// `opening.early-deviations`, …). Texts live in glossary.json; other `code` (moves, ids) is left alone.
function explain(raw, glossary, themes) {
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const full = raw.replace(/\s+/g, " ").trim();
  // `done_when: {…}` → done_when, `data/derived/diagnosis.json` → diagnosis.json
  const key = full.split(/[:{]/)[0].trim().split("/").pop().replace(/^coach\./, "");
  const term = (k) => ({ title: glossary.terms[k][0], text: glossary.terms[k][1] });
  const skill = (k) => ({ title: skillName(k), text: glossary.skills[k] });

  if (has(glossary.terms, key)) return term(key);
  if (has(glossary.skills, key)) return skill(key);
  if (has(themes, key)) {
    // a puzzle theme: only what the motif is, not how games are tagged with the skill
    const { title, text } = skill(themes[key]);
    return { title: `${title} · тема задач`, text: `Тема задач на Lichess. ${text.split(". ")[0].replace(/\.$/, "")}.` };
  }

  const [prefix, name] = key.includes(".") ? key.split(".", 2) : [null, key];
  if (has(glossary.metrics, name) && (!prefix || has(PERF_RU, prefix))) {
    const [title, text] = glossary.metrics[name];
    return { title: prefix ? `${title} · ${PERF_RU[prefix]}` : title, text };
  }
  // `selfAnalysis.criticalMomentsFoundShare`, `reviews.…`
  if ((prefix === "selfAnalysis" || prefix === "reviews") && name !== "games" && has(glossary.terms, name)) return term(name);
  return null;
}

function markTerms(glossary, themes) {
  for (const el of document.querySelectorAll(".prose code")) {
    const info = explain(el.textContent, glossary, themes);
    if (!info) continue;
    el.classList.add("term");
    el.tabIndex = 0;
    el.dataset.title = info.title;
    el.dataset.text = info.text;
  }
}

// One floating box on <body>, so scrollable tables and cards can't clip it.
function initTooltip() {
  const tip = document.createElement("div");
  tip.id = "tip";
  tip.role = "tooltip";
  tip.hidden = true;
  tip.append(document.createElement("b"), document.createElement("span"));
  document.body.append(tip);
  let current = null;

  const hide = () => {
    current?.removeAttribute("aria-describedby");
    current = null;
    tip.hidden = true;
  };
  const place = () => {
    const r = current.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const height = window.innerHeight;
    if (r.bottom < 0 || r.top > height) return hide();
    tip.style.left = `${Math.max(8, Math.min(r.left + r.width / 2 - tip.offsetWidth / 2, width - tip.offsetWidth - 8))}px`;
    const below = r.bottom + 8;
    tip.style.top = `${below + tip.offsetHeight <= height ? below : Math.max(8, r.top - tip.offsetHeight - 8)}px`;
  };
  const show = (el) => {
    hide();
    current = el;
    tip.firstChild.textContent = el.dataset.title;
    tip.lastChild.textContent = el.dataset.text;
    el.setAttribute("aria-describedby", "tip");
    tip.hidden = false;
    place();
  };

  const termOf = (e) => e.target.closest?.(".term");
  // hover is for the mouse only: on touch, pointerout fires as soon as the finger lifts
  document.addEventListener("pointerover", (e) => { const t = termOf(e); if (t && e.pointerType === "mouse") show(t); });
  document.addEventListener("pointerout", (e) => { if (termOf(e) && e.pointerType === "mouse") hide(); });
  document.addEventListener("focusin", (e) => { const t = termOf(e); if (t) show(t); });
  document.addEventListener("focusout", (e) => { if (termOf(e)) hide(); });
  document.addEventListener("click", (e) => { const t = termOf(e); if (t) show(t); else hide(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
  const follow = () => { if (current) place(); };
  window.addEventListener("scroll", follow, { capture: true, passive: true });
  window.addEventListener("resize", follow);
}

// Status of the GitHub Actions workflows, read live from the public API (not from dashboard.json:
// the site is built inside those runs, before they finish).
const REPO = "netangel/chess-coach";
// nightly runs at ~03:17 UTC; older than 30 h means today's run is missing.
const RUN_WORKFLOWS = [{ file: "nightly.yml", label: "nightly", staleHours: 30 }];

function runWhen(ts) {
  const d = new Date(ts);
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate());
  const ago = Math.round((day(new Date()) - day(d)) / 86400000);
  const time = d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  if (ago === 0) return `сегодня ${time}`;
  if (ago === 1) return `вчера ${time}`;
  return d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}

async function runChip({ file, label, staleHours }) {
  const res = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${file}/runs?branch=main&per_page=1`);
  if (!res.ok) throw new Error(`${file}: HTTP ${res.status}`);
  const run = (await res.json()).workflow_runs?.[0];
  if (!run) return `<span class="chip off">${esc(label)}: не запускался</span>`;
  const stale = Date.now() - new Date(run.updated_at) > staleHours * 3600000;
  const [cls, state] =
    run.status !== "completed" ? ["run", "идёт…"]
    : run.conclusion === "success" ? [stale ? "off" : "ok", "✓"]
    : run.conclusion === "cancelled" ? ["off", "отменён"]
    : ["miss", "✗ ошибка"];
  const title = `${run.event} · ${run.conclusion || run.status} · ${new Date(run.updated_at).toLocaleString("ru-RU")}`;
  return `<a class="chip ${cls}" href="${esc(safeUrl(run.html_url))}" title="${esc(title)}">${esc(label)} ${state} · ${esc(runWhen(run.updated_at))}</a>`;
}

async function renderRuns() {
  const chips = await Promise.all(RUN_WORKFLOWS.map((w) => runChip(w).catch((e) => (console.error(e), ""))));
  $("runs").innerHTML = chips.join(" ");
}

async function main() {
  renderRuns();
  try {
    const res = await fetch("dashboard.json", { cache: "no-store" });
    const d = await res.json();
    for (const fn of [renderToday, renderLatest, renderWeek, renderTrends, renderDiagnosis, renderJournal, renderFooter]) {
      try { fn(d); } catch (e) { console.error(fn.name, e); }
    }
    // the coach's links must never replace the page you are reading
    for (const a of document.querySelectorAll('.prose a[href^="http"]')) { a.target = "_blank"; a.rel = "noopener"; }
    try { initBoards(d.boards); } catch (e) { console.error("boards", e); }
    try {
      const glossary = await (await fetch("glossary.json", { cache: "no-store" })).json();
      markTerms(glossary, d.themes || {});
      initTooltip();
    } catch (e) { console.error("glossary", e); }
  } catch (e) {
    $("subtitle").textContent = "Не удалось загрузить данные";
    console.error(e);
  }
}
main();
