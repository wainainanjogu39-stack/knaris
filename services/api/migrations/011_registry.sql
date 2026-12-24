CREATE TABLE IF NOT EXISTS data_sources (id TEXT PRIMARY KEY, ref TEXT UNIQUE, authority TEXT NOT NULL, dataset TEXT NOT NULL, target TEXT NOT NULL, format TEXT, licence_terms TEXT, version TEXT, crs TEXT, retrieved_at TEXT, sha256 TEXT, full_snapshot INTEGER DEFAULT 0, options TEXT, status TEXT, summary TEXT, created_by TEXT, created_at TEXT, approved_by TEXT, approved_at TEXT, applied_at TEXT, rolled_back_at TEXT);
CREATE TABLE IF NOT EXISTS registry_staging (id TEXT PRIMARY KEY, source_id TEXT NOT NULL, k TEXT, props TEXT, geojson TEXT, status TEXT, issues TEXT, diff TEXT);
CREATE INDEX IF NOT EXISTS registry_staging_src ON registry_staging (source_id);
CREATE TABLE IF NOT EXISTS registry_applied (id TEXT PRIMARY KEY, source_id TEXT NOT NULL, target TEXT, k TEXT, before_state TEXT, after_state TEXT, ts TEXT);
CREATE INDEX IF NOT EXISTS registry_applied_src ON registry_applied (source_id);
CREATE TABLE IF NOT EXISTS registry_provenance (licence_id TEXT PRIMARY KEY, source_id TEXT, source_ref TEXT, authority TEXT, version TEXT, applied_at TEXT);
CREATE TABLE IF NOT EXISTS protected_areas (id TEXT PRIMARY KEY, ref TEXT UNIQUE, name TEXT, category TEXT, geojson TEXT NOT NULL, source_id TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS land_parcels (id TEXT PRIMARY KEY, parcel_id TEXT UNIQUE, owner TEXT, geojson TEXT NOT NULL, source_id TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS registry_uploads (id TEXT PRIMARY KEY, created_by TEXT, created_at TEXT, total_bytes INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS registry_upload_parts (upload_id TEXT NOT NULL, seq INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY (upload_id, seq))
