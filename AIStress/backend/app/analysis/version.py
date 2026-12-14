"""Versions of the analysis suite and of the analysis document schema.

``SUITE_VERSION`` (semver): major = schema change of the document, minor = a new
metric or finding, patch = a bug fix that changes values. An analysis whose
``suite_version`` differs from this one is stale.
"""

SUITE_VERSION = "1.0.0"
SCHEMA_VERSION = "1"
