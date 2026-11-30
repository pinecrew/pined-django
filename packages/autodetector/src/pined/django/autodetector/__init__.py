"""
Migration operations for custom field types, from django's own autodetector.

The code lives in `generators`: this package is imported while django fills
its app registry, so nothing here may reach for the registry or for models.
"""

from pined.django.autodetector.generators import KEY, SETTING, FieldContext, MigrationGenerator, depends_on, install

__all__ = ["KEY", "SETTING", "FieldContext", "MigrationGenerator", "depends_on", "install"]
