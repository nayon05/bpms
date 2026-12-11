from app.features.anomalies.rules import OPEN, REVIEW_OUTCOMES, can_review


def test_only_an_open_flag_can_be_reviewed():
    assert can_review(OPEN)
    for done in REVIEW_OUTCOMES:
        assert not can_review(done)
    assert not can_review("")


def test_outcomes_match_the_database_statuses():
    from pathlib import Path

    sql = (
        Path(__file__).resolve().parents[2] / "migrations/versions/0012_anomaly_detections.py"
    ).read_text()
    assert set(REVIEW_OUTCOMES) | {OPEN} == {"OPEN", "DISMISSED", "CONFIRMED"}
    for status in ("OPEN", "DISMISSED", "CONFIRMED"):
        assert f"'{status}'" in sql
