"""Safe LIKE patterns (PURE). User text must never act as a wildcard."""

ESCAPE = "\\"


def contains_pattern(text: str) -> str:
    """`%text%` with LIKE metacharacters escaped; use with `.like(pattern, escape=ESCAPE)`."""
    escaped = (
        text.strip()
        .lower()
        .replace(ESCAPE, ESCAPE + ESCAPE)
        .replace("%", ESCAPE + "%")
        .replace("_", ESCAPE + "_")
    )
    return f"%{escaped}%"
