// DeckyMultiFrameGen anonymous install count. Firestore database "multifg" in project steamstats-b40dd:
//   installs/{install_id}  one record per install: version, channel, device, os, first_seen, updated_at, removed,
//                          and once removed: removed_at, reason, purge_at (a TTL policy deletes it at purge_at)
//   removals/{YYYY-MM}     disabled / uninstalled counts, no IDs, kept after the records are purged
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
