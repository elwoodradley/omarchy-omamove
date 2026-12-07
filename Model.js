.pragma library

// Pure helpers, kept free of QML so tests/model.test.js can run them in node.
// Everything here treats the CLI's JSON as untrusted: it carries names and
// details that came from files and from other computers.

var ACTIONS = { send: "send", receive: "receive", undo: "undo" }
var NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
var COLOR_RE = /^#[0-9a-fA-F]{6}$/
var MAX_CARDS = 12

function clip(text, max) {
  var s = String(text === undefined || text === null ? "" : text)
  s = s.replace(/[\u0000-\u001f\u007f]/g, " ")
  return s.length > max ? s.substring(0, max - 1) + "…" : s
}

// Machine names reach Omarchy-owned tooltips whose text format this plugin
// cannot set, so they are reduced to the characters a name may contain.
function machineName(value, max) {
  return clip(String(value === undefined || value === null ? "" : value).replace(/[^A-Za-z0-9._-]/g, ""), max)
}

function count(value) {
  var n = Math.floor(Number(value))
  return n >= 0 && n <= 1000000 ? n : 0
}

function parseJson(text) {
  try {
    var v = JSON.parse(String(text || ""))
    return v && typeof v === "object" && !Array.isArray(v) ? v : null
  } catch (e) {
    return null
  }
}

function isoTime(value) {
  var s = String(value || "")
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/.test(s)) return ""
  return Number(s.substring(0, 4)) >= 2000 ? s : ""   // Tailscale reports year 1 for "never"
}

function num(value, max) {
  var n = Number(value)
  return typeof value === "number" && isFinite(n) && n >= 0 && n <= max ? n : -1
}

function color(value) {
  return COLOR_RE.test(String(value || "")) ? String(value) : ""
}

// state.json -> "new" | "ready" | "done". A missing or broken file is a new computer.
function parseStage(text) {
  var s = parseJson(text)
  if (!s) return "new"
  return s.done === true ? "done" : s.welcomed === true ? "ready" : "new"
}

// `hyprctl activewindow -j` -> {x, y, w, h} in screen points, or null.
function parseWindow(text) {
  var w = parseJson(text)
  if (!w || !Array.isArray(w.at) || !Array.isArray(w.size)) return null
  var v = [w.at[0], w.at[1], w.size[0], w.size[1]]
  for (var i = 0; i < 4; i++) if (typeof v[i] !== "number" || !isFinite(v[i]) || Math.abs(v[i]) > 100000) return null
  return v[2] > 0 && v[3] > 0 ? { x: v[0], y: v[1], w: v[2], h: v[3] } : null
}

function emptyStatus() {
  return { ok: false, name: "", moves: { apps: 0, plugins: 0, config: 0, themes: 0, extensions: 0, theme: "", font: "", bar: false }, notes: [], cards: [], undo: null }
}

// One computer's spec sheet from the facts it reported.
function card(name, relation, when, facts) {
  var f = facts && typeof facts === "object" ? facts : {}
  var c = f.colors && typeof f.colors === "object" ? f.colors : {}
  var b = f.battery && typeof f.battery === "object" ? f.battery : {}
  return {
    name: name, relation: relation, when: isoTime(when),
    model: modelName(f.model), cpu: cpuName(f.cpu),
    gpu: Array.isArray(f.gpu) ? f.gpu.slice(0, 4).map(gpuName).filter(function(g) { return g !== "" }).join(" + ") : "",
    threads: num(f.threads, 4096), packages: num(f.packages, 1e6),
    display: /^\d{3,5}x\d{3,5} @ \d{1,4} Hz$/.test(String(f.display || "")) ? String(f.display) : "",
    palette: (Array.isArray(f.palette) ? f.palette.slice(0, 8) : []).map(color).filter(function(x) { return x !== "" }),
    memoryGib: num(f.memory_kib, 1e12) >= 0 ? f.memory_kib / 1048576 : -1,
    diskTotalGib: num(f.disk_total, 1e18) >= 0 ? f.disk_total / 1073741824 : -1,
    diskFreeGib: num(f.disk_free, 1e18) >= 0 ? f.disk_free / 1073741824 : -1,
    omarchy: clip(f.omarchy, 32), kernel: clip(f.kernel, 64), theme: clip(f.theme, 64),
    uptime: num(f.uptime_s, 1e10), battery: num(b.percent, 100), batteryHealth: num(b.health, 100),
    address: /^[0-9.]{7,15}$/.test(String(f.address || "")) ? String(f.address) : "",
    accent: color(c.accent), background: color(c.background), foreground: color(c.foreground)
  }
}

// "20261206-204505" (a backup folder's name) -> ISO time, or "".
function stampTime(value) {
  var m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})$/.exec(String(value || ""))
  return m ? m[1] + "-" + m[2] + "-" + m[3] + "T" + m[4] + ":" + m[5] + ":" + m[6] : ""
}

// `omamove status --json` -> a bounded, fully typed object.
function parseStatus(text) {
  var out = emptyStatus()
  var raw = parseJson(text)
  if (!raw) return out
  out.ok = true
  out.name = machineName(raw.name, 64)
  var m = raw.moves && typeof raw.moves === "object" ? raw.moves : {}
  out.moves = { apps: count(m.apps), plugins: count(m.plugins), config: count(m.config), themes: count(m.themes), extensions: count(m.extensions),
                theme: clip(m.theme, 60), font: clip(m.font, 60), bar: m.bar === true }
  if (Array.isArray(raw.notes))
    for (var i = 0; i < raw.notes.length && out.notes.length < 6; i++) out.notes.push(clip(raw.notes[i], 200))
  if (out.name !== "") out.cards.push(card(out.name, "self", "", raw.facts))
  var list = Array.isArray(raw.machines) ? raw.machines : []
  for (var j = 0; j < list.length && out.cards.length < MAX_CARDS; j++) {
    var x = list[j]
    if (!x || typeof x !== "object" || !NAME_RE.test(String(x.name || "")) || x.name === out.name) continue
    if (x.relation !== "sent" && x.relation !== "received") continue
    out.cards.push(card(String(x.name), x.relation, x.when, x.facts))
  }
  var u = raw.undo
  if (u && typeof u === "object") out.undo = { from: machineName(u.from, 64), when: stampTime(u.when) }
  return out
}

function dateOf(iso) {
  var d = new Date(iso)
  return iso !== "" && !isNaN(d.getTime()) ? d : null
}

// Only fixed, known sub-commands ever reach the terminal.
function terminalArgs(action) {
  return Object.prototype.hasOwnProperty.call(ACTIONS, action) ? ACTIONS[action] : ""
}

// Hardware names as the kernel and lspci report them are long and full of
// legal decoration; these keep the part a person would say out loud.
function tidy(text, max) {
  return clip(String(text === undefined || text === null ? "" : text).replace(/\s+/g, " ").replace(/^[\s,]+|[\s,]+$/g, ""), max)
}

// "Intel(R) Core(TM) i7-8665U CPU @ 1.90GHz" -> "Intel Core i7-8665U"
function cpuName(raw) {
  return tidy(clip(raw, 200).replace(/\((R|TM|C)\)/gi, "").replace(/\s@\s.*$/, "").replace(/\s+\d+-Core Processor\s*$/i, "")
    .replace(/\s+(CPU|Processor)\b/gi, "").replace(/\s+w(ith|\/)\s+Radeon.*$/i, ""), 60)
}

// "Advanced Micro Devices, Inc. [AMD/ATI] Navi 44 [Radeon RX 9060 XT]" -> "AMD Radeon RX 9060 XT"
function gpuName(raw) {
  var s = clip(raw, 200)
  var vendor = /nvidia/i.test(s) ? "NVIDIA" : /advanced micro devices|\bAMD\b|\bATI\b/i.test(s) ? "AMD" : /\bintel\b/i.test(s) ? "Intel" : ""
  var marketed = s.match(/\[([^\[\]]+)\]\s*$/)
  var name = tidy(marketed ? marketed[1]
    : s.replace(/^(Intel Corporation|NVIDIA Corporation|Advanced Micro Devices, Inc\.(\s*\[AMD\/ATI\])?)/i, ""), 80)
  if (name !== "" && vendor !== "" && name.toLowerCase().indexOf(vendor.toLowerCase()) !== 0) name = vendor + " " + name
  return clip(name, 60)
}

// "Dell Inc. XPS 14 DA14260" -> "Dell XPS 14 DA14260"
function modelName(raw) {
  return tidy(clip(raw, 200).replace(/,?\s*\b(Inc\.?|Corporation|Corp\.?|Co\.,?\s*Ltd\.?|COMPUTER INC\.?)(?=\s|$)/gi, "")
    .replace(/System Product Name|System manufacturer|To Be Filled By O\.E\.M\.|Default string/gi, ""), 60)
}

// The Omarchy mark ships as block-character art. Turn it into runs of filled
// cells so it can be drawn crisply in any color: { cols, rows, runs: [{x, y, w}] }.
function parseLogo(text) {
  var out = { cols: 0, rows: 0, runs: [] }
  var lines = String(text || "").split("\n").slice(0, 64)
  while (lines.length > 0 && lines[lines.length - 1].trim() === "") lines.pop()
  for (var y = 0; y < lines.length; y++) {
    var chars = Array.from(lines[y]).slice(0, 128)
    var start = -1
    for (var x = 0; x <= chars.length; x++) {
      var filled = x < chars.length && chars[x] !== " " && chars[x] !== "\t" && chars[x] !== "\r"
      if (filled && start < 0) start = x
      if (!filled && start >= 0) {
        out.runs.push({ x: start, y: y, w: x - start })
        out.cols = Math.max(out.cols, x)
        start = -1
      }
    }
  }
  out.rows = out.runs.length > 0 ? lines.length : 0
  return out
}

// 197473 -> { days: 2, hours: 6, minutes: 51 }
function uptimeParts(seconds) {
  var s = Math.max(0, Math.floor(seconds))
  return { days: Math.floor(s / 86400), hours: Math.floor((s % 86400) / 3600), minutes: Math.floor((s % 3600) / 60) }
}

function shellQuote(value) {
  return "'" + String(value).replace(/'/g, "'\\''") + "'"
}
