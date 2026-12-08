from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import DBAPIError

from app.core.db_errors import map_db_error


@contextmanager
def translate_db_errors() -> Iterator[None]:
    """Wrap code that flushes; known integrity failures become 409/422 API errors."""
    try:
        yield
    except DBAPIError as exc:
        mapped = map_db_error(exc)
        if mapped is None:
            raise
        raise mapped from exc
