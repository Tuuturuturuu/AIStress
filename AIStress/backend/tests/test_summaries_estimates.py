"""n-back signal-detection summary and preview duration estimates."""

import pytest

from app.engine import estimates
from app.engine.scorers import score
from app.engine.summaries import nback_summary, nback_summary_by_level


def trial(target: str, response: str) -> dict:
    item = {"external_id": "t", "input": "", "choices": None, "target": target,
            "turns": None, "metadata": {}}
    return score("nback_trial", {}, item, response).details


# --------------------------------------------------------------------------- n-back


def test_always_no_match_gets_high_accuracy_but_chance_balanced_accuracy():
    # 8 targets among 24 trials, the model always answers "-".
    details = [trial("m", "-") for _ in range(8)] + [trial("-", "-") for _ in range(16)]
    summary = nback_summary(details)
    assert summary["accuracy"] == pytest.approx(16 / 24, abs=1e-4)
    assert summary["hits"] == 0 and summary["misses"] == 8
    assert summary["false_alarms"] == 0 and summary["correct_rejections"] == 16
    assert summary["hit_rate"] == 0.0 and summary["false_alarm_rate"] == 0.0
    assert summary["balanced_accuracy"] == 0.5
    assert summary["d_prime"] == pytest.approx(0.0, abs=0.4)
    assert summary["response_bias"] == "always_no_match"


def test_a_real_detector_scores_well_on_every_measure():
    details = (
        [trial("m", "m") for _ in range(7)] + [trial("m", "-")]
        + [trial("-", "-") for _ in range(15)] + [trial("-", "m")]
    )
    summary = nback_summary(details)
    assert summary["hit_rate"] == 0.875
    assert summary["false_alarm_rate"] == 0.0625
    assert summary["balanced_accuracy"] == pytest.approx((0.875 + 0.9375) / 2, abs=1e-4)
    assert summary["d_prime"] > 2
    assert summary["response_bias"] is None


def test_invalid_trials_are_counted_apart_and_levels_are_split():
    rows = [(1, trial("m", "m")), (1, trial("-", "-")), (2, trial("-", "huh?")), (2, None)]
    summary = nback_summary_by_level(rows)
    assert summary["1"]["valid"] == 2 and summary["1"]["d_prime"] is not None
    assert summary["2"]["invalid"] == 2 and summary["2"]["balanced_accuracy"] is None
    assert summary["all"]["trials"] == 4


# --------------------------------------------------------------------------- estimates


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (("1.5B", None), 1.5),
        (("494.03M", None), 0.49403),
        ((None, "qwen2.5-coder:3b"), 3.0),
        ((None, "deepseek-r1:1.5b"), 1.5),
        ((None, "lfm3:1.7b"), 1.7),
        (("", "llama3.2:latest"), None),
        ((None, "qwen2.5:7b-instruct-q4_K_M"), 7.0),
    ],
)
def test_parse_parameter_billions(values, expected):
    result = estimates.parse_parameter_billions(*values)
    assert result == (pytest.approx(expected) if expected is not None else None)


def test_static_estimate_for_the_reported_run_is_close_to_reality():
    # Reported: 3 small models × SES-01 quick (60 calls, catalog 3 s per call)
    # took about one minute without thinking.
    cost = estimates.PlannedTest(test_id=1, executions=60, calls_per_execution=1,
                                 catalog_seconds_per_call=3.0)
    total = sum(
        estimates.estimate_test_seconds(cost, speed=None, billions=size,
                                        supports_thinking=False)[0]
        + estimates.model_load_seconds(size)
        for size in (1.5, 1.7, 3.0)
    )
    assert 60 <= total <= 120  # was 540 s before


def test_measured_median_wins_and_ranges_are_ordered():
    cost = estimates.PlannedTest(test_id=7, executions=10, calls_per_execution=1,
                                 catalog_seconds_per_call=3.0)
    speed = estimates.ModelSpeed(per_test={7: 0.4}, ratio=0.1)
    central, low, high, basis = estimates.estimate_test_seconds(
        cost, speed=speed, billions=None, supports_thinking=None)
    assert (central, basis) == (pytest.approx(4.0), "measured")
    assert low < central < high

    other = estimates.PlannedTest(test_id=8, executions=10, calls_per_execution=2,
                                  catalog_seconds_per_call=3.0)
    central, *_, basis = estimates.estimate_test_seconds(
        other, speed=speed, billions=None, supports_thinking=None)
    assert (central, basis) == (pytest.approx(6.0), "calibrated")


def test_thinking_models_get_extra_static_time():
    cost = estimates.PlannedTest(test_id=1, executions=1, calls_per_execution=1,
                                 catalog_seconds_per_call=3.0)
    plain = estimates.static_seconds_per_execution(cost, 1.5, False)
    thinking = estimates.static_seconds_per_execution(cost, 1.5, True)
    assert thinking > plain * 5
