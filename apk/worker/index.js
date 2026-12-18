// apk-central worker: lease-based apkarchive state API backed by D1.
// Same routes/shapes as apk/scripts/central.py — workers talk to either.
// Deploy: cd apk && wrangler deploy   (config: wrangler.toml, binding DB)
const VERSION = "1";
const now = () => Math.floor(Date.now() / 1000);

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

class ApiError extends Error {
  constructor(status, msg) { super(msg); this.status = status; }
}

async function reap(db) {
  const t = now();
  // Batch leases live in a one-row-per-claim table: expiry is a single
  // DELETE plus per-app clears, and heartbeat costs one write per batch
  // instead of one per app (see heartbeat below).
  const { results } = await db.prepare(
    "SELECT lease_id FROM leases WHERE expires_at<?"
  ).bind(t).all();
  for (const chunk of chunkList(results.map((r) => r.lease_id), 90)) {
    await db.prepare(
      `UPDATE apps SET lease_id=NULL, lease_owner=NULL, lease_expires_at=NULL,
       status=CASE WHEN EXISTS(SELECT 1 FROM files f WHERE f.app_id=apps.id
         AND f.status='pending') THEN 'ready' ELSE 'new' END, updated_at=?
       WHERE lease_id IN (${chunk.map(() => "?").join(",")})
         AND status IN ('leased','ready')`
    ).bind(t, ...chunk).run();
  }
  if (results.length) {
    await db.prepare("DELETE FROM leases WHERE expires_at<?").bind(t).run();
  }
  // Legacy leases claimed before the leases table existed.
  await db.prepare(
    `UPDATE apps SET lease_id=NULL, lease_owner=NULL, lease_expires_at=NULL,
     status=CASE WHEN EXISTS(SELECT 1 FROM files f WHERE f.app_id=apps.id
       AND f.status='pending') THEN 'ready' ELSE 'new' END, updated_at=?
     WHERE lease_id IS NOT NULL AND lease_expires_at IS NOT NULL
       AND lease_expires_at<? AND status IN ('leased','ready')
       AND lease_id NOT IN (SELECT lease_id FROM leases)`
  ).bind(t, t).run();
}

async function checkLease(db, appId, leaseId, worker) {
  const row = await db.prepare(
    "SELECT lease_id, lease_owner FROM apps WHERE id=?"
  ).bind(appId).first();
  if (!row || row.lease_id !== leaseId || row.lease_owner !== worker) {
    throw new ApiError(409, `app ${appId} is not leased to ${worker} under ${leaseId}`);
  }
}

async function clearLease(db, appId, status) {
  await db.prepare(
    "UPDATE apps SET status=?, lease_id=NULL, lease_owner=NULL, "
    + "lease_expires_at=NULL, updated_at=? WHERE id=?"
  ).bind(status, now(), appId).run();
}

async function batched(db, stmts, size = 200) {
  const out = [];
  for (let i = 0; i < stmts.length; i += size) {
    out.push(...await db.batch(stmts.slice(i, i + size)));
  }
  return out;
}

const changes = (r) => (r && r.meta && r.meta.changes) || 0;

async function pick(db, body) {
  const requested = body.requested || [];
  const { results } = await db.prepare(
    "SELECT sources FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 20"
  ).all();
  const seen = new Set();
  for (const r of results) (r.sources || "").split(",").forEach((s) => seen.add(s));
  const missing = requested.filter((s) => !seen.has(s));
  if (missing.length) return { sources: missing.slice(0, 2) };
  const last = results.length ? (results[0].sources || "").split(",") : [];
  const rotated = requested.filter((s) => !last.includes(s));
  return { sources: (rotated.length ? rotated : requested).slice(0, 2) };
}

async function runStart(db, body) {
  const r = await db.prepare(
    "INSERT INTO runs(started_at,sources,note) VALUES(?,?,?)"
  ).bind(now(), (body.sources || []).join(","), body.note || "").run();
  return { run_id: r.meta.last_row_id };
}

async function runFinish(db, body) {
  const t = body.totals || {};
  await db.prepare(
    "UPDATE runs SET finished_at=?, discovered=?, resolved=?, downloaded=?, "
    + "uploaded=?, failed=?, bytes=? WHERE id=?"
  ).bind(now(), t.discovered || 0, t.resolved || 0, t.downloaded || 0,
         t.uploaded || 0, t.failed || 0, t.bytes || 0, body.run_id).run();
  return { ok: true };
}

async function discover(db, body) {
  // Read-first: only rows that actually change are written. Re-upserting
  // every known row on every batch burned the D1 daily write quota.
  const items = body.items || [];
  let fresh = 0;
  const t = now();
  for (const chunk of chunkList(items, 90)) {
    const bySource = new Map();
    for (const it of chunk) {
      if (!bySource.has(it.source)) bySource.set(it.source, []);
      bySource.get(it.source).push(it);
    }
    for (const citems of bySource.values()) {
      const { results } = await db.prepare(
        `SELECT slug, url FROM apps WHERE source=? AND slug IN (${citems.map(() => "?").join(",")})`
      ).bind(citems[0].source, ...citems.map((i) => i.slug)).all();
      const existing = new Map(results.map((r) => [r.slug, r.url]));
      const inserts = [], updates = [];
      for (const it of citems) {
        if (!existing.has(it.slug)) inserts.push(it);
        else if (existing.get(it.slug) !== it.url) updates.push(it);
      }
      fresh += inserts.length;
      if (inserts.length) {
        await batched(db, inserts.map((it) => db.prepare(
          "INSERT INTO apps(source,slug,url,discovered_at,updated_at) VALUES(?,?,?,?,?) "
          + "ON CONFLICT(source,slug) DO NOTHING"
        ).bind(it.source, it.slug, it.url, t, t)), 200);
      }
      if (updates.length) {
        await batched(db, updates.map((it) => db.prepare(
          "UPDATE apps SET url=?, updated_at=? WHERE source=? AND slug=?"
        ).bind(it.url, t, it.source, it.slug)), 200);
      }
    }
  }
  return { seen: items.length, fresh };
}

async function status(db) {
  await reap(db);
  const bySrc = await db.prepare(
    "SELECT source, status, COUNT(*) n FROM apps GROUP BY source, status ORDER BY source, status"
  ).all();
  const files = await db.prepare(
    "SELECT status, COUNT(*) n, COALESCE(SUM(bytes),0) b FROM files GROUP BY status"
  ).all();
  const totals = await db.prepare("SELECT COUNT(*) AS apps FROM apps").first();
  const archived = await db.prepare(
    "SELECT COUNT(*) n, COALESCE(SUM(f.bytes),0) b FROM files f WHERE f.status='done'"
  ).first();
  const leased = await db.prepare(
    "SELECT COUNT(*) n FROM apps WHERE status='leased'"
  ).first();
  const recent = await db.prepare(
    "SELECT * FROM runs ORDER BY id DESC LIMIT 3"
  ).all();
  return {
    by_src: bySrc.results, files: files.results, totals: totals.apps,
    archived, leased: leased.n, recent_runs: recent.results,
  };
}

async function claim(db, body) {
  await reap(db);
  const quotas = body.quotas || {};
  const only = body.only || [];
  const maxAttempts = parseInt(body.max_attempts || 3, 10);
  const ttl = parseInt(body.lease_seconds || 1800, 10);
  const dry = !!body.dry;
  const order = body.order === "newest" ? "DESC" : "ASC";
  const worker = body.worker || "?";
  const leaseId = dry ? null : crypto.randomUUID();
  const apps = [];
  for (const [src, rawQuota] of Object.entries(quotas)) {
    const quota = parseInt(rawQuota || 0, 10);
    if (!quota) continue;
    const results = [];
    const onlyChunks = only.length ? chunkList(only, 90) : [[]];
    for (const oc of onlyChunks) {
      if (results.length >= quota) break;
      let sql = "SELECT id, source, slug, url, attempts, status FROM apps "
        + "WHERE status IN ('new','failed','ready') "
        + "AND (status='ready' OR attempts < ?) AND lease_id IS NULL AND source=?";
      const params = [maxAttempts, src];
      if (oc.length) {
        sql += ` AND slug IN (${oc.map(() => "?").join(",")}) `;
        params.push(...oc);
      }
      sql += ` ORDER BY id ${order} LIMIT ?`;
      params.push(quota - results.length);
      const { results: rows } = await db.prepare(sql).bind(...params).all();
      results.push(...rows);
    }
    if (dry) { apps.push(...results); continue; }
    const t = now();
    const stmts = results.map((r) => db.prepare(
      "UPDATE apps SET status='leased', lease_id=?, lease_owner=?, "
      + "lease_expires_at=?, updated_at=? WHERE id=? AND lease_id IS NULL "
      + "AND status IN ('new','failed','ready')"
    ).bind(leaseId, worker, t + ttl, t, r.id));
    const res = await batched(db, stmts, 500);
    results.forEach((r, j) => {
      if (changes(res[j]) === 1) apps.push({ ...r, status: "leased" });
    });
  }
  if (!dry && apps.length) {
    const t = now();
    await db.prepare(
      "INSERT INTO leases(lease_id,owner,expires_at,created_at) VALUES(?,?,?,?) "
      + "ON CONFLICT(lease_id) DO UPDATE SET owner=excluded.owner, "
      + "expires_at=excluded.expires_at"
    ).bind(leaseId, worker, t + ttl, t).run();
  }
  return { lease_id: leaseId, apps };
}

async function heartbeat(db, body) {
  const ttl = parseInt(body.lease_seconds || 1800, 10);
  // One write per batch (leases table), not one per app: the old per-app
  // UPDATE rewrote ~1,000 rows every 4 minutes on beast batches and was
  // the main D1 daily-write-quota sink after discover was fixed.
  const r = await db.prepare(
    "UPDATE leases SET expires_at=? WHERE lease_id=? AND owner=?"
  ).bind(now() + ttl, body.lease_id, body.worker).run();
  if (changes(r) > 0) return { ok: true, extended: changes(r) };
  // Legacy fallback: claim predates the leases table.
  const legacy = await db.prepare(
    "UPDATE apps SET lease_expires_at=? WHERE lease_id=? AND lease_owner=? "
    + "AND status IN ('leased','ready')"
  ).bind(now() + ttl, body.lease_id, body.worker).run();
  return { ok: changes(legacy) > 0, extended: changes(legacy) };
}

// D1 allows at most 100 bound variables per query; chunk IN lists at 90.
function chunkList(arr, n) {
  const out = [];
  for (let i = 0; i < arr.length; i += n) out.push(arr.slice(i, i + n));
  return out;
}

async function pendingCounts(db, ids) {
  const map = new Map();
  for (let i = 0; i < ids.length; i += 90) {
    const chunk = ids.slice(i, i + 90);
    if (!chunk.length) break;
    const { results } = await db.prepare(
      `SELECT app_id, COUNT(*) n FROM files WHERE app_id IN (${chunk.map(() => "?").join(",")}) `
      + "AND status='pending' GROUP BY app_id"
    ).bind(...chunk).all();
    results.forEach((r) => map.set(r.app_id, r.n));
  }
  return map;
}

async function release(db, body) {
  const maxAttempts = parseInt(body.max_attempts || 3, 10);
  const { results } = await db.prepare(
    "SELECT id, attempts FROM apps WHERE lease_id=? AND lease_owner=? AND lease_id IS NOT NULL"
  ).bind(body.lease_id, body.worker).all();
  if (!results.length) {
    await db.prepare("DELETE FROM leases WHERE lease_id=? AND owner=?")
      .bind(body.lease_id, body.worker).run();
    return { released: 0 };
  }
  const pend = await pendingCounts(db, results.map((r) => r.id));
  const t = now();
  const stmts = results.map((r) => {
    const status = pend.get(r.id) ? "ready"
      : ((r.attempts || 0) >= maxAttempts ? "failed" : "new");
    return db.prepare(
      "UPDATE apps SET status=?, lease_id=NULL, lease_owner=NULL, "
      + "lease_expires_at=NULL, updated_at=? WHERE id=?"
    ).bind(status, t, r.id);
  });
  await batched(db, stmts, 500);
  await db.prepare("DELETE FROM leases WHERE lease_id=? AND owner=?")
    .bind(body.lease_id, body.worker).run();
  return { released: results.length };
}

async function appAttempt(db, body) {
  await checkLease(db, body.app_id, body.lease_id, body.worker);
  await db.prepare(
    "UPDATE apps SET attempts=attempts+1, updated_at=? WHERE id=?"
  ).bind(now(), body.app_id).run();
  const row = await db.prepare("SELECT attempts FROM apps WHERE id=?")
    .bind(body.app_id).first();
  return { attempts: row.attempts };
}

async function appResolveFailed(db, body) {
  await checkLease(db, body.app_id, body.lease_id, body.worker);
  if (body.permanent) {
    await db.prepare(
      "UPDATE apps SET status='failed', last_error=?, attempts=?, updated_at=? WHERE id=?"
    ).bind(String(body.error || "").slice(0, 400),
           parseInt(body.max_attempts || 3, 10), now(), body.app_id).run();
  } else {
    await db.prepare(
      "UPDATE apps SET status='failed', last_error=?, updated_at=? WHERE id=?"
    ).bind(String(body.error || "").slice(0, 400), now(), body.app_id).run();
  }
  await clearLease(db, body.app_id, "failed");
  return { ok: true };
}

async function appNoFiles(db, body) {
  await checkLease(db, body.app_id, body.lease_id, body.worker);
  await db.prepare(
    "UPDATE apps SET status='failed', attempts=?, last_error='no files', updated_at=? WHERE id=?"
  ).bind(parseInt(body.max_attempts || 3, 10), now(), body.app_id).run();
  await clearLease(db, body.app_id, "failed");
  return { ok: true };
}

async function appResolved(db, body) {
  await checkLease(db, body.app_id, body.lease_id, body.worker);
  const t = now();
  const stmts = (body.files || []).map((v) => db.prepare(
    "INSERT INTO files(app_id,label,url,referer,sha256,status,created_at,updated_at) "
    + "VALUES(?,?,?,?,?,'pending',?,?) ON CONFLICT(app_id,label) DO UPDATE SET "
    + "url=excluded.url, referer=excluded.referer, sha256=excluded.sha256, "
    + "updated_at=excluded.updated_at"
  ).bind(body.app_id, String(v.label).slice(0, 160), v.url, v.referer ?? null,
         v.sha256 ?? null, t, t));
  if (stmts.length) await db.batch(stmts);
  await db.prepare(
    "UPDATE apps SET status='ready', last_error=NULL, updated_at=? WHERE id=?"
  ).bind(t, body.app_id).run();
  const { results } = await db.prepare(
    "SELECT id, label, url, referer, sha256, status FROM files WHERE app_id=? "
    + "AND status='pending' ORDER BY id"
  ).bind(body.app_id).all();
  return { files: results };
}

async function fileDup(db, body) {
  const row = await db.prepare(
    "SELECT id FROM files WHERE sha256=? AND status='done' AND id!=?"
  ).bind(body.sha256, body.exclude_id ?? -1).first();
  return { id: row ? row.id : null };
}

async function fileResult(db, body) {
  const f = await db.prepare("SELECT app_id FROM files WHERE id=?")
    .bind(body.file_id).first();
  if (!f) throw new ApiError(404, `no file ${body.file_id}`);
  await checkLease(db, f.app_id, body.lease_id, body.worker);
  if (body.status === "failed") {
    await db.prepare(
      "UPDATE files SET attempts=attempts+1, last_error=?, updated_at=?, "
      + "status=CASE WHEN attempts+1>=? THEN 'failed' ELSE status END WHERE id=?"
    ).bind(String(body.error || "").slice(0, 400), now(),
           parseInt(body.max_attempts || 3, 10), body.file_id).run();
  } else {
    await db.prepare(
      "UPDATE files SET status=?, bytes=?, sha256=?, path=NULL, asset_tag=?, "
      + "asset_name=?, updated_at=? WHERE id=?"
    ).bind(body.status, body.bytes ?? null, body.sha256 ?? null,
           body.asset_tag ?? null, body.asset_name ?? null, now(), body.file_id).run();
  }
  return { ok: true };
}

async function appFinish(db, body) {
  await checkLease(db, body.app_id, body.lease_id, body.worker);
  const row = await db.prepare(
    "SELECT COUNT(*) n FROM files WHERE app_id=? AND status='pending'"
  ).bind(body.app_id).first();
  const okFiles = parseInt(body.ok_files || 0, 10);
  const state = row.n === 0 && okFiles ? "archived" : (okFiles ? "ready" : "failed");
  await clearLease(db, body.app_id, state);
  return { state };
}

const ROUTES = {
  "POST /pick": pick,
  "POST /runs/start": runStart,
  "POST /runs/finish": runFinish,
  "POST /discover": discover,
  "POST /jobs/claim": claim,
  "POST /jobs/heartbeat": heartbeat,
  "POST /jobs/release": release,
  "POST /apps/attempt": appAttempt,
  "POST /apps/resolve-failed": appResolveFailed,
  "POST /apps/no-files": appNoFiles,
  "POST /apps/resolved": appResolved,
  "POST /files/dup": fileDup,
  "POST /files/result": fileResult,
  "POST /apps/finish": appFinish,
};

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    try {
      if (request.method === "GET" && path === "/health") {
        return json({ ok: true, version: VERSION });
      }
      const auth = request.headers.get("Authorization") || "";
      const token = auth.startsWith("Bearer ") ? auth.slice(7) : "";
      if (!env.CENTRAL_TOKEN || token !== env.CENTRAL_TOKEN) {
        return json({ error: "unauthorized" }, 401);
      }
      const db = env.DB;
      if (request.method === "GET" && path === "/status") {
        return json(await status(db));
      }
      const fn = ROUTES[`${request.method} ${path}`];
      if (!fn) return json({ error: `no route ${request.method} ${path}` }, 404);
      const body = await request.json().catch(() => ({}));
      return json(await fn(db, body || {}));
    } catch (e) {
      if (e instanceof ApiError) return json({ error: e.message }, e.status);
      return json({ error: `${e.name || "Error"}: ${e.message}` }, 500);
    }
  },
};