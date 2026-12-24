#!/usr/bin/env bash
# KNARIS verified automatic update (run daily by knaris-update.timer). Pull -> verify signature -> run tests -> backup -> switch -> health check -> auto-rollback.
set -euo pipefail
DEST="${DEST:-/opt/knaris}"; ENVF="${ENVF:-/etc/knaris/government.env}"
set -a; . "$ENVF"; set +a
log() { echo "[knaris-update] $*"; }
[ -n "${UPDATE_GIT_URL:-}" ] || { log "UPDATE_GIT_URL not set; nothing to do"; exit 0; }
BRANCH="${UPDATE_BRANCH:-main}"; SRC="$DEST/src"
if [ -d "$SRC/.git" ]; then git -C "$SRC" fetch --quiet origin "$BRANCH"; else git clone --quiet "$UPDATE_GIT_URL" "$SRC"; git -C "$SRC" fetch --quiet origin "$BRANCH"; fi
NEW="$(git -C "$SRC" rev-parse "origin/$BRANCH")"; CUR="$(cat "$DEST/current/.release-commit" 2>/dev/null || true)"
[ "$NEW" != "$CUR" ] || { log "already at ${NEW:0:8}"; exit 0; }
REJ="$DEST/.rejected-commit"   # a release that failed signature/tests/backup/health is not retried (and the service not restarted) until a newer commit arrives
[ "$(cat "$REJ" 2>/dev/null || true)" != "$NEW" ] || { log "skipping ${NEW:0:8}: rejected earlier (waiting for a newer commit)"; exit 0; }
reject() { echo "$NEW" > "$REJ"; log "$1"; exit 1; }
if [ "${REQUIRE_SIGNED_COMMITS:-0}" = 1 ]; then git -C "$SRC" verify-commit "$NEW" 2>/dev/null || reject "REFUSED ${NEW:0:8}: commit is not signed by a trusted key"; fi
git -C "$SRC" checkout --quiet --detach "$NEW"
log "testing ${NEW:0:8} ..."
( cd "$SRC/services/api" && env -i PATH="$PATH" python3 -m unittest discover -s tests >/dev/null 2>&1 ) || reject "REFUSED: API tests failed"
( cd "$SRC/services/gateway" && env -i PATH="$PATH" node --test >/dev/null 2>&1 ) || reject "REFUSED: gateway tests failed"
PY=python3; [ -x "$DEST/venv/bin/python" ] && PY="$DEST/venv/bin/python"
log "backing up before the switch ..."
( cd "$DEST/current" && runuser -u knaris -- env $(grep -E '^(DATABASE_URL|BACKUP_PASSPHRASE|BACKUP_DIR|BACKUP_KEEP|BACKUP_COPY_DIR|SECRET_KEY)=' "$ENVF" | xargs) "$PY" tools/gov_ops.py backup ) || { log "REFUSED: pre-update backup failed (will retry next run)"; exit 1; }
REL="$DEST/releases/$(date +%Y%m%d%H%M%S)-${NEW:0:8}"; mkdir -p "$REL"
git -C "$SRC" archive "$NEW" apps services tools deploy | tar -x -C "$REL"
rm -rf "$REL/services/api/tests" "$REL/services/gateway/test.js"
mkdir -p "$REL/apps/web/vendor"; cp -r "$DEST/vendor/." "$REL/apps/web/vendor/" 2>/dev/null || true
echo "$NEW" > "$REL/.release-commit"
PREV="$(readlink -f "$DEST/current")"
switch() { ln -sfn "$1" "$DEST/current.tmp" && mv -T "$DEST/current.tmp" "$DEST/current"; systemctl restart knaris-api knaris-gateway; }
healthy() { for _ in $(seq 1 60); do curl -fsS "http://127.0.0.1:${PUBLIC_PORT:-8080}/api/v1/health" >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }
switch "$REL"
if healthy; then
  log "updated to ${NEW:0:8}"
  ls -1dt "$DEST"/releases/* | tail -n +6 | xargs -r rm -rf   # keep the 5 newest releases
else
  echo "$NEW" > "$REJ"; log "health check FAILED after update; rolling back to $(basename "$PREV")"
  switch "$PREV"; healthy && log "rolled back; the database backup taken before the update is in ${BACKUP_DIR:-/var/backups/knaris}" || log "ROLLBACK ALSO UNHEALTHY - intervene manually"
  exit 1
fi
