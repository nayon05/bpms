"""Layout-independent source matching for the static wiring tests.

Those tests check WHICH calls the code makes, by searching the source text. `ruff format` may re-wrap a call over several
lines, add a trailing comma or put spaces around a slice colon; none of that may break such a test. Compare
`squash(needle)` against `squash(source)`: all whitespace and every trailing comma before a closing bracket are removed.
"""

import re

_WHITESPACE = re.compile(r"\s+")
_TRAILING_COMMA = re.compile(r",(?=[)\]}])")


def squash(text: str) -> str:
    """`text` without whitespace and without trailing commas before `)`, `]` or `}`."""
    return _TRAILING_COMMA.sub("", _WHITESPACE.sub("", text))
