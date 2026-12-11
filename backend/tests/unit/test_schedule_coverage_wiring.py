"""B8 (U-7): a PBS is never given a schedule automatically; the unscheduled list is a read-only view."""

import re
from pathlib import Path

from tests.unit.source_text import squash

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_the_coverage_service_only_reads_and_needs_schedules_read():
    svc = read("app/features/schedules/service.py")
    fn = svc[svc.index("def get_schedule_coverage(") :]
    assert "rules.require_read(p)" in fn
    for forbidden in (
        "db.add(",
        "db.commit(",
        "db.flush(",
        "db.delete(",
        "audit.record(",
        "set_config",
    ):
        assert forbidden not in fn, forbidden
    router = read("app/features/schedules/router.py")
    block = router[
        router.index('@router.get("/schedule-coverage"') : router.index(
            "\n\n\n", router.index('@router.get("/schedule-coverage"')
        )
    ]
    assert (
        "ReadSchedules" in block
        and "ManageSchedules" not in block
        and 'Literal["OPERATIONAL", "TOU"]' in block
    )


def test_the_counts_cover_every_pbs_and_only_the_page_is_cut():
    fn = squash(read("app/features/schedules/service.py"))
    fn = fn[fn.index(squash("def get_schedule_coverage(")) :]
    for needle in (
        "pbs_total=len(everyone)",
        "unscheduled_total=len(gaps)",
        "covered_total=len(everyone) - len(gaps)",
    ):
        assert squash(needle) in fn, needle
    assert squash("gaps[params.offset : params.offset + params.limit]") in fn
    repo = squash(read("app/features/schedules/repository.py"))
    spans = repo[repo.index(squash("def assignment_spans_by_pbs")) :]
    assert spans.count(squash("db.execute(")) == 1  # one query for all PBS, never one per PBS


def test_nothing_creates_a_schedule_assignment_except_the_explicit_administration_services():
    """U-7: creating a PBS (or anything else) must not assign a schedule. Only the schedules feature may insert assignments."""
    offenders = []
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP).as_posix()
        if rel.startswith("features/schedules/"):
            continue
        src = path.read_text(encoding="utf-8")
        if re.search(
            r"(?<!class )\b(PbsOperationalScheduleAssignment|PbsTouAssignment)\(", src
        ):  # a call, not the class definition
            offenders.append(rel)
    assert offenders == []
    pbs = "".join(p.read_text(encoding="utf-8") for p in (APP / "features/pbs").glob("*.py"))
    assert "tou_schedules" not in pbs and "operational_schedules" not in pbs
    seed = read("scripts/seed_demo.py") if (ROOT / "scripts/seed_demo.py").exists() else ""
    assert (
        "pbs_tou_schedule_assignments" not in seed
        and "pbs_operational_schedule_assignments" not in seed
    )


def test_the_assignments_are_only_inserted_from_the_four_explicit_actions():
    ops = squash(read("app/features/schedules/service.py"))
    tou = squash(read("app/features/schedules/service_tou.py"))
    assert (
        ops.count(squash("A(pbs_id=")) == 3 and tou.count(squash("A(pbs_id=")) == 3
    )  # create, change, assign-missing in each
    for src in (ops, tou):
        assert (
            src.count(squash("rules.require_manage(p)")) >= 4
        )  # every one of them needs schedules:manage
