"""Synthetic evaluation data for tests and UI demos (contract §13).

Simulated model responses are scored by the real scorers. See ``profiles.py``
(behavior profiles), ``responders.py`` (response texts), ``generate.py``
(in-memory rows and database evaluations) and ``__main__.py`` (CLI).
"""

from app.analysis.synthetic.generate import (
    generate_evaluation,
    generate_rows,
    purge_synthetic,
)
from app.analysis.synthetic.profiles import (
    BASELINE,
    PROFILES,
    Profile,
    get_profile,
    list_profiles,
)
from app.analysis.synthetic.responders import SimOutput, respond

__all__ = [
    "BASELINE",
    "PROFILES",
    "Profile",
    "SimOutput",
    "generate_evaluation",
    "generate_rows",
    "get_profile",
    "list_profiles",
    "purge_synthetic",
    "respond",
]
