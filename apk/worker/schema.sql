-- apk-central D1 schema. Mirrors apkarchive.py SCHEMA plus lease columns
-- (same as apk/scripts/central.py). Apply:
--   wrangler d1 execute apk-central --remote --file=worker/schema.sql
CREATE TABLE IF NOT EXISTS apps (
    id           INTEGER PRIMARY KEY,
    source       TEXT NOT NULL,
    slug         TEXT NOT NULL,
    url          TEXT NOT NULL,
    name         TEXT,
    version      TEXT,
    status       TEXT NOT NULL DEFAULT 'new',
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_error   TEXT,
    discovered_at INTEGER,
    updated_at   INTEGER,
    lease_id     TEXT,
    lease_owner  TEXT,
    lease_expires_at INTEGER,
    UNIQUE(source, slug)
);
CREATE INDEX IF NOT EXISTS idx_apps_todo ON apps(status, source, id);
-- One row per claimed batch. Heartbeat/expiry touch this table only
-- (1 write per heartbeat), never the per-app rows. apps.lease_expires_at
-- is now only a legacy fallback for claims made before this table.
CREATE TABLE IF NOT EXISTS leases (
    lease_id   TEXT PRIMARY KEY,
    owner      TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    id           INTEGER PRIMARY KEY,
    app_id       INTEGER NOT NULL REFERENCES apps(id),
    label        TEXT NOT NULL,
    url          TEXT,
    path         TEXT,
    bytes        INTEGER,
    sha256       TEXT,
    status       TEXT NOT NULL DEFAULT 'pending',
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_error   TEXT,
    asset_tag    TEXT,
    asset_name   TEXT,
    created_at   INTEGER,
    updated_at   INTEGER,
    referer      TEXT,
    UNIQUE(app_id, label)
);
CREATE INDEX IF NOT EXISTS idx_files_sha ON files(sha256, status);
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY,
    started_at  INTEGER,
    finished_at INTEGER,
    sources     TEXT,
    discovered  INTEGER DEFAULT 0,
    resolved    INTEGER DEFAULT 0,
    downloaded  INTEGER DEFAULT 0,
    uploaded    INTEGER DEFAULT 0,
    failed      INTEGER DEFAULT 0,
    bytes       INTEGER DEFAULT 0,
    note        TEXT
);