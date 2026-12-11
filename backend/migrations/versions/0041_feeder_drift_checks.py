"""GF revision 2: drift checks for feeder models (GF-11, GF-14).

PBS-level models are retired (GF-11); the models that forecast are FEEDER models, so the advisory drift check must cover them.
`model_drift_checks` gets the one-subject shape migration 0040 gave runs, models and forecasts:

* `feeder_id` (FK feeders, RESTRICT) is added; `pbs_id` becomes nullable; `ck_drift_one_subject` requires exactly one of the two.
  Existing rows are all PBS rows and are not rewritten.
* The immutability guard (0017) also keeps `feeder_id` unchanged.
* `ix_drift_checks_feeder (feeder_id, check_date DESC)` mirrors `ix_drift_checks_pbs`.

Downgrade REFUSES while any feeder drift check exists (checks are never deleted); otherwise it restores 0040 exactly.

Revision ID: 0041
Revises: 0040
"""

from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def _guard(extra: str) -> str:
    return f"""CREATE OR REPLACE FUNCTION trg_drift_check_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'model_drift_checks rows cannot be deleted';
  END IF;
  IF OLD.result_status <> 'CHECK_FAILED' THEN
    RAISE EXCEPTION 'model_drift_checks: an assessed result is final';
  END IF;
  IF NEW.id IS DISTINCT FROM OLD.id
     OR NEW.model_version_id IS DISTINCT FROM OLD.model_version_id
     OR NEW.target_definition_id IS DISTINCT FROM OLD.target_definition_id
     OR NEW.pbs_id IS DISTINCT FROM OLD.pbs_id{extra}
     OR NEW.check_date IS DISTINCT FROM OLD.check_date THEN
    RAISE EXCEPTION 'model_drift_checks: the identity of a check cannot change';
  END IF;
  RETURN NEW;
END $$"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql(
        "ALTER TABLE model_drift_checks ADD COLUMN feeder_id bigint REFERENCES feeders(id) ON DELETE RESTRICT"
    )
    c.exec_driver_sql("ALTER TABLE model_drift_checks ALTER COLUMN pbs_id DROP NOT NULL")
    c.exec_driver_sql(
        "ALTER TABLE model_drift_checks ADD CONSTRAINT ck_drift_one_subject CHECK ((pbs_id IS NULL) <> (feeder_id IS NULL))"
    )
    c.exec_driver_sql("CREATE INDEX ix_drift_checks_feeder ON model_drift_checks (feeder_id, check_date DESC)")
    c.exec_driver_sql(_guard("\n     OR NEW.feeder_id IS DISTINCT FROM OLD.feeder_id"))


def downgrade() -> None:
    c = op.get_bind()
    n = c.exec_driver_sql("SELECT count(*) FROM model_drift_checks WHERE feeder_id IS NOT NULL").scalar_one()
    if n:
        raise RuntimeError(
            f"0041 refused: model_drift_checks holds {n} feeder drift check(s); drift checks are never deleted by a "
            "downgrade. Nothing was changed."
        )
    c.exec_driver_sql(_guard(""))
    c.exec_driver_sql("DROP INDEX ix_drift_checks_feeder")
    c.exec_driver_sql("ALTER TABLE model_drift_checks DROP CONSTRAINT ck_drift_one_subject")
    c.exec_driver_sql("ALTER TABLE model_drift_checks DROP COLUMN feeder_id")
    c.exec_driver_sql("ALTER TABLE model_drift_checks ALTER COLUMN pbs_id SET NOT NULL")
