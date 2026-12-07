"""Test settings that need no database privileges.

Django builds a throwaway `test_<DB_NAME>` for every run, which needs CREATE
on the MySQL server. A deployment user granted rights only on its own schema
cannot do that, so the suite fails before a single test runs — on an error
about the database, not about the code.

    python manage.py test accounts --settings=irri_ai.settings.test_sqlite

In-memory SQLite needs no grants, no cleanup and no server, and it is faster.

WHAT THIS IS AND IS NOT GOOD FOR

Suites that exercise ORM, auth, form and view logic — accounts, and the three
input/intent/recall cluster suites — behave the same on either engine, so this
is a faithful check for them.

It is NOT a substitute for running the full suite on MySQL. Anything that
depends on collation, utf8mb4 handling, STRICT_TRANS_TABLES, raw SQL or
MySQL-specific lookups can pass here and fail in production, which is the
failure mode that wastes the most time. Use this to run the tests you are
working on; keep MySQL for the pre-deploy run.
"""
from .base import *  # noqa

DEBUG = False

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Fast and deterministic: the real hashers burn CPU per created user, and
# nothing here is testing hash strength.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Keep the suite off the network and out of the media tree.
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Some of this project's tests reach live Google Translate. That is a separate
# problem, but there is no reason for a local run to also warm a speech model.
PRELOAD_LOCAL_STT = False
