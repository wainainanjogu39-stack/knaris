CREATE TABLE IF NOT EXISTS connector_contracts (system TEXT PRIMARY KEY, contract TEXT NOT NULL, updated_by TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS connector_state (system TEXT PRIMARY KEY, cursor TEXT, failures INTEGER DEFAULT 0, opened_at TEXT, last_ok TEXT, last_error TEXT);
CREATE TABLE IF NOT EXISTS connector_seen (system TEXT NOT NULL, key_hash TEXT NOT NULL, ts TEXT, PRIMARY KEY (system, key_hash));
CREATE TABLE IF NOT EXISTS connector_runs (id TEXT PRIMARY KEY, system TEXT, direction TEXT, started_at TEXT, duration_ms INTEGER, mode TEXT, dry_run INTEGER, received INTEGER, applied INTEGER, skipped INTEGER, failed INTEGER, error TEXT, run_by TEXT);
CREATE TABLE IF NOT EXISTS connector_dead_letters (id TEXT PRIMARY KEY, system TEXT, ts TEXT, payload TEXT, error TEXT, attempts INTEGER DEFAULT 1, status TEXT DEFAULT 'OPEN', source_key TEXT);
CREATE TABLE IF NOT EXISTS connector_push_state (outbox_id TEXT PRIMARY KEY, attempts INTEGER DEFAULT 0, last_error TEXT, delivered_at TEXT, last_try TEXT)
