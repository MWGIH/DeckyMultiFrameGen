const test = require("node:test");
const assert = require("node:assert");
const validate = require("./validate");

const good = { install_id: "3f1c2a9e-1b2c-4d3e-8f40-0123456789ab", version: "1.15.0", channel: "main", device: "Steam Deck OLED", os: "SteamOS 3.7.13" };

test("accepts a real ping and drops extra fields", () => {
  assert.deepStrictEqual(validate.ping({ ...good, ip: "1.2.3.4" }), good);
  assert.ok(validate.ping({ ...good, version: "1.14.16-test.320", channel: "test" }));
});

test("rejects bad pings", () => {
  for (const bad of [null, {}, { ...good, install_id: "x" }, { ...good, version: "1.0" }, { ...good, channel: "beta" },
    { ...good, device: "<script>" }, { ...good, os: "x".repeat(49) }]) {
    assert.strictEqual(validate.ping(bad), null);
  }
});

test("removal reasons", () => {
  assert.ok(validate.removal({ install_id: good.install_id, reason: "uninstalled" }));
  assert.strictEqual(validate.removal({ install_id: good.install_id, reason: "other" }), null);
});

const fpsGood = { appid: "1091500", choice: "optiscaler+mako", fg: "MAKO 2x", avg_fps: 72.04, counted_s: 600.4, device: "Steam Deck OLED", version: "1.16.0" };

test("accepts an FPS result and rounds it", () => {
  assert.deepStrictEqual(validate.fps({ ...fpsGood, install_id: "x" }), { ...fpsGood, avg_fps: 72, counted_s: 600 });
  assert.deepStrictEqual(validate.fps({ ...fpsGood, low1_fps: 41.04 }), { ...fpsGood, avg_fps: 72, counted_s: 600, low1_fps: 41 });
  assert.deepStrictEqual(validate.fps({ ...fpsGood, low1_fps: null }), { ...fpsGood, avg_fps: 72, counted_s: 600 });
  for (const low of [80, 0, "40", -1]) assert.strictEqual(validate.fps({ ...fpsGood, low1_fps: low }), null);
  assert.ok(validate.fps({ ...fpsGood, fg: "", choice: "none" }));
  assert.ok(validate.fps({ ...fpsGood, fg: "ANR FG 2x" }));
});

test("rejects bad FPS results", () => {
  for (const bad of [{ ...fpsGood, appid: "3000000000" }, { ...fpsGood, appid: "abc" }, { ...fpsGood, choice: "dlss" },
    { ...fpsGood, avg_fps: 0 }, { ...fpsGood, avg_fps: 5000 }, { ...fpsGood, counted_s: 10 }, { ...fpsGood, fg: "<x>" }]) {
    assert.strictEqual(validate.fps(bad), null);
  }
});

test("community query", () => {
  assert.deepStrictEqual(validate.community({ appid: "1091500", device: "Steam Deck OLED" }), { appid: "1091500", device: "Steam Deck OLED" });
  assert.strictEqual(validate.community({ appid: "x" }), null);
  assert.strictEqual(validate.resultKey(fpsGood), "optiscaler+mako|MAKO 2x|Steam Deck OLED");
});
