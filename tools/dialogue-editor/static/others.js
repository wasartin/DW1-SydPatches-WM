"use strict";

// The "Other Digimon" page: Digimon in the game that you can't raise. Data from /api/digimon (the editor server,
// tools/scripts/dw1digimon.py) or digimon.json next to the page in the static copy made by `make pages`.

const LEVELS = ["Fresh", "In-Training", "Rookie", "Champion", "Ultimate", "No level"];  // no level: Cherrymon, Jijimon...
const state = { data: [], byId: new Map(), selected: null, query: "", showTree: false };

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
const typeClass = (d) => `t-${(d.type || "").toLowerCase()}`;

/** Pixel sprite rendered from the Digimon's model (tools/scripts/dw1sprites.py). */
function picture(d, size, cls) {
  if (!d.sprite) return el("span", { class: `pic ${cls} none ${typeClass(d)}` }, d.name.slice(0, 2));
  return el("img", { class: `pic ${cls}`, src: `sprites/${d.id}-${size}.png`, alt: "", loading: "lazy",
    draggable: "false" });
}

async function load() {
  let res = null;
  if (!("static" in document.body.dataset)) res = await fetch("/api/digimon").catch(() => null);
  if (!res?.ok) res = await fetch("digimon.json", { cache: "no-cache" });
  state.data = (await res.json()).digimon;
  state.byId = new Map(state.data.map((d) => [d.id, d]));
}

function visible() {
  const q = state.query.trim().toLowerCase();
  return state.data.filter((d) => (state.showTree || !d.inTree) && (!q ||
    d.name.toLowerCase().includes(q) || d.maps.some((m) => m.toLowerCase().includes(q)) ||
    d.drops.some((x) => x.item.toLowerCase().includes(q))));
}

function render() {
  const shown = visible();
  const gallery = $("#gallery");
  const list = $("#list");
  gallery.innerHTML = "";
  list.innerHTML = "";
  for (const level of LEVELS) {
    const group = shown.filter((d) => d.level === level);
    if (!group.length) continue;
    gallery.append(el("div", { class: "evo-col-title gal-title" }, `${level} (${group.length})`),
      el("div", { class: "gallery" }, group.map((d) => el("button", {
        class: `gal-card ${typeClass(d)}` + (state.selected === d.id ? " selected" : "") + (d.inTree ? " raisable" : ""),
        title: `${d.name} · ${d.level} · ${d.type}`,
        onclick: (e) => { e.stopPropagation(); select(d.id); },
      }, picture(d, 48, "gal"), el("span", { class: "nm" }, d.name)))));
    list.append(el("div", { class: "group-title" }, level));
    for (const d of group) {
      list.append(el("a", { class: "item" + (state.selected === d.id ? " active" : ""), href: `#${d.id}` },
        el("div", { class: "row" }, picture(d, 24, "xs"), el("span", {}, d.name),
          el("span", { class: "count" }, d.type === "Undefined" ? "" : d.type))));
    }
  }
  if (!shown.length) gallery.append(el("div", { class: "empty small" }, "Nothing matches."));
  $("#status").textContent = `${state.data.filter((d) => !d.inTree).length} Digimon you can't raise`;
}

function section(title, ...body) {
  return el("div", { class: "ctx-section" }, el("h3", {}, title), ...body);
}

function renderContext() {
  const ctx = $("#context");
  const d = state.byId.get(state.selected);
  if (!d) {
    ctx.innerHTML = `<div class="empty small">Click a Digimon to see where it is and what it drops.</div>`;
    return;
  }
  ctx.innerHTML = "";
  ctx.append(el("div", { class: "ctx-section evo-head" },
    picture(d, 48, "lg"),
    el("div", {},
      el("h2", {}, d.name),
      el("div", { class: "chips" },
        el("span", { class: "chip", title: d.level === "No level" ? "The game data gives it no level" : null }, d.level),
        d.type !== "Undefined" ? el("span", { class: `chip ${typeClass(d)}` }, d.type) : null,
        el("span", { class: "chip mono" }, `#${d.ids.join(", #")}`)))));

  ctx.append(section("Raising",
    d.inTree
      ? el("div", {}, "You can raise it. ", el("a", { href: `evolution.html#${d.id}` }, "See how to get it."))
      : el("div", { class: "hint" }, "You can't raise it: no Digimon evolves into it and there is no item for it.")));

  ctx.append(section("Specialties", d.specialties.length
    ? el("div", { class: "chips" }, d.specialties.map((s) => el("span", { class: "chip" }, s)))
    : el("div", { class: "hint" }, "None.")));

  ctx.append(section("Found on", d.maps.length
    ? el("ul", { class: "plain" }, d.maps.map((m) => el("li", {}, m)))
    : el("div", { class: "hint" }, "Not placed on any map. It may only appear in battles or story scenes."),
    el("div", { class: "hint" }, "Maps the Digimon is placed on in the map files.")));

  ctx.append(section("Drops", d.drops.length
    ? el("ul", { class: "plain" }, d.drops.map((x) => el("li", {}, `${x.item} (${x.chance}%)`)))
    : el("div", { class: "hint" }, "Nothing.")));
}

function select(id) {
  state.selected = id;
  if (id !== null && location.hash !== `#${id}`) history.replaceState(null, "", `#${id}`);
  render();
  renderContext();
}

async function init() {
  $("#status").textContent = "Loading…";
  await load();
  $("#search").addEventListener("input", (e) => { state.query = e.target.value; render(); });
  $("#showTree").addEventListener("change", (e) => { state.showTree = e.target.checked; render(); });
  $("#main").addEventListener("click", () => select(null));
  window.addEventListener("hashchange", () => {
    const id = Number(location.hash.slice(1));
    if (state.byId.has(id)) select(id);
  });
  const id = Number(location.hash.slice(1));
  if (location.hash && state.byId.has(id)) {
    if (state.byId.get(id).inTree) { state.showTree = true; $("#showTree").checked = true; }
    select(id);
  } else render();
}

init();
