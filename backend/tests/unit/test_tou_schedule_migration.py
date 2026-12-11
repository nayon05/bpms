"""Static checks of migration 0023 (TOU data model) and its ORM mirror (Task 4). NO database is involved: these prove only what
can be read from the files, plus that the SQL coverage rule - modelled here in Python - agrees with the pure engine. The real
constraints and triggers are exercised by tests/integration/test_tou_schema.py, which needs PostgreSQL+PostGIS and was NOT run
when it was written."""

import ast
import random
import re
from pathlib import Path

from app.shared.operational_time import OPERATIONAL_TIMEZONE
from app.shared.tou import (
    MINUTES_PER_DAY,
    DayType,
    ProblemKind,
    TimeBand,
    TouCategory,
    TouValidationError,
    validate_bands,
)
from scripts import db_grants as g

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = ROOT / "migrations" / "versions"
M23 = (VERSIONS / "0023_tou_schedules.py").read_text()
UP = M23.split("def downgrade()")[0].split("def upgrade()")[1]
DOWN = M23.split("def downgrade()")[1]
TABLES = {
    "tou_schedules",
    "tou_schedule_versions",
    "tou_time_bands",
    "tou_holiday_calendar_entries",
    "pbs_tou_schedule_assignments",
}


def fn(name: str) -> str:
    """Source text of a module-level SQL constant (the function bodies live outside upgrade())."""
    return re.search(rf'^{name} = """(.*?)"""', M23, re.S | re.M).group(1)


# ---- structure ---------------------------------------------------------------------------------------------------------
def test_0023_follows_0022_and_is_not_forked():
    assert re.search(r'^revision = "0023"', M23, re.M) and re.search(
        r'^down_revision = "0022"', M23, re.M
    )
    downs = [
        re.search(r'^down_revision = "(\w+)"', p.read_text(), re.M) for p in VERSIONS.glob("*.py")
    ]
    assert [d.group(1) for d in downs if d].count("0022") == 1


def test_0023_has_no_percent_sign_no_destructive_statement_and_seeds_nothing():
    assert "%" not in M23
    cleaned = UP
    for allowed in (
        "BEFORE INSERT OR UPDATE OR DELETE",
        "BEFORE UPDATE OR DELETE",
        "BEFORE INSERT OR UPDATE",
        "BEFORE UPDATE",
        "ON DELETE RESTRICT",
        "BEFORE TRUNCATE",
    ):
        cleaned = cleaned.replace(allowed, "")
    for forbidden in (
        "DROP ",
        "TRUNCATE ",
        "DELETE ",
        "UPDATE ",
        "RENAME ",
        "ALTER TABLE",
        " TYPE ",
    ):
        assert forbidden not in cleaned, forbidden
    assert (
        "INSERT INTO" not in UP
    )  # NO default Peak/Off-Peak/Super-Off-Peak ranges (or anything else) are seeded


def test_0023_creates_exactly_the_five_tables_and_nothing_existing_is_touched():
    assert set(re.findall(r"CREATE TABLE (\w+)", UP)) == TABLES
    existing = "hourly_power_entries|feeder_pbs_assignments|operational_schedule|pbs_operational|audit_logs|users|roles"
    assert not re.search(
        rf"(?:ALTER TABLE|REFERENCES|ON) (?:{existing})\b(?!_)",
        UP.replace("REFERENCES users(id)", "").replace("REFERENCES pbs(id)", ""),
    )
    assert set(re.findall(r"REFERENCES (\w+)\(", UP)) == {
        "users",
        "tou_schedules",
        "tou_schedule_versions",
        "pbs",
    }


def test_vocabularies_and_ranges_equal_the_pure_engine():
    assert set(
        re.findall(r"category IN \(([^)]*)\)", UP)[0].replace("'", "").replace(" ", "").split(",")
    ) == {c.value for c in TouCategory}
    assert set(
        re.findall(r"day_type IN \(([^)]*)\)", UP)[0].replace("'", "").replace(" ", "").split(",")
    ) == {d.value for d in DayType}
    assert (
        f"start_minute BETWEEN 0 AND {MINUTES_PER_DAY - 1}" in UP
        and f"duration_minutes BETWEEN 1 AND {MINUTES_PER_DAY}" in UP
    )
    assert f"timezone = '{OPERATIONAL_TIMEZONE}'" in UP
    assert "status IN ('DRAFT', 'ACTIVE', 'RETIRED')" in UP and "DEFAULT 'DRAFT'" in UP
    TimeBand(
        DayType.NORMAL, TouCategory.PEAK, MINUTES_PER_DAY - 1, MINUTES_PER_DAY
    )  # the engine accepts exactly these bounds ...
    for start, duration in ((MINUTES_PER_DAY, 60), (0, MINUTES_PER_DAY + 1), (0, 0), (-1, 60)):
        try:
            TimeBand(DayType.NORMAL, TouCategory.PEAK, start, duration)
        except TouValidationError:
            continue
        raise AssertionError((start, duration))  # ... and rejects what the CHECKs reject


def test_bands_are_unique_per_version_day_type_and_start_and_cannot_be_orphaned():
    assert "UNIQUE (tou_schedule_version_id, day_type, start_minute)" in UP
    assert (
        "tou_schedule_version_id bigint NOT NULL REFERENCES tou_schedule_versions(id) ON DELETE RESTRICT"
        in UP
    )
    assert "UNIQUE (tou_schedule_id, version_no)" in UP


# ---- lifecycle, coverage and immutability ----------------------------------------------------------------------------------
def test_the_version_guard_allows_only_draft_to_active_to_retired_and_checks_coverage_on_activation():
    f = fn("_VERSION_GUARD_FN")
    assert (
        "OLD.status = 'DRAFT' AND NEW.status = 'ACTIVE'" in f
        and "OLD.status = 'ACTIVE' AND NEW.status = 'RETIRED'" in f
    )
    assert f.count("AND NEW.status =") == 2  # no other transition is listed
    assert (
        "tou_version_is_covered(OLD.id, 'NORMAL')" in f
        and "tou_version_is_covered(OLD.id, 'HOLIDAY')" in f
    )
    assert "day_type = 'HOLIDAY'" in f  # HOLIDAY coverage is demanded only when HOLIDAY bands exist
    assert "OLD.status <> 'DRAFT' THEN" in f  # only a DRAFT version can be deleted
    for column in ("tou_schedule_id", "version_no", "timezone", "created_by"):
        assert f"NEW.{column} IS DISTINCT FROM OLD.{column}" in f
    assert (
        "NEW.description IS DISTINCT FROM OLD.description" in f
        and "OLD.status <> 'DRAFT' AND (NEW.description" in f
    )
    assert (
        "BEFORE UPDATE OR DELETE ON tou_schedule_versions" in UP
        and "BEFORE TRUNCATE ON tou_schedule_versions" in UP
    )
    assert (
        "(status = 'DRAFT' AND activated_at IS NULL AND activated_by IS NULL)" in UP
    )  # activation columns follow the status
    assert "status IN ('ACTIVE', 'RETIRED') AND activated_at IS NOT NULL" in UP


def test_bands_can_change_only_while_the_version_is_draft():
    f = fn("_BAND_GUARD_FN")
    assert (
        f.count("IS DISTINCT FROM 'DRAFT'") == 2
    )  # the old version (update/delete) and the new version (insert/update)
    assert "OLD.tou_schedule_version_id" in f and "NEW.tou_schedule_version_id" in f
    assert (
        "BEFORE INSERT OR UPDATE OR DELETE ON tou_time_bands" in UP
        and "BEFORE TRUNCATE ON tou_time_bands" in UP
    )


def test_the_holiday_calendar_is_append_only_with_one_active_row_per_date():
    f = fn("_HOLIDAY_GUARD_FN")
    assert "TG_OP = 'DELETE'" in f and "append-only" in f
    for column in ("holiday_date", "name", "added_by", "added_at", "add_reason"):
        assert f"NEW.{column} IS DISTINCT FROM OLD.{column}" in f
    assert (
        "OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL" in f
    )  # revoke once, and only revoke
    assert re.search(
        r"CREATE UNIQUE INDEX uq_tou_holiday_active_date ON tou_holiday_calendar_entries \(holiday_date\)\s+WHERE revoked_at IS NULL",
        UP,
    )
    assert "revoke_reason IS NOT NULL AND btrim(revoke_reason) <> ''" in UP
    assert "BEFORE TRUNCATE ON tou_holiday_calendar_entries" in UP


def test_assignments_are_inclusive_non_overlapping_and_need_an_active_version():
    assert "daterange(effective_from, effective_to, '[]') WITH &&" in UP and "pbs_id WITH =" in UP
    assert "effective_to IS NULL OR effective_to >= effective_from" in UP
    f = fn("_ASSIGNMENT_GUARD_FN")
    assert (
        "IS DISTINCT FROM 'ACTIVE'" in f
        and "only an ACTIVE TOU schedule version can be assigned" in f
    )
    assert (
        "IF TG_OP = 'INSERT' THEN" in f and "TG_OP = 'INSERT' OR" not in f
    )  # OLD is never read while inserting
    assert "BEFORE INSERT OR UPDATE ON pbs_tou_schedule_assignments" in UP


def test_triggers_never_read_old_or_new_on_an_operation_that_does_not_have_it():
    for name in ("_BAND_GUARD_FN", "_ASSIGNMENT_GUARD_FN"):
        f = fn(name)
        assert "TG_OP = 'INSERT' OR" not in f and "TG_OP <> 'INSERT' OR" not in f, name
    band = fn("_BAND_GUARD_FN")
    assert band.index("IF TG_OP <> 'INSERT' THEN") < band.index(
        "OLD.tou_schedule_version_id"
    )  # OLD only inside the guard
    assert band.index("IF TG_OP <> 'DELETE' THEN") < band.index(
        "NEW.tou_schedule_version_id"
    )  # NEW only inside the guard


def test_the_schedule_key_cannot_change():
    assert "NEW.schedule_key IS DISTINCT FROM OLD.schedule_key" in fn("_KEY_FN")
    assert "BEFORE UPDATE ON tou_schedules" in UP


# ---- the SQL coverage rule, modelled in Python, equals the pure engine -----------------------------------------------------
def sql_covered(bands: list[TimeBand], day_type: DayType) -> bool:
    """tou_version_is_covered: every minute cell 0..1439 is inside exactly one band of the day type (count <> 1 fails)."""
    return all(
        sum(
            1
            for b in bands
            if b.day_type is day_type and (m - b.start_minute + 1440) % 1440 < b.duration_minutes
        )
        == 1
        for m in range(1440)
    )


def test_the_sql_formula_is_exactly_the_one_modelled_here():
    f = fn("_COVERED_FN")
    assert (
        "generate_series(0, 1439) AS m" in f
        and "mod(m - b.start_minute + 1440, 1440) < b.duration_minutes" in f
    )
    assert (
        ") <> 1)" in f
        and "b.day_type = p_day_type" in f
        and "b.tou_schedule_version_id = p_version" in f
    )
    assert "LANGUAGE sql STABLE" in f and "%" not in f


def random_bands(rng: random.Random, day_type: DayType) -> list[TimeBand]:
    kind = rng.random()
    cats = list(TouCategory)
    if (
        kind < 0.45
    ):  # a valid partition of the circle (random cut points, rotated so bands may cross midnight)
        cuts = sorted(rng.sample(range(0, 1440), rng.randint(1, 5)))
        parts = [
            (cuts[i], (cuts[(i + 1) % len(cuts)] - cuts[i]) % 1440 or 1440)
            for i in range(len(cuts))
        ]
        return [TimeBand(day_type, rng.choice(cats), s, d) for s, d in parts]
    return [
        TimeBand(day_type, rng.choice(cats), rng.randrange(1440), rng.randint(1, 1440))
        for _ in range(rng.randint(0, 5))
    ]


def test_the_sql_coverage_rule_agrees_with_the_pure_engine_on_random_schedules():
    rng = random.Random(20261129)
    agree_true = agree_false = 0
    for _ in range(300):
        bands = random_bands(rng, DayType.NORMAL)
        engine_ok = not [
            p for p in validate_bands(bands) if p.day_type is DayType.NORMAL
        ]  # no GAP, OVERLAP or MISSING_NORMAL
        sql_ok = sql_covered(bands, DayType.NORMAL)
        assert engine_ok == sql_ok, bands
        agree_true += sql_ok
        agree_false += not sql_ok
    assert agree_true > 30 and agree_false > 30  # both outcomes were really exercised
    # HOLIDAY: engine and SQL agree on a partial set, and an absent HOLIDAY set is skipped by the guard (not demanded)
    normal = [TimeBand(DayType.NORMAL, TouCategory.PEAK, 0, 1440)]
    partial = normal + [TimeBand(DayType.HOLIDAY, TouCategory.OFF_PEAK, 0, 720)]
    assert not sql_covered(partial, DayType.HOLIDAY) and ProblemKind.GAP in {
        p.kind for p in validate_bands(partial)
    }
    assert sql_covered(
        normal + [TimeBand(DayType.HOLIDAY, TouCategory.OFF_PEAK, 600, 1440)], DayType.HOLIDAY
    )


def test_midnight_crossing_and_all_day_bands_count_as_covered_by_the_sql_rule():
    night = [
        TimeBand(DayType.NORMAL, TouCategory.SUPER_OFF_PEAK, 1380, 420),
        TimeBand(DayType.NORMAL, TouCategory.OFF_PEAK, 360, 1020),
    ]
    assert sql_covered(night, DayType.NORMAL) and not validate_bands(night)
    assert sql_covered([TimeBand(DayType.NORMAL, TouCategory.PEAK, 0, 1440)], DayType.NORMAL)
    assert not sql_covered(
        [], DayType.NORMAL
    )  # no bands at all: NORMAL missing -> activation refused


# ---- downgrade, ORM mirror, grants, scope -------------------------------------------------------------------------------------
def test_the_downgrade_removes_exactly_what_the_upgrade_created_dependants_first():
    assert set(re.findall(r"DROP TABLE (\w+)", DOWN)) == set(re.findall(r"CREATE TABLE (\w+)", UP))
    created = {re.match(r"(\w+)", x).group(1) for x in re.findall(r"CREATE FUNCTION ([^\n]+)", M23)}
    dropped = set(
        re.findall(r'"(\w+)\(', DOWN)
    )  # the downgrade lists signatures such as "trg_tou_band_guard()"
    assert created == dropped, (created, dropped)
    order = [m for m in re.findall(r"DROP TABLE (\w+)", DOWN)]
    assert order.index("pbs_tou_schedule_assignments") < order.index(
        "tou_schedule_versions"
    ) and order.index("tou_time_bands") < order.index("tou_schedule_versions") < order.index(
        "tou_schedules"
    )


def orm_columns(class_name: str) -> dict[str, bool]:
    tree = ast.parse((ROOT / "app" / "features" / "tou_schedules" / "models.py").read_text())
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == class_name)
    return {
        n.target.id: "None" not in ast.unparse(n.annotation)
        for n in cls.body
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
    }


def sql_columns(table: str) -> dict[str, bool]:
    block = re.search(rf"CREATE TABLE {table} \((.*?)\"\"\"\)", UP, re.S).group(1)
    block = re.split(r"\n\s*CONSTRAINT", block)[
        0
    ]  # column definitions only (constraints may continue over several lines)
    out = {}
    for line in block.splitlines():
        m = re.match(r"\s+(\w+) (?!CHECK|UNIQUE|FOREIGN|EXCLUDE)\w+", line)
        if m and m.group(1).upper() != "CONSTRAINT" and not line.strip().startswith("CONSTRAINT"):
            out[m.group(1)] = (
                "NOT NULL" in line
                or "PRIMARY KEY" in line
                or "DEFAULT" in line
                and "NOT NULL" in line
            )
    return out


def test_the_orm_models_mirror_the_migration_columns_and_nullability():
    cases = {
        "tou_schedules": ("TouSchedule", {}),
        "tou_schedule_versions": ("TouScheduleVersionRow", {}),
        "tou_time_bands": ("TouTimeBandRow", {}),
        "tou_holiday_calendar_entries": ("TouHolidayEntry", {}),
        "pbs_tou_schedule_assignments": (
            "PbsTouAssignment",
            {"created_at": True, "updated_at": True},
        ),
    }
    for table, (cls, extra) in cases.items():
        orm, sql = {**orm_columns(cls), **extra}, sql_columns(table)
        assert set(orm) == set(sql), (table, sorted(set(orm) ^ set(sql)))
        for column in orm:
            assert orm[column] == sql[column], (
                f"{table}.{column}: ORM required={orm[column]} SQL required={sql[column]}"
            )
    registry = (ROOT / "app" / "models.py").read_text()
    for cls, _ in cases.values():
        assert cls in registry
    assert (
        "TouScheduleVersion\n" not in registry
    )  # the ORM row is never confused with the pure engine's value object


def test_the_runtime_role_gets_exactly_what_the_task_5_services_write():
    assert g.GRANTS["tou_schedules"] == {g.SELECT, g.INSERT}
    assert g.GRANTS["tou_schedule_versions"] == {
        g.SELECT,
        g.INSERT,
        g.UPDATE,
    }  # UPDATE = activate / retire; never DELETE
    assert g.GRANTS["tou_time_bands"] == {
        g.SELECT,
        g.INSERT,
        g.DELETE,
    }  # a DRAFT's bands are replaced; never UPDATE
    assert g.GRANTS["tou_holiday_calendar_entries"] == {
        g.SELECT,
        g.INSERT,
        g.UPDATE,
    }  # UPDATE = revoke, once; never DELETE
    assert g.GRANTS["pbs_tou_schedule_assignments"] == {g.SELECT, g.INSERT, g.UPDATE, g.DELETE}


def test_only_the_schedule_administration_feature_uses_the_tou_tables():
    pattern = re.compile(
        r"tou_schedules|tou_schedule_versions|tou_time_bands|tou_holiday_calendar_entries|pbs_tou_schedule_assignments|"
        r"TouScheduleVersionRow|TouTimeBandRow|TouHolidayEntry|PbsTouAssignment|TouSchedule\b"
    )
    allowed = {
        "app/models.py",
        "app/features/tou_schedules/models.py",
        "app/shared/tou.py",  # tou.py is the DB-free pure engine
        "app/features/schedules/repository.py",
        "app/features/schedules/service_tou.py",  # Task 5 admin API
        "app/features/schedules/router_tou.py",
        "app/features/schedules/schemas.py",
        "app/features/schedules/rules.py",
        "app/features/reports/repository.py",
    }  # Task 8 TOU report: reads the assignments (read-only, never writes)
    hits = {}
    for path in (ROOT / "app").rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if (
            rel not in allowed
            and "__pycache__" not in path.parts
            and pattern.search(path.read_text())
        ):
            hits[rel] = sorted(set(pattern.findall(path.read_text())))
    assert hits == {}, hits
