"""D-09: static guards for the Ubuntu 24.04 systemd units, the production env template and the host nginx site.

Nothing here installs or starts anything (that needs root on a real host); the units are also checked with `systemd-analyze verify`
by hand. These tests keep the files consistent with the application: settings names, job types, privilege separation, hardening.
"""

import re
from pathlib import Path

from app.jobs.states import JobType

ROOT = Path(__file__).resolve().parents[3]
UNITS = ROOT / "deploy/systemd"
API = (UNITS / "bpms-api.service").read_text()
SCHEDULED = (UNITS / "bpms-worker-scheduled.service").read_text()
TRAIN = (UNITS / "bpms-worker-train.service").read_text()
BACKUP = (UNITS / "bpms-backup.service").read_text()
TIMER = (UNITS / "bpms-backup.timer").read_text()
ENV = (UNITS / "bpms.env.example").read_text()
SITE = (ROOT / "deploy/nginx/bpms.conf").read_text()


def settings_fields() -> set[str]:
    return set(re.findall(r"^    ([a-z_]+):", (ROOT / "backend/app/config.py").read_text(), re.M))


def directive(unit: str, name: str) -> list[str]:
    return re.findall(rf"^{name}=(.*)$", unit, re.M)


def test_every_service_runs_unprivileged_and_hardened():
    for name, unit in {
        "api": API,
        "scheduled": SCHEDULED,
        "train": TRAIN,
        "backup": BACKUP,
    }.items():
        assert directive(unit, "User") and directive(unit, "User")[0] != "root", name
        for line in (
            "NoNewPrivileges=yes",
            "ProtectSystem=strict",
            "ProtectHome=yes",
            "PrivateTmp=yes",
            "CapabilityBoundingSet=",
        ):
            assert re.search(rf"^{re.escape(line)}$", unit, re.M), f"{name}: {line}"


def test_the_api_is_one_local_process_that_lets_only_the_app_judge_proxies_and_writes_nothing():
    exec_start = directive(API, "ExecStart")[0]
    assert exec_start.startswith("/opt/bpms/backend/.venv/bin/uvicorn app.main:app ")
    assert (
        "--host 127.0.0.1" in exec_start
        and "--no-proxy-headers" in exec_start
        and "--workers" not in exec_start
    )
    assert directive(API, "User") == ["bpms-api"] and not directive(API, "ReadWritePaths")
    assert directive(API, "SupplementaryGroups") == ["bpms-config bpms-artifacts"]


def test_the_two_workers_split_the_job_types_without_gap_or_overlap_and_only_they_write_artifacts():
    def types(unit: str) -> list[str]:
        return directive(unit, "ExecStart")[0].split("--types ", 1)[1].split()

    assert types(TRAIN) == ["TRAIN"]
    assert sorted(types(SCHEDULED) + types(TRAIN)) == sorted(t.value for t in JobType)
    assert "FORECAST" in types(
        SCHEDULED
    )  # the forecast scheduler runs in the worker that serves FORECAST
    for unit in (SCHEDULED, TRAIN):
        assert directive(unit, "User") == ["bpms-worker"] and directive(unit, "UMask") == ["0027"]
        assert directive(unit, "ReadWritePaths") == ["/var/lib/bpms/artifacts"]
        assert directive(unit, "EnvironmentFile") == ["/etc/bpms/bpms.env"] and directive(
            unit, "KillMode"
        ) == ["mixed"]
    assert int(directive(TRAIN, "TimeoutStopSec")[0]) >= int(
        directive(SCHEDULED, "TimeoutStopSec")[0]
    )


def test_the_env_template_names_only_real_settings_and_holds_no_secret():
    names = re.findall(r"^([A-Z_]+)=", ENV, re.M)
    assert names and {n.lower() for n in names} <= settings_fields(), (
        set(n.lower() for n in names) - settings_fields()
    )
    values = dict(re.findall(r"^([A-Z_]+)=(.*)$", ENV, re.M))
    assert (
        values["ARTIFACT_GROUP_READABLE"] == "true"
        and values["ARTIFACT_DIR"] == "/var/lib/bpms/artifacts"
    )
    assert values["TRUSTED_PROXIES"] == '["127.0.0.1"]'
    assert values["DATABASE_URL"].startswith(
        "postgresql+psycopg://bpms_app:CHANGE_ME@"
    )  # runtime role, placeholder password
    assert "CHANGE_ME" in values["SECRET_KEY"] and values["METRICS_TOKEN"] == ""
    assert (
        "DATABASE_ADMIN_URL" not in values and "APP_DB_PASSWORD" not in values
    )  # the owner login stays out


def test_the_backup_runs_the_verified_script_nightly_without_any_password():
    assert directive(BACKUP, "ExecStart") == [
        "/opt/bpms/deploy/backup/backup.sh -o /var/backups/bpms -k 14 -a /var/lib/bpms/artifacts -d bpms"
    ]
    assert (
        directive(BACKUP, "ReadWritePaths") == ["/var/backups/bpms"] and "PGPASSWORD" not in BACKUP
    )
    assert directive(TIMER, "OnCalendar") == ["*-*-* 02:30:00 Asia/Dhaka"] and directive(
        TIMER, "Persistent"
    ) == ["true"]
    assert (ROOT / "deploy/backup/backup.sh").stat().st_mode & 0o111


def test_the_host_site_proxies_only_api_forwards_the_real_address_and_keeps_headers_everywhere():
    assert "proxy_pass http://127.0.0.1:8000;" in SITE and SITE.count("proxy_pass") == 1
    assert (
        "proxy_set_header X-Forwarded-For $remote_addr;" in SITE
        and "$proxy_add_x_forwarded_for" not in SITE
    )
    assert "/metrics" not in SITE and "location /health" not in SITE
    assert (
        "return 301 https://$host$request_uri;" in SITE and "ssl_protocols TLSv1.2 TLSv1.3;" in SITE
    )
    https = SITE.split("listen 443", 1)[1]
    locations = re.findall(r"^  location ([^{\n]+)\{(.*?)\n  \}", https, re.S | re.M)
    assert [name.strip() for name, _ in locations] == ["/api/", "/assets/", "= /index.html", "/"]
    for name, body in locations:
        if "add_header" in body or name.strip() == "/api/":
            assert "bpms-security-headers.conf" in body and "Strict-Transport-Security" in body, (
                name
            )
    assert (ROOT / "frontend/nginx/security-headers.conf").is_file()


def test_the_host_site_parses_on_the_nginx_of_ubuntu_24_04():
    """D-09: Ubuntu 24.04 ships nginx 1.24, which rejects the separate `http2 on;` directive (nginx >= 1.25.1). HTTP/2 is a
    listen flag on both TLS listeners instead (checked with nginx 1.24.0 `nginx -t` and a real HTTP/2 request, 2026-12-11)."""
    directives = [line.split("#", 1)[0].strip() for line in SITE.splitlines()]
    assert not any(re.match(r"http2\s", d) for d in directives)
    assert "listen 443 ssl http2;" in directives and "listen [::]:443 ssl http2;" in directives


def test_the_docs_describe_the_install():
    docs = (ROOT / "docs/deployment.md").read_text()
    for needle in (
        "Ubuntu 24.04 production install (D-09)",
        "deploy/systemd/",
        "bpms.env.example",
        "deploy/nginx/bpms.conf",
        "bpms-backup.timer",
        "ARTIFACT_GROUP_READABLE=true",
        "bpms-security-headers.conf",
    ):
        assert needle in docs, needle
