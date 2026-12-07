// Run: node tests/model.test.js
const fs = require("fs")
const path = require("path")
const assert = require("assert")

const src = fs.readFileSync(path.join(__dirname, "..", "Model.js"), "utf8").replace(/^\.pragma library\s*/, "")
const M = new Function(src + "\nreturn { parseStage, parseWindow, parseStatus, terminalArgs, shellQuote, stampTime, cpuName, gpuName, modelName, parseLogo, uptimeParts, MAX_CARDS }")()

// Garbage in, safe object out
for (const bad of ["", "nope", "[]", "null"]) {
  const s = M.parseStatus(bad)
  assert.strictEqual(s.ok, false)
  assert.deepStrictEqual(s.cards, [])
}

// Markup-shaped and oversized input is carried as plain, bounded text
const hostile = '<img src="https://example.invalid/t">' + "x".repeat(5000)
const s = M.parseStatus(JSON.stringify({
  name: "xps<b>", moves: { apps: 44, plugins: -3, config: "many", theme: hostile, font: "Mono", bar: "yes" },
  notes: [hostile, "b", "c", "d", "e", "f", "g", "h"],
  facts: { model: "Dell Inc. XPS 14", cpu: "Intel(R) Core(TM) i7-8665U CPU @ 1.90GHz", gpu: ["Intel Corporation Panther Lake [Arc B390]", "<b>"],
           memory_kib: 33554432, disk_total: 1073741824000, disk_free: 536870912000, uptime_s: 197473, threads: 16, packages: 1078,
           display: "2880x1800 @ 120 Hz", address: "192.168.4.43", battery: { percent: 58, health: 97 },
           palette: ["#ff0000", "red", "#00ff00"], colors: { accent: "#ffc21a", background: "javascript:1", foreground: "#e6e4f7" } },
  machines: [
    { name: "framework", relation: "sent", when: "2026-12-07T10:00:00Z", facts: { model: hostile, address: "<img>", display: "<b>", threads: "16" } },
    { name: "desk", relation: "received", when: "never", facts: "nope" },
    { name: "xpsb", relation: "owned", facts: {} },
    { name: "bad name; rm", relation: "sent", facts: {} }, null
  ],
  undo: { from: "desk<script>", when: "20261206-204505" }
}))
assert.strictEqual(s.ok, true)
assert.strictEqual(s.name, "xpsb", "names cannot carry markup")
assert.deepStrictEqual([s.moves.apps, s.moves.plugins, s.moves.config, s.moves.themes, s.moves.bar], [44, 0, 0, 0, false])
assert.ok(s.moves.theme.length <= 60 && s.moves.theme.startsWith("<img"), "kept as text for a PlainText sink")
assert.strictEqual(s.notes.length, 6)
assert.ok(s.notes[0].length <= 200)
assert.deepStrictEqual(s.cards.map(c => [c.name, c.relation]), [["xpsb", "self"], ["framework", "sent"], ["desk", "received"]])
const me = s.cards[0]
assert.deepStrictEqual([me.model, me.cpu, me.gpu], ["Dell XPS 14", "Intel Core i7-8665U", "Intel Arc B390 + <b>"])
assert.deepStrictEqual([me.memoryGib, me.diskFreeGib, me.threads, me.packages, me.display, me.address], [32, 500, 16, 1078, "2880x1800 @ 120 Hz", "192.168.4.43"])
assert.deepStrictEqual([me.accent, me.background, me.palette], ["#ffc21a", "", ["#ff0000", "#00ff00"]], "only #rrggbb is a color")
const fw = s.cards[1]
assert.ok(fw.model.length <= 60)
assert.deepStrictEqual([fw.address, fw.display, fw.threads, fw.when], ["", "", -1, "2026-12-07T10:00:00Z"])
assert.strictEqual(s.cards[2].when, "")
assert.deepStrictEqual(s.undo, { from: "deskscript", when: "2026-12-06T20:45:05" })
assert.strictEqual(M.parseStatus(JSON.stringify({ name: "a", undo: null })).undo, null)
const lots = { name: "me", machines: [] }
for (let i = 0; i < 100; i++) lots.machines.push({ name: "m" + i, relation: "sent", facts: {} })
assert.strictEqual(M.parseStatus(JSON.stringify(lots)).cards.length, M.MAX_CARDS)

// The bar icon's stage and the window the comet starts from
assert.deepStrictEqual(["", "junk", "{}", '{"welcomed":true}', '{"welcomed":true,"done":true}', '{"done":"yes"}'].map(M.parseStage),
  ["new", "new", "new", "ready", "done", "new"])
assert.deepStrictEqual(M.parseWindow('{"at":[12,38],"size":[701,850]}'), { x: 12, y: 38, w: 701, h: 850 })
for (const bad of ["{}", '{"at":["a",1],"size":[1,1]}', '{"at":[1,1],"size":[0,5]}', '{"at":[1e9,1],"size":[5,5]}']) assert.strictEqual(M.parseWindow(bad), null)

// Only fixed sub-commands ever reach the terminal
assert.deepStrictEqual(["send", "receive", "undo"].map(a => M.terminalArgs(a)), ["send", "receive", "undo"])
for (const bad of ["send; rm -rf ~", "status", "", undefined, "constructor", "__proto__"]) assert.strictEqual(M.terminalArgs(bad), "", String(bad))
assert.strictEqual(M.shellQuote("a'b c"), "'a'\\''b c'")
assert.strictEqual(M.stampTime("<b>"), "")

// Hardware names are shortened to what a person would say
assert.strictEqual(M.cpuName("AMD Ryzen 7 5700X 8-Core Processor"), "AMD Ryzen 7 5700X")
assert.strictEqual(M.gpuName("Advanced Micro Devices, Inc. [AMD/ATI] Navi 44 [Radeon RX 9050 / 9060 XT]"), "AMD Radeon RX 9050 / 9060 XT")
assert.strictEqual(M.gpuName("NVIDIA Corporation AD104 [GeForce RTX 4070]"), "NVIDIA GeForce RTX 4070")
assert.strictEqual(M.modelName("ASUS System Product Name"), "ASUS")
assert.deepStrictEqual(M.parseLogo("██  █\n  ██\n\n"), { cols: 5, rows: 2, runs: [{ x: 0, y: 0, w: 2 }, { x: 4, y: 0, w: 1 }, { x: 2, y: 1, w: 2 }] })
const big = M.parseLogo(("█".repeat(500) + "\n").repeat(500))
assert.ok(big.rows <= 64 && big.cols <= 128)
assert.deepStrictEqual(M.uptimeParts(197473), { days: 2, hours: 6, minutes: 51 })

console.log("model tests passed")
