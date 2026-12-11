"""Migration 0038 against a real PostgreSQL: loss_mw flags become storable, demand_mw history stays valid, and the downgrade refuses
while a loss_mw flag exists (committed rows on the THROWAWAY database, purged afterwards)."""

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from tests.integration.conftest import URL, Seed, alembic_config, expect_db_error
from tests.integration.test_entry_period_backfill import _purge

INSERT = (
    "INSERT INTO anomaly_detections (pbs_id, feeder_id, measure, rule, ts_start, ts_end, observed, expected, score, "
    "detector_version, parameters) VALUES (:p, :f, :m, 'SPIKE', :ts, :ts, 200, 50, 12.5, 'robust-mad-1', CAST('{}' AS jsonb))"
)


def test_0038_widens_the_measure_check_and_guards_its_downgrade(migrated: None) -> None:
    cfg = alembic_config()
    engine = create_engine(URL)  # type: ignore[arg-type]
    try:
        with engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM anomaly_detections")).scalar_one() == 0, (
                "needs an empty test database"
            )
        command.downgrade(cfg, "0037")
        with engine.begin() as c:
            seed = Seed(c)
            p, f = seed.pbs(seed.zone()), seed.feeder(seed.grid())
            c.execute(
                text(INSERT), {"p": p, "f": f, "m": "demand_mw", "ts": "2026-01-01T00:00:00Z"}
            )  # pre-0038 history
        with engine.begin() as c:
            assert "ck_anomaly_measure" in expect_db_error(
                c, INSERT, {"p": p, "f": f, "m": "loss_mw", "ts": "2026-01-01T01:00:00Z"}
            )

        command.upgrade(cfg, "0038")
        with engine.begin() as c:
            c.execute(text(INSERT), {"p": p, "f": f, "m": "loss_mw", "ts": "2026-01-01T01:00:00Z"})
            assert (
                c.execute(
                    text("SELECT count(*) FROM anomaly_detections WHERE measure = 'demand_mw'")
                ).scalar_one()
                == 1
            )
            assert "ck_anomaly_measure" in expect_db_error(
                c, INSERT, {"p": p, "f": f, "m": "unknown_mw", "ts": "2026-01-01T02:00:00Z"}
            )
        with pytest.raises(RuntimeError, match="loss_mw anomaly flags exist"):
            command.downgrade(cfg, "0037")
        with engine.connect() as c:
            assert (
                c.execute(text("SELECT count(*) FROM anomaly_detections")).scalar_one() == 2
            )  # nothing removed by the refusal
    finally:
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            c.execute(text("ALTER TABLE anomaly_detections DISABLE TRIGGER USER"))
            c.execute(text("DELETE FROM anomaly_detections"))
            c.execute(text("ALTER TABLE anomaly_detections ENABLE TRIGGER USER"))
        _purge(engine)
        engine.dispose()
