"""Static parity checks between app.ml.anomaly and migration 0012 (no database needed).
Real behaviour (constraints, trigger, uniqueness) is covered by tests/integration/test_anomaly_db.py."""

import re
from pathlib import Path

from app.ml.anomaly import DETECTOR_VERSION, RULES

SQL = (
    Path(__file__).resolve().parents[2] / "migrations/versions/0012_anomaly_detections.py"
).read_text()
MEASURES = ("received_from_grid_mw", "local_generation_mw", "loadshed_mw", "demand_mw")


def _check_values(name: str) -> set[str]:
    m = re.search(rf"CONSTRAINT {name} CHECK \((?:\w+ )?IN\s*\(([^)]*)\)", SQL)
    assert m, name
    return set(re.findall(r"'([^']+)'", m.group(1)))


def test_rule_check_matches_detector_rules():
    assert _check_values("ck_anomaly_rule") == set(RULES)


def test_measure_check_matches_entry_measures():
    assert _check_values("ck_anomaly_measure") == set(MEASURES)


def test_revision_chain_and_no_percent_characters():
    assert 'revision = "0012"' in SQL and 'down_revision = "0011"' in SQL
    code = SQL.split("branch_labels", 1)[1]  # the docstring above mentions the character
    assert "%" not in code  # statements go through exec_driver_sql verbatim


def test_detector_version_fits_the_column():
    assert len(DETECTOR_VERSION) <= 40


def test_guard_covers_every_evidence_column():
    guarded = set(re.findall(r"NEW\.(\w+) IS DISTINCT FROM OLD", SQL))
    table = SQL[SQL.index("CREATE TABLE anomaly_detections") : SQL.index("_GUARD")]
    columns = set(
        re.findall(r"^  (\w+) (?:bigint|varchar|timestamptz|numeric|jsonb|text)", table, re.M)
    )
    mutable = {"status", "reviewed_by", "reviewed_at", "review_note", "updated_at"}
    assert columns - mutable == guarded, (columns - mutable) ^ guarded


def test_0038_allows_every_scanned_measure_and_keeps_demand_history():
    from app.ml.anomaly_scan import SCAN_MEASURES

    m38 = (
        Path(__file__).resolve().parents[2] / "migrations/versions/0038_anomaly_loss_measure.py"
    ).read_text()
    new = set(re.findall(r"'([^']+)'", re.search(r'_NEW = "\(([^)]*)\)"', m38).group(1)))
    old = set(re.findall(r"'([^']+)'", re.search(r'_OLD = "\(([^)]*)\)"', m38).group(1)))
    assert old == set(MEASURES)  # downgrade restores exactly the 0012 check
    assert new == set(SCAN_MEASURES) | {
        "demand_mw"
    }  # demand_mw kept for flags stored before 2026-12-10
    assert 'revision = "0038"' in m38 and 'down_revision = "0037"' in m38
    assert "%" not in m38.split("branch_labels", 1)[1]
