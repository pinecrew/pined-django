# pined-django

*The missing pieces of Django, for perfectionists with deadlines.*

Settings that type-check, Pydantic models in the database, the commands a
start-up sequence needs, and the small things — one distribution each. This one
has no modules of its own and installs all five:

```bash
pip install pined-django
```

```python
INSTALLED_APPS = [..., "pined.django.autodetector", "pined.django.commands"]
```

Upgrading from 0.2, uninstall it first. The
[repository's README](https://github.com/pinecrew/pined-django#readme) has the
packages, what each one does, and how to take only the ones you need.
