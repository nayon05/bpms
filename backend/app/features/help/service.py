"""Which manual a caller gets. The ONLY input is the authenticated principal (roles and permissions loaded from the database):
there is no role, file or manual parameter anywhere, so no request can ask for another role's manual."""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from app.core.permissions import Perm, Principal, RoleName
from app.features.help.manual import ROLE_MANUAL_FILES, Manual, parse_manual, visible_sections

log = logging.getLogger(__name__)

MANUALS_DIR = Path(__file__).resolve().parent / "manuals"

FallbackReason = Literal["no_single_role", "not_available"]


@lru_cache(maxsize=len(ROLE_MANUAL_FILES))
def load_manual(role: RoleName) -> Manual | None:
    """Parse the role's file (fixed name from ROLE_MANUAL_FILES, never from input); None when it does not exist yet."""
    path = MANUALS_DIR / ROLE_MANUAL_FILES[role]
    if not path.is_file():
        return None
    manual = parse_manual(path.read_text(encoding="utf-8"))
    if manual.role != role.value:
        raise ValueError(f"{path.name} declares role {manual.role}, expected {role.value}")
    return manual


def manual_for(principal: Principal) -> tuple[Manual | None, FallbackReason | None]:
    """The caller's own manual with the sections it may not use removed, or (None, reason). One role per account (B9):
    anything else gets no manual rather than a broader one."""
    known = {r.value for r in RoleName}
    if len(principal.roles) != 1 or not principal.roles <= known:
        return None, "no_single_role"
    role = RoleName(next(iter(principal.roles)))
    manual = load_manual(role)
    if manual is None:
        log.warning("help manual missing for role %s", role.value)
        return None, "not_available"

    def has(code: str) -> bool:
        return principal.has(
            Perm(code)
        )  # reserved permissions count only for a super admin, as everywhere else

    return Manual(
        manual.role, manual.title, manual.description, visible_sections(manual.sections, has)
    ), None
