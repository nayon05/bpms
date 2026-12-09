# D-09: production on Ubuntu 24.04 LTS with systemd

Status: WRITTEN and statically verified by the assistant, 2026-12-09. **Not installed on a real server yet.**

## Owner decisions (2026-12-09)
1. Ubuntu **24.04 LTS** (PostgreSQL 16 from the archive, as verified in development).
2. **Separate accounts**: `bpms-api` and `bpms-worker`; one root-owned config file shared through group `bpms-config`.
3. **nginx on the same host with the organisation's certificate**; it serves the frontend and proxies `/api`.
4. **Nightly systemd timer** for the existing backup script (keep 14).
5. Because the API verifies a model file's SHA-256 before promotion (it never loads it): **group read-only artifacts**. A new
   setting `ARTIFACT_GROUP_READABLE` (default false) makes the worker write 0750 directories and 0640 files; on the host the
   artifact directory is `bpms-worker:bpms-artifacts` with setgid, and `bpms-api` joins `bpms-artifacts`.

## Files
- `deploy/systemd/bpms-api.service`: one uvicorn process on 127.0.0.1:8000, `--no-proxy-headers` (the app's `TRUSTED_PROXIES`
  decides alone; uvicorn 0.56 would otherwise trust 127.0.0.1 itself), no writable paths.
- `deploy/systemd/bpms-worker-scheduled.service` (FORECAST, ANOMALY_SCAN, MAINTENANCE, DRIFT_CHECK and their schedulers) and
  `bpms-worker-train.service` (TRAIN; 10 minutes to finish a job on stop). `UMask=0027`, write access only to the artifact directory.
- `deploy/systemd/bpms-backup.service` + `.timer`: 02:30 Asia/Dhaka, `Persistent=true`, as `postgres` over the socket (peer
  authentication, no password), artifacts read through `bpms-artifacts`.
- `deploy/systemd/bpms.env.example`: runtime settings template (placeholders only).
- `deploy/nginx/bpms.conf`: HTTP to HTTPS redirect, TLS 1.2/1.3, HSTS, the existing security-header snippet in every location
  that sets headers, `X-Forwarded-For $remote_addr`, `/metrics` and `/health` not exposed.
- Code: `app/config.py` `artifact_group_readable`; `app/ml/artifacts.save_model(group_readable=)`; `app/ml/tasks.py` passes it.
- Docs: `docs/deployment.md` "Ubuntu 24.04 production install (D-09)" (layout table, numbered commands, upgrades, notes).

## Evidence (2026-12-09)
- `systemd-analyze verify` (systemd 255, the version Ubuntu 24.04 ships) on all five units: no findings apart from the expected
  "not executable" for the `/opt/bpms` paths; with the paths pointed at this checkout: no findings. Timer: next run 02:30 +06.
- uvicorn 0.56 accepts `--no-proxy-headers` / `--no-server-header`; the worker accepts every listed job type.
- Backend full suite 1369 passed, 0 failed (least-privilege module excluded as before). New: 7 static unit tests
  (`test_systemd_deploy.py`: unprivileged and hardened services, API single local process, the two workers cover every job type
  exactly once, env names are real settings with no secret, backup command and timer, nginx headers and address forwarding,
  docs) and 1 artifact-mode test (0640/0750 under umask 0027, still verifiable). 7 deliberate breakages of the files were caught.
- mypy: the 9 pre-existing errors only.

## Not verified (needs a real Ubuntu 24.04 host)
Installing and starting the units, the hardening in practice (e.g. that nothing the API or the numeric libraries need is blocked by
`ProtectSystem=strict` / `PrivateDevices`), `nginx -t` and TLS with the real certificate, a backup run and a restore check.
Noticed in passing: the root `.env.example` already set `ARTIFACT_DIR` twice (same value); left as is.

## Owner items
- Run the runbook once on a fresh Ubuntu 24.04 host and send the output (especially steps 5, 7 to 9).
