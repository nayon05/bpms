"""zones, pbs, grids, feeders with nullable geography

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa


def _run(*statements: str) -> None:
    # One statement per execute: avoids multi-statement problems with the driver.
    for s in statements:
        op.execute(sa.text(s))


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_TS = "created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()"


def _touch(table: str) -> str:
    return (f"CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION set_updated_at()")


def upgrade() -> None:
    _run(
        f"""CREATE TABLE zones (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          code varchar(32) NOT NULL, name varchar(200) NOT NULL, {_TS},
          CONSTRAINT uq_zones_code UNIQUE (code), CONSTRAINT uq_zones_name UNIQUE (name))""",
        f"""CREATE TABLE pbs (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          zone_id bigint NOT NULL REFERENCES zones(id) ON DELETE RESTRICT,
          code varchar(32) NOT NULL, name varchar(200) NOT NULL,
          address_line varchar(500), division varchar(100), district varchar(100),
          upazila varchar(100), postal_code varchar(20),
          contact_phone varchar(50), contact_email varchar(255),
          office_point geometry(Point,4326), service_area geometry(MultiPolygon,4326),
          is_active boolean NOT NULL DEFAULT true, {_TS},
          CONSTRAINT uq_pbs_code UNIQUE (code), CONSTRAINT uq_pbs_name UNIQUE (name),
          CONSTRAINT ck_pbs_point_range CHECK (office_point IS NULL OR
            (ST_X(office_point) BETWEEN -180 AND 180 AND ST_Y(office_point) BETWEEN -90 AND 90)),
          CONSTRAINT ck_pbs_area_valid CHECK (service_area IS NULL OR ST_IsValid(service_area)))""",
        "CREATE INDEX ix_pbs_zone_id ON pbs (zone_id)",
        "CREATE INDEX ix_pbs_office_point ON pbs USING gist (office_point)",
        "CREATE INDEX ix_pbs_service_area ON pbs USING gist (service_area)",
        f"""CREATE TABLE grids (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          code varchar(32) NOT NULL, name varchar(200) NOT NULL,
          address_line varchar(500), division varchar(100), district varchar(100),
          upazila varchar(100), elevation_m numeric(8,2),
          site_point geometry(Point,4326),
          site_boundary geometry(MultiPolygon,4326),  -- physical SITE boundary, not a service/coverage area
          is_active boolean NOT NULL DEFAULT true, {_TS},
          CONSTRAINT uq_grids_code UNIQUE (code), CONSTRAINT uq_grids_name UNIQUE (name),
          CONSTRAINT ck_grids_point_range CHECK (site_point IS NULL OR
            (ST_X(site_point) BETWEEN -180 AND 180 AND ST_Y(site_point) BETWEEN -90 AND 90)),
          CONSTRAINT ck_grids_boundary_valid CHECK (site_boundary IS NULL OR ST_IsValid(site_boundary)))""",
        "CREATE INDEX ix_grids_site_point ON grids USING gist (site_point)",
        "CREATE INDEX ix_grids_site_boundary ON grids USING gist (site_boundary)",
        f"""CREATE TABLE feeders (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          grid_id bigint NOT NULL REFERENCES grids(id) ON DELETE RESTRICT,
          code varchar(32) NOT NULL, name varchar(200) NOT NULL,
          is_active boolean NOT NULL DEFAULT true, {_TS},
          CONSTRAINT uq_feeders_grid_code UNIQUE (grid_id, code))""",
        "CREATE INDEX ix_feeders_grid_id ON feeders (grid_id)",
        *[_touch(t) for t in ("zones", "pbs", "grids", "feeders")],
    )


def downgrade() -> None:
    _run("DROP TABLE feeders", "DROP TABLE grids", "DROP TABLE pbs", "DROP TABLE zones")
