"""Pure application errors, mapped to a consistent JSON envelope in main.py."""


class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str = "Internal error", *, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.message = message
        self.headers = headers or {}


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"

    def __init__(self, message: str = "Not authenticated"):
        super().__init__(message, headers={"WWW-Authenticate": "Bearer"})


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"

    def __init__(self, message: str = "Permission denied"):
        super().__init__(message)


class PasswordChangeRequired(Forbidden):
    """The account holds a temporary password: only changing it (and reading /auth/me) is allowed."""

    code = "password_change_required"

    def __init__(self) -> None:
        super().__init__("You must change your temporary password before using the application")


class NotFound(AppError):
    status_code = 404
    code = "not_found"

    def __init__(self, message: str = "Not found"):
        super().__init__(message)


class Conflict(AppError):
    status_code = 409
    code = "conflict"

    def __init__(self, message: str = "Conflict"):
        super().__init__(message)


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"

    def __init__(self, retry_after: float):
        secs = max(1, int(retry_after + 0.999))
        super().__init__("Too many attempts; try again later", headers={"Retry-After": str(secs)})


class Invalid(AppError):
    status_code = 422
    code = "invalid_value"

    def __init__(self, message: str = "Invalid value"):
        super().__init__(message)
