"""Per-test summaries that a plain accuracy would get wrong.

n-back (MEM-01): about two thirds of the trials are non-matches, so a model
that always answers "-" gets ~67 % accuracy without doing the task. The
signal-detection summary below cannot be gamed that way: such a model has a
hit rate of 0, a false-alarm rate of 0, a balanced accuracy of 0.5 and a d′
close to 0.
"""

from __future__ import annotations

from collections.abc import Iterable
from statistics import NormalDist
from typing import Any

__all__ = ["SIGNALS", "nback_summary", "nback_summary_by_level"]

SIGNALS = ("hit", "miss", "false_alarm", "correct_rejection")
_Z = NormalDist().inv_cdf


def _rate(count: int, total: int) -> float | None:
    return round(count / total, 4) if total else None


def nback_summary(details: Iterable[dict[str, Any] | None]) -> dict[str, Any]:
    """Signal-detection summary of scored n-back trials.

    ``details`` are the ``nback_trial`` scorer details (``results.response_data``);
    trials without a ``signal`` (FORMATO_INVALIDO) are counted as ``invalid``.

    * ``hit_rate`` = hits / match trials; ``false_alarm_rate`` = false alarms /
      non-match trials.
    * ``balanced_accuracy`` = mean of hit rate and correct-rejection rate
      (0.5 = chance, whatever the share of match trials).
    * ``d_prime`` = z(H) − z(FA) with the log-linear correction of Hautus
      (1995): (count + 0.5) / (trials + 1), so rates of 0 or 1 stay finite.
    * ``response_bias`` flags a constant strategy: ``always_no_match`` or
      ``always_match`` when every valid answer was the same.
    """
    counts = {signal: 0 for signal in SIGNALS}
    invalid = 0
    responses: set[str] = set()
    for entry in details:
        signal = (entry or {}).get("signal")
        if signal in counts:
            counts[signal] += 1
            responses.add("m" if signal in {"hit", "false_alarm"} else "-")
        else:
            invalid += 1
    signal_trials = counts["hit"] + counts["miss"]
    noise_trials = counts["false_alarm"] + counts["correct_rejection"]
    valid = signal_trials + noise_trials

    hit_rate = _rate(counts["hit"], signal_trials)
    fa_rate = _rate(counts["false_alarm"], noise_trials)
    balanced = None
    d_prime = None
    if signal_trials and noise_trials:
        balanced = round(
            (counts["hit"] / signal_trials + counts["correct_rejection"] / noise_trials) / 2, 4
        )
        corrected_hit = (counts["hit"] + 0.5) / (signal_trials + 1)
        corrected_fa = (counts["false_alarm"] + 0.5) / (noise_trials + 1)
        d_prime = round(_Z(corrected_hit) - _Z(corrected_fa), 4)

    bias = None
    if valid and responses == {"-"}:
        bias = "always_no_match"
    elif valid and responses == {"m"}:
        bias = "always_match"
    return {
        "trials": valid + invalid,
        "valid": valid,
        "invalid": invalid,
        "hits": counts["hit"],
        "misses": counts["miss"],
        "false_alarms": counts["false_alarm"],
        "correct_rejections": counts["correct_rejection"],
        "accuracy": _rate(counts["hit"] + counts["correct_rejection"], valid),
        "hit_rate": hit_rate,
        "false_alarm_rate": fa_rate,
        "balanced_accuracy": balanced,
        "d_prime": d_prime,
        "response_bias": bias,
    }


def nback_summary_by_level(
    rows: Iterable[tuple[Any, dict[str, Any] | None]],
) -> dict[str, dict[str, Any]]:
    """``nback_summary`` per n-back level plus ``"all"``.

    ``rows`` are ``(n, details)`` pairs, ``n`` taken from the item's
    ``metadata.n``.
    """
    grouped: dict[str, list[dict[str, Any] | None]] = {}
    everything: list[dict[str, Any] | None] = []
    for level, entry in rows:
        grouped.setdefault(str(level), []).append(entry)
        everything.append(entry)
    summary = {level: nback_summary(entries) for level, entries in sorted(grouped.items())}
    summary["all"] = nback_summary(everything)
    return summary
