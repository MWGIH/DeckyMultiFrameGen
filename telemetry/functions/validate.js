// Checks a ping or removal body against fixed shapes; anything else is dropped.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const VERSION = /^\d{1,3}\.\d{1,3}\.\d{1,3}(-test\.\d{1,6})?$/;
const LABEL = /^[\w .()+-]{1,48}$/;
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

module.exports = { ping, removal };
