"""
Settings for the autodetector test run.

Django's own apps and the autodetector, with no generator registered: the
tests register their own, and nothing here has a field that needs one.
"""

SECRET_KEY = "django-insecure-tests"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "pined.django.autodetector",
]
