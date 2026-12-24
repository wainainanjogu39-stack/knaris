# KNARIS infrastructure, resilience and assurance plan

Some capabilities in the KNARIS 2.0 list cannot be delivered by application code. They need infrastructure, contracts or independent
people. This document says what each needs, what the software already provides to support it, and what to do when you are ready.
Targets below are **placeholders for the programme to set**, not commitments.

| Item (capability #) | What it needs | What the software provides |
|---|---|---|
| High-availability database (257) | Managed HA PostgreSQL (e.g. a paid Neon/Postgres tier with a standby) or a self-run cluster (Patroni + etcd, 3 nodes) | Works with any PostgreSQL via `DATABASE_URL`; automatic reconnect on dropped connections |
| Disaster recovery (259) | A second environment in another zone/provider, tested restore | `tools/backup.py` (encrypted export/restore), the government installer's nightly backup timer with a copy to a second location (`docs/GOVERNMENT.md`), `deploy/deploy.*` (rebuild everything from GitHub in minutes), runbook below |
| Geographically separated backup (260) | Storage in a different region/provider from the primary | Encrypted backup files are safe to copy to any storage (the passphrase is the only secret) |
| HSM for key protection (262) | A hardware security module or cloud KMS holding signing/encryption keys | Keys come from environment variables; replace `state.secret()` with a KMS call to move signing into an HSM |
| Government-controlled AI inference (294, 295) | GPU or CPU servers hosting an open-weight model inside government infrastructure | `app/llm.py` talks to any OpenAI-compatible local server (`LLM_BASE_URL`, `LLM_MODEL`); only aggregated facts are sent; every output waits for human review |
| Independent penetration test (274) | A qualified independent firm | Scope checklist below; `tools/security_selftest.py` (starting evidence); CI runs SAST, dependency audit, CodeQL and the self-test |
| Disaster-recovery exercises (275) | People and a schedule | Exercise script below |
| WAF / network IPS / micro-segmentation (263, 265) | Cloud WAF or reverse-proxy appliance, private networking | The gateway blocks common attack signatures at application level and reports them to the security log |
| Encryption at rest and in transit (269, 270) | Provided by the database and hosting platforms | Backups are AES-256 encrypted; the gateway and web host send HSTS |
| Write-once audit storage (271) | Object storage with retention lock (WORM) or a second system of record | Hash-chained audit log and signed checkpoints (`POST /admin/audit-checkpoint`): store each checkpoint outside the database |
| External monitoring (276) | An uptime and metrics service (e.g. Prometheus/Grafana, a hosted uptime monitor) | `GET /api/v1/health`, `GET /api/v1/security/health`, `GET /api/v1/admin/secrets-health` |
| Native Android app (279) | An Android build pipeline and Play Store listing | The field app is an installable PWA with offline storage, GPS, camera and QR scanning (BarcodeDetector) |

## Suggested production topology
```
Citizens/staff -> CDN/WAF -> Web (static) ........... Netlify / any static host
                           -> Node gateway (2+ instances, autoscaled)
                                -> Python API (2+ instances, stateless)
                                     -> PostgreSQL primary + synchronous standby (zone B) + async replica (region 2)
Backups: encrypted nightly dump (tools/backup.py) + provider point-in-time recovery -> storage in a second region
Secrets: managed secret store / KMS; never in the repository
```
Rate limits and sessions live in the database, so any number of API instances can run side by side. The gateway's own per-IP limiter is
per instance; put the platform's edge rate limiting in front for a distributed ceiling.

## Placeholder targets (to be set by the programme)
RPO (data you can afford to lose): **15 minutes**. RTO (time to restore service): **4 hours**. Review quarterly.

## Runbook: backup and restore
1. Set `BACKUP_PASSPHRASE` (long, random, stored in the secret manager; losing it makes backups unreadable).
2. `python3 tools/backup.py backup knaris-$(date +%F).enc $DATABASE_URL`; copy the file to storage in another region.
3. To restore: create a new empty database, start the API once (it migrates and creates tables) with `SEED_DEMO=0`, stop it, then
   `python3 tools/backup.py restore knaris-YYYY-MM-DD.enc $NEW_DATABASE_URL`. Verify with `GET /api/v1/audit/verify` that the audit chain is intact.

## Runbook: rollback
`deploy\rollback.bat` (Windows) or `python3 deploy/deploy.py --rollback` moves the GitHub branch back one commit and Render redeploys it.
Do not re-run the normal deploy afterwards until the fix is in your local files, or it will publish the bad version again.

## Runbook: security incident
1. Security officer reviews open alerts (Security ops page). 2. Disable affected accounts and revoke sessions (Admin). 3. Revoke affected
devices and API keys. 4. Create an audit checkpoint, then export events (`GET /api/v1/security/export`) to the SIEM/evidence store.
5. Rotate `SECRET_KEY`, `GATEWAY_KEY` and webhook secrets in the host's settings (all sessions end). 6. Record the incident and lessons learned.

## Exercise script (run at least twice a year)
Restore last night's backup into a clean environment; confirm login, audit-chain verification, and a sample of records; time each step
against the RTO; list problems; fix; repeat. Include a rollback drill and a lost-laptop drill (revoke a field device).

## Penetration-test scope checklist
Web app and public portals; Node gateway; Python API; authentication, MFA, session revocation; authorisation (role, tenant and county
boundaries); webhook signature handling; file/evidence upload; anonymous channels (whistleblower, complaints); open-data API keys;
offline field app (local storage, signature forgery, replay); supply chain (dependencies, CI); infrastructure configuration.
Give testers synthetic data only, a staging copy, written rules of engagement and a retest after fixes.

## What this plan does not cover
Data-protection impact assessment, legal basis for each data-sharing agreement, records-retention schedules and staff vetting are legal
and organisational work that must accompany any real deployment.
