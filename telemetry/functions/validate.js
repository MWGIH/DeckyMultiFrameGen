// Checks a ping or removal body against fixed shapes; anything else is dropped.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const VERSION = /^\d{1,3}\.\d{1,3}\.\d{1,3}(-test\.\d{1,6})?$/;
const LABEL = /^[\w .()+-]{1,48}$/;
const FG = /^[\w .()+:-]{0,48}$/;
const APPID = /^[1-9]\d{0,9}$/;
// Use choices (src/api.ts GameChoice)
const CHOICES = ["none", "optiscaler", "helixsr", "mako", "optiscaler+mako", "helixsr+mako", "optiscaler+helixsr",
  "optiscaler+helixsr+mako", "fsr4injector", "fsr4injector+mako", "anrfg"];
const CHANNELS = ["main", "test"];
const REASONS = ["disabled", "uninstalled"];

function ping(body) {
  if (!body || typeof body !== "object") return null;
  const { install_id, version, channel, device, os } = body;
  if (typeof install_id !== "string" || !UUID.test(install_id)) return null;
  if (typeof version !== "string" || !VERSION.test(version)) return null;
  if (!CHANNELS.includes(channel)) return null;
  if (typeof device !== "string" || !LABEL.test(device)) return null;
  if (typeof os !== "string" || !LABEL.test(os)) return null;
  return { install_id, version, channel, device, os };
}

function removal(body) {
  if (!body || typeof body !== "object") return null;
  const { install_id, reason } = body;
  if (typeof install_id !== "string" || !UUID.test(install_id)) return null;
  if (!REASONS.includes(reason)) return null;
  return { install_id, reason };
}

// One shared FPS result: no install ID. Steam app IDs only (non-Steam shortcuts are 2^31 and up).
function fps(body) {
  if (!body || typeof body !== "object") return null;
  const { appid, choice, fg, avg_fps, counted_s, device, version, low1_fps } = body;
  if (typeof appid !== "string" || !APPID.test(appid) || Number(appid) >= 2 ** 31) return null;
  if (!CHOICES.includes(choice)) return null;
  if (typeof fg !== "string" || !FG.test(fg)) return null;
  if (typeof avg_fps !== "number" || !(avg_fps >= 1 && avg_fps <= 1000)) return null;
  if (typeof counted_s !== "number" || !(counted_s >= 60 && counted_s <= 7 * 86400)) return null;
  if (typeof device !== "string" || !LABEL.test(device)) return null;
  if (typeof version !== "string" || !VERSION.test(version)) return null;
  const out = { appid, choice, fg, avg_fps: Math.round(avg_fps * 10) / 10, counted_s: Math.round(counted_s), device, version };
  // 1% low FPS (1.18.3 and later): optional, never above the average
  if (low1_fps !== undefined && low1_fps !== null) {
    if (typeof low1_fps !== "number" || !(low1_fps >= 0.5 && low1_fps <= avg_fps + 0.1)) return null;
    out.low1_fps = Math.round(low1_fps * 10) / 10;
  }
  return out;
}

function community(query) {
  const appid = String((query && query.appid) || "");
  if (!APPID.test(appid)) return null;
  const device = String((query && query.device) || "");
  if (device && !LABEL.test(device)) return null;
  return { appid, device };
}

// the key of one game's result in fps_games/{appid}.results: one per Use choice, frame gen and device
const resultKey = (r) => `${r.choice}|${r.fg}|${r.device}`;

module.exports = { ping, removal, fps, community, resultKey };
