"""Static guards for the deployment files (compose, Dockerfiles, nginx, backup scripts, DB-role tool).

Nothing here builds an image or starts a container; these tests keep the files consistent with the application and with
each other (settings names, file paths, privilege separation, refusal guards) so a careless edit fails in CI, not in production.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
COMPOSE = (ROOT / "docker-compose.yml").read_text()


def settings_fields() -> set[str]:
    return set(re.findall(r"^    ([a-z_]+):", (BACKEND / "app/config.py").read_text(), re.M))


def block(text: str, header: str) -> str:
    """The lines nested under `header`: everything up to the next non-blank line indented no deeper than the header itself."""
    start = text.index(header)
    header_line = text[start:].lstrip("\n").split("\n")[0]
    indent = len(header_line) - len(header_line.lstrip(" "))
    out: list[str] = []
    for line in text[start:].lstrip("\n").split("\n")[1:]:
        if line.strip() and (len(line) - len(line.lstrip(" "))) <= indent:
            break
        out.append(line)
    return "\n".join(out)


def service(name: str) -> str:
    return block(COMPOSE, f"\n  {name}:\n")


# ---------------------------------------------------------------------------------------------------- compose


def test_published_ports_are_loopback_only_by_default():
    ports = re.findall(
        r'^\s+- "(\d[^"]*:\d+)"', COMPOSE, re.M
    )  # every published port, with or without a host address
    assert len(ports) == 2, ports  # db and web, nothing else
    assert all(p.startswith("127.0.0.1:") for p in ports), f"published on every interface: {ports}"


def test_images_are_pinned_and_no_secret_is_a_literal():
    assert ":latest" not in COMPOSE
    assert re.search(r"image: postgis/postgis:\d", COMPOSE)
    for key in re.findall(r"^\s+([A-Z_]*(?:PASSWORD|SECRET)[A-Z_]*):\s*(.*)$", COMPOSE, re.M):
        assert "${" in key[1], (
            f"{key[0]} must come from the environment, not be written in the file"
        )


def test_the_runtime_services_use_the_restricted_role_and_the_owner_is_only_for_migrations_and_grants():
    runtime = block(COMPOSE, "x-runtime-env: &runtime-env")
    assert "bpms_app:" in runtime and "//bpms:" not in runtime
    assert re.search(r"x-owner-url: &owner-url postgresql\+psycopg://bpms:", COMPOSE)
    assert "*owner-url" in service("migrate") and "*owner-url" in service("grants")
    for name in ("api", "worker", "web"):
        assert "*owner-url" not in service(name), f"{name} must not hold the owner credentials"
    assert "*runtime-env" in service("api") and "*runtime-env" in service("worker")


def test_every_runtime_variable_is_a_real_setting():
    names = re.findall(r"^  ([A-Z_]+):", block(COMPOSE, "x-runtime-env: &runtime-env"), re.M)
    assert names
    unknown = [n for n in names if n.lower() not in settings_fields()]
    assert unknown == [], f"not Settings fields (would be silently ignored): {unknown}"
    for n in re.findall(r"^      ([A-Z_]+):", service("worker"), re.M):
        assert n.lower() in settings_fields() or n in {"DATABASE_URL"}, n


def test_startup_order_is_migrate_then_grants_then_api_and_worker_then_web():
    assert "service_healthy" in service("migrate") and "db:" in service("migrate")
    assert "migrate:" in service("grants") and "service_completed_successfully" in service("grants")
    for name in ("api", "worker"):
        assert "grants:" in service(name) and "service_completed_successfully" in service(name)
    assert "api:" in service("web") and "service_healthy" in service("web")


def test_the_stack_is_opt_in_so_the_development_workflow_is_unchanged():
    for name in ("migrate", "grants", "api", "worker", "web"):
        assert 'profiles: ["stack"]' in service(name), name
    assert "profiles" not in service("db")
    # compose interpolates the whole file: a stack-only `:?` would break `docker compose up -d db`
    stack_only = COMPOSE.split("services:", 1)[0] + "".join(
        service(n) for n in ("migrate", "grants", "api", "worker", "web")
    )
    assert "APP_DB_PASSWORD:?" not in stack_only and "SECRET_KEY:?" not in stack_only
    assert "DB_PASSWORD:?" in service("db")


def test_the_worker_has_no_http_healthcheck_and_the_api_cannot_write_artifacts():
    assert re.search(r"healthcheck:\s*\n\s+disable: true", service("worker"))
    assert re.search(r"artifacts:/var/bpms/artifacts:ro", service("api"))
    assert re.search(r"artifacts:/var/bpms/artifacts\s*$", service("worker"), re.M)
    assert "stop_grace_period" in service("worker")


def test_trusted_proxies_matches_the_compose_network():
    subnet = re.search(r"subnet: (\d+\.\d+\.\d+\.\d+/\d+)", COMPOSE).group(1)  # type: ignore[union-attr]
    assert f"TRUSTED_PROXIES: '[\"{subnet}\"]'" in COMPOSE


# ------------------------------------------------------------------------------------------------ Dockerfiles


def copy_sources(dockerfile: Path) -> list[str]:
    out = []
    for line in dockerfile.read_text().splitlines():
        m = re.match(r"COPY (?!--from)(.+)", line)
        if m:
            parts = m.group(1).split()
            out += [p for p in parts[:-1]]
    return out


def test_backend_dockerfile_builds_from_files_that_exist_and_runs_unprivileged():
    df = BACKEND / "Dockerfile"
    text = df.read_text()
    for src in copy_sources(df):
        assert list(BACKEND.glob(src)) or src.endswith("*"), f"COPY source missing: {src}"
    assert re.search(r"^FROM python:3\.12-slim-bookworm", text, re.M) and ":latest" not in text
    assert "uv==" in text  # pinned installer
    assert text.index("USER bpms") < text.index("CMD [")
    assert "chmod 700 /var/bpms/artifacts" in text and "HEALTHCHECK" in text
    assert not re.search(r"^(ARG|ENV)\s+\w*(PASSWORD|SECRET|TOKEN)", text, re.M | re.I)
    assert "app.main:app" in text and (BACKEND / "app/main.py").exists()


def test_frontend_dockerfile_never_passes_an_empty_vite_value_and_serves_with_unprivileged_nginx():
    df = ROOT / "frontend" / "Dockerfile"
    text = df.read_text()
    for src in copy_sources(df):
        assert (ROOT / "frontend" / src).exists() or src in {".", "package-lock.json"}, src
    assert "npm ci" in text and "nginxinc/nginx-unprivileged:" in text and ":latest" not in text
    assert not re.search(r"^ENV\s+VITE_", text, re.M)  # "" would defeat the app's `?? default`
    assert (
        text.count('if [ -n "${VITE_MAP_TILE_URL}" ]') == 1
        and text.count('if [ -n "${VITE_MAP_ATTRIBUTION}" ]') == 1
    )
    assert "ARG VITE_API_BASE_URL=/api/v1" in text


def test_dockerignores_keep_secrets_and_dependencies_out_of_the_build_context():
    for d in ("backend", "frontend"):
        ign = (ROOT / d / ".dockerignore").read_text().split()
        assert ".env" in ign and ".env.*" in ign
    assert (
        ".venv/" in (BACKEND / ".dockerignore").read_text()
        and "node_modules/" in (ROOT / "frontend/.dockerignore").read_text()
    )


# ------------------------------------------------------------------------------------------------------ nginx

NGINX = (ROOT / "frontend/nginx/default.conf").read_text()
HEADERS = (ROOT / "frontend/nginx/security-headers.conf").read_text()


def locations() -> dict[str, str]:
    out = {}
    for m in re.finditer(r"location (=? ?\S+) \{(.*?)\n  \}", NGINX, re.S):
        out[m.group(1).strip()] = m.group(2)
    return out


def test_every_nginx_location_that_sets_its_own_header_repeats_the_security_headers():
    locs = locations()
    assert {"/api/", "= /healthz", "/assets/", "= /index.html", "/"} <= set(locs)
    for name, body in locs.items():
        if "add_header" in body or name == "/api/":
            assert "security-headers.conf" in body, (
                f"location {name} would lose the security headers (add_header is not inherited)"
            )
    assert "include /etc/nginx/snippets/security-headers.conf;" in NGINX.split("location", 1)[0]


def test_nginx_forwards_the_real_client_address_and_does_not_trust_a_client_supplied_one():
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in NGINX
    assert "$proxy_add_x_forwarded_for" not in NGINX
    assert "proxy_pass http://api:8000;" in NGINX and "server_tokens off;" in NGINX
    assert "try_files $uri /index.html;" in NGINX and "return 200" in NGINX


def test_security_headers_ship_the_csp_in_report_only_mode_with_the_documented_policy():
    assert "Content-Security-Policy-Report-Only" in HEADERS and "frame-ancestors 'none'" in HEADERS
    assert "object-src 'none'" in HEADERS and "connect-src 'self'" in HEADERS
    assert (
        re.search(r'add_header Content-Security-Policy "', HEADERS) is None
    )  # not enforcing until checked in a browser
    docs = (ROOT / "docs/deployment.md").read_text()
    assert "default-src 'self'; script-src 'self'" in docs


# --------------------------------------------------------------------------------------------- backup scripts

BACKUP = ROOT / "deploy/backup"


def script_code(name: str) -> str:
    """The script without comments, help blocks and doc lines, so a word in the documentation cannot satisfy a check."""
    out, in_help = [], False
    for line in (BACKUP / name).read_text().splitlines():
        stripped = line.lstrip()
        if stripped.startswith("<#"):
            in_help = True
        if not in_help and not stripped.startswith("#"):
            out.append(line)
        if "#>" in stripped:
            in_help = False
    return "\n".join(out)


def test_backup_scripts_never_take_a_password_on_the_command_line():
    for name in ("backup.ps1", "backup.sh", "restore-check.ps1", "restore-check.sh"):
        text = (BACKUP / name).read_text()
        code = "\n".join(
            line for line in text.splitlines() if not line.lstrip().startswith(("#", "<#", "*"))
        )
        assert not re.search(r"PGPASSWORD\s*=\s*\S", code), name
        assert " -W" not in code and "--password" not in code, name


def test_backups_are_verified_after_writing_and_checksummed_and_carry_no_ownership():
    for name in ("backup.ps1", "backup.sh"):
        text = script_code(name)
        assert re.search(r"pg_dump --format=custom --no-owner --no-privileges --file", text), name
        assert "pg_restore --list" in text, name
        assert (
            "Get-FileHash -Algorithm SHA256" if name.endswith(".ps1") else "sha256sum"
        ) in text, name  # a real checksum, not just a file name
    ps = (BACKUP / "backup.ps1").read_text()
    assert ps.index("-match '^bpms-") < ps.rindex(
        "Remove-Item"
    )  # retention deletes only our own file names
    sh = (BACKUP / "backup.sh").read_text()
    assert "grep -E '^bpms-" in sh and sh.index("grep -E '^bpms-") < sh.index('rm -f "$out/$old"')


def test_restore_check_refuses_anything_that_is_not_a_throwaway_database_before_it_drops_anything():
    ps = (BACKUP / "restore-check.ps1").read_text()
    sh = (BACKUP / "restore-check.sh").read_text()

    def code(text: str) -> str:  # comments and help text must not satisfy the guards
        return "\n".join(
            line
            for line in text.splitlines()
            if not line.lstrip().startswith(("#", "<#", "*", "."))
        )

    ps_code, sh_code = code(ps), code(sh)
    guards = {
        "ps": (
            "-cnotmatch '^[a-z0-9_]*(restore|check|scratch|test)[a-z0-9_]*$'",
            "$TargetDatabase -eq $env:PGDATABASE",
        ),
        "sh": (
            '[[ "$target" =~ ^[a-z0-9_]*(restore|check|scratch|test)[a-z0-9_]*$ ]]',
            '"$target" != "$PGDATABASE"',
        ),
    }
    for text, (name_guard, live_guard) in ((ps_code, guards["ps"]), (sh_code, guards["sh"])):
        first_drop = text.index("DROP DATABASE")
        for guard in (name_guard, live_guard):
            assert guard in text and text.index(guard) < first_drop, guard
    for needle in (
        "ex_feeder_assignment_no_overlap",
        "tgisinternal",
        "btree_gist",
        "postgis",
        "alembic_version",
    ):
        assert needle in ps and needle in sh, needle


def test_the_docs_describe_every_ops_artifact():
    docs = (ROOT / "docs/deployment.md").read_text()
    for needle in (
        "--profile stack",
        "backup.ps1",
        "restore-check.ps1",
        "db_grants",
        "app_role_grants.sql",
        "stack.env.example",
    ):
        assert needle in docs, needle
