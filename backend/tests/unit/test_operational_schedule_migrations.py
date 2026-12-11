"""Static checks of migrations 0021/0022 and their ORM mirror (Task 3). NO database is involved, so these prove only what can be
read from the files; the real constraints are exercised by tests/integration/test_operational_schedule_schema.py, which needs
PostgreSQL+PostGIS (and was NOT run when it was written)."""

import ast
import re
from pathlib import Path

from app.shared.operational_time import (
    GRACE_MINUTES,
    OPERATIONAL_TIMEZONE,
    PERIOD_MINUTES,
    STANDARD_PROFILE,
)
from scripts import db_grants as g

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = ROOT / "migrations" / "versions"
M21 = (VERSIONS / "0021_operational_schedules.py").read_text()
M22 = (VERSIONS / "0022_entry_period_columns.py").read_text()
NEW_TABLES = {
    "operational_schedules",
    "operational_schedule_versions",
    "pbs_operational_schedule_assignments",
}
ENTRY_NEW_COLUMNS = [
    "period_start_at",
    "period_end_at",
    "operational_date",
    "period_number",
    "schedule_version_id",
    "period_kind",
    "is_late",
    "late_reason",
    "first_recorded_at",
]


def part(text: str, name: str) -> str:
    """Source of upgrade() or downgrade() (the file ends with downgrade)."""
    up, down = text.split("def downgrade()")
    return up.split("def upgrade()")[1] if name == "upgrade" else down


def strings(text: str) -> str:
    return text


# ---- revision chain -----------------------------------------------------------------------------------------------
def test_the_revision_chain_is_linear_and_0021_0022_follow_0020():
    revs, downs = {}, {}
    for path in VERSIONS.glob("*.py"):
        s = path.read_text()
        rev = re.search(r'^revision = "(\w+)"', s, re.M).group(1)
        down = re.search(r'^down_revision = "(\w+)"', s, re.M)
        revs[rev] = path.name
        downs[rev] = down.group(1) if down else None
    assert downs["0021"] == "0020" and downs["0022"] == "0021"
    referenced = {d for d in downs.values() if d}
    heads = set(revs) - referenced
    assert (
        len(heads) == 1 and max(revs) in heads
    )  # exactly one head: the newest revision (later tasks add more)
    assert (
        sorted(v for v in downs.values() if v).count("0020") == 1
    )  # nobody else branches from 0020


def test_no_percent_signs_and_no_destructive_statements_in_the_upgrades():
    for text in (M21, M22):
        assert "%" not in text  # statements run through exec_driver_sql verbatim
    for name, text in (("0021", M21), ("0022", M22)):
        up = part(text, "upgrade")
        for forbidden in ("DROP ", "TRUNCATE ", "DELETE ", "UPDATE ", "RENAME ", " TYPE "):
            cleaned = up
            for allowed in (
                "BEFORE UPDATE",
                "OR UPDATE",
                "OR DELETE",
                "ON DELETE RESTRICT",
                "BEFORE TRUNCATE",
            ):
                cleaned = cleaned.replace(
                    allowed, ""
                )  # trigger events and foreign-key actions, not data changes
            assert forbidden not in cleaned, (name, forbidden)


# ---- 0021 ----------------------------------------------------------------------------------------------------------
def test_0021_creates_exactly_the_three_tables_and_alters_nothing_that_exists():
    up = part(M21, "upgrade")
    assert set(re.findall(r"CREATE TABLE (\w+)", up)) == NEW_TABLES
    assert "ALTER TABLE" not in up
    assert set(re.findall(r"INSERT INTO (\w+)", up)) == {
        "operational_schedules",
        "operational_schedule_versions",
    }
    assert "pbs_operational_schedule_assignments" not in " ".join(
        re.findall(r"INSERT INTO \w+", up)
    )  # no assignment is invented


def test_0021_gate_matches_the_pure_engine_and_the_seed_is_the_standard_profile():
    gate = re.search(
        r"CONSTRAINT ck_schedule_profile_gate CHECK \((.*?)\)\)\"\"\"", M21, re.S
    ).group(1)
    assert (
        f"timezone = '{OPERATIONAL_TIMEZONE}'" in gate
        and f"period_minutes = {PERIOD_MINUTES}" in gate
    )
    assert f"grace_minutes = {GRACE_MINUTES}" in gate and "day_start_minute = 0" in gate
    assert (
        "period_convention = 'BEGINNING'" in gate and "late_entry_policy = 'ALLOW_REASON'" in gate
    )
    assert STANDARD_PROFILE.day_start.hour * 60 + STANDARD_PROFILE.day_start.minute == 0
    seed = re.search(
        r"SELECT id, 1, ('Asia/Dhaka'.*?) FROM operational_schedules", M21, re.S
    ).group(1)
    tz, day_start, period, convention, grace, policy = [v.strip() for v in seed.split(",")[:6]]
    assert (
        tz.strip("'"),
        int(day_start),
        int(period),
        convention.strip("'"),
        int(grace),
        policy.strip("'"),
    ) == (
        STANDARD_PROFILE.timezone,
        0,
        STANDARD_PROFILE.period_minutes,
        STANDARD_PROFILE.convention.value,
        STANDARD_PROFILE.grace_minutes,
        STANDARD_PROFILE.late_entry_policy.value,
    )
    assert "schedule_key = 'STANDARD-60-BEGINNING'" in M21


def test_0021_versions_are_immutable_and_the_key_cannot_change():
    assert (
        "BEFORE UPDATE OR DELETE ON operational_schedule_versions" in M21
        and "forbid_modification()" in M21
    )
    assert "BEFORE TRUNCATE ON operational_schedule_versions" in M21
    assert "trg_schedule_key_immutable" in M21 and "BEFORE UPDATE ON operational_schedules" in M21
    assert "uq_operational_schedule_version UNIQUE (schedule_id, version_no)" in M21
    assert (
        "mod(1440, period_minutes) = 0" in M21
    )  # a whole number of periods per day (no percent operator)


def test_0021_assignments_cannot_overlap_per_pbs_and_use_inclusive_dates():
    assert "EXCLUDE USING gist" in M21 and "pbs_id WITH =" in M21
    assert "daterange(effective_from, effective_to, '[]') WITH &&" in M21
    assert "effective_to IS NULL OR effective_to >= effective_from" in M21
    assert (
        "REFERENCES pbs(id) ON DELETE RESTRICT" in M21
        and "REFERENCES operational_schedule_versions(id) ON DELETE RESTRICT" in M21
    )


def test_0021_downgrade_removes_exactly_what_the_upgrade_created():
    up, down = part(M21, "upgrade"), part(M21, "downgrade")
    assert set(re.findall(r"DROP TABLE (\w+)", down)) == set(re.findall(r"CREATE TABLE (\w+)", up))
    assert set(re.findall(r"DROP FUNCTION (\w+)", down)) == set(
        re.findall(r"CREATE FUNCTION (\w+)", up)
    )
    assert (
        down.index("pbs_operational_schedule_assignments")
        < down.index("operational_schedule_versions")
        < down.index("DROP TABLE operational_schedules")
    )  # dependants first


# ---- 0022 ----------------------------------------------------------------------------------------------------------
def test_0022_only_adds_columns_to_entries_each_nullable_or_defaulted():
    up = part(M22, "upgrade")
    assert set(re.findall(r"ALTER TABLE (\w+)", up)) == {"hourly_power_entries"}
    assert "CREATE TABLE" not in up
    block = re.search(
        r"ALTER TABLE hourly_power_entries\n\s+(ADD COLUMN.*?)\"\"\"\)", up, re.S
    ).group(1)
    cols = re.findall(r"ADD COLUMN (\w+) ([^,\n]+)", block)
    assert [c for c, _ in cols] == ENTRY_NEW_COLUMNS
    for name, definition in cols:
        assert "NOT NULL" not in definition or "DEFAULT" in definition, (
            f"{name}: NOT NULL without a default would fail on existing rows"
        )
    code = M22.split('"""', 2)[
        2
    ]  # after the module docstring, which names the legacy objects it leaves alone
    for legacy in (
        "uq_entry_assignment_date_hour",
        "ck_entry_hour",
        "ix_entries_pbs_date_hour",
        "trg_entry_revision",
        "trg_entry_state_guard",
        "trg_entry_within_assignment",
    ):
        assert legacy not in code, legacy  # nothing existing is touched or replaced


def test_0022_consistency_constraints_and_the_partial_unique_index():
    for name in (
        "ck_entry_period_complete",
        "ck_entry_period_order",
        "ck_entry_period_number",
        "ck_entry_period_kind",
        "ck_entry_period_legacy",
        "ck_entry_period_gate",
        "ck_entry_late_reason",
        "fk_entry_schedule_version",
    ):
        assert f"ADD CONSTRAINT {name}" in M22, name
    assert (
        "entry_date = operational_date AND entry_hour = period_number - 1" in M22
    )  # the legacy mapping verified in Task 0A
    assert (
        f"AT TIME ZONE '{OPERATIONAL_TIMEZONE}'" in M22
        and PERIOD_MINUTES == 60
        and "interval '1 hour'" in M22
    )
    assert re.search(
        r"CREATE UNIQUE INDEX uq_entry_assignment_period ON hourly_power_entries \(assignment_id, period_start_at\)\s+"
        r"WHERE period_start_at IS NOT NULL",
        M22,
    )
    assert (
        "btrim(late_reason) <> '' AND length(late_reason) <= 500" in M22
    )  # the existing reason rule
    assert "NOT is_late OR" in M22
    assert "REFERENCES operational_schedule_versions(id) ON DELETE RESTRICT" in M22


def test_0022_guard_trigger_is_separate_and_protects_identity_and_lateness():
    assert "CREATE TRIGGER trg_entries_period_guard BEFORE UPDATE ON hourly_power_entries" in M22
    fn = re.search(r'_GUARD_FN = """(.*?)"""', M22, re.S).group(1)
    for column in (
        "period_start_at",
        "period_end_at",
        "operational_date",
        "period_number",
        "schedule_version_id",
        "period_kind",
    ):
        assert f"NEW.{column} IS DISTINCT FROM OLD.{column}" in fn, column
    assert (
        "OLD.period_start_at IS NOT NULL" in fn
    )  # a NULL identity may be filled once (backfill), never changed
    assert "NEW.is_late IS DISTINCT FROM OLD.is_late" in fn and "OLD.late_reason IS NOT NULL" in fn


def test_0022_downgrade_removes_exactly_what_the_upgrade_created():
    up, down = part(M22, "upgrade"), part(M22, "downgrade")
    constraints = set(re.findall(r"ADD CONSTRAINT (\w+)", up))
    dropped = set(re.findall(r"DROP CONSTRAINT (\w+)", down)) | set(
        re.findall(r'"(ck_\w+|fk_\w+)"', down)
    )
    assert constraints == dropped
    assert set(re.findall(r"CREATE (?:UNIQUE )?INDEX (\w+)", up)) == set(
        re.findall(r"DROP INDEX (\w+)", down)
    )
    # the guard function is defined in a module-level constant, so look at the whole file for CREATE statements
    assert set(re.findall(r"CREATE FUNCTION (\w+)", M22)) == set(
        re.findall(r"DROP FUNCTION (\w+)", down)
    )
    assert set(re.findall(r"CREATE TRIGGER (\w+)", up)) == set(
        re.findall(r"DROP TRIGGER (\w+)", down)
    )
    assert set(re.findall(r"DROP COLUMN (\w+)", down)) == set(ENTRY_NEW_COLUMNS)


# ---- ORM mirror (static substitute for the integration parity test) ---------------------------------------------------
def orm_columns(path: Path, class_name: str) -> dict[str, bool]:
    """name -> required (True when the annotation is not Optional and it is not a nullable column)."""
    tree = ast.parse(path.read_text())
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == class_name)
    out = {}
    for node in cls.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out[node.target.id] = "None" not in ast.unparse(node.annotation)
    return out


def sql_columns(create_table_sql: str) -> dict[str, bool]:
    out = {}
    for line in create_table_sql.splitlines():
        m = re.match(r"\s+(\w+) (?!CHECK|UNIQUE|FOREIGN|EXCLUDE)(\w+)", line)
        if (
            m
            and m.group(1).upper() not in {"CONSTRAINT", "PRIMARY", "REFERENCES"}
            and not line.strip().startswith("CONSTRAINT")
        ):
            out[m.group(1)] = "NOT NULL" in line or "PRIMARY KEY" in line
    return out


def create_table_block(name: str) -> str:
    return re.search(
        rf"CREATE TABLE {name} \((.*?)\n\s*CONSTRAINT|CREATE TABLE {name} \((.*?)\"\"\"\)",
        M21,
        re.S,
    ).group(0)


def test_the_new_orm_models_have_exactly_the_columns_and_nullability_of_the_migration():
    path = ROOT / "app" / "features" / "operational_schedules" / "models.py"
    mixin = {"created_at": True, "updated_at": True}
    cases = {
        "operational_schedules": ("OperationalSchedule", {}),
        "operational_schedule_versions": ("OperationalScheduleVersion", {}),
        "pbs_operational_schedule_assignments": ("PbsOperationalScheduleAssignment", mixin),
    }
    for table, (cls, extra) in cases.items():
        orm = {**orm_columns(path, cls), **extra}
        sql = sql_columns(create_table_block(table))
        assert set(orm) == set(sql), (table, sorted(set(orm) ^ set(sql)))
        for column in orm:
            assert orm[column] == sql[column], (
                f"{table}.{column}: ORM required={orm[column]} but SQL required={sql[column]}"
            )


def test_the_entry_orm_has_the_new_columns_matching_the_migration():
    orm = orm_columns(ROOT / "app" / "features" / "data_entry" / "models.py", "HourlyPowerEntry")
    m35 = (ROOT / "migrations" / "versions" / "0035_entry_period_not_null.py").read_text()
    made_not_null = set(
        re.findall(
            r'"(\w+)"', m35[m35.index("_COLUMNS = (") : m35.index(")\n", m35.index("_COLUMNS = ("))]
        )
    )
    assert made_not_null == {
        "period_start_at",
        "period_end_at",
        "operational_date",
        "period_number",
        "schedule_version_id",
        "first_recorded_at",
    }
    for line in re.findall(r"ADD COLUMN (\w+) ([^,\n]+)", part(M22, "upgrade")):
        name, definition = line
        assert name in orm, name
        expected = (
            "NOT NULL" in definition or name in made_not_null
        )  # Task 9: 0035 made the period columns NOT NULL
        assert orm[name] == expected, (
            f"{name}: nullability differs between ORM and migrations 0022/0035"
        )


def test_the_models_are_registered_for_alembic_and_drift_tests():
    registry = (ROOT / "app" / "models.py").read_text()
    for cls in (
        "OperationalSchedule",
        "OperationalScheduleVersion",
        "PbsOperationalScheduleAssignment",
    ):
        assert cls in registry


# ---- grants and scope --------------------------------------------------------------------------------------------------
def test_the_runtime_role_gets_exactly_what_the_task_5_services_write():
    # Widening any line is a deliberate decision (Task 5 admin API). Versions stay append-only: INSERT, never UPDATE/DELETE.
    assert g.GRANTS["operational_schedules"] == {g.SELECT, g.INSERT}
    assert g.GRANTS["operational_schedule_versions"] == {g.SELECT, g.INSERT}
    assert g.GRANTS["pbs_operational_schedule_assignments"] == {
        g.SELECT,
        g.INSERT,
        g.UPDATE,
        g.DELETE,
    }


ALLOWED_REFERENCES = {
    "app/models.py",
    "app/features/operational_schedules/models.py",
    "app/features/data_entry/models.py",
    "app/features/tou_schedules/models.py",  # Task 4 ORM; guarded by test_tou_schedule_migration.py
    "app/features/schedules/repository.py",
    "app/features/schedules/service.py",  # Task 5 admin API
    "app/features/schedules/schemas.py",
    "app/features/schedules/rules.py",
    "app/features/schedules/router.py",
    "app/features/schedules/service_grace.py",  # B1 global grace administration; guarded by test_grace_wiring.py
    # Task 6 entry enforcement: the entry service/repository/schemas/pure rules and the scoped read endpoint;
    # guarded by test_entry_enforcement_wiring.py and test_entry_reason_order.py
    "app/features/data_entry/service.py",
    "app/features/data_entry/repository.py",
    "app/features/data_entry/schemas.py",
    "app/features/data_entry/periods.py",
    "app/features/data_entry/summary_logic.py",  # HE-1: keys summary cells by period start
    "app/features/operational_time/service.py",
    "app/features/operational_time/schemas.py",
    # the two pure engines (no database; their own tests prove it) use these words as field names
    "app/shared/operational_time.py",
    "app/shared/tou.py",
    # Task 9: ML extraction/dataset and the anomaly scan READ the entry's period start (no schedule lookup);
    # guarded by test_entry_hour_guard.py
    "app/ml/extract.py",
    "app/ml/dataset.py",
    "app/ml/anomaly_scan.py",
    "app/features/anomalies/scan.py",
    # Task 10 stage 10d: reports build clock hours from period instants and count each feeder-day's expected
    # periods from its schedule version (READ only); guarded by test_gate_reports_api.py
    "app/features/reports/repository.py",
}
PATTERN = re.compile(
    r"operational_schedules|operational_schedule_versions|pbs_operational_schedule|OperationalSchedule|"
    r"PbsOperationalScheduleAssignment|\bschedule_version_id\b|\bperiod_start_at\b|\bperiod_end_at\b|"
    r"\bfirst_recorded_at\b|\bis_late\b|\blate_reason\b|\bperiod_kind\b"
)


def test_scope_guard_only_the_schedule_administration_feature_uses_the_operational_schedule_objects():
    # Anything new that touches these objects must extend ALLOWED_REFERENCES deliberately (Task 6 added the entry write path).
    app = ROOT / "app"
    hits = {}
    for path in app.rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if rel in ALLOWED_REFERENCES or "__pycache__" in path.parts:
            continue
        found = PATTERN.findall(path.read_text())
        if found:
            hits[rel] = sorted(set(found))
    assert hits == {}, hits
