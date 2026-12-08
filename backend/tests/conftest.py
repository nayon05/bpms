import os

# Must be set before app modules are imported (settings are read at app creation).
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://user:pw@localhost:5432/bpms_test")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-0123456789abcdef0123")
