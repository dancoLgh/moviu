const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../../site/theme.js"), "utf8");
const query = "(prefers-color-scheme: dark)";

// The theme must work before the body, its controls and the deferred scripts exist.
function boot(dark, stored) {
  const palette = { media: query };
  const meta = {};
  const events = {};
  const system = { media: query, matches: dark, addEventListener: (name, fn) => events[name] = fn };
  const window = {
    matchMedia: (value) => {
      assert.equal(value, query);
      return system;
    },
    addEventListener: (name, fn) => events[name] = fn,
  };
  const document = {
    getElementById: () => palette,
    querySelector: () => meta,
    addEventListener() {},
  };
  const localStorage = {
    getItem(key) {
      assert.equal(key, "moviu.theme");
      if (stored instanceof Error) throw stored;
      return stored;
    },
  };
  vm.runInNewContext(script, { window, document, localStorage });
  return { palette, meta, events, system };
}

test("absent, invalid or inaccessible preferences follow the OS at startup and while open", () => {
  for (const preference of [null, "system", "invalid", new Error("Storage denied")]) {
    const { palette, meta, events, system } = boot(true, preference);
    assert.equal(palette.media, query);
    assert.equal(meta.content, "#0c1321");
    system.matches = false;
    events.change();
    assert.equal(meta.content, "#ffffff");
    assert.equal(palette.media, query);
  }
});

test("saved dark and light overrides win even on an opposite OS", () => {
  for (const [preference, media, color] of [["dark", "all", "#0c1321"], ["light", "not all", "#ffffff"]]) {
    const { palette, meta, events, system } = boot(preference === "light", preference);
    assert.equal(palette.media, media);
    assert.equal(meta.content, color);
    for (const dark of [false, true]) {
      system.matches = dark;
      events.change();
      assert.equal(palette.media, media);
      assert.equal(meta.content, color);
    }
  }
});

test("other tabs can select a theme, reset it or clear storage", () => {
  const { palette, events } = boot(false, "light");
  events.storage({ key: "unrelated", newValue: "dark" });
  assert.equal(palette.media, "not all");
  events.storage({ key: "moviu.theme", newValue: "dark" });
  assert.equal(palette.media, "all");
  events.storage({ key: "moviu.theme", newValue: null });
  assert.equal(palette.media, query);
  events.storage({ key: "moviu.theme", newValue: "light" });
  events.storage({ key: null, newValue: null });
  assert.equal(palette.media, query);
});
