# Task 9, part 1: U-1 backfill of legacy entry periods; hour-ending refused in ML targets (2026-12-09)

Decisions applied (docs/decisions.md): U-1 (a legacy `entry_hour` H is the period H:00 to H+1:00 Asia/Dhaka, the same as new data),
U-2 (the schedule convention is authoritative; ML target conventions must not reinterpret entries), U-7 (nothing is assigned
automatically).

## Migration 0034 `entry_period_backfill` (Alembic head 0034)
* Every entry whose period columns are NULL gets the period ck_entry_period_gate already allows:
  * `period_start_at` = entry_date + entry_hour in Asia/Dhaka, and `period_end_at` = start + 1 h;
  * `operational_date = entry_date` and `period_number = entry_hour + 1`;
  * `schedule_version_id` = STANDARD-60-BEGINNING v1. The migration refuses to run if that version is missing or has other
    parameters;
  * `first_recorded_at = created_at`, the row's own time, never the migration time;
  * `is_late` stays false, and no late reason is invented.
* Provenance column `period_backfilled`:
  * It is true only for these rows. The services never set it; an INSERT claiming it is refused by
    `trg_entries_period_provenance`, and the CHECK `ck_entry_backfill_has_period` also applies.
  * It can become true only together with the first filling of the period. After that it never changes (extended
    `trg_entry_period_guard`).
* What the backfill leaves unchanged:
  * values, statuses, legacy fields, revisions (the revision trigger writes none) and `updated_at`;
  * no PBS gets an operational schedule assignment.
  * Only the `updated_at` trigger is switched off for the UPDATE, inside the migration transaction. Every guard trigger stays on.
* The migration fails if any row is left without a period.
* The downgrade undoes exactly the backfilled rows, `updated_at` included.
* Not changed:
  * The columns stay nullable, because legacy-only writers (seed scripts, test fixtures) still insert without a period.
  * The partial unique index stays partial.
  * The legacy unique constraint stays.
  * Making the columns NOT NULL belongs to the gate relaxation (Task 10).

## U-1/U-2 in forecasting
* `app/ml/target.py` adds `DECIDED_HOUR_CONVENTION = HOUR_BEGINNING`, `ALLOWED_HOUR_CONVENTIONS` and `check_hour_convention`.
* HOUR_ENDING is refused (422, the message names U-1) in five places:
  * target create and update;
  * approval;
  * the data-quality override;
  * a target that already records it;
  * the training gate (`assert_trainable`, 409).
* The enum value stays so that old rows remain readable.
* The frontend contract now exports only HOUR_BEGINNING, so the approval dialog, the target form and the quality explorer offer
  only that. The approval dialog says why.

## Evidence (WSL2, PostgreSQL 16.16, `bpms_test`, by the assistant)
* `tests/integration/test_entry_period_backfill.py` (2 tests):
  * The fixture: 3 PBS, a feeder reassigned between two of them, legacy hours 0, 12 and 23, an approved legacy row, and one row
    written the new way.
  * Checks: exact hour-beginning instants; the new row is untouched; nothing else changes and no revision is written; the four
    verification queries of the data-model plan return 0; no schedule assignment is created; the downgrade is an exact undo;
    the provenance cannot be claimed or rewritten.
  * A mutant that leaves the `updated_at` trigger on was caught.
  * The test removes its own committed rows. The first draft tried a downgrade to base, which 0025 refuses while revisions hold
    receive times; the leftover test rows in `bpms_test` were removed with the new cleanup function.
* Updated tests: `test_target_definitions_api.py`, `tests/unit/test_ml_target_and_gate.py`, `frontend/src/lib/targets.test.ts`,
  `TargetsPage.test.tsx`.
* Results: full backend suite 1392 passed, 0 failed (the 22 errors are `test_least_privilege_role.py`, whose `postgres` admin login is refused, the same exclusion as the baseline); backend unit tests 1014 passed; frontend typecheck and lint clean;
  test:core 379/380 (the `.gitignore` item in HEAD); test:ui 289/289; build ok, 150.8 kB gzip; contract and docs up to date.

## Applied to the dev database (2026-12-09, owner-approved, by the assistant as the `bpms` owner login)
`bpms` 0033 -> 0034:
* 9,851 entries, from 2026-09-29 to 2026-12-07, now have periods, and all 9,851 are marked `period_backfilled`.
* The revision count is unchanged at 9,851.
* A checksum over the id, `updated_at`, status and received MW of every entry is identical before and after.
* The operational schedule assignments are still the 2 that existed.
* Verification queries all return 0: legacy-field mismatch, wrong instant, duplicate period, `first_recorded_at <> created_at`,
  late rows.
* `scripts.db_grants --verify`: "least-privilege role verified". No grant change was needed, and the `bpms_app` password was not
  touched.

## Remaining in Task 9
* Move ML extraction, the anomaly scan and scoring from `entry_date`/`entry_hour` to the period instants, with a golden test
  showing the dataset is unchanged under the approved profile.
* Add a grep guard that shrinks the `entry_hour` allowlist.
* Decide how legacy-only writers (seed_demo) fill periods: a compatibility trigger or a code change.
