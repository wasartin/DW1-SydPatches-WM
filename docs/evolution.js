"use strict";

// ---------------------------------------------------------------------------------------------------------------------
// state and helpers

const LEVELS = ["Fresh", "In-Training", "Rookie", "Champion", "Ultimate"];
const state = { data: null, byId: new Map(), selected: null, editing: false, query: "", readOnly: false };

const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) node.append(c);
  return node;
};
const nameOf = (id) => state.byId.get(id)?.name ?? `#${id}`;
const levelIndex = (d) => LEVELS.indexOf(d.level);
const tree = () => state.data.digimon.filter((d) => d.inTree);

/** Pixel sprite rendered from the Digimon's 3D model (tools/scripts/dw1sprites.py): xs 24px, sm 32px, lg 48px. */
const SPRITE_SIZES = { xs: 24, sm: 32, lg: 48 };
function picture(d, size) {
  if (d.sprite) {
    return el("img", { class: `pic ${size}`, src: `sprites/${d.id}-${SPRITE_SIZES[size]}.png`, alt: "",
      loading: "lazy", draggable: "false" });
  }
  return el("span", { class: `pic ${size} none t-${d.type.toLowerCase()}` }, d.name.slice(0, 2));
}

// The editor server answers /api/evolution. The static copy made by `make pages` (for GitHub Pages) has no server:
// its <body data-static> tells the page to read evolution.json next to it and hide editing.
async function load() {
  let res = null;
  if (!("static" in document.body.dataset)) res = await fetch("/api/evolution").catch(() => null);
  if (!res?.ok) {
    res = await fetch("evolution.json", { cache: "no-cache" });  // GitHub Pages lets browsers keep it 10 minutes
    state.readOnly = true;
  }
  state.data = await res.json();
  state.byId = new Map(state.data.digimon.map((d) => [d.id, d]));
}

/** Special evolutions that start from specific Digimon, as [from, to, rule]. */
function specialEdges() {
  const out = [];
  for (const d of tree()) {
    for (const rule of d.special) for (const from of rule.fromIds || []) out.push([from, d.id, rule]);
  }
  return out;
}

/** Every Digimon that can evolve into id, with how. */
function sourcesOf(id) {
  const target = state.byId.get(id);
  const out = [];
  for (const d of tree()) if (d.to.includes(id)) out.push({ id: d.id, how: "normal" });
  for (const rule of target.special) for (const from of rule.fromIds || []) out.push({ id: from, how: "special", rule });
  return out;
}

/** All Digimon before and after id in the tree (normal paths only). */
function lineage(id) {
  const up = new Set(), down = new Set();
  const walkDown = (x) => {
    for (const t of state.byId.get(x)?.to ?? []) if (!down.has(t)) { down.add(t); walkDown(t); }
  };
  const walkUp = (x) => { for (const d of tree()) if (d.to.includes(x) && !up.has(d.id)) { up.add(d.id); walkUp(d.id); } };
  walkDown(id);
  walkUp(id);
  return { up, down };
}

// ---------------------------------------------------------------------------------------------------------------------
// tree

/** Columns by level; each column ordered by the average position of the Digimon it comes from (fewer crossings). */
function columns() {
  const cols = LEVELS.map((level) => tree().filter((d) => d.level === level));
  for (let c = 1; c < cols.length; c++) {
    const prev = new Map(cols[c - 1].map((d, i) => [d.id, i]));
    const weight = (d) => {
      const pos = sourcesOf(d.id).map((s) => prev.get(s.id)).filter((x) => x !== undefined);
      return pos.length ? pos.reduce((a, b) => a + b, 0) / pos.length : Infinity;
    };
    cols[c].sort((a, b) => weight(a) - weight(b) || a.id - b.id);
  }
  return cols;
}

function renderTree() {
  const host = $("#tree");
  host.querySelectorAll(".evo-col").forEach((n) => n.remove());
  columns().forEach((col, c) => {
    const column = el("div", { class: "evo-col" }, el("div", { class: "evo-col-title" }, `${LEVELS[c]} (${col.length})`));
    for (const d of col) {
      column.append(el("button", {
        class: `evo-card t-${d.type.toLowerCase()}`,
        id: `d-${d.id}`,
        title: `${d.name} · ${d.level} · ${d.type}`,
        onclick: (e) => { e.stopPropagation(); select(d.id); },
      }, picture(d, "sm"), el("span", { class: "nm" }, d.name),
        d.items.length ? el("span", { class: "badge", title: `Evolution item: ${d.items.join(", ")}` }, "◆") : null,
        d.special.length ? el("span", { class: "badge sp", title: "Has a special evolution" }, "★") : null));
    }
    host.append(column);
  });
  drawLines();
  applyHighlight();
}

function drawLines() {
  const host = $("#tree");
  const svg = $("#lines");
  const box = host.getBoundingClientRect();
  svg.setAttribute("width", host.scrollWidth);
  svg.setAttribute("height", host.scrollHeight);
  svg.innerHTML = "";
  const anchor = (id, side) => {
    const r = document.getElementById(`d-${id}`)?.getBoundingClientRect();
    if (!r) return null;
    return { x: (side === "right" ? r.right : r.left) - box.left, y: r.top + r.height / 2 - box.top };
  };
  const line = (from, to, cls) => {
    const a = anchor(from, "right"), b = anchor(to, "left");
    if (!a || !b) return;
    // special evolutions inside one level (Champion to Champion) go around the right side
    const sameColumn = Math.abs(a.x - b.x) < 200 && levelIndex(state.byId.get(from)) === levelIndex(state.byId.get(to));
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    if (sameColumn) {
      const r = anchor(to, "right");
      const bulge = a.x + 28 + Math.min(60, Math.abs(a.y - r.y) / 8);
      path.setAttribute("d", `M${a.x},${a.y} C${bulge},${a.y} ${bulge},${r.y} ${r.x},${r.y}`);
    } else {
      const mid = (a.x + b.x) / 2;
      path.setAttribute("d", `M${a.x},${a.y} C${mid},${a.y} ${mid},${b.y} ${b.x},${b.y}`);
    }
    path.setAttribute("class", cls);
    path.dataset.from = from;
    path.dataset.to = to;
    svg.append(path);
  };
  for (const d of tree()) for (const t of d.to) line(d.id, t, "normal");
  if ($("#showSpecial").checked) for (const [f, t] of specialEdges()) line(f, t, "special");
}

function applyHighlight() {
  const sel = state.selected;
  const q = state.query.trim().toLowerCase();
  const matches = (d) => !q || d.name.toLowerCase().includes(q) || d.items.some((i) => i.toLowerCase().includes(q));
  let related = null;
  if (sel !== null) {
    const { up, down } = lineage(sel);
    const direct = new Set([...state.byId.get(sel).to, ...sourcesOf(sel).map((s) => s.id)]);
    related = { up, down, direct };
  }
  for (const d of tree()) {
    const card = document.getElementById(`d-${d.id}`);
    if (!card) continue;
    card.classList.toggle("selected", d.id === sel);
    card.classList.toggle("direct", !!related && related.direct.has(d.id));
    card.classList.toggle("lineage", !!related && (related.up.has(d.id) || related.down.has(d.id)));
    card.classList.toggle("dim", (!!related && d.id !== sel && !related.direct.has(d.id) &&
      !related.up.has(d.id) && !related.down.has(d.id)) || !matches(d));
  }
  for (const p of document.querySelectorAll("#lines path")) {
    const f = Number(p.dataset.from), t = Number(p.dataset.to);
    const on = sel !== null && (f === sel || t === sel);
    const chain = sel !== null && related &&
      ((related.up.has(f) || f === sel) && (related.up.has(t) || t === sel) ||
        (related.down.has(f) || f === sel) && (related.down.has(t) || t === sel));
    p.classList.toggle("on", on);
    p.classList.toggle("chain", !on && !!chain);
    p.classList.toggle("dim", sel !== null && !on && !chain);
  }
}

// ---------------------------------------------------------------------------------------------------------------------
// left list

function renderList() {
  const list = $("#list");
  list.innerHTML = "";
  const q = state.query.trim().toLowerCase();
  for (const level of LEVELS) {
    const items = tree().filter((d) => d.level === level &&
      (!q || d.name.toLowerCase().includes(q) || d.items.some((i) => i.toLowerCase().includes(q))));
    if (!items.length) continue;
    list.append(el("div", { class: "group-title" }, level));
    for (const d of items) {
      const item = el("a", {
        class: "item" + (state.selected === d.id ? " active" : ""),
        href: `#${d.id}`,
      });
      const itemMatch = q && !d.name.toLowerCase().includes(q) ? d.items.find((i) => i.toLowerCase().includes(q)) : "";
      item.innerHTML = `<div class="row"><span class="pic-slot"></span>
        <span>${d.name}</span><span class="count">${d.type}</span></div>
        ${itemMatch ? `<div class="preview">item: ${itemMatch}</div>` : ""}`;
      item.querySelector(".pic-slot").replaceWith(picture(d, "xs"));
      list.append(item);
    }
  }
}

// ---------------------------------------------------------------------------------------------------------------------
// right: how to get it

// Each check returns [text, note]: note is "always", "never" or "" (src/Evolution.cpp calculateRequirementScore).

function careCheck(r) {
  const max = (r.flags & 0x10) !== 0;
  if (max) return r.care < 0 ? ["at most -1", "never"] : [`at most ${r.care}`, ""];
  return r.care <= 0 ? [`at least ${r.care}`, "always"] : [`at least ${r.care}`, ""];
}

function weightCheck(r) {
  return [`${r.weight - 5} to ${r.weight + 5} (${r.weight} ± 5)`, r.weight + 5 < 0 ? "never" : ""];
}

const STAT_ROWS = (r) => [["HP", r.hp, 10], ["MP", r.mp, 10], ["Offense", r.offense, 1], ["Defense", r.defense, 1],
  ["Speed", r.speed, 1], ["Brains", r.brains, 1]];

function statsCheck(d, r) {
  if (d.level === "Rookie") {
    const marked = STAT_ROWS(r).filter(([, v]) => v === 1).map(([n]) => n);
    return marked.length ? [`highest stat is ${marked.join(" or ")}`, ""] : ["no stat marked", "never"];
  }
  const listed = STAT_ROWS(r).filter(([, v]) => v !== -1);
  if (!listed.length) return ["none listed", "always"];
  return [listed.map(([n, v, m]) => `${n} ≥ ${v * m}`).join(", "), ""];
}

function bonusCheck(r) {
  const out = [];
  if (r.bonusDigimon !== -1) out.push(`evolving from ${nameOf(r.bonusDigimon)}`);
  if (r.discipline !== -1) out.push(`discipline ≥ ${r.discipline}`);
  if (r.happiness !== -1) out.push(`happiness ≥ ${r.happiness}`);
  if (r.battles !== -1) out.push((r.flags & 1) ? `at most ${r.battles} battles` : `${r.battles}+ battles`);
  if (r.techs !== -1) out.push(`${r.techs}+ techniques learned`);
  // values every partner meets: discipline runs 0 to 100, happiness -100 to 100, battles and techniques from 0
  const trivial = (r.discipline !== -1 && r.discipline <= 0) || (r.happiness !== -1 && r.happiness <= -100) ||
    (r.battles !== -1 && !(r.flags & 1) && r.battles <= 0) || (r.techs !== -1 && r.techs <= 0);
  if (!out.length) return ["none listed", "never"];
  return [out.join(" · "), trivial ? "always" : ""];
}

function chip(id, extra = "") {
  const d = state.byId.get(id);
  return el("a", { class: `chip evo-chip t-${(d?.type || "").toLowerCase()}`, href: `#${id}` }, nameOf(id) + extra);
}

function section(title, ...body) {
  return el("div", { class: "ctx-section" }, el("h3", {}, title), ...body);
}

function renderContext() {
  const ctx = $("#context");
  const d = state.byId.get(state.selected);
  if (!d) {
    ctx.innerHTML = `<div class="empty small">Click a Digimon to see what it evolves into and what it takes to get it.</div>`;
    return;
  }
  ctx.innerHTML = "";
  const rules = state.data.rules;

  ctx.append(el("div", { class: "ctx-section evo-head" },
    picture(d, "lg"),
    el("div", {},
      el("h2", {}, d.name),
      el("div", { class: "chips" },
        el("span", { class: "chip" }, d.level),
        el("span", { class: `chip t-${d.type.toLowerCase()}` }, d.type),
        el("span", { class: "chip mono" }, `#${d.id}`)))));

  // what it becomes
  const specialsOut = specialEdges().filter(([f]) => f === d.id);
  const levelSpecials = tree().flatMap((t) => t.special.filter((s) => s.from === d.level || s.from === "any")
    .map((s) => t.id));
  ctx.append(section("Evolves into",
    d.to.length || specialsOut.length
      ? el("div", { class: "chips" }, d.to.map((id) => chip(id)), specialsOut.map(([, t]) => chip(t, " ★")))
      : el("div", { class: "hint" }, d.level === "Ultimate" ? "Nothing, this is the last level." : "Nothing."),
    d.level !== "Ultimate" && state.data.hours[d.level]
      ? el("div", { class: "hint", title: rules.timing },
        `Checked from ${state.data.hours[d.level]} hours as ${aOrAn(d.level)} ${d.level} on, whenever it is idle.`)
      : null,
    levelSpecials.length
      ? el("div", { class: "hint" }, "Also possible: ", [...new Set(levelSpecials)].map((id) => nameOf(id)).join(", "),
        " (special, see their pages).")
      : null));

  // how to get it
  const how = [];
  const sources = sourcesOf(d.id).filter((s) => s.how === "normal");
  if (d.level === "Fresh") {
    how.push(el("div", { class: "evo-way" }, el("b", {}, "From an egg"),
      el("div", { class: "hint" }, "Every Fresh Digimon comes from an egg: one at the start of the game, and a new one each time your partner dies.")));
  }
  if (sources.length) {
    const prevLevel = LEVELS[levelIndex(d) - 1];
    const way = el("div", { class: "evo-way" }, el("b", {}, "Normal evolution"),
      el("div", { class: "chips" }, sources.map((s) => chip(s.id))),
      el("div", { class: "hint" }, `After ${state.data.hours[prevLevel] ?? "?"} hours as ${aOrAn(prevLevel)} ${prevLevel}` +
        (prevLevel === "Fresh" ? ", always." : `. ${rules.timing}`)));
    if (d.reqs && prevLevel !== "Fresh") way.append(requirementsTable(d));
    how.push(way);
  }
  for (const item of d.items) {
    const prev = LEVELS[levelIndex(d) - 1];
    how.push(el("div", { class: "evo-way" }, el("b", {}, `Item: ${item}`),
      el("div", { class: "hint" }, `Give it to any ${prev} Digimon. No stat changes` +
        (d.level === "Ultimate" ? " and no lifespan bonus." : "."))));
  }
  for (const rule of d.special) {
    const from = Array.isArray(rule.from) ? rule.from.join(" or ") : rule.from === "any" ? "any Digimon" : `any ${rule.from}`;
    how.push(el("div", { class: "evo-way special" }, el("b", {}, `Special: from ${from}`),
      el("div", {}, rule.how), el("div", { class: "hint mono" }, rule.source)));
  }
  ctx.append(section(`How to get ${d.name}`, how.length ? how : el("div", { class: "hint" }, "No known way.")));

  // stat changes
  if (d.gains && d.level !== "Fresh") {
    const g = d.gains;
    const rows = [["HP", g.hp], ["MP", g.mp], ["Offense", g.offense], ["Defense", g.defense], ["Speed", g.speed], ["Brains", g.brains]];
    ctx.append(section("Stats on evolving into it",
      el("div", { class: "evo-stats" }, rows.map(([n, v]) => el("div", {}, el("span", { class: "k" }, n), el("b", {}, String(v))))),
      el("div", { class: "hint" }, rules.gains),
      d.level === "Ultimate" ? el("div", { class: "hint" }, rules.ultimateLifespan) : null));
  }

  // editing
  if ((d.reqs || d.gains) && !state.readOnly) {
    ctx.append(section("Edit",
      state.editing ? editForm(d) : el("button", { class: "small", onclick: () => { state.editing = true; renderContext(); } },
        "Edit requirements and stats"),
      el("div", { class: "hint" }, "Saves to asm/EvoReqs.asm and asm/EvoGains.asm. Run make build afterwards.")));
  }
}

function aOrAn(word) {
  return /^[AEIOU]/i.test(word || "") ? "an" : "a";
}

function requirementsTable(d) {
  const r = d.reqs;
  const rules = state.data.rules;
  const rows = [
    ["Care mistakes", careCheck(r)],
    ["Weight", weightCheck(r)],
    ["Stats", statsCheck(d, r), d.level === "Rookie" ? rules.statsRookie : rules.stats],
    ["Bonus (any one)", bonusCheck(r)],
  ];
  const always = rows.filter(([, [, n]]) => n === "always").length;
  const never = rows.filter(([, [, n]]) => n === "never").length;
  let summary = rules.points;
  if (never > 1) summary += ` ${d.name} can't reach 3 points through normal evolution with these values.`;
  else if (never === 1) summary += " The other three rows must all score.";
  else if (always >= 3) summary += ` With these values ${d.name} always has 3 points.`;
  else if (always) summary += always === 1 ? " One row scores by itself." : ` ${always} rows score by themselves.`;
  return el("div", {},
    el("table", { class: "evo-req" }, rows.map(([k, [text, note], tip]) => el("tr", {},
      el("th", {}, k),
      el("td", { title: tip || "" }, text, note ? el("span", { class: `evo-note ${note}` }, rules[note]) : null)))),
    el("div", { class: "hint" }, summary),
    el("div", { class: "hint" }, d.level === "Rookie" ? rules.tieRookie : rules.tie),
    el("div", { class: "hint" }, rules.raised));
}

const REQ_LABELS = {
  bonusDigimon: "Bonus: was Digimon #", hp: "HP (÷10)", mp: "MP (÷10)", offense: "Offense", defense: "Defense",
  speed: "Speed", brains: "Brains", care: "Care mistakes", weight: "Weight", discipline: "Bonus: discipline",
  happiness: "Bonus: happiness", battles: "Bonus: battles", techs: "Bonus: techniques",
};
const GAIN_LABELS = { hp: "HP", mp: "MP", offense: "Offense", defense: "Defense", speed: "Speed", brains: "Brains" };

function editForm(d) {
  const form = el("form", { class: "evo-form", onsubmit: (e) => { e.preventDefault(); saveEdit(d, form); } });
  if (d.reqs) {
    form.append(el("div", { class: "hint" }, d.level === "Rookie"
      ? "-1 = not used. For Rookies, 1 marks a stat that may be the highest one."
      : "-1 = not used. HP and MP are compared as a tenth of the real value."));
    const grid = el("div", { class: "evo-grid" });
    for (const [k, label] of Object.entries(REQ_LABELS)) {
      grid.append(el("label", {}, label, el("input", { type: "number", name: `r.${k}`, value: d.reqs[k], step: 1 })));
    }
    form.append(grid,
      el("label", { class: "toggle" }, el("input", { type: "checkbox", name: "maxCare", checked: (d.reqs.flags & 0x10) !== 0 }),
        " Care mistakes is a maximum"),
      el("label", { class: "toggle" }, el("input", { type: "checkbox", name: "maxBattles", checked: (d.reqs.flags & 1) !== 0 }),
        " Battles is a maximum"));
  }
  if (d.gains) {
    form.append(el("div", { class: "hint", style: "margin-top:10px" }, "Stats on evolving"));
    const grid = el("div", { class: "evo-grid" });
    for (const [k, label] of Object.entries(GAIN_LABELS)) {
      grid.append(el("label", {}, label, el("input", { type: "number", name: `g.${k}`, value: d.gains[k], step: 1 })));
    }
    form.append(grid);
  }
  form.append(el("div", { class: "evo-actions" },
    el("button", { class: "primary small", type: "submit" }, "Save"),
    el("button", { class: "small", type: "button", onclick: () => { state.editing = false; renderContext(); } }, "Cancel"),
    el("span", { class: "err", id: "evo-err" })));
  return form;
}

async function saveEdit(d, form) {
  const body = { reqs: {}, gains: {} };
  for (const input of form.querySelectorAll("input[type=number]")) {
    const [kind, key] = input.name.split(".");
    const value = Number(input.value);
    if (!Number.isInteger(value)) {
      $("#evo-err").textContent = `${input.name}: whole numbers only`;
      return;
    }
    body[kind === "r" ? "reqs" : "gains"][key] = value;
  }
  if (d.reqs) {
    body.reqs.flags = (form.maxCare.checked ? 0x10 : 0) | (form.maxBattles.checked ? 1 : 0) | (d.reqs.flags & ~0x11);
  }
  const res = await (await fetch(`/api/evolution/${d.id}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  })).json();
  if (!res.ok) {
    $("#evo-err").textContent = res.error || "Not saved";
    return;
  }
  await load();
  state.editing = false;
  $("#status").innerHTML = `<span class="saved">Saved ${d.name}</span> · run <code>make build</code> to build the disc`;
  renderTree();
  renderContext();
}

// ---------------------------------------------------------------------------------------------------------------------
// selection and start

function select(id) {
  if (state.selected !== id) state.editing = false;
  state.selected = id;
  if (id === null) history.replaceState(null, "", location.pathname);
  else if (location.hash !== `#${id}`) history.replaceState(null, "", `#${id}`);
  applyHighlight();
  renderList();
  renderContext();
  const card = id !== null && document.getElementById(`d-${id}`);
  if (card) {  // scroll vertically only, the columns always fit side by side
    const main = $("#main"), r = card.getBoundingClientRect(), m = main.getBoundingClientRect();
    if (r.top < m.top + 50 || r.bottom > m.bottom) main.scrollBy({ top: r.top - m.top - m.height / 3, behavior: "smooth" });
  }
}

async function init() {
  $("#status").textContent = "Loading…";
  await load();
  const t = tree();
  $("#status").textContent = `${t.length} Digimon · ${t.reduce((n, d) => n + d.to.length, 0)} evolutions`;
  renderTree();
  renderList();
  $("#search").addEventListener("input", (e) => { state.query = e.target.value; renderList(); applyHighlight(); });
  $("#showSpecial").addEventListener("change", () => { drawLines(); applyHighlight(); });
  $("#main").addEventListener("click", () => select(null));
  window.addEventListener("resize", () => { drawLines(); applyHighlight(); });
  window.addEventListener("hashchange", () => {
    const id = Number(location.hash.slice(1));
    if (location.hash && state.byId.has(id)) select(id);
  });
  const id = Number(location.hash.slice(1));
  if (location.hash && state.byId.has(id)) select(id);
}

init();
