"""Tiny DB layer: PostgreSQL (psycopg) when DATABASE_URL is postgres://, otherwise SQLite file."""
import os, sqlite3, threading
from pathlib import Path

LOCK = threading.RLock()


class DB:
    def __init__(self, url):
        self.pg = url.startswith(("postgres://", "postgresql://"))
        self.url = url
        self.conn = None
        self._connect()

    def _connect(self):
        if self.pg:
            import psycopg  # only needed on PostgreSQL deployments
            from psycopg.rows import dict_row
            self.conn = psycopg.connect(self.url, row_factory=dict_row, autocommit=True)
        else:
            path = self.url.replace("sqlite:///", "", 1)
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            self.conn.row_factory = sqlite3.Row

    def run(self, sql, params=()):
        """Execute SQL written with ? placeholders; return list of dict rows."""
        with LOCK:
            for attempt in (1, 2):
                try:
                    if self.pg:
                        cur = self.conn.execute(sql.replace("?", "%s"), params)
                        return [dict(r) for r in cur.fetchall()] if cur.description else []
                    cur = self.conn.execute(sql, params)
                    return [dict(r) for r in cur.fetchall()] if cur.description else []
                except Exception as e:
                    if self.pg and attempt == 1 and "connection" in str(e).lower():
                        self._connect()  # Neon free tier suspends idle connections
                        continue
                    raise

    def migrate(self, folder):
        self.run("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
        done = {r["name"] for r in self.run("SELECT name FROM schema_migrations")}
        for f in sorted(Path(folder).glob("*.sql")):
            if f.name in done or (f.name.endswith(".pg.sql") and not self.pg):
                continue  # *.pg.sql files (PostGIS) run only on PostgreSQL
            try:
                for stmt in f.read_text(encoding="utf-8").split(";"):
                    if stmt.strip():
                        self.run(stmt)
            except Exception as e:
                if f.name.endswith(".pg.sql"):  # optional extension: boundaries still work as GeoJSON without PostGIS
                    print(f"[knaris] optional migration {f.name} skipped: {e}", flush=True)
                    continue
                raise
            self.run("INSERT INTO schema_migrations (name) VALUES (?)", (f.name,))
