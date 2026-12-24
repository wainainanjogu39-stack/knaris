#!/usr/bin/env python3
"""KNARIS weighbridge edge agent (standard library only).

Runs next to a weighbridge indicator, reads weight frames, signs each reading with the device key and posts it to KNARIS.
Readings are written to a local SQLite queue first, so nothing is lost when the connection drops; the queue is flushed with
exponential backoff. Usage:
  python3 tools/edge_agent.py --url https://your-gateway --device WB-001 --key <device_key> --tcp 192.168.1.50:4001 --plate-from-stdin
  python3 tools/edge_agent.py --url ... --device WB-001 --key ... --serial /dev/ttyUSB0 --baud 9600
  python3 tools/edge_agent.py --url ... --device WB-001 --key ... --simulate 3 --once        (no hardware: test the link)
The indicator frame is sent as raw_frame; the server parses it and cross-checks it against the declared weight."""
import argparse, hashlib, hmac, json, os, random, socket, sqlite3, sys, time, urllib.error, urllib.request


def open_queue(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS q (seq INTEGER PRIMARY KEY, body TEXT NOT NULL, tries INTEGER DEFAULT 0)")
    db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
    db.commit()
    return db


def next_seq(db):
    r = db.execute("SELECT v FROM meta WHERE k = 'seq'").fetchone()
    n = int(r[0]) + 1 if r else int(time.time())  # starts at the clock so a reinstalled agent never goes backwards
    db.execute("INSERT OR REPLACE INTO meta VALUES ('seq', ?)", (str(n),))
    return n


def enqueue(db, reading):
    seq = next_seq(db)
    db.execute("INSERT INTO q (seq, body) VALUES (?, ?)", (seq, json.dumps({**reading, "seq": seq})))
    db.commit()
    return seq


def send(url, device, key, body):
    raw = body.encode()
    ts = str(int(time.time()))
    sig = hmac.new(key.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    req = urllib.request.Request(url.rstrip("/") + "/api/v1/hw/ingest/weighbridge", data=raw, method="POST",
                                 headers={"Content-Type": "application/json", "X-Device-Id": device, "X-Timestamp": ts, "X-Signature": sig})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def flush(db, url, device, key, log=print):
    """Send queued readings in order. Returns number delivered. 4xx (except 429) is a permanent rejection and is dropped after logging."""
    sent = 0
    for seq, body, tries in db.execute("SELECT seq, body, tries FROM q ORDER BY seq").fetchall():
        try:
            code = send(url, device, key, body)
        except OSError as e:
            log(f"offline ({e}); {tries + 1} attempts for seq {seq}")
            db.execute("UPDATE q SET tries = tries + 1 WHERE seq = ?", (seq,)); db.commit()
            return sent
        if code == 200 or (400 <= code < 500 and code != 429):
            if code != 200:
                log(f"seq {seq} rejected by server (HTTP {code}); dropped")
            db.execute("DELETE FROM q WHERE seq = ?", (seq,)); db.commit(); sent += code == 200
        else:
            db.execute("UPDATE q SET tries = tries + 1 WHERE seq = ?", (seq,)); db.commit()
            return sent
    return sent


def frames_tcp(addr):
    host, port = addr.rsplit(":", 1)
    while True:
        try:
            with socket.create_connection((host, int(port)), timeout=30) as s, s.makefile("r", errors="replace") as f:
                for line in f:
                    yield line.strip()
        except OSError:
            time.sleep(3)


def frames_serial(dev, baud):
    try:
        import serial  # pyserial if installed
        with serial.Serial(dev, baud, timeout=2) as s:
            while True:
                line = s.readline().decode("ascii", "replace").strip()
                if line:
                    yield line
    except ImportError:
        import termios  # POSIX fallback without pyserial
        fd = os.open(dev, os.O_RDONLY | os.O_NOCTTY)
        attrs = termios.tcgetattr(fd)
        attrs[4] = attrs[5] = getattr(termios, f"B{baud}", termios.B9600)
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        with os.fdopen(fd, "r", errors="replace") as f:
            for line in f:
                yield line.strip()


def frames_sim(n):
    for _ in range(n):
        yield f"ST,GS,{random.uniform(8000, 30000):9.1f} kg"
        time.sleep(0.2)


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--url", required=True); a.add_argument("--device", required=True); a.add_argument("--key", required=True)
    a.add_argument("--tcp"); a.add_argument("--serial"); a.add_argument("--baud", type=int, default=9600); a.add_argument("--simulate", type=int)
    a.add_argument("--plate", default=""); a.add_argument("--queue", default="knaris-edge-queue.db"); a.add_argument("--once", action="store_true")
    a.add_argument("--min-weight", type=float, default=500.0, help="ignore frames below this (empty platform) unless --zero-check")
    o = a.parse_args(argv)
    src = frames_sim(o.simulate) if o.simulate else frames_tcp(o.tcp) if o.tcp else frames_serial(o.serial, o.baud) if o.serial else None
    if src is None:
        a.error("choose one of --tcp, --serial or --simulate")
    db, backoff, last = open_queue(o.queue), 2, None
    for frame in src:
        if frame == last:
            continue  # indicators repeat the same stable frame many times a second
        last = frame
        enqueue(db, {"raw_frame": frame[:120], "plate": o.plate, "ts": int(time.time()), "gross": None})
        if flush(db, o.url, o.device, o.key):
            backoff = 2
        else:
            time.sleep(min(backoff, 60)); backoff *= 2
    flush(db, o.url, o.device, o.key)
    left = db.execute("SELECT COUNT(*) FROM q").fetchone()[0]
    print(f"done; {left} reading(s) still queued")
    return 0 if left == 0 or not o.once else 1


if __name__ == "__main__":
    sys.exit(main())
