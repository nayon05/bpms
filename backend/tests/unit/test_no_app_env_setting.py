"""`app_env` was removed from Settings (docs/security.md finding 3): a defaulted environment name must never
steer application behaviour. Only scripts/demo_data.py may look at APP_ENV, and only in the process environment."""

import pathlib
import re

APP = pathlib.Path(__file__).resolve().parents[2] / "app"


def test_application_code_does_not_define_or_read_app_env() -> None:
    offenders = []
    for path in APP.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"\bapp_env\b|\bAPP_ENV\b", text):
            offenders.append(str(path.relative_to(APP)))
    assert offenders == [], f"app_env/APP_ENV found in application code: {offenders}"
