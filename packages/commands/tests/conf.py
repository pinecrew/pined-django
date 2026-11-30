"""
Settings for the commands test run.

Django's own apps and the commands: `create_admin` reaches no further than
the user model, and `chain` no further than the commands installed here.
"""

SECRET_KEY = "django-insecure-tests"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "pined.django.commands",
]
