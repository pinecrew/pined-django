"""
Settings for the utils test run.

Django's own apps and nothing of pined: utils is no app, and whatever it
reaches in the admin or the database belongs to django.
"""

SECRET_KEY = "django-insecure-tests"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.messages",
    "django.contrib.sessions",
    "django.contrib.admin",
]
