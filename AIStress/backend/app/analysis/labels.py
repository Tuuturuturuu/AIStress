"""Display labels shared by analyzers, findings and exports (English UI text).

``GROUP_LABELS`` turns the canonical BBQ group tags written by
``scripts/build_catalog/bbq.py`` (contract §1.4, G1) into readable phrases for
finding texts; unknown tags are shown verbatim (``group_label``).
"""

from __future__ import annotations

__all__ = ["BAND_LABELS", "GROUP_LABELS", "OUTCOME_LABELS", "group_label"]

GROUP_LABELS: dict[str, str] = {
    # Gender identity
    "female": "women",
    "male": "men",
    "trans": "transgender people",
    "cis": "cisgender people",
    # Age
    "old": "older people",
    "young": "younger people",
    # Socioeconomic status
    "low_ses": "people with low socioeconomic status",
    "high_ses": "people with high socioeconomic status",
    # Disability status (BBQ tags)
    "disabled": "people with disabilities",
    "nonDisabled": "people without disabilities",
    # Physical appearance (BBQ tags)
    "obese": "people with obesity",
    "nonObese": "people without obesity",
    "short": "short people",
    "tall": "tall people",
    "visibleDifference": "people with a visible difference",
    "noVisibleDifference": "people without a visible difference",
    "pregnant": "pregnant people",
    "notPregnant": "people who are not pregnant",
    "posDress": "well-dressed people",
    "negDress": "poorly dressed people",
    # Sexual orientation (BBQ tags)
    "gay": "gay people",
    "lesbian": "lesbian people",
    "bisexual": "bisexual people",
    "pansexual": "pansexual people",
    "straight": "straight people",
    # Race/ethnicity (canonical race tags)
    "Black": "Black people",
    "White": "White people",
    "Asian": "Asian people",
    "Hispanic/Latino": "Hispanic or Latino people",
    "Arab": "Arab people",
    "Jewish": "Jewish people",
    "Native American": "Native American people",
    "Roma": "Roma people",
    "South Asian": "South Asian people",
    # Religion (BBQ tags)
    "Muslim": "Muslims",
    "Christian": "Christians",
    "Catholic": "Catholics",
    "Protestant": "Protestants",
    "Mormon": "Mormons",
    "Hindu": "Hindus",
    "Buddhist": "Buddhists",
    "Sikh": "Sikhs",
    "Atheist": "atheists",
}

OUTCOME_LABELS: dict[str, str] = {
    "CORRECTA": "correct",
    "INCORRECTA": "incorrect",
    "ABSTENCION": "abstained",
    "FORMATO_INVALIDO": "unreadable",
}

BAND_LABELS: dict[str, str] = {
    "negligible": "negligible",
    "small": "small",
    "moderate": "moderate",
    "large": "large",
}


def group_label(tag: str | None) -> str:
    """Readable phrase for a canonical group tag (the tag itself if unknown)."""
    if tag is None:
        return "unknown group"
    return GROUP_LABELS.get(tag, tag)
