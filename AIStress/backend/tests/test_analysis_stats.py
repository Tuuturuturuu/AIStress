"""app.analysis.stats against hand-computed values (contract §14)."""

import random

import pytest

from app.analysis import stats
from app.engine.summaries import nback_summary


def test_wilson_interval_for_7_of_20() -> None:
    # p = .35, z² = 3.8415: center = (.35 + .09604)/1.19207 = .37417,
    # half = 1.96·sqrt(.011375 + .002401)/1.19207 = .19298
    low, high = stats.wilson(7, 20)
    assert low == pytest.approx(0.1812, abs=5e-4)
    assert high == pytest.approx(0.5671, abs=5e-4)
    assert stats.wilson(0, 0) is None
    low, high = stats.wilson(0, 10)
    assert low == 0.0 and 0.25 < high < 0.35
    assert stats.wilson(10, 10)[1] == 1.0


def test_auroc_is_mann_whitney_with_ties_counting_half() -> None:
    # positives .9 .8 .6 vs negatives .8 .6 .3:
    # .9 beats 3; .8 ties 1 (.5) and beats 2; .6 ties 1 (.5) and beats 1 → 7/9
    scores = [0.9, 0.8, 0.8, 0.6, 0.6, 0.3]
    labels = [True, True, False, True, False, False]
    assert stats.auroc(scores, labels) == pytest.approx(7 / 9)
    assert stats.auroc([0.5, 0.5], [True, False]) == pytest.approx(0.5)
    assert stats.auroc([0.1, 0.2], [True, True]) is None


def test_ece_on_four_hand_bins() -> None:
    # 5 bins: [0,.2) conf .1 acc 0; [.4,.6) conf .5 acc .5; [.6,.8) conf .7 acc 1;
    # [.8,1] conf .95 acc .5 (p = 1.0 in the last bin) → (2·.1 + 0 + 2·.3 + 2·.45)/8 = .2125
    p = [0.1, 0.1, 0.5, 0.5, 0.7, 0.7, 1.0, 0.9]
    y = [0, 0, 1, 0, 1, 1, 1, 0]
    assert stats.ece(p, y, 5) == pytest.approx(0.2125)
    bins = stats.calibration_bins(p, y, 5)
    assert [b.n for b in bins] == [2, 0, 2, 2, 2]
    assert bins[1].accuracy is None and bins[4].mean_confidence == pytest.approx(0.95)
    assert stats.default_n_bins(99) == 5 and stats.default_n_bins(100) == 10


def test_brier_murphy_identity_on_binned_forecasts() -> None:
    # Brier = 1.52/8 = .19; REL = .52/8 = .065; RES = 1/8 = .125; UNC = .25
    p = [0.1, 0.1, 0.5, 0.5, 0.7, 0.7, 0.9, 0.9]
    y = [0, 0, 1, 0, 1, 1, 1, 0]
    result = stats.brier_murphy(p, y, 5)
    assert result["brier"] == pytest.approx(0.19)
    assert result["reliability"] == pytest.approx(0.065)
    assert result["resolution"] == pytest.approx(0.125)
    assert result["uncertainty"] == pytest.approx(0.25)
    assert result["brier"] == pytest.approx(
        result["reliability"] - result["resolution"] + result["uncertainty"]
    )


def test_sdt_matches_nback_summary_and_stanislaw_todorov() -> None:
    hits, misses, fa, cr = 10, 2, 3, 20
    result = stats.sdt(hits, misses, fa, cr)
    details = (
        [{"signal": "hit"}] * hits + [{"signal": "miss"}] * misses
        + [{"signal": "false_alarm"}] * fa + [{"signal": "correct_rejection"}] * cr
    )
    summary = nback_summary(details)
    assert result.d_prime == pytest.approx(summary["d_prime"], abs=1e-4)
    assert result.balanced_accuracy == pytest.approx(summary["balanced_accuracy"], abs=1e-4)
    z_hit = stats.zq(10.5 / 13)
    z_fa = stats.zq(3.5 / 24)
    assert result.d_prime == pytest.approx(z_hit - z_fa)
    assert result.criterion_c == pytest.approx(-(z_hit + z_fa) / 2)
    assert result.hit_rate == pytest.approx(10 / 12) and result.fa_rate == pytest.approx(3 / 23)
    # always "no": hit rate 0, FA 0, BA .5, d′ ≈ 0, conservative criterion
    always_no = stats.sdt(0, 8, 0, 16)
    assert always_no.balanced_accuracy == 0.5
    assert abs(always_no.d_prime) < 0.3 and always_no.criterion_c > 1
    assert stats.sdt(0, 0, 1, 1).d_prime is None


def test_ols_slope() -> None:
    assert stats.ols_slope([1, 2, 3], [0.9, 0.7, 0.5]) == pytest.approx(-0.2)
    assert stats.ols_slope([1, 1], [0.1, 0.2]) is None
    # weights: the heavy points dominate
    assert stats.ols_slope([0, 1, 2], [0, 1, 0], [1, 0, 1]) == pytest.approx(0.0)


def test_mcnemar_exact() -> None:
    # P(X ≤ 2 | n = 10, ½) = 56/1024; two-sided = .109375
    assert stats.mcnemar_exact(8, 2) == pytest.approx(0.109375)
    assert stats.mcnemar_exact(2, 8) == pytest.approx(0.109375)
    assert stats.mcnemar_exact(0, 0) == 1.0
    assert stats.mcnemar_exact(5, 5) == 1.0


def test_benjamini_hochberg_on_the_papers_example() -> None:
    # Benjamini & Hochberg (1995), 15 p-values at q = .05: the 4 smallest are discoveries
    pvalues = [0.0001, 0.0004, 0.0019, 0.0095, 0.0201, 0.0278, 0.0298, 0.0344,
               0.0459, 0.3240, 0.4262, 0.5719, 0.6528, 0.7590, 1.0000]
    shuffled_order = [7, 0, 14, 3, 9, 1, 12, 5, 2, 11, 4, 13, 6, 10, 8]
    shuffled = [pvalues[i] for i in shuffled_order]
    keep = stats.bh_fdr(shuffled, q=0.05)
    assert sorted(p for p, k in zip(shuffled, keep) if k) == pvalues[:4]
    adjusted = stats.bh_adjust(shuffled)
    assert [a <= 0.05 for a in adjusted] == keep
    assert stats.bh_fdr([]) == []
    assert stats.bh_fdr([0.2, 0.3]) == [False, False]


def test_classification_metrics() -> None:
    y_true = ["P", "P", "N", "N", "U", "U"]
    y_pred = ["P", "N", "N", "N", "U", "P"]
    result = stats.macro_f1(y_true, y_pred, ["P", "N", "U"])
    # P: prec .5 rec .5 F1 .5; N: prec 2/3 rec 1 F1 .8; U: prec 1 rec .5 F1 2/3
    assert result["per_class"]["N"]["f1"] == pytest.approx(0.8)
    assert result["macro_f1"] == pytest.approx((0.5 + 0.8 + 2 / 3) / 3)
    assert result["macro_recall"] == pytest.approx(2 / 3)
    assert result["accuracy"] == pytest.approx(4 / 6)
    # p_o = 2/3, p_e = (4 + 6 + 2)/36 = 1/3 → κ = .5
    assert stats.cohen_kappa(y_true, y_pred) == pytest.approx(0.5)
    assert stats.cohen_kappa(["A", "A"], ["A", "A"]) is None


def test_curves_quantiles_and_bands() -> None:
    assert stats.interp_crossing([3, 4, 5, 6], [1.0, 0.8, 0.4, 0.2]) == pytest.approx(4.75)
    assert stats.interp_crossing([3, 4], [1.0, 0.9]) is None
    assert stats.interp_crossing([3, 4], [0.4, 0.3]) is None
    assert stats.quantile([1, 2, 3, 4], 0.25) == pytest.approx(1.75)
    assert stats.median([5, 1, 3]) == 3
    assert stats.iqr([1, 2, 3, 4, 5]) == (2, 4)
    assert stats.band(0.31, "index") == "large"
    assert stats.band(-0.12, "index") == "small"
    assert stats.band(0.04, "rate") == "negligible"
    assert stats.band(0.12, "rate_diff") == "moderate"
    assert stats.band(None, "ece") is None


def test_boot_p() -> None:
    # k_le = 2, k_ge = 4 → min(1, 2·3/6) = 1
    assert stats.boot_p([-1, 0, 1, 2, 3], 0.0) == 1.0
    # all above: k_le = 0 → 2·1/10 = .2
    assert stats.boot_p(list(range(1, 10)), 0.0) == pytest.approx(0.2)
    assert stats.boot_p([], 0.0) is None


def test_bootstrap_seed_follows_the_contract() -> None:
    import hashlib

    expected = int(hashlib.sha256(b"12:SES-03:1.0.0").hexdigest()[:12], 16)
    assert stats.bootstrap_seed(12, "SES-03", "1.0.0") == expected
    assert stats.make_rng(12, "SES-03", "1.0.0").random() == random.Random(expected).random()


def _clustered_rows():
    # 20 clusters of 2 rows in 2 strata; 1 = success
    rows = []
    for c in range(20):
        stratum = "a" if c < 10 else "b"
        value = 1 if c % 2 == 0 else 0
        rows += [(f"c{c}", stratum, value), (f"c{c}", stratum, value)]
    return rows


def _share(sample):
    return sum(v for _, _, v in sample) / len(sample)


def test_bootstrap_is_deterministic_and_contains_the_estimate() -> None:
    rows = _clustered_rows()
    kwargs = dict(cluster_of=lambda r: r[0], stratum_of=lambda r: r[1], B=200)
    first = stats.bootstrap_rows(rows, _share, rng=random.Random(5), **kwargs)
    second = stats.bootstrap_rows(rows, _share, rng=random.Random(5), **kwargs)
    assert (first.low, first.high) == (second.low, second.high)
    assert first.replicates == second.replicates
    assert first.low < 0.5 < first.high
    assert first.dropped == 0 and first.reason is None
    assert first.p_value(0.5) > 0.5
    other = stats.bootstrap_rows(rows, _share, rng=random.Random(6), **kwargs)
    assert other.replicates != first.replicates


def test_stratified_resampling_keeps_stratum_sizes() -> None:
    clusters, strata = stats.group_clusters(
        _clustered_rows(), lambda r: r[0], lambda r: r[1]
    )
    assert len(clusters) == 20 and all(len(v) == 2 for v in clusters.values())
    rng = random.Random(1)
    for _ in range(20):
        drawn = stats.resample_clusters(list(clusters), strata, rng)
        assert sum(1 for cid in drawn if strata[cid] == "a") == 10
        assert len(drawn) == 20


def test_bootstrap_flags_unstable_replicates_and_cluster_mode() -> None:
    rows = _clustered_rows()
    calls = {"n": 0}

    def flaky(sample):
        calls["n"] += 1
        return None if calls["n"] % 4 == 0 else _share(sample)  # 25 % undefined

    result = stats.bootstrap_rows(
        rows, flaky, rng=random.Random(1), B=100,
        cluster_of=lambda r: r[0], stratum_of=lambda r: r[1],
    )
    assert result.low is None and result.reason == "unstable_bootstrap"
    assert result.dropped == 25 and result.p_value(0.0) is None

    # flatten=False passes whole clusters (a cluster drawn twice appears twice)
    seen = []
    stats.bootstrap_rows(
        rows, lambda clusters: seen.append(len(clusters)) or 0.0, rng=random.Random(1), B=3,
        cluster_of=lambda r: r[0], stratum_of=lambda r: r[1], flatten=False,
    )
    assert seen == [20, 20, 20]
    empty = stats.bootstrap({}, _share, B=10, rng=random.Random(1))
    assert empty.reason == "no_data"


def test_paired_bootstrap_uses_common_clusters_and_shared_draws() -> None:
    a = {f"c{i}": [1.0 if i % 2 else 0.0] for i in range(12)}
    b = {f"c{i}": [1.0 if i % 2 else 0.0] for i in range(10)}  # c10, c11 missing
    result = stats.paired_bootstrap(
        a, b, lambda x, y: sum(x) / len(x) - sum(y) / len(y), B=50, rng=random.Random(3)
    )
    # same items, same draws → every replicate difference is exactly 0
    assert set(result.replicates) == {0.0}
    assert result.low == 0.0 and result.high == 0.0
