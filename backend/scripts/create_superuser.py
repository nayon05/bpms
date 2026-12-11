"""Bootstrap the first SUPER_ADMIN. Usage (from backend/):  uv run python -m scripts.create_superuser EMAIL

The password is read interactively (never from argv or logs) and checked against the policy.
"""

import getpass
import sys

from sqlalchemy import text
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (registers all ORM tables on Base.metadata)
from app.core.context import RequestContext
from app.core.password_policy import password_problems
from app.core.security import hash_password
from app.database import get_engine
from app.features.audit import service as audit
from app.features.users import repository as users
from app.features.users.models import User


def main() -> int:
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        print("usage: python -m scripts.create_superuser EMAIL", file=sys.stderr)
        return 2
    email = sys.argv[1].strip()
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match", file=sys.stderr)
        return 1
    problems = password_problems(password, email)
    if problems:
        print("Password rejected: " + "; ".join(problems), file=sys.stderr)
        return 1
    with Session(get_engine()) as db:
        if users.get_by_email(db, email):
            print("A user with that email already exists", file=sys.stderr)
            return 1
        user = User(
            email=email, full_name="Super Admin", password_hash=hash_password(password), pbs_id=None
        )
        db.add(user)
        db.flush()
        db.execute(
            text(
                "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name='SUPER_ADMIN'"
            ),
            {"u": user.id},
        )
        audit.record(
            db,
            RequestContext(user_agent="cli:create_superuser"),
            actor_user_id=None,
            action="user.create",
            entity_type="user",
            entity_id=user.id,
            new={"email": email, "roles": ["SUPER_ADMIN"], "source": "bootstrap_cli"},
        )
        db.commit()
        print(f"Created SUPER_ADMIN id={user.id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
