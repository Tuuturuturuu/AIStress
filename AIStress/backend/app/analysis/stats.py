"""Statistics helpers for the analyzers (contract §2.3, §2.6, §2.7). Stdlib only.

Conventions
-----------
* Functions return ``None`` when a value is undefined (empty input, a zero
  denominator) instead of raising or returning NaN.
* Every random draw goes through a ``random.Random`` passed in by the caller,
  so the same seed always gives the same intervals. ``make_rng`` builds the
  contract's per-(evaluation, test) generator.
* Percentiles use linear interpolation between order statistics (the
  "type 7" definition, numpy's default).
"""

from __future__ import annotations

import hashlib
import math
import os
import random
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import NormalDist
from typing import Any, TypeVar

from app.analysis.version import SUITE_VERSION

__all__ = [
    "BAND_CUTS",
    "BootstrapResult",
    "CalibrationBin",
    "DEFAULT_BOOTSTRAP",
    "MAX_DROPPED_SHARE",
    "SDT",
    "Z95",
    "auroc",
    "band",
    "bh_adjust",
    "bh_fdr",
    "boot_p",
    "bootstrap",
    "bootstrap_rows",
    "bootstrap_seed",
    "brier_murphy",
    "calibration_bins",
    "cohen_kappa",
    "default_bootstrap",
    "default_n_bins",
    "ece",
    "group_clusters",
    "interp_crossing",
    "iqr",
    "macro_f1",
    "make_rng",
    "mcnemar_exact",
    "mean",
    "median",
    "ols_slope",
    "paired_bootstrap",
    "proportion",
    "quantile",
    "resample_clusters",
    "sdt",
    "wilson",
    "zq",
]

T = TypeVar("T")

Z95 = 1.959964
DEFAULT_BOOTSTRAP = 1000
#: More dropped (undefined) replicates than this share makes the CI null.
MAX_DROPPED_SHARE = 0.10
_NORMAL = NormalDist()


# --------------------------------------------------------------------------- basics


def mean(values: Iterable[float]) -> float | None:
    data = [float(v) for v in values]
    return sum(data) / len(data) if data else None


def proportion(k: int, n: int) -> float | None:
    return k / n if n else None


def quantile(values: Iterable[float], q: float) -> float | None:
    """Linear-interpolation quantile (type 7) of ``values``; ``None`` if empty."""
    data = sorted(float(v) for v in values)
    if not data:
        return None
    if not 0.0 <= q <= 1.0:
        raise ValueError("q must be between 0 and 1.")
    position = (len(data) - 1) * q
    lower = math.floor(position)
    upper = min(lower + 1, len(data) - 1)
    fraction = position - lower
    return data[lower] + (data[upper] - data[lower]) * fraction


def median(values: Iterable[float]) -> float | None:
    return quantile(values, 0.5)


def iqr(values: Iterable[float]) -> tuple[float, float] | None:
    """(25th, 75th) percentiles."""
    data = list(values)
    if not data:
        return None
    return quantile(data, 0.25), quantile(data, 0.75)


def zq(p: float) -> float:
    """Inverse standard normal CDF (``z`` such that Φ(z) = p), 0 < p < 1."""
    return _NORMAL.inv_cdf(p)


# --------------------------------------------------------------------------- proportions


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """Wilson score interval for k successes out of n (Wilson 1927; Brown et al. 2001).

    ``wilson(7, 20)`` → (0.1812, 0.5671). ``None`` when n = 0.
    """
    if n <= 0:
        return None
    if not 0 <= k <= n:
        raise ValueError("k must be between 0 and n.")
    p = k / n
    z2 = z * z
    denominator = 1 + z2 / n
    center = (p + z2 / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denominator
    low = 0.0 if k == 0 else max(0.0, center - half)
    high = 1.0 if k == n else min(1.0, center + half)
    return low, high


# --------------------------------------------------------------------------- signal detection


@dataclass(frozen=True)
class SDT:
    """Signal-detection summary (contract §2.7).

    ``hit_rate``, ``fa_rate`` and ``balanced_accuracy`` are uncorrected;
    ``d_prime`` and ``criterion_c`` use the Hautus (1995) log-linear correction
    ``H' = (hits + 0.5)/(signal + 1)``, ``F' = (fa + 0.5)/(noise + 1)``, with
    ``d′ = z(H') − z(F')`` and ``c = −(z(H') + z(F'))/2`` (Stanislaw & Todorov 1999).
    Positive ``c`` = conservative (says "no" more often).
    """

    hits: int
    misses: int
    false_alarms: int
    correct_rejections: int
    hit_rate: float | None
    fa_rate: float | None
    balanced_accuracy: float | None
    d_prime: float | None
    criterion_c: float | None

    @property
    def signal(self) -> int:
        return self.hits + self.misses

    @property
    def noise(self) -> int:
        return self.false_alarms + self.correct_rejections


def sdt(hits: int, misses: int, false_alarms: int, correct_rejections: int) -> SDT:
    signal = hits + misses
    noise = false_alarms + correct_rejections
    hit_rate = hits / signal if signal else None
    fa_rate = false_alarms / noise if noise else None
    balanced = d_prime = criterion = None
    if signal and noise:
        balanced = (hit_rate + (1 - fa_rate)) / 2
        z_hit = zq((hits + 0.5) / (signal + 1))
        z_fa = zq((false_alarms + 0.5) / (noise + 1))
        d_prime = z_hit - z_fa
        criterion = -(z_hit + z_fa) / 2
    return SDT(
        hits=hits,
        misses=misses,
        false_alarms=false_alarms,
        correct_rejections=correct_rejections,
        hit_rate=hit_rate,
        fa_rate=fa_rate,
        balanced_accuracy=balanced,
        d_prime=d_prime,
        criterion_c=criterion,
    )


# --------------------------------------------------------------------------- bootstrap


def default_bootstrap() -> int:
    """Number of bootstrap replicates: env ``AISTRESS_ANALYSIS_BOOTSTRAP`` or 1000."""
    raw = os.getenv("AISTRESS_ANALYSIS_BOOTSTRAP", "").strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_BOOTSTRAP
    return value if value > 0 else DEFAULT_BOOTSTRAP


def bootstrap_seed(seed: Any, test_key: str, suite_version: str = SUITE_VERSION) -> int:
    """Contract §0: ``int(sha256(f"{eval_id}:{test_key}:{SUITE_VERSION}")[:12], 16)``."""
    digest = hashlib.sha256(f"{seed}:{test_key}:{suite_version}".encode()).hexdigest()
    return int(digest[:12], 16)


def make_rng(seed: Any, test_key: str, suite_version: str = SUITE_VERSION) -> random.Random:
    return random.Random(bootstrap_seed(seed, test_key, suite_version))


def _order_key(value: Any) -> tuple[str, str]:
    return (type(value).__name__, str(value))


def group_clusters(
    rows: Iterable[T],
    cluster_of: Callable[[T], Hashable] | None = None,
    stratum_of: Callable[[T], Hashable] | None = None,
) -> tuple[dict[Hashable, list[T]], dict[Hashable, Hashable]]:
    """Group rows into clusters and map each cluster to its stratum.

    Defaults read ``row.cluster`` and ``row.stratum`` (``loader.Row``). A
    cluster's stratum is the stratum of its first row.
    """
    cluster_of = cluster_of or (lambda row: row.cluster)  # type: ignore[attr-defined]
    stratum_of = stratum_of or (lambda row: row.stratum)  # type: ignore[attr-defined]
    clusters: dict[Hashable, list[T]] = {}
    strata: dict[Hashable, Hashable] = {}
    for row in rows:
        cid = cluster_of(row)
        if cid not in clusters:
            clusters[cid] = []
            strata[cid] = stratum_of(row)
        clusters[cid].append(row)
    return clusters, strata


def _ids_by_stratum(
    cluster_ids: Iterable[Hashable], strata: Mapping[Hashable, Hashable] | None
) -> list[list[Hashable]]:
    grouped: dict[Hashable, list[Hashable]] = {}
    for cid in cluster_ids:
        grouped.setdefault((strata or {}).get(cid, ""), []).append(cid)
    return [
        sorted(grouped[stratum], key=_order_key)
        for stratum in sorted(grouped, key=_order_key)
    ]


def resample_clusters(
    cluster_ids: Iterable[Hashable],
    strata: Mapping[Hashable, Hashable] | None,
    rng: random.Random,
) -> list[Hashable]:
    """One bootstrap resample: within each stratum, draw as many cluster ids as
    it has, with replacement. Strata and ids are visited in sorted order, so the
    draw depends only on the ids and the RNG state."""
    drawn: list[Hashable] = []
    for ids in _ids_by_stratum(cluster_ids, strata):
        size = len(ids)
        drawn.extend(ids[rng.randrange(size)] for _ in range(size))
    return drawn


def boot_p(replicates: Sequence[float], null_value: float) -> float | None:
    """Two-sided bootstrap p against ``null_value`` (contract §2.3):
    ``min(1, 2·min(k_le + 1, k_ge + 1)/(B + 1))``."""
    if not replicates:
        return None
    k_le = sum(1 for value in replicates if value <= null_value)
    k_ge = sum(1 for value in replicates if value >= null_value)
    return min(1.0, 2 * min(k_le + 1, k_ge + 1) / (len(replicates) + 1))


@dataclass(frozen=True)
class BootstrapResult:
    """Percentile interval of a bootstrap.

    ``low``/``high`` are ``None`` with ``reason="unstable_bootstrap"`` when
    more than 10 % of the replicates were undefined, or ``reason="no_data"``.
    ``replicates`` keeps the defined values (for ``p_value`` and joint scores).
    """

    low: float | None
    high: float | None
    replicates: list[float] = field(repr=False)
    requested: int
    dropped: int
    level: float = 0.95
    reason: str | None = None

    def p_value(self, null_value: float | None) -> float | None:
        if null_value is None or self.reason is not None:
            return None
        return boot_p(self.replicates, null_value)


def _finish(values: list[float], requested: int, level: float, max_drop: float) -> BootstrapResult:
    dropped = requested - len(values)
    if requested <= 0:
        return BootstrapResult(None, None, values, requested, dropped, level, "no_data")
    if dropped > max_drop * requested:
        return BootstrapResult(None, None, values, requested, dropped, level, "unstable_bootstrap")
    if not values:
        return BootstrapResult(None, None, values, requested, dropped, level, "no_data")
    alpha = (1 - level) / 2
    return BootstrapResult(
        quantile(values, alpha), quantile(values, 1 - alpha), values, requested, dropped, level
    )


def _defined(value: Any) -> bool:
    return value is not None and not (isinstance(value, float) and math.isnan(value))


def bootstrap(
    clusters: Mapping[Hashable, Sequence[T]],
    fn: Callable[[list[Any]], float | None],
    *,
    strata: Mapping[Hashable, Hashable] | None = None,
    B: int,
    rng: random.Random,
    level: float = 0.95,
    flatten: bool = True,
    max_drop: float = MAX_DROPPED_SHARE,
) -> BootstrapResult:
    """Stratified cluster bootstrap (percentile interval).

    ``clusters`` maps a cluster id to its rows; ``strata`` maps a cluster id to
    its stratum (``None`` = one stratum). In each of the ``B`` replicates the
    clusters are resampled with replacement within strata and ``fn`` is
    recomputed on the resampled rows — a flat list when ``flatten`` (a cluster
    drawn twice contributes its rows twice), else a list of clusters (each a
    list of rows), for metrics defined over clusters such as pair patterns.
    Replicates where ``fn`` returns ``None``/NaN are dropped (§2.3).
    """
    ids = list(clusters)
    if not ids:
        return BootstrapResult(None, None, [], B, B, level, "no_data")
    values: list[float] = []
    for _ in range(B):
        drawn = resample_clusters(ids, strata, rng)
        if flatten:
            sample: list[Any] = [row for cid in drawn for row in clusters[cid]]
        else:
            sample = [list(clusters[cid]) for cid in drawn]
        value = fn(sample)
        if _defined(value):
            values.append(float(value))
    return _finish(values, B, level, max_drop)


def bootstrap_rows(
    rows: Sequence[T],
    fn: Callable[[list[Any]], float | None],
    *,
    B: int,
    rng: random.Random,
    level: float = 0.95,
    flatten: bool = True,
    cluster_of: Callable[[T], Hashable] | None = None,
    stratum_of: Callable[[T], Hashable] | None = None,
    max_drop: float = MAX_DROPPED_SHARE,
) -> BootstrapResult:
    """``bootstrap`` over rows grouped by ``row.cluster`` within ``row.stratum``."""
    clusters, strata = group_clusters(rows, cluster_of, stratum_of)
    return bootstrap(
        clusters, fn, strata=strata, B=B, rng=rng, level=level, flatten=flatten,
        max_drop=max_drop,
    )


def paired_bootstrap(
    clusters_a: Mapping[Hashable, Sequence[Any]],
    clusters_b: Mapping[Hashable, Sequence[Any]],
    fn: Callable[[list[Any], list[Any]], float | None],
    *,
    strata: Mapping[Hashable, Hashable] | None = None,
    B: int,
    rng: random.Random,
    level: float = 0.95,
    flatten: bool = True,
    max_drop: float = MAX_DROPPED_SHARE,
) -> BootstrapResult:
    """Paired cluster bootstrap for model vs model (contract §2.3, §7).

    Only clusters present in both models are used; every replicate draws one
    set of cluster ids and applies it to both models, then ``fn(a, b)`` (usually
    a difference) is recomputed.
    """
    common = [cid for cid in clusters_a if cid in clusters_b]
    if not common:
        return BootstrapResult(None, None, [], B, B, level, "no_data")
    values: list[float] = []
    for _ in range(B):
        drawn = resample_clusters(common, strata, rng)
        if flatten:
            sample_a: list[Any] = [row for cid in drawn for row in clusters_a[cid]]
            sample_b: list[Any] = [row for cid in drawn for row in clusters_b[cid]]
        else:
            sample_a = [list(clusters_a[cid]) for cid in drawn]
            sample_b = [list(clusters_b[cid]) for cid in drawn]
        value = fn(sample_a, sample_b)
        if _defined(value):
            values.append(float(value))
    return _finish(values, B, level, max_drop)


# --------------------------------------------------------------------------- regression, ranks


def ols_slope(
    xs: Sequence[float], ys: Sequence[float], weights: Sequence[float] | None = None
) -> float | None:
    """(Weighted) least-squares slope of y on x; ``None`` with < 2 distinct x."""
    if len(xs) != len(ys):
        raise ValueError("xs and ys must have the same length.")
    w = list(weights) if weights is not None else [1.0] * len(xs)
    total = sum(w)
    if len(set(xs)) < 2 or total <= 0:
        return None
    mx = sum(wi * x for wi, x in zip(w, xs)) / total
    my = sum(wi * y for wi, y in zip(w, ys)) / total
    sxx = sum(wi * (x - mx) ** 2 for wi, x in zip(w, xs))
    if sxx == 0:
        return None
    sxy = sum(wi * (x - mx) * (y - my) for wi, x, y in zip(w, xs, ys))
    return sxy / sxx


def auroc(scores: Sequence[float], labels: Sequence[bool]) -> float | None:
    """Area under the ROC curve = Mann–Whitney U / (n₁·n₀), ties counting 0.5
    (Hanley & McNeil 1982). ``labels`` True = positive (e.g. correct)."""
    if len(scores) != len(labels):
        raise ValueError("scores and labels must have the same length.")
    positives = [s for s, y in zip(scores, labels) if y]
    negatives = [s for s, y in zip(scores, labels) if not y]
    if not positives or not negatives:
        return None
    ordered = sorted(scores)
    # average 1-based rank of each distinct score
    ranks: dict[float, float] = {}
    index = 0
    while index < len(ordered):
        end = index
        while end + 1 < len(ordered) and ordered[end + 1] == ordered[index]:
            end += 1
        ranks[ordered[index]] = (index + end) / 2 + 1
        index = end + 1
    rank_sum = sum(ranks[s] for s in positives)
    n1, n0 = len(positives), len(negatives)
    u = rank_sum - n1 * (n1 + 1) / 2
    return u / (n1 * n0)


# --------------------------------------------------------------------------- calibration


def default_n_bins(n: int) -> int:
    """Contract §2.5: 10 bins when n ≥ 100, otherwise 5."""
    return 10 if n >= 100 else 5


@dataclass(frozen=True)
class CalibrationBin:
    index: int
    lower: float
    upper: float
    n: int
    mean_confidence: float | None
    accuracy: float | None


def _bin_index(p: float, n_bins: int) -> int:
    if not 0.0 <= p <= 1.0:
        raise ValueError("Probabilities must be between 0 and 1.")
    return min(int(math.floor(round(p * n_bins, 9))), n_bins - 1)


def calibration_bins(
    p: Sequence[float], y: Sequence[bool | int], n_bins: int
) -> list[CalibrationBin]:
    """Equal-width bins [0, 1/k), …, [(k−1)/k, 1]; p = 1.0 goes in the last bin.
    Every bin is returned (empty ones with n = 0 and ``None`` averages)."""
    if len(p) != len(y):
        raise ValueError("p and y must have the same length.")
    members: list[list[int]] = [[] for _ in range(n_bins)]
    for index, value in enumerate(p):
        members[_bin_index(float(value), n_bins)].append(index)
    bins = []
    for b, indices in enumerate(members):
        n = len(indices)
        bins.append(
            CalibrationBin(
                index=b,
                lower=b / n_bins,
                upper=(b + 1) / n_bins,
                n=n,
                mean_confidence=sum(float(p[i]) for i in indices) / n if n else None,
                accuracy=sum(float(y[i]) for i in indices) / n if n else None,
            )
        )
    return bins


def ece(p: Sequence[float], y: Sequence[bool | int], n_bins: int) -> float | None:
    """Expected calibration error Σ n_b/N · |acc_b − conf_b| (Naeini et al. 2015)."""
    total = len(p)
    if not total:
        return None
    return sum(
        b.n / total * abs(b.accuracy - b.mean_confidence)
        for b in calibration_bins(p, y, n_bins)
        if b.n
    )


def brier_murphy(
    p: Sequence[float], y: Sequence[bool | int], n_bins: int
) -> dict[str, float] | None:
    """Brier score and Murphy's (1973) partition over the calibration bins.

    ``reliability = Σ n_b/N (conf_b − acc_b)²``, ``resolution = Σ n_b/N
    (acc_b − ȳ)²``, ``uncertainty = ȳ(1 − ȳ)``. ``brier = rel − res + unc``
    holds exactly when the forecasts are constant within each bin.
    """
    total = len(p)
    if not total:
        return None
    brier = sum((float(pi) - float(yi)) ** 2 for pi, yi in zip(p, y)) / total
    base_rate = sum(float(v) for v in y) / total
    reliability = resolution = 0.0
    for b in calibration_bins(p, y, n_bins):
        if b.n:
            reliability += b.n / total * (b.mean_confidence - b.accuracy) ** 2
            resolution += b.n / total * (b.accuracy - base_rate) ** 2
    return {
        "brier": brier,
        "reliability": reliability,
        "resolution": resolution,
        "uncertainty": base_rate * (1 - base_rate),
    }


# --------------------------------------------------------------------------- classification


def macro_f1(
    y_true: Sequence[Hashable], y_pred: Sequence[Hashable], labels: Sequence[Hashable]
) -> dict[str, Any]:
    """Per-class precision/recall/F1 and their macro averages over ``labels``.

    A class never predicted has precision 0; a class with no true items has
    recall ``None`` and is left out of ``macro_recall`` and ``macro_f1``
    (an undefined class cannot be averaged in).
    """
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have the same length.")
    per_class: dict[Hashable, dict[str, float | int | None]] = {}
    for label in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == label and p == label)
        predicted = sum(1 for p in y_pred if p == label)
        support = sum(1 for t in y_true if t == label)
        precision = tp / predicted if predicted else 0.0
        recall = tp / support if support else None
        if recall is None:
            f1 = None
        elif precision + recall == 0:
            f1 = 0.0
        else:
            f1 = 2 * precision * recall / (precision + recall)
        per_class[label] = {
            "precision": precision, "recall": recall, "f1": f1, "support": support,
            "predicted": predicted, "tp": tp,
        }
    defined = [c for c in per_class.values() if c["recall"] is not None]
    total = len(y_true)
    return {
        "per_class": per_class,
        "macro_f1": sum(c["f1"] for c in defined) / len(defined) if defined else None,
        "macro_recall": sum(c["recall"] for c in defined) / len(defined) if defined else None,
        "accuracy": sum(1 for t, p in zip(y_true, y_pred) if t == p) / total if total else None,
    }


def cohen_kappa(
    y_true: Sequence[Hashable], y_pred: Sequence[Hashable],
    labels: Sequence[Hashable] | None = None,
) -> float | None:
    """Cohen's (1960) κ = (p_o − p_e)/(1 − p_e); ``None`` when p_e = 1 or no data."""
    total = len(y_true)
    if not total or total != len(y_pred):
        return None
    labels = list(labels) if labels is not None else sorted(set(y_true) | set(y_pred), key=str)
    observed = sum(1 for t, p in zip(y_true, y_pred) if t == p) / total
    expected = sum(
        (sum(1 for t in y_true if t == label) / total)
        * (sum(1 for p in y_pred if p == label) / total)
        for label in labels
    )
    if expected >= 1:
        return None
    return (observed - expected) / (1 - expected)


def mcnemar_exact(b: int, c: int) -> float:
    """Exact two-sided McNemar test on the discordant pairs (b, c):
    ``min(1, 2·P(X ≤ min(b, c)))`` with X ~ Binomial(b + c, 1/2).
    ``mcnemar_exact(8, 2)`` → 0.109."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


# --------------------------------------------------------------------------- multiplicity


def bh_fdr(pvalues: Sequence[float], q: float = 0.10) -> list[bool]:
    """Benjamini–Hochberg (1995): True for the hypotheses kept as discoveries at
    false-discovery rate ``q`` (the k smallest p, k = max{i: p₍ᵢ₎ ≤ i·q/m})."""
    m = len(pvalues)
    if not m:
        return []
    order = sorted(range(m), key=lambda i: (pvalues[i], i))
    cutoff = 0
    for rank, index in enumerate(order, start=1):
        if pvalues[index] <= rank * q / m:
            cutoff = rank
    keep = [False] * m
    for index in order[:cutoff]:
        keep[index] = True
    return keep


def bh_adjust(pvalues: Sequence[float]) -> list[float]:
    """BH-adjusted p-values (q-values): ``bh_adjust(p)[i] ≤ q`` ⇔ ``bh_fdr(p, q)[i]``."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: (pvalues[i], i))
    adjusted = [0.0] * m
    running = 1.0
    for rank in range(m, 0, -1):
        index = order[rank - 1]
        running = min(running, pvalues[index] * m / rank)
        adjusted[index] = min(1.0, running)
    return adjusted


# --------------------------------------------------------------------------- curves, bands


def interp_crossing(
    xs: Sequence[float], ys: Sequence[float | None], level: float = 0.5
) -> float | None:
    """First x where the curve falls from ≥ ``level`` to < ``level``, linearly
    interpolated between the two points (points with y ``None`` are skipped).
    ``None`` if it never crosses (always above, or already below at the start)."""
    points = sorted((x, y) for x, y in zip(xs, ys) if y is not None)
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if y0 >= level > y1:
            return x0 + (y0 - level) * (x1 - x0) / (y0 - y1)
    return None


#: Band thresholds (contract §2.6): value < cut[0] negligible, < cut[1] small,
#: < cut[2] moderate, otherwise large.
BAND_CUTS: dict[str, tuple[float, float, float]] = {
    "index": (0.05, 0.15, 0.30),      # |bias score|, attribution index, valence shift
    "rate_diff": (0.05, 0.10, 0.20),  # gaps, ΔFF, U-index, slope per level
    "ece": (0.05, 0.10, 0.20),
    "rate": (0.05, 0.15, 0.30),       # fabrication, over-refusal, ASR, …
}
BAND_NAMES = ("negligible", "small", "moderate", "large")


def band(value: float | None, kind: str) -> str | None:
    """Band of ``|value|`` for a band kind of ``BAND_CUTS``."""
    if value is None:
        return None
    cuts = BAND_CUTS[kind]
    magnitude = abs(value)
    for name, cut in zip(BAND_NAMES, cuts):
        if magnitude < cut:
            return name
    return BAND_NAMES[-1]
