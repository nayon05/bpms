# Stage 1: least-privilege role configuration

Date: 2026-12-08. Environment: WSL2 Ubuntu 24.04.5, PostgreSQL 16.16, port 5434. No secret values appear in this report.

## Outcome
COMPLETE for the code and test blocker. The credential exposure is mitigated for the future, but **remediating the already exposed password is still open** and is the owner's decision.

## Confirmed findings
- The 20 fixture failures (`permission denied to alter role`) happened because `role_statement()` always ran `ALTER ROLE bpms_app ... NOSUPERUSER ...`. PostgreSQL 16 lets only a superuser write the SUPERUSER attribute at all, even `NOSUPERUSER`, and `TEST_DB_ADMIN_URL` then pointed at the owner `bpms` (CREATEROLE, not superuser). The same flaw broke `--apply --rotate-password` for the owner, which is how `docker-compose.yml` runs the `grants` service.
- That statement built `PASSWORD '<plaintext>'` server-side with `format(%L)`. On failure PostgreSQL echoed it in the error CONTEXT, which reached both the client exception and the server log. That's the exposure the owner saw.
- The test module used the database named in `TEST_DB_ADMIN_URL` but didn't check it against `TEST_DATABASE_URL`. It also always re-set the cluster-wide `bpms_app` password.

## Work completed
| File | Change |
|---|---|
| `backend/scripts/db_grants.py` | `scram_sha256_verifier()`: client-side SCRAM-SHA-256, so the plaintext never reaches the server. `role_statement(current, verifier)`: CREATE with the full attribute set, or ALTER naming **only attributes that are wrong**, plus the password if one is given; a malformed verifier is refused. `fetch_role()`. `apply()` corrects drift on every run and sets the password only on creation or `--rotate-password`. `ROLE_ATTRIBUTES` now also requires `rolinherit = false`. Moved two misplaced `noqa: S608` comments and removed two unused `type: ignore` comments (ruff and mypy are clean on this file; at baseline: ruff 3, mypy 2) |
| `backend/tests/unit/test_db_grants.py` | Replaced the old role-statement test and added 8 tests: RFC 7677 test vector, fresh salt, CREATE form, "ALTER names only wrong attributes", verifier format guard, and three `apply()` tests with a recording fake connection (no plaintext sent, no password change without rotate, weak password refused) |
| `backend/tests/integration/test_least_privilege_role.py` | Target guard: the admin URL must name the same host, port and database as `TEST_DATABASE_URL`, and the name must contain `test`, or every test fails. The fixture applies with `rotate=False` and fails with an explanation if `TEST_APP_ROLE_PASSWORD` doesn't log in, so the existing password is never re-set. New tests: guard behaviour, role attributes plus "stored password is a SCRAM verifier", and "client-side verifier logs in" on a temporary role that is dropped afterwards |
| `docs/deployment.md`, `docs/security.md` (finding 9 update), both copies of the WSL2 manual (still identical), `CLAUDE.md` §10, `docs/development_status.md` | Documentation |

## Database impact
No migration and no schema change. `bpms_test`: grants re-applied by the tests (also as the owner `bpms`). `bpms`: read-only `verify()` only. The `bpms_app` role was **not altered**: the fingerprint of its stored verifier matches before and after. Two temporary `bpms_lp_probe_*` roles were created and dropped, and none remain.

## Verification (real outputs)
| Command / check | Result |
|---|---|
| `uv run pytest tests/integration/test_least_privilege_role.py -v` (admin = `postgres`, db `bpms_test`) | **23 passed** (20 original + 3 new); 17 denial cases all refused |
| `uv run pytest tests/unit -q` | 915 passed (908 before, +7 net) |
| `g.verify()` on `bpms_test` / on `bpms` | `[]` / `[]` |
| Grants-only `apply()` as owner `bpms` on `bpms_test`, then `verify()` | `[]` |
| As owner `bpms`, on a probe role: `ALTER ROLE ... PASSWORD <verifier>` / `ALTER ROLE ... NOSUPERUSER` | OK / refused (proves both the root cause and the fix on PostgreSQL 16) |
| Development runtime login `bpms_app` to `bpms` with `backend/.env` | OK |
| New plaintext `PASSWORD '...'` lines in the server log after the runs | 0 (still 3 old ones) |
| `python -m scripts.db_grants --check`; ruff and mypy on the changed files | up to date; all passed; no issues |

## Mutation testing
9 mutants, **9 killed**: ALTER naming every attribute, swapped stored/server keys, plaintext sent instead of the verifier, verifier format check removed, password set without rotate, `rolinherit` dropped from verify, fixed salt, guard ignoring the port, guard ignoring the `test` name rule. Originals were restored and checksum-verified.

## Not verified
- The `--apply`/`--verify` **CLI wrappers** (the functions they call were run). `--rotate-password` was not run against `bpms_app`, deliberately.
- The full integration suite and `verify-all.sh` (Stage 4).

## Risks and assumptions
- A failing ALTER/CREATE can still echo the **SCRAM verifier** into the log. That's a salted hash, which is what `pg_authid` stores and what `psql \password` sends; it's not the password itself.
- `apply()` now corrects attribute drift even without `--rotate-password`. If someone made `bpms_app` a superuser, a non-superuser admin's apply fails loudly instead of silently granting. This is intended.

## Remaining work (owner decisions)
1. Rotate the exposed `bpms_app` password with the fixed script: `--apply --rotate-password`, then update `backend/.env`, `APP_DB_PASSWORD` and `TEST_APP_ROLE_PASSWORD` together.
2. Remove the 3 old log lines from `/var/log/postgresql/postgresql-16-main.log` (needs sudo).
3. Remove `backend/users.txt` from the repository (Stage 0, S2).
4. Next: Stage 2 (the remaining integration failures).
