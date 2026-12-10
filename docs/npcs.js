"use strict";

// The "NPC Battles" page: the stats and moves of every Digimon placed on a map. Data from /api/npcs (the editor
// server, tools/scripts/dw1npcs.py) or npcs.json next to the page in the static copy made by `make pages`.

const STATS = [["hp", "HP"], ["mp", "MP"], ["off", "Off"], ["def", "Def"], ["speed", "Spd"], ["brains", "Brn"],
  ["bits", "Bits"]];
const state = { npcs: [], moves: [], selected: null, query: "", sort: "area", desc: false };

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

function picture(n, size, cls) {
  if (!n.sprite) return el("span", { class: `pic ${cls} none` }, n.name.slice(0, 2));
  return el("img", { class: `pic ${cls}`, src: `sprites/${n.id}-${size}.png`, alt: "", loading: "lazy",
    draggable: "false" });
}

async function load() {
  let res = null;
  if (!("static" in document.body.dataset)) res = await fetch("/api/npcs").catch(() => null);
  if (!res?.ok) res = await fetch("npcs.json", { cache: "no-cache" });
  const data = await res.json();
  state.npcs = data.npcs;
  state.moves = data.moves;
}

const moveName = (p) => state.moves[p.move].name;

function visible() {
  const q = state.query.trim().toLowerCase();
  const shown = state.npcs.filter((n) => !q || n.name.toLowerCase().includes(q) || n.map.toLowerCase().includes(q) ||
    n.moves.some((p) => moveName(p).toLowerCase().includes(q)));
  const key = state.sort;
  const cmp = key === "area" ? (a, b) => a.mapId - b.mapId || a.key - b.key
    : key === "name" ? (a, b) => a.name.localeCompare(b.name) || a.mapId - b.mapId
      : (a, b) => a[key] - b[key] || a.mapId - b.mapId;
  shown.sort(cmp);
  if (state.desc) shown.reverse();
  return shown;
}

function setSort(key) {
  if (state.sort === key) state.desc = !state.desc;
  else { state.sort = key; state.desc = !["area", "name"].includes(key); }  // numbers: biggest first
  render();
}

function render() {
  const shown = visible();
  const table = $("#table");
  table.innerHTML = "";
  const head = (key, label, cls = "") => el("th", {
    class: `${cls} sortable` + (state.sort === key ? (state.desc ? " desc" : " asc") : ""),
    onclick: () => setSort(key),
  }, label);
  table.append(el("thead", {}, el("tr", {},
    head("name", "Digimon"), head("area", "Area"), STATS.map(([k, label]) => head(k, label, "num")),
    el("th", {}, "Moves"))));
  const body = el("tbody");
  let lastMap = null;
  for (const n of shown) {
    const newArea = state.sort === "area" && n.map !== lastMap;
    lastMap = n.map;
    body.append(el("tr", {
      class: (state.selected === n.key ? "selected" : "") + (newArea ? " area-start" : ""),
      onclick: (e) => { e.stopPropagation(); select(n.key); },
    },
    el("td", {}, el("div", { class: "who" }, picture(n, 24, "xs"), el("span", {}, n.name),
      n.count > 1 ? el("span", { class: "count", title: `${n.count} placed with these stats` }, `×${n.count}`) : null)),
    el("td", { class: "area" }, n.map),
    STATS.map(([k]) => el("td", { class: "num" }, n[k].toLocaleString())),
    el("td", { class: "moves" }, n.moves.map(moveName).join(", ") || el("span", { class: "hint" }, "none"))));
  }
  table.append(body);
  if (!shown.length) table.append(el("caption", { class: "empty small" }, "Nothing matches."));

  // sidebar: areas in game order
  const list = $("#list");
  list.innerHTML = "";
  const areas = new Map();
  for (const n of [...shown].sort((a, b) => a.mapId - b.mapId || a.key - b.key)) {
    if (!areas.has(n.map)) areas.set(n.map, []);
    areas.get(n.map).push(n);
  }
  for (const [area, group] of areas) {
    list.append(el("div", { class: "group-title" }, area));
    for (const n of group) {
      list.append(el("a", { class: "item" + (state.selected === n.key ? " active" : ""), href: `#${n.key}` },
        el("div", { class: "row" }, picture(n, 24, "xs"), el("span", {}, n.name),
          el("span", { class: "count" }, `${n.hp} HP`))));
    }
  }
  $("#status").textContent = `${state.npcs.length} placed Digimon in ${new Set(state.npcs.map((n) => n.map)).size} areas`;
}

function section(title, ...body) {
  return el("div", { class: "ctx-section" }, el("h3", {}, title), ...body);
}

function renderContext() {
  const ctx = $("#context");
  const n = state.npcs[state.selected];
  if (!n) {
    ctx.innerHTML = `<div class="empty small">Click a Digimon to see its moves.</div>`;
    return;
  }
  ctx.innerHTML = "";
  ctx.append(el("div", { class: "ctx-section evo-head" },
    picture(n, 48, "lg"),
    el("div", {},
      el("h2", {}, n.name),
      el("div", { class: "chips" },
        el("span", { class: "chip" }, n.map),
        n.count > 1 ? el("span", { class: "chip" }, `${n.count} placed`) : null,
        el("a", { class: "chip", href: `others.html#${n.id}` }, "Drops and maps")))));

  ctx.append(section("Stats", el("div", { class: "kv" },
    STATS.flatMap(([k]) => [el("span", { class: "k" }, { hp: "HP", mp: "MP", off: "Offense", def: "Defense",
      speed: "Speed", brains: "Brains", bits: "Bits" }[k]), el("span", { class: "mono" }, n[k].toLocaleString())]))));

  ctx.append(section("Moves", n.moves.length
    ? n.moves.map((p) => {
      const m = state.moves[p.move];
      return el("div", { class: "npc-move" },
        el("div", { class: "npc-move-head" }, el("b", {}, m.name),
          el("span", { class: "chance", title: "Chance the AI picks this move" }, `${p.chance}%`)),
        el("div", { class: "chips" },
          m.special ? el("span", { class: "chip" }, m.special) : null,
          el("span", { class: "chip mono" }, `Power ${m.power}`),
          el("span", { class: "chip mono" }, `MP ${m.mp}`),
          m.range ? el("span", { class: "chip" }, m.range) : null,
          el("span", { class: "chip mono" }, `Hit ${m.accuracy}%`),
          m.status ? el("span", { class: "chip" }, `${m.status} ${m.statusChance}%`) : null));
    })
    : el("div", { class: "hint" }, "No moves. It doesn't fight here.")));

  const elsewhere = state.npcs.filter((o) => o.name === n.name && o !== n).sort((a, b) => a.mapId - b.mapId);
  if (elsewhere.length) {
    ctx.append(section(`Other ${n.name}`, el("ul", { class: "plain" }, elsewhere.map((o) =>
      el("li", {}, el("a", { href: `#${o.key}` }, o.map), ` · ${o.hp.toLocaleString()} HP, ${o.off} Off`)))));
  }

  ctx.append(section("Note", el("div", { class: "hint" },
    "These are the stats in the map file. A story battle's script could still change them when the fight starts.")));
}

function select(key) {
  state.selected = key;
  if (key !== null && location.hash !== `#${key}`) history.replaceState(null, "", `#${key}`);
  render();
  renderContext();
}

async function init() {
  $("#status").textContent = "Loading…";
  await load();
  $("#search").addEventListener("input", (e) => { state.query = e.target.value; render(); });
  $("#main").addEventListener("click", () => select(null));
  const fromHash = () => {
    const key = Number(location.hash.slice(1));
    return location.hash && state.npcs[key] ? key : null;
  };
  window.addEventListener("hashchange", () => { if (fromHash() !== null) select(fromHash()); });
  if (fromHash() !== null) select(fromHash());
  else render();
}

init();
