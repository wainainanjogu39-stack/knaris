CREATE TABLE IF NOT EXISTS field_sync_log (client_id TEXT PRIMARY KEY, rtype TEXT, ref TEXT, payload_sha TEXT, device_id TEXT, username TEXT, synced_at TEXT)
