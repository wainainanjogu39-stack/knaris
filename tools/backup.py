#!/usr/bin/env python3
"""Encrypted backup / restore of the KNARIS database (SQLite or PostgreSQL).
  BACKUP_PASSPHRASE='...' python3 tools/backup.py backup  out.enc [DATABASE_URL]
  BACKUP_PASSPHRASE='...' python3 tools/backup.py restore in.enc  [DATABASE_URL]   (restores into an EMPTY database that has been migrated)
Encryption is AES-256-CBC with PBKDF2 via the system `openssl`; the tool refuses to write an unencrypted backup."""
import json, os, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "services" / "api"))
from app.db import DB  # noqa: E402


def tables(db):
    if db.pg:
        return [r["table_name"] for r in db.run("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'")]
    return [r["name"] for r in db.run("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]


def openssl(args, data):
    if not os.environ.get("BACKUP_PASSPHRASE"):
        raise SystemExit("set BACKUP_PASSPHRASE (a long random passphrase stored in your secret manager)")
    p = subprocess.run(["openssl", "enc", *args, "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-pass", "env:BACKUP_PASSPHRASE"], input=data, capture_output=True)
    if p.returncode:
        raise SystemExit("openssl failed: " + p.stderr.decode()[:200])
    return p.stdout


def backup(out, url):
    db = DB(url)
    dump = {t: db.run(f"SELECT * FROM {t}") for t in tables(db)}
    Path(out).write_bytes(openssl(["-e"], json.dumps(dump, default=str).encode()))
    print(f"backed up {sum(len(v) for v in dump.values())} rows from {len(dump)} tables -> {out} (encrypted)")


def restore(src, url):
    db = DB(url)
    dump = json.loads(openssl(["-d"], Path(src).read_bytes()))
    have = set(tables(db))
    for t, rows in dump.items():
        if t not in have:
            continue
        if db.run(f"SELECT 1 FROM {t} LIMIT 1") and t != "schema_migrations":
            raise SystemExit(f"table {t} is not empty - restore only into a fresh, migrated database")
    n = 0
    for t, rows in dump.items():
        if t not in have or t == "schema_migrations":
            continue
        for r in rows:
            db.run(f"INSERT INTO {t} ({','.join(r)}) VALUES ({','.join('?' * len(r))})", tuple(r.values()))
            n += 1
    print(f"restored {n} rows")


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("backup", "restore"):
        raise SystemExit(__doc__)
    url = sys.argv[3] if len(sys.argv) > 3 else os.environ.get("DATABASE_URL", "sqlite:///data/knaris.db")
    (backup if sys.argv[1] == "backup" else restore)(sys.argv[2], url)
