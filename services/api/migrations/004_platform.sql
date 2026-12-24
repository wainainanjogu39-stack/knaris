ALTER TABLE users ADD COLUMN token_epoch INTEGER DEFAULT 0;
ALTER TABLE users ADD COLUMN disabled INTEGER DEFAULT 0;
ALTER TABLE devices ADD COLUMN revoked INTEGER DEFAULT 0;
CREATE TABLE IF NOT EXISTS certificates (id TEXT PRIMARY KEY, ref TEXT UNIQUE, code TEXT UNIQUE NOT NULL, consignment_id TEXT, export_id TEXT, operator_id TEXT, mineral TEXT, quantity DOUBLE PRECISION, unit TEXT, origin_county TEXT, destination TEXT, issued_by TEXT, issued_at TEXT, signature TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS evidence (id TEXT PRIMARY KEY, ref TEXT UNIQUE, case_ref TEXT, kind TEXT, description TEXT, content_b64 TEXT, uri TEXT, sha256 TEXT, size INTEGER, captured_at TEXT, captured_by TEXT, created_at TEXT NOT NULL, custody TEXT);
CREATE TABLE IF NOT EXISTS whistleblower_reports (id TEXT PRIMARY KEY, code_hash TEXT UNIQUE NOT NULL, category TEXT, county TEXT, body TEXT, status TEXT, assigned_to TEXT, notes TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_keys (id TEXT PRIMARY KEY, name TEXT, key_hash TEXT UNIQUE NOT NULL, scopes TEXT, quota_per_min INTEGER, owner TEXT, created_at TEXT, revoked INTEGER DEFAULT 0, last_used TEXT, uses INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS rate_hits (k TEXT NOT NULL, t INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit_checkpoints (id TEXT PRIMARY KEY, seq INTEGER, head_hash TEXT, created_at TEXT, signature TEXT);
CREATE TABLE IF NOT EXISTS ai_outputs (id TEXT PRIMARY KEY, ref TEXT UNIQUE, agent TEXT, kind TEXT, title TEXT, content TEXT, citations TEXT, model TEXT, model_version TEXT, status TEXT, requested_by TEXT, reviewed_by TEXT, review_note TEXT, created_at TEXT NOT NULL, reviewed_at TEXT);
CREATE TABLE IF NOT EXISTS agent_runs (id TEXT PRIMARY KEY, ts TEXT, run_by TEXT, agents TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS agency_records (id TEXT PRIMARY KEY, system TEXT, kind TEXT, k TEXT, data TEXT, ts TEXT)
