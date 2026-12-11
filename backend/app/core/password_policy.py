"""Minimal password policy (PURE). Length matters most; no composition rules."""

MIN_LENGTH = 12
MAX_LENGTH = 128


def password_problems(password: str, email: str = "") -> list[str]:
    problems: list[str] = []
    if len(password) < MIN_LENGTH:
        problems.append(f"must be at least {MIN_LENGTH} characters")
    if len(password) > MAX_LENGTH:
        problems.append(f"must be at most {MAX_LENGTH} characters")
    local = email.split("@")[0].lower()
    if local and len(local) >= 4 and local in password.lower():
        problems.append("must not contain the email name")
    if password and len(set(password)) < 5:
        problems.append("is too repetitive")
    return problems
