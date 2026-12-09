// DeckyMultiFrameGen anonymous install count. Firestore database "multifg" in project steamstats-b40dd:
//   installs/{install_id}  one record per install: version, channel, device, os, first_seen, updated_at, removed,
//                          and once removed: removed_at, reason, purge_at (a TTL policy deletes it at purge_at)
//   removals/{YYYY-MM}     disabled / uninstalled counts, no IDs, kept after the records are purged
//   fps_reports/{auto}     one shared FPS result each (Share FPS results): appid, choice, fg, avg_fps, low1_fps (1.18.3+), counted_s, device,
//                          version, received_at; no install ID
//   fps_games/{appid}      community totals per game: results[`${choice}|${fg}|${device}`] = {choice, fg, device,
//                          count, sum, avg}; the only thing the Firestore rules let signed-in app users read
//   fps_sharers/{key}      one per device that shares FPS: just expire_at (TTL, 90 days after its last result).
//                          The key is never stored with results; it only lets the community function answer
//                          devices that share their own results.
// No IP address or anything else about the caller is stored.
const { onRequest } = require("firebase-functions/v2/https");
const { initializeApp } = require("firebase-admin/app");
const { getFirestore, FieldValue, Timestamp } = require("firebase-admin/firestore");
const validate = require("./validate");

initializeApp();
const db = getFirestore("multifg");
const OPTS = { region: "europe-west2", maxInstances: 3, memory: "256MiB", timeoutSeconds: 30 };
const RETENTION_DAYS = 30;

const month = (d) => d.toISOString().slice(0, 7);

exports.ping = onRequest(OPTS, async (req, res) => {
  if (req.method !== "POST") return res.status(405).end();
  const body = validate.ping(req.body);
  if (!body) return res.status(400).end();
  const ref = db.collection("installs").doc(body.install_id);
  const now = Timestamp.now();
  await db.runTransaction(async (tx) => {
    const doc = await tx.get(ref);
    const fields = { version: body.version, channel: body.channel, device: body.device, os: body.os, updated_at: now };
    if (!doc.exists) {
      tx.set(ref, { ...fields, first_seen: now, removed: false });
    } else if (!doc.get("removed")) {
      tx.update(ref, fields);
    } else if (doc.get("reason") === "uninstalled") {
      // Decky uninstalls a plugin before installing its update (or the user reinstalled it): the same install is back,
      // so its record is restored and the uninstall it was counted as is taken off again
      const removedAt = doc.get("removed_at");
      tx.update(ref, {
        ...fields,
        removed: false,
        removed_at: FieldValue.delete(),
        reason: FieldValue.delete(),
        purge_at: FieldValue.delete(),
      });
      if (removedAt) {
        tx.set(db.collection("removals").doc(month(removedAt.toDate())), { uninstalled: FieldValue.increment(-1) }, { merge: true });
      }
    }
    // a disabled install's ID is forgotten on the device, so a ping for it is stale: left alone
  });
  res.status(204).end();
});

exports.forget = onRequest(OPTS, async (req, res) => {
  if (req.method !== "POST") return res.status(405).end();
  const body = validate.removal(req.body);
  if (!body) return res.status(400).end();
  const ref = db.collection("installs").doc(body.install_id);
  const now = new Date();
  await db.runTransaction(async (tx) => {
    const doc = await tx.get(ref);
    if (!doc.exists || doc.get("removed")) return;
    tx.update(ref, {
      removed: true,
      removed_at: Timestamp.fromDate(now),
      reason: body.reason,
      purge_at: Timestamp.fromMillis(now.getTime() + RETENTION_DAYS * 86400000),
    });
    tx.set(db.collection("removals").doc(month(now)), { [body.reason]: FieldValue.increment(1) }, { merge: true });
  });
  res.status(204).end();
});

// Totals only, no IDs: active installs by version, channel, device and OS, new installs per week, removals per month.
// Private: only callers with Cloud Run invoke permission on the project (the "Install count stats" workflow).
exports.stats = onRequest({ ...OPTS, invoker: "private" }, async (req, res) => {
  if (req.method !== "GET") return res.status(405).end();
  const tally = (map, key) => (map[key] = (map[key] || 0) + 1);
  const out = { active: 0, removed_pending_purge: 0, version: {}, channel: {}, device: {}, os: {}, new_per_week: {}, removals: {} };
  const installs = await db.collection("installs").select("version", "channel", "device", "os", "first_seen", "removed").get();
  installs.forEach((doc) => {
    const d = doc.data();
    const seen = d.first_seen && d.first_seen.toDate();
    if (seen) {
      const monday = new Date(Date.UTC(seen.getUTCFullYear(), seen.getUTCMonth(), seen.getUTCDate() - ((seen.getUTCDay() + 6) % 7)));
      tally(out.new_per_week, monday.toISOString().slice(0, 10));
    }
    if (d.removed) return void out.removed_pending_purge++;
    out.active++;
    tally(out.version, d.version);
    tally(out.channel, d.channel);
    tally(out.device, d.device);
    tally(out.os, d.os);
  });
  (await db.collection("removals").get()).forEach((doc) => (out.removals[doc.id] = doc.data()));
  res.set("Cache-Control", "private, no-store").json(out);
});

const MIN_REPORTS = 3;
const SHARER_DAYS = 90;
const KEY = /^[0-9a-f]{32}$/;
const crypto = require("node:crypto");

const sharerExpiry = () => Timestamp.fromMillis(Date.now() + SHARER_DAYS * 86400000);

exports.fps = onRequest(OPTS, async (req, res) => {
  if (req.method !== "POST") return res.status(405).end();
  const r = validate.fps(req.body);
  if (!r) return res.status(400).end();
  const now = Timestamp.now();
  const game = db.collection("fps_games").doc(r.appid);
  const key = validate.resultKey(r);
  // the device's sharing key: kept fresh with each result, a new one when it has none (or an expired one)
  const given = typeof req.body.share_key === "string" && KEY.test(req.body.share_key) ? req.body.share_key : null;
  const shareKey = given || crypto.randomBytes(16).toString("hex");
  await db.runTransaction(async (tx) => {
    const doc = await tx.get(game);
    const old = (doc.exists && (doc.get("results") || {})[key]) || { count: 0, sum: 0 };
    const count = old.count + 1;
    const sum = Math.round((old.sum + r.avg_fps) * 10) / 10;
    // 1% low: only results from 1.18.3 on carry it, so it has its own count
    const lowCount = (old.low_count || 0) + (r.low1_fps != null ? 1 : 0);
    const lowSum = Math.round(((old.low_sum || 0) + (r.low1_fps || 0)) * 10) / 10;
    const low = lowCount ? { low_count: lowCount, low_sum: lowSum, low_avg: Math.round((lowSum / lowCount) * 10) / 10 } : {};
    // set with merge takes the nested key as it is (choices hold "+" and frame gen labels spaces)
    tx.set(game, {
      appid: r.appid,
      updated_at: now,
      results: { [key]: { choice: r.choice, fg: r.fg, device: r.device, count, sum, avg: Math.round((sum / count) * 10) / 10, ...low } },
    }, { merge: true });
    tx.create(db.collection("fps_reports").doc(), { ...r, received_at: now });
    tx.set(db.collection("fps_sharers").doc(shareKey), { expire_at: sharerExpiry() });
  });
  res.json({ share_key: shareKey });
});

// One game's community results (optionally for one device), only those with at least MIN_REPORTS reports
exports.community = onRequest(OPTS, async (req, res) => {
  if (req.method !== "GET") return res.status(405).end();
  const q = validate.community(req.query);
  if (!q) return res.status(400).end();
  // only for devices that share their own results
  const key = req.get("X-Share-Key") || "";
  if (!KEY.test(key) || !(await db.collection("fps_sharers").doc(key).get()).exists) return res.status(403).end();
  const doc = await db.collection("fps_games").doc(q.appid).get();
  const results = Object.values((doc.exists && doc.get("results")) || {})
    .filter((r) => r.count >= MIN_REPORTS && (!q.device || r.device === q.device))
    .map(({ choice, fg, device, count, avg, low_count, low_avg }) => ({
      choice, fg, device, count, avg,
      ...(low_count >= MIN_REPORTS ? { low1: low_avg, low_count } : {}),
    }))
    .sort((a, b) => b.avg - a.avg);
  res.set("Cache-Control", "private, max-age=3600").json({ appid: q.appid, results });
});
