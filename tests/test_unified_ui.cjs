// The shared web UI is the desktop and Android interface. Keep its merged navigation and native links intact.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const root = path.join(__dirname, "..");
const read = (name) => fs.readFileSync(path.join(root, name), "utf8");

const html = read("web/index.html");
const tabs = [...html.matchAll(/<a href="#[^"]+" data-tab="([^"]+)"/g)].map((m) => m[1]);
assert.deepEqual(tabs, ["ignite", "screen", "rules"]);

const screen = html.match(/<section id="page-screen"[\s\S]*?(?=<section id="page-rules")/)?.[0];
assert.ok(screen, "combined Screen page exists");
assert.match(screen, /id="screen-time-view"/);
assert.match(screen, /id="burn-stats-view"/);
assert.match(screen, /data-screen-view="time"/);
assert.match(screen, /data-screen-view="burns"/);
assert.doesNotMatch(html, /id="page-(?:stats|limits)"/);

const rules = html.match(/<section id="page-rules"[\s\S]*?(?=<section id="page-settings")/)?.[0];
assert.ok(rules, "Rules page exists");
assert.match(rules, /id="nudge-rule"/);
assert.match(rules, /id="lim-list"/);
assert.deepEqual([...html.matchAll(/data-new-rule="([^"]+)"/g)].map((m) => m[1]), ["limit", "nudge", "burn"]);
assert.match(html, /id="nudge-dialog"/);
assert.doesNotMatch(html, /class="set-page" data-page="nudges"/);

const app = read("web/app.js");
assert.match(app, /const TABS = \["ignite", "screen", "rules"\]/);
assert.match(app, /hash === "stats"\) \{ hash = "screen"; sub = "burns"; \}/);
assert.match(app, /hash === "limits"\) hash = "rules"/);
assert.match(app, /hash === "settings" && sub === "nudges"\) \{ hash = "rules"; sub = "nudge"; \}/);

assert.match(read("android/app/src/main/kotlin/ca/heeney/ignition/Widgets.kt"), /override val page = "screen\/burns"/);
assert.match(read("android/app/src/main/kotlin/ca/heeney/ignition/Notifier.kt"), /openApp\(context, "rules\/nudge", 60\)/);
assert.match(read("android/app/src/main/kotlin/ca/heeney/ignition/BlockerService.kt"), /EXTRA_PAGE, "rules"/);
assert.match(read("plasma/goals/contents/ui/main.qml"), /\/#screen\/burns/);
console.log("Unified desktop/Android navigation regression tests passed");
