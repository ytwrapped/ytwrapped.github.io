-- YouTube Wrapped 2026 — начальная схема SQLite.
-- Все даты хранятся в ISO-8601 (UTC). Год в схеме не участвует: сервис только для 2026.

CREATE TABLE IF NOT EXISTS channels (
  cid                 TEXT PRIMARY KEY,
  handle              TEXT NOT NULL,
  handle_norm         TEXT NOT NULL,
  name                TEXT NOT NULL,
  avatar              TEXT,
  subs                INTEGER NOT NULL DEFAULT 0,
  created_at          TEXT NOT NULL,
  updated_at          TEXT NOT NULL,
  last_open_at        TEXT,
  opens               INTEGER NOT NULL DEFAULT 0,
  generation_requests INTEGER NOT NULL DEFAULT 0,
  csv_used            INTEGER NOT NULL DEFAULT 0,
  csv_metrics         TEXT NOT NULL DEFAULT '[]',
  data_size           INTEGER NOT NULL DEFAULT 0,
  status              TEXT NOT NULL DEFAULT 'ready',
  hidden              INTEGER NOT NULL DEFAULT 0,
  generation_ms       INTEGER,
  api_calls           INTEGER NOT NULL DEFAULT 0,
  error_count         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_channels_handle ON channels(handle_norm);
CREATE INDEX IF NOT EXISTS ix_channels_created ON channels(created_at);

CREATE TABLE IF NOT EXISTS handle_aliases (
  handle_norm TEXT PRIMARY KEY,
  cid         TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_aliases_cid ON handle_aliases(cid);

CREATE TABLE IF NOT EXISTS recaps (
  cid          TEXT PRIMARY KEY,
  payload_json TEXT NOT NULL,
  data_as_of   TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  size_bytes   INTEGER NOT NULL DEFAULT 0,
  status       TEXT NOT NULL DEFAULT 'ready'
);

CREATE TABLE IF NOT EXISTS private_recaps (
  id           TEXT PRIMARY KEY,
  cid          TEXT NOT NULL,
  token_hash   TEXT NOT NULL UNIQUE,
  payload_json TEXT NOT NULL,
  metrics_json TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  last_open_at TEXT,
  opens        INTEGER NOT NULL DEFAULT 0,
  size_bytes   INTEGER NOT NULL DEFAULT 0,
  hidden       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_private_cid ON private_recaps(cid);

CREATE TABLE IF NOT EXISTS jobs (
  id            TEXT PRIMARY KEY,
  cid           TEXT,
  handle_norm   TEXT NOT NULL,
  handle        TEXT NOT NULL,
  status        TEXT NOT NULL,
  error_code    TEXT,
  error_message TEXT,
  created_at    TEXT NOT NULL,
  started_at    TEXT,
  finished_at   TEXT,
  api_calls     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS ix_jobs_created ON jobs(created_at);

CREATE TABLE IF NOT EXISTS events (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  ts        TEXT NOT NULL,
  level     TEXT NOT NULL,
  type      TEXT NOT NULL,
  cid       TEXT,
  handle    TEXT,
  ip_hash   TEXT,
  meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS ix_events_type ON events(type);
CREATE INDEX IF NOT EXISTS ix_events_cid ON events(cid);
CREATE INDEX IF NOT EXISTS ix_events_level ON events(level);

CREATE TABLE IF NOT EXISTS api_usage (
  day      TEXT NOT NULL,
  method   TEXT NOT NULL,
  units    INTEGER NOT NULL DEFAULT 0,
  requests INTEGER NOT NULL DEFAULT 0,
  errors   INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, method)
);

CREATE TABLE IF NOT EXISTS settings (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_sessions (
  token_hash TEXT PRIMARY KEY,
  csrf       TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  ip_hash    TEXT,
  ua_hash    TEXT
);
CREATE INDEX IF NOT EXISTS ix_sessions_expires ON admin_sessions(expires_at);

CREATE TABLE IF NOT EXISTS backups (
  id         TEXT PRIMARY KEY,
  path       TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  status     TEXT NOT NULL
);
