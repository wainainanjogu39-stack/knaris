# KNARIS government profile

One command installs KNARIS for a government-controlled environment with the production safeguards switched on. Choose one:

| Where | Command | Needs |
|---|---|---|
| Linux server (systemd) | `sudo bash deploy/install-government.sh` | python3, Node 18+, openssl, curl (installed from your package manager if missing) |
| Docker | `bash deploy/install-government-docker.sh` | Docker with Compose v2 |

Both install, start, and then **run safety checks and exit non-zero if any fails** (`tools/gov_ops.py verify`).

## What the profile does automatically
| Area | Behaviour |
|---|---|
| Data | No demo data, no demo logins. One `admin` account with a generated one-time password (saved to a root-only file). MFA is required for privileged roles. |
| Enforcement | Node gateway is the only public port. The API listens on `127.0.0.1` (Docker: private network) and refuses traffic without the gateway key. The gateway also serves the portal, so there is a single port to expose. |
| Fail-safe start | `DEPLOYMENT_PROFILE=government` makes the API **refuse to start** (exit 78) if the secret is short, the gateway key is missing, demo seeding is on, MFA is off, the database is not explicit, or the API is bound publicly. |
| Secrets | All generated at install (signing key, gateway key, 16 partner webhook secrets, backup passphrase). Re-running the installer keeps existing secrets. The first-admin password is removed from the config after the first successful start. |
| Backups | Nightly encrypted backup (AES-256) + a signed audit checkpoint written next to it; 14 copies kept; an optional second location (`BACKUP_COPY_DIR`) receives every copy. The installer runs one backup immediately to prove the job works. |
| Updates (optional) | With `UPDATE_GIT_URL` (systemd) or `ENABLE_AUTO_UPDATE=1` (Docker) a daily job fetches your repository, optionally requires a **signed commit**, runs the API and gateway tests, takes a backup, switches, health-checks, and **rolls back automatically** on failure. Five releases are kept. |
| Local AI (optional) | `LLM_BASE_URL`/`LLM_MODEL` point at a government-hosted OpenAI-compatible server. `verify` fails if the address looks public. Outputs still require human review. |
| Restart | Services restart on failure and start on boot. |

## Settings (environment variables when you run the installer)
`PORT` (8080) - `BEHIND_TLS_PROXY=1` (bind gateway to 127.0.0.1) - `PUBLIC_URL` - `DATABASE_URL` (postgres://...) - `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` -
`BACKUP_COPY_DIR` (Docker: `BACKUP_COPY_HOST_DIR`) - `UPDATE_GIT_URL`, `UPDATE_BRANCH`, `REQUIRE_SIGNED_COMMITS=1` - `VENDOR_SRC` (offline copy of React/Leaflet for air-gapped hosts).
Config lives in `/etc/knaris/government.env` (systemd) or `deploy/docker/.env` (Docker).

## Gates and egress (added in v2.1)
In the government profile these default to ON: `LEGAL_GATE=1` (royalty rules, live integrations and public disclosures need an approved legal review) and `MODEL_VALIDATION_GATE=1` (models need VALIDATED status).
All outbound calls (connectors, imagery, ArcGIS fetches) are refused until `EGRESS_ALLOWLIST` lists the approved hosts; `EGRESS_ALLOW_PRIVATE` lists trusted internal gateways, `EGRESS_CA_FILE` a private CA.
See `docs/ASSURANCE.md` for each requirement, and `GET /assurance/controls` for live checks.

## Before real use (the installer cannot do these)
1. **TLS**: put a reverse proxy with a government-issued certificate in front; use `BEHIND_TLS_PROXY=1`.
2. **Store the secrets**: move the admin password and `BACKUP_PASSPHRASE` from the generated file to your secret manager, then delete the file. Losing the passphrase makes backups unreadable.
3. **Royalty rules and compliance rule IDs are placeholders** until your legal team approves them with a statutory reference. `INTEGRATION_MODE` stays `sandbox` until agreements and credentials exist for each agency.
4. **Private update repository**: give the server read access (deploy key); for signed updates, import the trusted public keys into root's GPG keyring.
5. Schema changes apply at start-up; a rollback restores the previous code, not an older schema. The pre-update backup is the way back if a migration must be undone.
6. Everything in the README "Honest limits" still applies: no independent penetration test, load test, accessibility audit or legal/data-protection review has been done.
