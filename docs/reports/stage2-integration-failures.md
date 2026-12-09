# Stage 2: integration-test failures on PostgreSQL 16

Date: 2026-12-09. Environment: WSL2 Ubuntu 24.04.5, PostgreSQL 16.16, port 5434, test database `bpms_test`. No secret values appear in this report.

## Outcome
COMPLETE. Stage 0 listed five failures. They had three causes: two tests expected PostgreSQL 18 error wording, one assertion was too broad, and the WSL2 wall clock steps backwards. The schema needed no change. One application change was made, the 5-second JWT leeway, which the owner approved.

## Confirmed findings
| # | Test | Root cause (evidence) |
|---|---|---|
| 1 | `test_metrics_endpoint.py::..._no_secrets` | Order-dependent. The HTTP series are process-wide, so after the password tests the body contains `route="/api/v1/auth/change-password"` and `/users/{user_id}/reset-password`. Those are route templates, not credentials. A raw dump confirmed the token is absent. pytest's "token is contained here" text was its explanation of the `A and B` assertion, not a real match. |
| 2 | `test_operational_schedule_schema.py::test_assignment_dates_and_references_are_checked` | The FK is `ON DELETE RESTRICT` (`confdeltype = 'r'`). PostgreSQL 16 reports "violates foreign key constraint" without the word RESTRICT, and only PostgreSQL 18 names the action. |
| 4 | `test_tou_schema.py::test_a_draft_can_be_edited_and_deleted_after_its_bands_are_removed` | Same as #2 (`tou_time_bands_tou_schedule_version_id_fkey`, `'r'`). |
| 3, 5 (+2 more) | `test_spatial_filter`, `test_grace_api` (`KeyError: 'version_no'`); also seen in `test_entries_api` (`KeyError: 'id'`) and `test_anomalies_api` (`401 == 200`) | A scratch pytest plugin (kept outside the repo) logged the cause of each unexpected 401: `ImmatureSignatureError: The token is not yet valid (iat)`, with `iat` 0.5 to 1 s **after** the decode-time clock. A clock probe measured a **1.2 s backward step** of the WSL2 wall clock within 40 s. No test fakes the clock. PyJWT checks `iat` with zero leeway, so a token minted just before a backward step is refused until the clock catches up. |

One unexplained occurrence: in the first probe run, one `test_anomalies_api` failure left no decode log. That probe version did not record login failures. It did not recur in more than 30 later targeted runs or in the two full runs.

## Work completed
| File | Change |
|---|---|
| `backend/app/core/security.py` | `CLOCK_SKEW_LEEWAY = timedelta(seconds=5)`, passed to `jwt.decode(leeway=...)`. Fixed, not configurable (owner decision). Side effect: an access token stays valid up to 5 s past `exp`. |
| `backend/tests/unit/test_security.py` | New test: `iat` 2 s ahead and `exp` 2 s past are accepted; 30 s ahead and 30 s past are rejected; the constant is 5 s. |
| `backend/tests/integration/test_operational_schedule_schema.py`, `test_tou_schema.py` | Assert the named FK in the error and `confdeltype = 'r'` from `pg_constraint`, independent of the PostgreSQL version. |
| `backend/tests/integration/test_metrics_endpoint.py` | Blank the `route="..."` label values before the "password" check. The token check is unchanged. |
| `docs/security.md`, `docs/development_status.md`, `CLAUDE.md` §10 | Documentation. |

## Database impact
None. No migration, schema, grant or role change. The full suite ran on `bpms_test` only, including `test_migrations`, which downgrades to base and upgrades again as usual.

## Verification (real outputs)
| Command / check | Result |
|---|---|
| `uv run pytest` (full; `TEST_DATABASE_URL` and `TEST_DB_ADMIN_URL` set) | **1244 passed, 0 failed, 22 errors**. All 22 errors are least-privilege fixture setup: `password authentication failed for user "postgres"` |
| `uv run pytest --deselect tests/integration/test_least_privilege_role.py` | **1243 passed, 0 failed** |
| The 5 affected files, in the order that broke #1 | 58 passed |
| `uv run pytest tests/unit/test_security.py` | 6 passed |
| ruff on changed files | No new findings (pre-existing: S608 in the two schema tests, I001 in `test_security.py`, identical to HEAD) |
| mypy `app/core/security.py` | no issues |

## Mutation testing
7 mutants, **7 killed**: delete action `'r'` changed to `'a'` (both FK tests); a different constraint name; a `password="..."` label injected outside `route`; the token injected into the body; leeway removed; leeway widened to 60 s. Originals restored.

## Not verified
- The least-privilege module (23 tests) in this run: the `postgres` password in `~/.bpms-test-env` (unchanged since 2026-12-08 16:23) is now refused by the server, although Stage 1 passed with it. The likeliest explanation is that the `postgres` password was changed after Stage 1. This needs the owner; no workaround was attempted.
- `ruff format` was not applied: the touched files were not format-clean before (LINT decision: no reformatting of untouched lines).
- The frontend (Stage 5) and `verify-all.sh` (Stage 4).

## Risks and assumptions
- The leeway also extends `exp` by up to 5 s. That is negligible against the 15-minute lifetime and covers clock steps up to 5 s. Larger steps would still refuse fresh tokens briefly.
- The metrics check relies on route labels being templates. The same test still asserts that raw paths (`/pbs/999999`) never appear.

## Remaining work
1. Owner: fix or confirm the `postgres` admin password in `~/.bpms-test-env`, then re-run `uv run pytest tests/integration/test_least_privilege_role.py -v` (expected 23 passed).
2. Still open from Stage 1: rotate the exposed `bpms_app` password, remove the 3 old log lines, remove `backend/users.txt`.
3. Next: Stage 3 (migrations).
