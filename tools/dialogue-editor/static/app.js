"use strict";

// ---------------------------------------------------------------------------------------------------------------------
// state

const state = {
  index: [],          // every script: {name, areas, files, count, edited, preview}
  script: null,       // the open script, as sent by the server
  edits: new Map(),   // pos -> lines, unsaved changes of the open script
  errors: new Map(),  // pos -> error message
  selected: null,     // pos of the selected entry
  query: "",
  results: null,      // search results
};

const LONG_LINE = 30; // the longest lines in the original game are about 30 characters
const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined) node.append(c);
  return node;
};
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json();
}

// ---------------------------------------------------------------------------------------------------------------------
// text helpers

const sameLines = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
const linesOf = (entry) => state.edits.get(entry.pos) ?? entry.lines;
const isEdited = (entry) => !sameLines(linesOf(entry), entry.original);

/** Rough number of visible characters, names count as 8 and numbers as 3. */
function visibleLength(line) {
  return line
    .replace(/\{(color:\d+|raw:[0-9a-f]+|rest:[0-9a-f]+|music:\d+|empty)\}/g, "")
    .replace(/\{(tamer|partner|digimon:\d+|item:\d+|move:\d+|cup:\d+)\}/g, "x".repeat(8))
    .replace(/\{[a-z]+(:\d+)?\}/g, "xxx").length;
}

const PLACEHOLDER = {
  tamer: "Tamer", partner: "Partner", digimon: "‹Digimon›", item: "‹Item›", move: "‹Move›", cup: "‹Cup›",
  money: "100", merit: "50", shopvalue: "100", pstat: "0", wins: "3", losses: "1", cupswon: "2", music: "♪",
  triangle: "△", circle: "○", square: "□", cross: "×", empty: "",
};

/** HTML of the lines as the game would show them (approximately). */
function renderGameText(lines) {
  let color = 1;
  let hidden = false;
  return lines.map((line) => {
    let html = "";
    hidden = false;
    for (const part of line.split(/(\{[^}]*\})/)) {
      if (!part) continue;
      const m = part.match(/^\{([a-z]+)(?::([0-9a-f]+))?\}$/);
      if (!m) {
        html += `<span class="c${color}${hidden ? " hidden" : ""}">${esc(part)}</span>`;
        continue;
      }
      const [, name, arg] = m;
      if (name === "color") color = Number(arg);
      else if (name === "raw" && arg === "0000") hidden = true;
      else if (name === "raw" || name === "rest") continue;
      else if (name in PLACEHOLDER) {
        html += `<span class="tag c${color}${hidden ? " hidden" : ""}">${esc(PLACEHOLDER[name])}</span>`;
      }
    }
    return html;
  }).join("\n");
}

/** The lines as plain text: colours dropped, names replaced by placeholders. */
function plainText(lines) {
  const div = document.createElement("div");
  div.innerHTML = renderGameText(lines);
  return div.textContent.replace(/\n/g, " ");
}

function highlight(text, query) {
  if (!query) return esc(text);
  const i = text.toLowerCase().indexOf(query.toLowerCase());
  if (i < 0) return esc(text);
  return esc(text.slice(0, i)) + "<mark>" + esc(text.slice(i, i + query.length)) + "</mark>" +
    esc(text.slice(i + query.length));
}

// ---------------------------------------------------------------------------------------------------------------------
// status bar and saving

function unsavedCount() {
  if (!state.script) return 0;
  let n = 0;
  for (const entry of state.script.entries) {
    if (state.edits.has(entry.pos) && !sameLines(state.edits.get(entry.pos), entry.lines)) n++;
  }
  return n;
}

function setStatus(html) {
  $("#status").innerHTML = html;
}

function refreshStatus() {
  const n = unsavedCount();
  $("#save").disabled = n === 0;
  if (state.errors.size) setStatus(`<span class="error">${state.errors.size} line(s) can't be encoded</span>`);
  else if (n) setStatus(`<span class="dirty">${n} unsaved change${n > 1 ? "s" : ""}</span>`);
  else if (state.script) setStatus(`dialogue/${state.script.name}.txt`);
}

async function save() {
  if (!state.script || unsavedCount() === 0) return true;
  if (state.errors.size) {
    setStatus(`<span class="error">Fix the marked lines before saving</span>`);
    return false;
  }
  const changes = {};
  for (const [pos, lines] of state.edits) changes[pos] = lines;
  const res = await api(`/api/script/${state.script.name}`, { changes });
  if (!res.ok) {
    for (const [pos, msg] of Object.entries(res.errors || {})) {
      if (pos) state.errors.set(pos, msg);
    }
    renderErrors();
    setStatus(`<span class="error">Not saved: ${esc(Object.values(res.errors || {}).join("; "))}</span>`);
    return false;
  }
  for (const entry of state.script.entries) {
    if (state.edits.has(entry.pos)) entry.lines = state.edits.get(entry.pos);
  }
  state.edits.clear();
  state.script.size = res.size;
  const item = state.index.find((s) => s.name === state.script.name);
  if (item) item.edited = state.script.entries.filter(isEdited).length;
  renderMeter();
  renderList();
  refreshStatus();
  const count = $("#edited-count");
  if (count) count.textContent = `${state.script.entries.length} text boxes · ${item?.edited || 0} edited`;
  setStatus(`<span class="saved">Saved dialogue/${state.script.name}.txt</span> · run <code>bash rebuild.sh</code> to build the disc`);
  return true;
}

// ---------------------------------------------------------------------------------------------------------------------
// left: list of scripts

function renderList() {
  const list = $("#list");
  list.innerHTML = "";
  const q = state.query.trim().toLowerCase();
  const editedOnly = $("#editedOnly").checked;

  let scripts = state.index;
  if (editedOnly) scripts = scripts.filter((s) => s.edited > 0);
  if (q) {
    scripts = scripts.filter((s) =>
      s.name.includes(q) || s.areas.some((a) => a.toLowerCase().includes(q)) ||
      s.files.some((f) => f.toLowerCase().includes(q)));
  }

  // group by the first area name
  const groups = new Map();
  for (const s of scripts) {
    const key = s.areas[0] || "Not tied to a map";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(s);
  }
  const keys = [...groups.keys()].sort((a, b) => {
    const rank = (k) => (k === "Shared by all maps" ? 0 : k === "Not tied to a map" ? 2 : 1);
    return rank(a) - rank(b) || a.localeCompare(b);
  });

  if (q && keys.length) list.append(el("div", { class: "group-title" }, `Maps matching “${state.query}”`));
  for (const key of keys) {
    if (!q) list.append(el("div", { class: "group-title" }, key));
    for (const s of groups.get(key)) {
      const item = el("a", {
        class: "item" + (state.script?.name === s.name ? " active" : ""),
        href: `#/${s.name}`,
      });
      item.innerHTML = `
        <div class="row">
          <span class="name">${s.name}</span>
          <span class="files">${esc(s.files.slice(0, 3).join(" ") + (s.files.length > 3 ? " …" : ""))}</span>
          <span class="count">${s.edited ? `<span class="edited">${s.edited} edited · </span>` : ""}${s.count}</span>
        </div>
        ${q ? `<div class="preview">${esc(s.areas.join(", "))}</div>` : `<div class="preview">${esc(s.preview)}</div>`}`;
      list.append(item);
    }
  }

  if (state.results) {
    list.append(el("div", { class: "group-title" },
      state.results.length ? `Lines containing “${state.query}” (${state.results.length}${state.results.length >= 300 ? "+" : ""})`
        : `No lines contain “${state.query}”`));
    for (const r of state.results) {
      const area = state.index.find((s) => s.name === r.name)?.areas[0] || "";
      const line = r.lines.find((l) => l.toLowerCase().includes(q)) || r.lines.join(" ");
      const item = el("a", { class: "item result", href: `#/${r.name}/${r.pos}` });
      item.innerHTML = `
        <div class="row"><span class="name">${r.name}</span><span class="files">${esc(area)}</span></div>
        <div class="line">${highlight(line, state.query)}</div>`;
      list.append(item);
    }
  }
  if (!list.children.length) list.append(el("div", { class: "empty small" }, "Nothing here."));
}

let searchTimer;
function onSearch() {
  state.query = $("#search").value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(async () => {
    const q = state.query.trim();
    state.results = q.length >= 2 ? await api(`/api/search?q=${encodeURIComponent(q)}`) : null;
    renderList();
  }, 200);
  renderList();
}

// ---------------------------------------------------------------------------------------------------------------------
// middle: the open script

/** Groups entries into scenes by the first section that reaches them, in file order. */
function scenes(script) {
  const out = new Map();
  for (const entry of script.entries) {
    const key = entry.sections.length ? String(entry.sections[0]) : "none";
    if (!out.has(key)) out.set(key, []);
    out.get(key).push(entry);
  }
  return out;
}

function sceneLabel(script, key) {
  if (key === "none") return "Not reached by any scene (probably unused)";
  return script.sections[key] || `Section ${key}`;
}

function speakerOf(entry) {
  if (entry.kind === "choice") return "Choice";
  return entry.speakers.join(" / ") || "Unknown speaker";
}

function renderMeter() {
  const meter = $(".meter");
  if (!meter || !state.script) return;
  const { size, limit } = state.script;
  const pct = Math.min(100, (100 * size) / limit);
  meter.className = "meter" + (size > limit ? " over" : pct > 90 ? " warn" : "");
  meter.title = `The script is ${size} of at most ${limit} bytes. It updates when you save.`;
  meter.innerHTML = `<span>Size</span><div class="bar"><div class="fill" style="width:${pct}%"></div></div>
    <span>${size.toLocaleString()} / ${limit.toLocaleString()} bytes</span>`;
}

function renderScript() {
  const script = state.script;
  const editor = $("#editor");
  editor.innerHTML = "";
  const item = state.index.find((s) => s.name === script.name);
  const groups = scenes(script);

  const mapNames = [...new Set(script.maps.map((m) => m.name || m.file))];
  const head = el("div", { class: "script-head" },
    el("h1", {}, script.name === "maphead" ? "Shared dialogue" : (mapNames.join(" · ") || script.name)),
    el("div", { class: "sub" },
      `dialogue/${script.name}.txt · ${script.title}` +
      (script.maps.length ? ` · map files ${[...new Set(script.maps.map((m) => m.file))].join(", ")}` : "")),
    el("div", { class: "tools" },
      el("div", { class: "meter" }),
      el("span", { class: "sub", id: "edited-count" }, `${script.entries.length} text boxes · ${item?.edited || 0} edited`),
      el("label", { class: "jump" },
        el("select", {
          onchange: (e) => {
            $(`#scene-${CSS.escape(e.target.value)}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
          },
        },
          el("option", { value: "" }, `Jump to scene (${groups.size})…`),
          [...groups.keys()].map((k) => el("option", { value: k }, `${sceneLabel(script, k)} (${groups.get(k).length})`))))));
  editor.append(head);

  for (const [key, entries] of groups) {
    const scene = el("section", { class: "scene", id: `scene-${key}` },
      el("div", { class: "scene-title" }, sceneLabel(script, key),
        key !== "none" ? el("span", { class: "id" }, `section ${key}`) : null));
    for (const entry of entries) scene.append(renderEntry(entry));
    editor.append(scene);
  }
  renderMeter();
}

function renderEntry(entry) {
  const lines = linesOf(entry);
  const textarea = el("textarea", {
    spellcheck: "true",
    rows: Math.max(1, lines.length),
    "aria-label": `Text at ${entry.pos}`,
  });
  textarea.value = lines.join("\n");
  const counts = el("div", { class: "counts" });
  const node = el("div", {
    class: "entry",
    id: `e-${entry.pos}`,
    onclick: () => select(entry.pos, false),
  },
    el("div", { class: "who" }, speakerOf(entry),
      el("span", { class: "kind" }, entry.kind === "choice" ? "question with choices" : "text box"),
      el("span", { class: "pos" }, entry.pos)),
    el("div", { class: "textwrap" }, textarea, counts));

  const update = () => {
    const newLines = textarea.value.split("\n");
    textarea.rows = Math.max(1, newLines.length);
    if (sameLines(newLines, entry.lines)) state.edits.delete(entry.pos);
    else state.edits.set(entry.pos, newLines);
    node.classList.toggle("is-edited", isEdited(entry));
    counts.innerHTML = newLines.map((l) => {
      const n = visibleLength(l);
      return `<div class="${n > LONG_LINE ? "long" : ""}" title="${n > LONG_LINE ? "Longer than any line in the original game, it may not fit the box" : "visible characters"}">${n}</div>`;
    }).join("");
    check(entry, newLines);
    refreshStatus();
    if (state.selected === entry.pos) {
      renderPreview();
      const current = document.querySelector(".convo a.current .text");
      if (current) current.textContent = plainText(newLines);
    }
  };
  textarea.addEventListener("input", update);
  textarea.addEventListener("focus", () => select(entry.pos, false));
  update();
  return node;
}

const checkTimers = new Map();
function check(entry, lines) {
  clearTimeout(checkTimers.get(entry.pos));
  if (sameLines(lines, entry.lines) || sameLines(lines, entry.original)) {
    state.errors.delete(entry.pos);
    renderErrors();
    return;
  }
  checkTimers.set(entry.pos, setTimeout(async () => {
    const res = await api("/api/check", { lines });
    if (res.error) state.errors.set(entry.pos, res.error);
    else state.errors.delete(entry.pos);
    renderErrors();
    refreshStatus();
  }, 250));
}

function renderErrors() {
  for (const node of document.querySelectorAll(".entry")) {
    const pos = node.id.slice(2);
    const msg = state.errors.get(pos);
    node.classList.toggle("has-error", !!msg);
    let err = node.querySelector(".err");
    if (msg && !err) node.append(err = el("div", { class: "err" }));
    if (err) msg ? (err.textContent = msg) : err.remove();
  }
}

// ---------------------------------------------------------------------------------------------------------------------
// right: context of the selected entry

function select(pos, scroll = true) {
  if (state.selected === pos && !scroll) return;
  document.querySelector(".entry.selected")?.classList.remove("selected");
  state.selected = pos;
  const node = document.getElementById(`e-${pos}`);
  if (!node) return;
  node.classList.add("selected");
  if (scroll) {
    node.scrollIntoView({ block: "center" });
    node.querySelector("textarea").focus({ preventScroll: true });
  }
  history.replaceState(null, "", `#/${state.script.name}/${pos}`);
  renderContext();
}

/** Line of the [header] of an entry in its dialogue file, as last saved. */
function fileLine(entry) {
  let line = 4;
  for (const e of state.script.entries) {
    line += 2;
    if (e === entry) return line;
    line += e.lines.length;
  }
  return 0;
}

function renderPreview() {
  const entry = state.script.entries.find((e) => e.pos === state.selected);
  const box = $("#preview");
  if (!entry || !box) return;
  const speaker = entry.kind === "textbox" && entry.speakers.length ? entry.speakers[0] : "";
  box.innerHTML = (speaker ? `<span class="speaker">${esc(speaker)}</span>` : "") + renderGameText(linesOf(entry));
}

function insertTag(tag) {
  const node = document.getElementById(`e-${state.selected}`);
  const ta = node?.querySelector("textarea");
  if (!ta) return;
  const { selectionStart: a, selectionEnd: b, value } = ta;
  ta.value = value.slice(0, a) + tag + value.slice(b);
  ta.focus();
  ta.selectionStart = ta.selectionEnd = a + tag.length;
  ta.dispatchEvent(new Event("input"));
}

function revert(entry) {
  const node = document.getElementById(`e-${entry.pos}`);
  const ta = node.querySelector("textarea");
  ta.value = entry.original.join("\n");
  ta.dispatchEvent(new Event("input"));
  renderContext();
}

function renderContext() {
  const ctx = $("#context");
  const script = state.script;
  const entry = script?.entries.find((e) => e.pos === state.selected);
  if (!entry) {
    ctx.innerHTML = `<div class="empty small">Click a line to see where it appears in the game.</div>`;
    return;
  }
  ctx.innerHTML = "";

  // preview
  ctx.append(el("div", { class: "ctx-section" },
    el("h3", {}, "In-game preview"),
    el("div", { class: "gamebox", id: "preview" }),
    el("div", { class: "hint" }, "Names and numbers are placeholders. Colours are approximate.")));
  renderPreview();

  // where
  const scenesHere = [...new Set(entry.sections.map((s) => sceneLabel(script, String(s))))];
  const where = el("div", { class: "kv" },
    el("span", { class: "k" }, "Map"),
    el("span", {}, script.name === "maphead"
      ? "Any map (shared)"
      : script.maps.length
        ? el("div", { class: "chips" }, script.maps.map((m) =>
          el("span", { class: "chip", title: `map ${m.id}` }, `${m.name || "?"} · ${m.file}`)))
        : "Unknown"),
    el("span", { class: "k" }, "Scene"),
    el("span", {}, scenesHere.length ? scenesHere.join(", ") : "Not reached (probably unused)"),
    el("span", { class: "k" }, "Speaker"),
    el("span", {}, entry.kind === "textbox" && !entry.speakers.length
      ? "Not set by this scene, usually whoever you are talking to" : speakerOf(entry)),
    el("span", { class: "k" }, "File"),
    el("span", { class: "mono" }, `dialogue/${script.name}.txt:${fileLine(entry)}`));
  const whereSection = el("div", { class: "ctx-section" }, el("h3", {}, "Where it appears"), where);
  if (script.calledFrom.length) {
    whereSection.append(el("div", { class: "hint" }, "Scenes in these scripts jump into this one:"),
      el("div", { class: "chips" }, [...new Set(script.calledFrom.map((c) => c.script))].map((name) =>
        el("a", { class: "chip", href: `#/${name}` }, name))));
  }
  ctx.append(whereSection);

  // conversation around it
  const key = entry.sections.length ? String(entry.sections[0]) : "none";
  const sceneEntries = scenes(script).get(key) || [];
  const i = sceneEntries.indexOf(entry);
  const around = sceneEntries.slice(Math.max(0, i - 4), i + 5);
  ctx.append(el("div", { class: "ctx-section" },
    el("h3", {}, `Same scene (${i + 1} of ${sceneEntries.length})`),
    el("div", { class: "convo" }, around.map((e) => {
      const a = el("a", { class: e === entry ? "current" : "", onclick: () => select(e.pos) });
      a.innerHTML = `<span class="who">${esc(speakerOf(e))}</span><span class="text">${esc(plainText(linesOf(e)))}</span>`;
      return a;
    })),
    el("div", { class: "hint" }, "Lines are in script order. Branches (choices, conditions) may skip some.")));

  // tags
  const tags = ["{tamer}", "{partner}", "{color:6}", "{color:7}", "{color:10}", "{color:1}", "{empty}",
    "{money}", "{triangle}", "{circle}", "{square}", "{cross}"];
  ctx.append(el("div", { class: "ctx-section" },
    el("h3", {}, "Insert"),
    el("div", { class: "tags" }, tags.map((t) => el("button", { class: "small", onclick: () => insertTag(t) }, t))),
    el("div", { class: "hint" },
      "{color:6} player colour, {color:7} speaker, {color:10} partner, {color:1} back to normal. " +
      "Only plain ASCII characters work.")));

  // original
  const edited = isEdited(entry);
  ctx.append(el("div", { class: "ctx-section" },
    el("h3", {}, edited ? "Original text (you changed this)" : "Original text"),
    el("div", { class: "original" }, entry.original.join("\n")),
    edited ? el("button", { class: "small", style: "margin-top:8px", onclick: () => revert(entry) }, "Revert to original") : null));
}

// ---------------------------------------------------------------------------------------------------------------------
// routing

async function route() {
  const [, name, pos] = location.hash.match(/^#\/([^/]+)(?:\/(0x[0-9a-f]+))?/) || [];
  if (!name) return;
  if (state.script?.name !== name) {
    if (state.script && unsavedCount() > 0 && !(await save())) {
      history.replaceState(null, "", `#/${state.script.name}`);
      return;
    }
    const script = await api(`/api/script/${name}`);
    if (script.error) {
      setStatus(`<span class="error">${esc(script.error)}</span>`);
      return;
    }
    state.script = script;
    state.edits.clear();
    state.errors.clear();
    state.selected = null;
    renderScript();
    renderList();
    refreshStatus();
    $("#editor").scrollTop = 0;
    renderContext();
  }
  if (pos) select(pos);
}

// ---------------------------------------------------------------------------------------------------------------------
// start

async function init() {
  $("#save").addEventListener("click", save);
  $("#search").addEventListener("input", onSearch);
  $("#editedOnly").addEventListener("change", renderList);
  window.addEventListener("hashchange", route);
  window.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "s") {
      e.preventDefault();
      save();
    }
  });
  window.addEventListener("beforeunload", (e) => {
    if (unsavedCount() > 0) e.preventDefault();
  });

  setStatus("Loading…");
  state.index = await api("/api/index");
  renderList();
  refreshStatus();
  if (!location.hash) setStatus(`${state.index.length} scripts · ${state.index.reduce((n, s) => n + s.count, 0)} text boxes`);
  await route();
}

init();
