"""effective-dated feeder to PBS assignments

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


def _run(*statements: str) -> None:
    # One statement per execute: avoids multi-statement problems with the driver.
    for s in statements:
        op.execute(sa.text(s))


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _run(
        # Date boundaries are INCLUSIVE: [effective_from, effective_to]; NULL effective_to = open-ended.
        """CREATE TABLE feeder_pbs_assignments (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          feeder_id bigint NOT NULL REFERENCES feeders(id) ON DELETE RESTRICT,
          pbs_id bigint NOT NULL REFERENCES pbs(id) ON DELETE RESTRICT,
          effective_from date NOT NULL, effective_to date,
          created_by bigint REFERENCES users(id), updated_by bigint REFERENCES users(id),
          created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT ck_assignment_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
          CONSTRAINT uq_assignment_id_feeder_pbs UNIQUE (id, feeder_id, pbs_id),
          CONSTRAINT ex_feeder_assignment_no_overlap EXCLUDE USING gist (
            feeder_id WITH =, daterange(effective_from, effective_to, '[]') WITH &&))""",
        "CREATE INDEX ix_assignments_pbs_from ON feeder_pbs_assignments (pbs_id, effective_from)",
        """CREATE FUNCTION trg_assignment_guard() RETURNS trigger AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            IF EXISTS (SELECT 1 FROM hourly_power_entries WHERE assignment_id = OLD.id) THEN
              RAISE EXCEPTION USING MESSAGE = 'assignment has measurements and cannot be deleted',
                ERRCODE = 'restrict_violation';
            END IF;
            RETURN OLD;
          END IF;
          IF EXISTS (SELECT 1 FROM hourly_power_entries e
                     WHERE e.assignment_id = NEW.id
                       AND (e.entry_date < NEW.effective_from
                            OR (NEW.effective_to IS NOT NULL AND e.entry_date > NEW.effective_to))) THEN
            RAISE EXCEPTION USING
              MESSAGE = 'new assignment range would exclude existing measurements',
              ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql""",
        "CREATE TRIGGER trg_assignments_updated_at BEFORE UPDATE ON feeder_pbs_assignments "
        "FOR EACH ROW EXECUTE FUNCTION set_updated_at()",
    )
    # The function body references hourly_power_entries (resolved at run time); the trigger that
    # uses it is attached in 0005, after that table exists.


def downgrade() -> None:
    _run("DROP FUNCTION trg_assignment_guard()", "DROP TABLE feeder_pbs_assignments")
