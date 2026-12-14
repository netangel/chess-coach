// Boards in the coach's text: a link to a move (`lichess.org/<id>/<color>#<ply>`) opens the position
// right under its paragraph instead of leaving the page. Every frame is precomputed by
// pipeline/boards.py, so there are no chess rules here: this file only draws and animates.

const SVG = "http://www.w3.org/2000/svg";
const SQ = 45; // the piece artwork is drawn on a 45×45 square
const STEP_MS = 1100;
const CLASS_RU = { blunder: "зевок", mistake: "ошибка", inaccuracy: "неточность" };
const LINK = /^https:\/\/lichess\.org\/([A-Za-z0-9]{8})(?:\/(white|black))?#(\d+)$/;

const own = (o, k) => (Object.prototype.hasOwnProperty.call(o, k) ? o[k] : null);

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

function svgEl(tag, attrs) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

// "r1k…/…" → Map("a8" → "bR", …)
function parseFen(fen) {
  const out = new Map();
  fen.split("/").forEach((row, r) => {
    let file = 0;
    for (const ch of row) {
      if (ch >= "1" && ch <= "8") { file += Number(ch); continue; }
      out.set("abcdefgh"[file] + (8 - r), (ch < "a" ? "w" : "b") + ch.toUpperCase());
      file += 1;
    }
  });
  return out;
}

class Board {
  constructor(orientation) {
    this.black = orientation === "black";
    this.pieces = new Map(); // square → { code, node }
    this.svg = svgEl("svg", { viewBox: `0 0 ${8 * SQ} ${8 * SQ}`, class: "board", role: "img" });
    this.marks = svgEl("g", {});
    this.men = svgEl("g", {});
    this.arrows = svgEl("g", {});
    const squares = svgEl("g", {});
    for (let i = 0; i < 64; i++) {
      const col = i % 8, row = Math.floor(i / 8);
      squares.append(svgEl("rect", { x: col * SQ, y: row * SQ, width: SQ, height: SQ, class: (col + row) % 2 ? "dark" : "light" }));
    }
    const coords = svgEl("g", { class: "coords" });
    for (let i = 0; i < 8; i++) {
      const file = svgEl("text", { x: i * SQ + 3, y: 8 * SQ - 3, class: i % 2 ? "on-light" : "on-dark" });
      file.textContent = "abcdefgh"[this.black ? 7 - i : i];
      const rank = svgEl("text", { x: 8 * SQ - 3, y: i * SQ + 11, "text-anchor": "end", class: i % 2 ? "on-light" : "on-dark" });
      rank.textContent = this.black ? i + 1 : 8 - i;
      coords.append(file, rank);
    }
    this.svg.append(squares, this.marks, coords, this.men, this.arrows);
  }

  xy(square) {
    const file = "abcdefgh".indexOf(square[0]), rank = Number(square[1]) - 1;
    return this.black ? [(7 - file) * SQ, rank * SQ] : [file * SQ, (7 - rank) * SQ];
  }

  // Pieces that only changed square slide there; CSS does the animation.
  show(fen, { last, arrow }) {
    const next = parseFen(fen);
    const loose = [];
    for (const [square, piece] of this.pieces) {
      if (next.get(square) !== piece.code) { loose.push(piece); this.pieces.delete(square); }
    }
    for (const [square, code] of next) {
      if (this.pieces.has(square)) continue;
      const i = loose.findIndex((p) => p.code === code);
      const piece = i >= 0 ? loose.splice(i, 1)[0] : { code, node: svgEl("use", { href: `pieces.svg#${code}`, width: SQ, height: SQ }) };
      this.men.append(piece.node); // on top of what it passes over
      if (i >= 0) piece.node.getBoundingClientRect(); // settle the old place, or re-appending skips the slide
      const [x, y] = this.xy(square);
      piece.node.style.transform = `translate(${x}px, ${y}px)`;
      this.pieces.set(square, piece);
    }
    loose.forEach((p) => p.node.remove());

    this.marks.replaceChildren(...(last ? [last.slice(0, 2), last.slice(2, 4)] : []).map((square) => {
      const [x, y] = this.xy(square);
      return svgEl("rect", { x, y, width: SQ, height: SQ, class: "last" });
    }));
    this.arrows.replaceChildren(...(arrow ? [this.arrow(arrow)] : []));
  }

  arrow({ uci, kind }) {
    const [x1, y1] = this.xy(uci.slice(0, 2)).map((v) => v + SQ / 2);
    const [x2, y2] = this.xy(uci.slice(2, 4)).map((v) => v + SQ / 2);
    const len = Math.hypot(x2 - x1, y2 - y1), head = 18, w = 4, tip = len - 4;
    // drawn pointing right from the origin, then turned into place
    return svgEl("path", {
      class: `arrow ${kind}`,
      d: `M0,${-w} H${tip - head} V${-w * 2.6} L${tip},0 L${tip - head},${w * 2.6} V${w} H0 Z`,
      transform: `translate(${x1} ${y1}) rotate(${(Math.atan2(y2 - y1, x2 - x1) * 180) / Math.PI})`,
    });
  }
}

// The lines one can play through. `from` is the first position shown, `at` where it opens.
function linesOf(game, moment, ply) {
  const at = (n) => (n ? game.moves[n - 1].fen : game.start);
  const lines = [{ kind: "played", name: "В партии", hint: "Как было в партии", start: game.start, moves: game.moves, at: ply - 1, until: ply }];
  if (moment.reply.length) lines.push({ kind: "reply", name: "Сильнейший ответ", hint: "Сильнейший ответ соперника на этот ход, по движку", start: at(ply), moves: moment.reply, at: 0, until: moment.reply.length });
  if (moment.best.length) lines.push({ kind: "best", name: "Лучше было", hint: "Лучший ход и вариант, по движку", start: at(ply - 1), moves: moment.best, at: 0, until: moment.best.length });
  return lines;
}

function viewer({ game, moment, ply, orientation, url, onClose }) {
  const lines = linesOf(game, moment, ply);
  const board = new Board(orientation);
  let line = lines[0], pos = line.at, timer = null;

  const box = el("div", "board-box");
  const side = el("div", "board-side");
  const win = (v) => `${Math.round(v)} %`;
  const title = el("p", "board-title");
  title.append(el("b", "", game.moves[ply - 1].label));
  if (moment.class) {
    const facts = [own(CLASS_RU, moment.class), `${win(moment.winBefore)} → ${win(moment.winAfter)}`].filter(Boolean);
    title.append(` · ${facts.join(" · ")}`);
  }

  const button = (label, text, action) => {
    const b = el("button", "", text);
    b.type = "button";
    b.title = label;
    b.setAttribute("aria-label", label);
    b.addEventListener("click", action);
    return b;
  };
  const tabs = el("div", "board-tabs");
  const tabButtons = lines.map((l) => {
    const b = button(l.hint, l.name, () => { stop(); line = l; pos = l.at; draw(); play(); });
    b.removeAttribute("aria-label"); // the visible text names it; the hint stays in the title
    return b;
  });
  tabs.append(...tabButtons);

  const moves = el("p", "board-moves");
  const prev = button("Ход назад", "◀︎", () => { stop(); go(pos - 1); });
  const next = button("Ход вперёд", "▶︎", () => { stop(); go(pos + 1); });
  const nav = el("div", "board-nav");
  const out = el("a", "small", "Lichess ↗");
  out.href = url;
  out.target = "_blank";
  out.rel = "noopener";
  nav.append(prev, next, out, button("Закрыть доску", "×", () => onClose()));

  function go(n) {
    pos = Math.max(0, Math.min(line.moves.length, n));
    draw();
  }
  function stop() { clearTimeout(timer); timer = null; }
  function play() {
    timer = setTimeout(() => {
      if (!box.isConnected || pos >= line.until) return stop();
      go(pos + 1);
      play();
    }, STEP_MS * 0.7);
  }

  function draw() {
    const last = pos ? line.moves[pos - 1] : line.kind === "reply" ? game.moves[ply - 1] : line.kind === "best" && ply > 1 ? game.moves[ply - 2] : null;
    const arrow = pos === line.at ? { uci: line.moves[pos].uci, kind: line.kind } : null;
    board.show(pos ? line.moves[pos - 1].fen : line.start, { last: last?.uci, arrow });
    board.svg.setAttribute("aria-label", last ? `Позиция после ${last.label}` : "Начальная позиция");
    tabButtons.forEach((b, i) => b.setAttribute("aria-pressed", String(lines[i] === line)));
    prev.disabled = pos === 0;
    next.disabled = pos === line.moves.length;
    // the whole engine line, or the stretch of the game around the current move
    const first = line.kind === "played" ? Math.max(0, Math.min(pos, line.at) - 1, pos - 5) : 0;
    moves.replaceChildren(...line.moves.slice(first, first + 8).map((m, i) => {
      const n = first + i + 1;
      const b = button(`Позиция после ${m.label}`, m.label, () => { stop(); go(n); });
      if (n === pos) b.setAttribute("aria-current", "true");
      return b;
    }));
  }

  side.append(title, tabs, moves, nav);
  box.append(board.svg, side);
  box.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    stop();
    go(pos + (e.key === "ArrowLeft" ? -1 : 1));
  });
  draw();
  return { box, stop };
}

export function initBoards(boards) {
  if (!boards) return;
  const open = new Map(); // paragraph → { link, box, stop }: one board per paragraph

  const close = (block) => {
    const shown = open.get(block);
    if (!shown) return;
    shown.stop();
    shown.box.remove();
    shown.link.setAttribute("aria-expanded", "false");
    open.delete(block);
  };
  const show = (link, info) => {
    const block = link.closest("p, li, table") || link;
    close(block);
    const onClose = () => { close(block); link.focus(); };
    const view = viewer({ ...info, onClose });
    if (block.tagName === "LI") block.append(view.box);
    else block.after(view.box);
    link.setAttribute("aria-expanded", "true");
    open.set(block, { link, ...view });
  };

  for (const link of document.querySelectorAll(".prose a")) {
    const [, id, color, n] = link.href.match(LINK) || [];
    const game = id && own(boards.games, id);
    const moment = game && own(boards.moments, `${id}#${Number(n)}`);
    if (!moment) continue;
    const info = { game, moment, ply: Number(n), orientation: color || "white", url: link.href };
    link.classList.add("has-board");
    link.title = "Показать на доске";
    link.setAttribute("aria-expanded", "false");
    link.addEventListener("click", (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; // still an ordinary link
      e.preventDefault();
      if (link.getAttribute("aria-expanded") === "true") close(link.closest("p, li, table") || link);
      else show(link, info);
    });
    link.showBoard = () => show(link, info);
  }

  // «Примеры» is about positions: each example starts with its first board already drawn
  for (const heading of document.querySelectorAll(".prose h2")) {
    if (!heading.textContent.trim().startsWith("Примеры")) continue;
    for (let node = heading.nextElementSibling; node && node.tagName !== "H2"; node = node.nextElementSibling) {
      const items = node.matches("ol, ul") ? [...node.children] : [];
      items.forEach((li) => li.querySelector("a.has-board")?.showBoard());
    }
  }
}
