import os

# Must be set before app modules are imported (settings are read at app creation).
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://user:pw@localhost:5432/bpms_test")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-0123456789abcdef0123")
# B4: the integration TestClient talks to https://testserver like a production browser (Secure cookie, exact Origin).
# These override a developer's backend/.env (process environment wins), so tests never depend on local cookie settings.
os.environ.setdefault("CSRF_TRUSTED_ORIGINS", '["https://testserver"]')
os.environ.setdefault("REFRESH_COOKIE_SECURE", "true")
