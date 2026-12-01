"""Tests for evals.metrics with small hand-checked score lists."""
import math

import pytest

from evals.metrics import (
    HIGH_RISK,
    REVIEW,
    VERIFIED,
    dashboard_levels,
    equal_error_rate,
    false_accept_rate,
    false_reject_rate,
    sweep,
)

GENUINE = [0.90, 0.85, 0.82, 0.78, 0.60]   # 2 of 5 below 0.8
IMPOSTOR = [0.40, 0.55, 0.65, 0.80, 0.30]  # 1 of 5 at or above 0.8


def test_false_reject_rate_counts_genuine_below_threshold():
    assert false_reject_rate(GENUINE, 0.8) == pytest.approx(0.4)


def test_false_accept_rate_counts_impostor_at_or_above_threshold():
    assert false_accept_rate(IMPOSTOR, 0.8) == pytest.approx(0.2)  # 0.80 counts as accepted


def test_empty_inputs_are_nan_not_zero():
    # "no data" must not read as a perfect 0% error rate
    assert math.isnan(false_reject_rate([], 0.8))
    assert math.isnan(false_accept_rate([], 0.8))


def test_sweep_trades_false_rejects_for_false_accepts():
    low, high = sweep(GENUINE, IMPOSTOR, [0.5, 0.9])
    assert (low.frr, low.far) == (0.0, pytest.approx(0.6))
    assert (high.frr, high.far) == (pytest.approx(0.8), 0.0)


def test_equal_error_rate_on_separable_scores_is_zero():
    point = equal_error_rate([0.9, 0.85, 0.8], [0.3, 0.4, 0.5])
    assert point.frr == point.far == 0.0
    assert 0.5 < point.threshold <= 0.8


def test_equal_error_rate_on_overlapping_scores():
    point = equal_error_rate(GENUINE, IMPOSTOR)
    # At 0.78: genuine 0.60 is rejected (FRR 1/5) and impostor 0.80 gets
    # through (FAR 1/5). At 0.65 FAR is 2/5; at 0.80 FRR is 2/5.
    assert point.threshold == pytest.approx(0.78)
    assert point.frr == point.far == pytest.approx(0.2)


def test_equal_error_rate_needs_both_sides():
    with pytest.raises(ValueError):
        equal_error_rate(GENUINE, [])


def test_dashboard_levels_use_rolling_average_of_five():
    # One bad window (0.3) drags the next 3 averages to 0.78 (needs review),
    # but never to high risk: the 5-score average softens a single outlier
    levels = dashboard_levels([0.9, 0.9, 0.9, 0.9, 0.3, 0.9, 0.9])
    assert levels[VERIFIED] == pytest.approx(4 / 7)
    assert levels[REVIEW] == pytest.approx(3 / 7)
    assert levels[HIGH_RISK] == 0.0


def test_dashboard_levels_high_risk_below_half():
    levels = dashboard_levels([0.45, 0.45, 0.45])
    assert levels == {VERIFIED: 0.0, REVIEW: 0.0, HIGH_RISK: 1.0}


# --- How run_voice_eval groups trial scores (no model needed) ----------------

from evals.run_voice_eval import TrialResult, summarize  # noqa: E402


def trial(speaker, scores, kind="human"):
    return TrialResult(clip=f"{speaker}.wav", enrolled="customer", speaker=speaker,
                       kind=kind, genuine=speaker == "customer", scores=scores)


def test_summary_splits_genuine_human_and_synthetic_and_ignores_skips():
    results = [
        trial("customer", [0.9, None, 0.7, 0.85]),       # 1 of 3 scored below 0.8
        trial("friend", [0.5, 0.82, None]),               # 1 of 2 at/above 0.8
        trial("robot", [0.3, 0.4], kind="synthetic"),     # none get through
    ]
    s = summarize(results, threshold=0.8)
    assert s["genuine_windows"] == 3
    assert s["frr"] == pytest.approx(1 / 3)
    assert s["far_human"] == pytest.approx(0.5)
    assert s["far_synthetic"] == 0.0
    assert s["eer_against"] == "human"  # real people are the meaningful test


def test_clones_are_reported_separately_and_left_out_of_eer():
    results = [
        trial("customer", [0.9, 0.85, 0.75]),
        trial("friend", [0.5, 0.55]),
        trial("robot", [0.4, 0.45], kind="synthetic"),
        trial("ai_clone", [0.86, 0.84, 0.88], kind="clone"),  # sounds like the customer
    ]
    s = summarize(results, threshold=0.8)
    assert s["far_clone"] == 1.0         # every clone window passes voice match...
    assert s["far_synthetic"] == 0.0     # ...and is not blended into the TTS voices
    assert s["clone_windows"] == 3
    # EER against real people only: 0.75 genuine vs 0.55 friend is separable
    assert s["eer"] == 0.0


def test_unknown_kind_is_rejected(tmp_path):
    import json

    from evals.run_voice_eval import run

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "enrollments": {},
        "trials": [{"enrolled": "c", "clip": "x.wav", "speaker": "y", "kind": "syntehtic"}],
    }))
    with pytest.raises(ValueError, match="kind must be one of"):
        run(manifest, step=0.5, compare_old=False)


def test_summary_falls_back_to_synthetic_when_no_human_impostors():
    results = [trial("customer", [0.9, 0.85]), trial("robot", [0.3], kind="synthetic")]
    s = summarize(results, threshold=0.8)
    assert math.isnan(s["far_human"])
    assert s["eer_against"] == "synthetic"
