"""Static authorization audit of every HTTP route (it reads the source with `ast`; no framework).

It cannot prove the services are correct (the integration tests do that), but it makes these
mistakes impossible to merge unnoticed: a route with no authentication, a state-changing route
guarded only by a read permission, a client-supplied PBS/zone/grid that never reaches a scope
check, and a router that was written but never registered.
"""

import ast
from dataclasses import dataclass, field
from pathlib import Path

from app.core.permissions import ROLE_PERMISSIONS, SUPER_ADMIN_RESERVED, Perm, RoleName

APP = Path(__file__).resolve().parents[2] / "app"
VERBS = {"get", "post", "put", "patch", "delete"}
WRITE_VERBS = {"post", "put", "patch", "delete"}

# Deliberate exceptions. Adding to these sets is a security decision: justify it in the review.
PUBLIC = {
    ("auth", "login"),
    ("auth", "refresh"),
    ("auth", "logout"),  # no session yet / ending one
    ("health", "liveness"),
    ("health", "readiness"),  # monitoring probes (no data)
    (
        "metrics",
        "metrics",
    ),  # F8: not session-authenticated; its own bearer METRICS_TOKEN check, 404 when unset (integration-tested)
}
# Signed in is enough; the finer check lives in the service (verified by tests below).
AUTHENTICATED_ONLY = {
    ("auth", "me"),
    ("auth", "change_password"),
    ("meta", "read_meta"),
    ("data_entry", "transition"),
    # B7: a person's own sessions; every query is filtered by the authenticated user id (integration-tested)
    ("auth", "list_sessions"),
    ("auth", "current_session"),
    ("auth", "revoke_session"),
    ("auth", "revoke_other_sessions"),
    # The caller's OWN user manual: no parameters; chosen from the DB role, sections filtered by permission (integration-tested)
    ("help", "read_manual"),
}


# A person who still holds an administrator-issued temporary password may do exactly these two things.
# Every other route must go through get_current_principal / require_permission, which refuse them (403).
PENDING_PASSWORD_OK = {("auth", "me"), ("auth", "change_password")}


@dataclass
class Access:
    authenticated: bool = False
    perms: set[str] = field(default_factory=set)
    pending_ok: bool = False  # uses the dependency that does NOT enforce the forced password change

    def merge(self, other: "Access") -> None:
        self.authenticated |= other.authenticated
        self.perms |= other.perms
        self.pending_ok |= other.pending_ok


def _depends_access(call: ast.Call) -> Access:
    """Access from `Depends(require_permission(Perm.X))` or `Depends(get_current_principal)`."""
    out = Access()
    if not (isinstance(call.func, ast.Name) and call.func.id == "Depends") or not call.args:
        return out
    inner = call.args[0]
    if isinstance(inner, ast.Name) and inner.id == "get_current_principal":
        out.authenticated = True
    elif isinstance(inner, ast.Name) and inner.id == "get_current_principal_allowing_pending":
        out.authenticated = True
        out.pending_ok = True
    elif (
        isinstance(inner, ast.Call)
        and isinstance(inner.func, ast.Name)
        and inner.func.id == "require_permission"
        and inner.args
    ):
        arg = inner.args[0]
        if (
            isinstance(arg, ast.Attribute)
            and isinstance(arg.value, ast.Name)
            and arg.value.id == "Perm"
        ):
            out.authenticated = True
            out.perms.add(arg.attr)
    return out


def _annotation_access(node: ast.AST | None, aliases: dict[str, Access]) -> Access:
    out = Access()
    if node is None:
        return out
    if isinstance(node, ast.Name) and node.id in aliases:
        out.merge(aliases[node.id])
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            out.merge(_depends_access(sub))
    return out


def _module_aliases(tree: ast.Module, inherited: dict[str, Access]) -> dict[str, Access]:
    aliases = dict(inherited)
    for stmt in tree.body:
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1):
            continue
        target = stmt.targets[0]
        if isinstance(target, ast.Name):
            access = _annotation_access(stmt.value, aliases)
            if access.authenticated:
                aliases[target.id] = access
    return aliases


def _dependencies_aliases() -> dict[str, Access]:
    return _module_aliases(ast.parse((APP / "dependencies.py").read_text()), {})


def _is_route(fn: ast.AST) -> ast.Call | None:
    if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
        return None
    for dec in fn.decorator_list:
        if (
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr in VERBS
            and isinstance(dec.func.value, ast.Name)
        ):
            return dec
    return None


@dataclass
class Route:
    feature: str
    function: str
    verb: str
    access: Access

    @property
    def key(self) -> tuple[str, str]:
        return (self.feature, self.function)


def scan_routes(root: Path = APP) -> list[Route]:
    base = _dependencies_aliases()
    routes: list[Route] = []
    for path in sorted((root / "features").glob("*/router*.py")):
        tree = ast.parse(path.read_text())
        aliases = _module_aliases(tree, base)
        for fn in ast.walk(tree):
            dec = _is_route(fn)
            if dec is None:
                continue
            access = Access()
            for arg in [*fn.args.args, *fn.args.kwonlyargs]:
                access.merge(_annotation_access(arg.annotation, aliases))
            for kw in dec.keywords:  # dependencies=[Depends(...)] on the decorator
                access.merge(_annotation_access(kw.value, aliases))
            routes.append(Route(path.parent.name, fn.name, dec.func.attr, access))
    return routes


# ---------------------------------------------------------------------------- the audit


def test_the_scanner_finds_the_routes_it_should():
    routes = scan_routes()
    assert len(routes) >= 60
    keys = {r.key for r in routes}
    expected = [
        ("users", "create_user"),
        ("audit", "list_audit_logs"),
        ("zones", "create_zone"),
        ("forecasting", "promote"),
        ("data_entry", "bulk_upsert"),
        ("meta", "read_meta"),
    ]
    for item in expected:
        assert item in keys, item


def test_every_route_requires_authentication_unless_it_is_deliberately_public():
    open_routes = [
        f"{r.verb.upper()} {r.feature}.{r.function}"
        for r in scan_routes()
        if not r.access.authenticated and r.key not in PUBLIC
    ]
    assert open_routes == [], f"routes with no authentication rule: {open_routes}"


def test_the_public_list_is_exactly_what_is_allowed_and_nothing_stray_is_unauthenticated():
    unauthenticated = {r.key for r in scan_routes() if not r.access.authenticated}
    assert unauthenticated == PUBLIC


def test_state_changing_routes_need_a_write_permission_not_a_read_one():
    bad = []
    for r in scan_routes():
        if r.verb not in WRITE_VERBS or r.key in PUBLIC or r.key in AUTHENTICATED_ONLY:
            continue
        perms = {Perm[p].value for p in r.access.perms}
        if not perms or all(p.endswith(":read") for p in perms):
            bad.append(f"{r.verb.upper()} {r.feature}.{r.function} -> {sorted(perms) or 'none'}")
    assert bad == [], f"write routes guarded by nothing or only a read permission: {bad}"


def test_routes_that_are_signed_in_only_are_the_known_ones():
    only = {r.key for r in scan_routes() if r.access.authenticated and not r.access.perms}
    assert only == AUTHENTICATED_ONLY


def test_every_permission_a_route_uses_exists_and_is_granted_to_someone():
    granted = {p for perms in ROLE_PERMISSIONS.values() for p in perms}
    for r in scan_routes():
        for name in r.access.perms:
            assert name in Perm.__members__, f"{r.feature}.{r.function}: unknown permission {name}"
            assert Perm[name] in granted, f"{r.feature}.{r.function}: no role has {name}"


def test_sensitive_permissions_stay_with_the_super_admin_until_someone_decides_otherwise():
    # Policy pin: widening any of these must be a conscious change that updates this test. The owner's R1 approval (2026-12-10)
    # moved master_data:manage, forecast:train, forecast:target_manage and report_access:manage to SUPER_ADMIN + REB_ADMIN.
    super_only = [
        Perm.AUDIT_READ,
        Perm.FORECAST_PROMOTE,
        Perm.FORECAST_TARGET_APPROVE,
        Perm.ENTRIES_UNLOCK,
        Perm.SCHEDULES_READ,
        Perm.SCHEDULES_MANAGE,
        Perm.ANOMALIES_CONFIGURE,
        Perm.ELIGIBILITY_CONFIGURE,
        Perm.ADMIN_DELEGATION_MANAGE,
    ]
    for perm in super_only:
        holders = {role for role, perms in ROLE_PERMISSIONS.items() if perm in perms}
        assert holders == {RoleName.SUPER_ADMIN}, f"{perm} is held by {sorted(map(str, holders))}"
    # R1 (0039): this list IS the Super Admin reserved set: only a super admin can use these, whatever a role was seeded with
    assert set(super_only) == set(SUPER_ADMIN_RESERVED)


def test_infrastructure_status_audit_and_user_admin_use_the_expected_permissions():
    by_key = {r.key: r for r in scan_routes()}
    assert by_key[("forecasting", "pipeline_health")].access.perms == {"FORECAST_TRAIN"}
    assert by_key[("audit", "list_audit_logs")].access.perms == {"AUDIT_READ"}
    assert by_key[("users", "create_user")].access.perms == {"USERS_MANAGE"}
    assert by_key[("users", "list_users")].access.perms == {"USERS_READ"}
    assert by_key[("users", "reset_password")].access.perms == {"USERS_MANAGE"}


# ------------------------------------------------------- signed-in-only routes do their own checks


def _function_source(module: str, name: str) -> str:
    text = (APP / module).read_text()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node) or ""
    raise AssertionError(f"{module}:{name} not found")


def test_the_workflow_transition_checks_the_permission_per_action_in_the_service():
    src = _function_source("features/data_entry/service.py", "transition")
    assert "action_permission" in src or ".require(" in src, "transition must check itself"


def test_changing_ones_own_password_verifies_the_current_password():
    src = _function_source("features/auth/service.py", "change_password")
    assert "verify_password" in src
    assert "revoke_all_refresh_tokens" in src


# ------------------------------------------------------------ nothing written but never registered


def _registered_router_modules() -> set[str]:
    tree = ast.parse((APP / "main.py").read_text())
    imported: dict[str, str] = {}  # alias -> module
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("app.features.")
        ):
            for a in node.names:
                if a.name == "router":
                    imported[a.asname or a.name] = node.module
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    return {module for alias, module in imported.items() if alias in used}


def test_every_router_module_is_registered_in_main():
    registered = _registered_router_modules()
    on_disk = {
        f"app.features.{p.parent.name}.{p.stem}" for p in (APP / "features").glob("*/router*.py")
    }
    missing = sorted(on_disk - registered)
    assert missing == [], f"routers never registered: {missing}"


# ------------------------------------- client-supplied ids must be confined to the caller's scope

CLIENT_IDS = ("pbs_id", "zone_id", "grid_id")
SCOPE_WORDS = ("restrict_pbs_id", "ensure_visible", "scope", "scoped")


def _reachable_source(module: Path, name: str, depth: int = 2) -> str:
    """The function's source plus the same-module helpers it calls (to `depth` levels)."""
    text = module.read_text()
    tree = ast.parse(text)
    defs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    seen: set[str] = set()

    def walk(fn_name: str, level: int) -> str:
        node = defs.get(fn_name)
        if node is None or fn_name in seen:
            return ""
        seen.add(fn_name)
        out = ast.get_source_segment(text, node) or ""
        if level > 0:
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                    out += "\n" + walk(call.func.id, level - 1)
        return out

    return walk(name, depth)


@dataclass
class IdRoute:
    feature: str
    function: str
    ids: list[str]
    targets: list[tuple[Path, str]]  # (service module, function) the route calls
    perms: set[str]


def _routes_with_client_ids() -> list[IdRoute]:
    base = _dependencies_aliases()
    found: list[IdRoute] = []
    for path in sorted((APP / "features").glob("*/router*.py")):
        tree = ast.parse(path.read_text())
        aliases = _module_aliases(tree, base)
        modules: dict[str, Path] = {}
        for node in tree.body:
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("app.features.")
            ):
                for a in node.names:
                    candidate = APP / Path(*node.module.split(".")[1:]) / f"{a.name}.py"
                    if candidate.exists():
                        modules[a.asname or a.name] = candidate
        for fn in ast.walk(tree):
            if _is_route(fn) is None:
                continue
            args = [*fn.args.args, *fn.args.kwonlyargs]
            ids = [a.arg for a in args if a.arg in CLIENT_IDS]
            if not ids:
                continue
            access = Access()
            for arg in args:
                access.merge(_annotation_access(arg.annotation, aliases))
            targets = [
                (modules[c.func.value.id], c.func.attr)
                for c in ast.walk(fn)
                if isinstance(c, ast.Call)
                and isinstance(c.func, ast.Attribute)
                and isinstance(c.func.value, ast.Name)
                and c.func.value.id in modules
            ]
            found.append(IdRoute(path.parent.name, fn.name, ids, targets, access.perms))
    return found


def _only_super_admin(perms: set[str]) -> bool:
    if not perms:
        return False
    return all(
        {r for r, held in ROLE_PERMISSIONS.items() if Perm[p] in held} == {RoleName.SUPER_ADMIN}
        for p in perms
    )


def test_the_scope_audit_finds_the_routes_that_take_client_supplied_ids():
    keys = {(r.feature, r.function) for r in _routes_with_client_ids()}
    expected = [
        ("forecasting", "pbs_forecast"),
        ("reports", "pbs_report"),
        ("users", "list_users"),
        ("data_entry", "list_entries"),
    ]
    for item in expected:
        assert item in keys, item
    assert len(keys) >= 20


def test_a_client_supplied_pbs_zone_or_grid_is_confined_to_the_callers_scope():
    unscoped = []
    for r in _routes_with_client_ids():
        if _only_super_admin(r.perms):
            continue  # global scope: there is nothing to confine
        if not r.targets:
            unscoped.append(f"{r.feature}.{r.function}: takes {r.ids} but is not delegated")
            continue
        reaches = any(
            any(w in _reachable_source(mod, fn) for w in SCOPE_WORDS) for mod, fn in r.targets
        )
        if not reaches:
            unscoped.append(f"{r.feature}.{r.function}: {r.ids} never reaches a scope check")
    assert unscoped == [], unscoped


def test_only_the_two_password_change_routes_skip_the_forced_password_change():
    skipping = {r.key for r in scan_routes() if r.access.pending_ok}
    assert skipping == PENDING_PASSWORD_OK, (
        f"routes that do not enforce the forced password change: {skipping}"
    )
    for r in scan_routes():
        if r.access.pending_ok:
            assert not r.access.perms, (
                f"{r.feature}.{r.function} mixes the relaxed dependency with a permission"
            )


def test_the_enforcing_dependencies_are_wired_to_refuse_a_pending_account():
    tree = ast.parse((APP / "dependencies.py").read_text())
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    enforcing = ast.dump(fns["get_current_principal"])
    assert "PasswordChangeRequired" in enforcing and "must_change_password" in enforcing
    assert (
        "get_current_principal_allowing_pending" in enforcing
    )  # it builds on the relaxed one, so nothing is duplicated
    perm_dep = ast.dump(fns["require_permission"])
    assert (
        "get_current_principal" in perm_dep and "allowing_pending" not in perm_dep
    )  # permissions always enforce
    relaxed = ast.dump(fns["get_current_principal_allowing_pending"])
    assert "PasswordChangeRequired" not in relaxed


def test_anomaly_review_route_requires_the_dedicated_permission_not_entry_approval() -> None:
    by_key = {r.key: r for r in scan_routes()}
    assert by_key[("anomalies", "review_anomaly")].access.perms == {"ANOMALIES_REVIEW"}
    for name in ("list_anomalies", "get_anomaly"):  # reading is unchanged by D4
        assert by_key[("anomalies", name)].access.perms == {"REPORTS_READ"}


def test_overview_route_needs_only_forecast_read() -> None:
    by_key = {r.key: r for r in scan_routes()}
    assert by_key[("forecasting", "pbs_overview")].access.perms == {"FORECAST_READ"}
