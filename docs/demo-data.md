# Synthetic demo data (development only)

`backend/scripts/seed_demo.py` fills a **throwaway development database** with clearly labelled **synthetic** data, so the screens
can be tried and the end-to-end tests have something to work on. It says nothing about real feeders, PBS, demand, or forecast
accuracy.

**Status: the orchestration is unit-tested against a fake database gateway; the SQL has never been executed against PostgreSQL.**
Run it once on a fresh development database and report any error (it is part of stage F0).

## Run it
```powershell
cd backend
uv run alembic upgrade head                     # roles must exist
$env:APP_ENV = "development"                    # must be set in the process environment, not only in .env
uv run python -m scripts.seed_demo --dry-run    # shows what would be created; needs no database
uv run python -m scripts.seed_demo              # creates it; prints the sign-in accounts once
```
Options: `--days N` (7..400, default 70), `--with-demo-geography` (placeholder map positions, see below), `--approve-demo-target`
(see below), `--seed N` (different random values), `--today YYYY-MM-DD`.

## Safety rules
* Refuses unless `APP_ENV=development` is **explicitly** set in the process environment (the application's own default is
  `development`, which is why the setting is not trusted) **and** the database host is `localhost`, `127.0.0.1`, `::1` or `db`.
* Only inserts. The single exceptions are two guarded `UPDATE`s of rows it has just created (optional geography, optional demo-target
  approval). It never deletes. If demo data already exists it refuses; recreate the development database for a clean start.
* Everything is named `DEMO...`; user emails end in `@demo.invalid` (a reserved domain that can never be a real mailbox).
* Passwords are random, printed once, and stored only as Argon2 hashes.
* One audit-log row (`demo.seed`) records that it ran.

## What it creates
| Thing | Detail |
|-------|--------|
| 2 zones, 3 PBS, 2 grids, 6 feeders | PBS 1 and 2 are in zone 1, PBS 3 in zone 2 |
| 7 assignments | **Grid DEMO-G1 serves PBS in both zones** (feeder 3 -> PBS 3). Feeder G1F4 is **reassigned half-way through the history** (ends the day before, next starts the day after: adjacent, inclusive) |
| 8 users | one SUPER_ADMIN; an admin and an operator for each PBS; one viewer (PBS 1) |
| ~9,850 hourly entries | 70 days, hourly, per feeder. Statuses by age: yesterday DRAFT, the day before SUBMITTED, then APPROVED, the oldest 10 days LOCKED |
| Deliberate gaps | about 2% of hours are missing, and one whole feeder-day, so completeness and missing-data reports show something |
| 1 demo target definition | `DEMO-synthetic-demand` v1, DERIVED official formula (local generation + received + load shed + loss; never `demand_mw`, DEM-1c), sum across feeders, **DRAFT** unless `--approve-demo-target` |

## Things to be aware of
* **Demand is not defined by the demo.** The four measured columns are generated independently; no row satisfies
  `demand = received + local + loadshed` by construction (a test enforces this). The business has not confirmed how demand is
  defined, and the demo must not suggest an answer.
* **The demo target is a DRAFT by default.** Approve it yourself on the Targets screen (the realistic flow, including choosing the hour
  convention), or pass `--approve-demo-target` to approve it as `DEMO ONLY`. Either way it is not a business decision; never carry
  it into a database with real data.
* **Geography is opt-in** (`--with-demo-geography`): five placeholder positions and two areas so the map has something to draw. They are
  invented positions, not real office or substation locations.
* Training and promotion are not run by the seed. With an approved demo target, use the Training and Models screens (and the worker:
  `uv run python -m workers.main --types TRAIN`) to produce a candidate and promote it with criteria you choose.
* Entries are inserted directly with workflow metadata consistent with each status; the usual revision trigger still writes revision 1
  for each, stamped at seeding time.
