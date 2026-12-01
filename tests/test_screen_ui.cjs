// Exercise the real device-selector renderer without opening a desktop/browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../web/screen.js"), "utf8");
const renderer = source.match(/^function who\(list, allSeconds\) \{[\s\S]*?^\}/m)?.[0];
assert.ok(renderer, "device selector renderer exists");
const host = { innerHTML: "" };
const context = {
  sc: { device: null },
  $: (selector) => { assert.equal(selector, "#sc-who"); return host; },
  dur: (seconds) => `${seconds}s`,
  esc: (value) => String(value).replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;"),
};
vm.createContext(context);
vm.runInContext(renderer, context);

context.who([
  { id: "phone", name: "Halley", seconds: 600 },
  { id: "mars", name: "Mars", seconds: 0 },
  { id: "regolith", name: "Regolith", seconds: 0 },
], 600);
assert.match(host.innerHTML, /data-dev="mars">Mars <b>0s<\/b>/);
assert.match(host.innerHTML, /data-dev="regolith">Regolith <b>0s<\/b>/);
assert.equal((host.innerHTML.match(/data-dev=/g) || []).length, 4);

context.sc.device = "mars";
context.who([{ id: "mars", name: "Mars", seconds: 0 }], 0);
assert.match(host.innerHTML, /class="on" data-dev="mars"/);
assert.match(host.innerHTML, /data-dev=""/);

context.sc.device = null;
context.who([{ id: "phone", name: "Halley", seconds: 600 }], 600);
assert.equal(host.innerHTML, "");
context.who([], 0);
assert.equal(host.innerHTML, "");
console.log("Screen device-selector regression tests passed");
