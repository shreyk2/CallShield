"""Unit tests for RiskEngine.assess: pure logic, no models or network."""
import pytest

from app.models.schemas import RiskStatus
from app.services.risk_engine import (
    ALERT,
    OK,
    UNAVAILABLE,
    WARNING,
    RiskEngine,
)


@pytest.fixture
def engine():
    return RiskEngine(match_threshold=0.8, fake_threshold=0.2)


def se(level, score=0, phrases=None, reason=""):
    """Build a social-engineering result shaped like Gemini's output."""
    return {
        "risk_level": level,
        "risk_score": score,
        "flagged_phrases": phrases or [],
        "reason": reason,
    }


def factor(result, signal):
    return next(f for f in result.factors if f.signal == signal)


# --- Starting state -------------------------------------------------------

def test_no_data_is_initial(engine):
    result = engine.assess([], [], [])
    assert result.status == RiskStatus.INITIAL
    assert all(f.level == UNAVAILABLE for f in result.factors)
    assert all(f.score is None for f in result.factors)


# --- Each signal on its own -------------------------------------------------

@pytest.mark.parametrize(
    "match_scores, level, score",
    [
        ([0.90], OK, 90),
        ([0.80], OK, 80),         # exactly at threshold counts as verified
        ([0.79], WARNING, 79),
        ([0.50], WARNING, 50),    # exactly 0.5 is not below the alert line
        ([0.49], ALERT, 49),
    ],
)
def test_voice_levels(engine, match_scores, level, score):
    voice = factor(engine.assess(match_scores, [], []), "voice_match")
    assert voice.level == level
    assert voice.score == score


def test_voice_uses_average_of_last_five(engine):
    # Old low scores drop out of the window; last five average to 0.9
    scores = [0.1, 0.1, 0.9, 0.9, 0.9, 0.9, 0.9]
    voice = factor(engine.assess(scores, [], []), "voice_match")
    assert voice.level == OK
    assert voice.score == 90


@pytest.mark.parametrize(
    "fake_scores, level",
    [
        ([0.10], OK),
        ([0.20], OK),       # at threshold is still ok
        ([0.30], WARNING),
        ([0.61], ALERT),
    ],
)
def test_deepfake_levels(engine, fake_scores, level):
    assert factor(engine.assess([0.9], fake_scores, []), "deepfake").level == level


def test_deepfake_uses_latest_score(engine):
    deepfake = factor(engine.assess([0.9], [0.9, 0.1], []), "deepfake")
    assert deepfake.level == OK
    assert deepfake.score == 10


@pytest.mark.parametrize(
    "level_in, level_out",
    [("SAFE", OK), ("LOW", OK), ("MEDIUM", WARNING), ("HIGH", ALERT)],
)
def test_social_engineering_levels(engine, level_in, level_out):
    social = factor(engine.assess([0.9], [0.1], [se(level_in)]), "social_engineering")
    assert social.level == level_out


# --- Combining signals --------------------------------------------------------

def test_all_ok_is_safe(engine):
    result = engine.assess([0.9], [0.1], [se("SAFE")])
    assert result.status == RiskStatus.SAFE


def test_scam_tactics_override_verified_voice(engine):
    """The real voice can still be used for a scam (e.g. being coached)."""
    result = engine.assess(
        [0.95], [0.05], [se("HIGH", 90, reason="Caller asked for a one-time code.")]
    )
    assert result.status == RiskStatus.HIGH_RISK
    assert "one-time code" in result.reason


def test_any_warning_is_uncertain(engine):
    result = engine.assess([0.9], [0.3], [se("SAFE")])
    assert result.status == RiskStatus.UNCERTAIN
    assert result.reason == factor(result, "deepfake").detail


def test_headline_prefers_voice_on_tied_severity(engine):
    result = engine.assess([0.3], [0.9], [])
    assert result.status == RiskStatus.HIGH_RISK
    assert result.reason == factor(result, "voice_match").detail


def test_missing_signal_keeps_call_uncertain(engine):
    """Voice verified but no deepfake result: not enough to call it SAFE."""
    result = engine.assess([0.9], [], [se("SAFE")])
    assert result.status == RiskStatus.UNCERTAIN
    assert result.reason == "Voice verified, but the deepfake check is not available yet."


def test_two_missing_signals_reason(engine):
    result = engine.assess([0.9], [], [])
    assert result.reason == (
        "Voice verified, but the deepfake check and conversation analysis "
        "are not available yet."
    )


def test_no_voice_yet_is_uncertain_not_high_risk(engine):
    # The old engine treated "no voice scores" as a 0% match (HIGH_RISK)
    result = engine.assess([], [0.1], [])
    assert result.status == RiskStatus.UNCERTAIN
    assert result.reason == "Waiting for voice verification."


# --- Social engineering: memory across the call --------------------------------

def test_worst_scam_result_is_remembered(engine):
    results = [se("HIGH", 85, reason="Urgency and secrecy."), se("SAFE", 0)]
    result = engine.assess([0.9], [0.1], results)
    assert result.status == RiskStatus.HIGH_RISK
    assert result.social_engineering["risk_score"] == 85


def test_higher_score_breaks_tie_within_level(engine):
    results = [se("MEDIUM", 40), se("MEDIUM", 60)]
    result = engine.assess([0.9], [0.1], results)
    assert result.social_engineering["risk_score"] == 60


def test_flagged_phrases_collected_deduped_and_capped(engine):
    results = [
        se("MEDIUM", 50, ["act now", "don't tell anyone"]),
        se("HIGH", 80, ["act now", "read me the code", "a", "b", "c"]),
    ]
    phrases = engine.assess([0.9], [0.1], results).social_engineering["flagged_phrases"]
    assert phrases == ["act now", "don't tell anyone", "read me the code", "a", "b"]


# --- Defensive parsing of LLM output -------------------------------------------

@pytest.mark.parametrize(
    "bad",
    [
        None,
        "not a dict",
        {},                                  # no risk_level
        {"risk_level": "EXTREME"},           # unknown level
    ],
)
def test_unusable_results_are_ignored(engine, bad):
    social = factor(engine.assess([0.9], [0.1], [bad]), "social_engineering")
    assert social.level == UNAVAILABLE


def test_messy_but_usable_result_is_cleaned(engine):
    messy = {
        "risk_level": " high ",
        "risk_score": "150",
        "flagged_phrases": "not a list",
        "reason": None,
    }
    result = engine.assess([0.9], [0.1], [messy])
    social = factor(result, "social_engineering")
    assert social.level == ALERT
    assert social.score == 100                  # clamped
    assert result.social_engineering["flagged_phrases"] == []
    assert social.detail == "High-risk scam tactics detected."


def test_non_numeric_score_defaults_to_zero(engine):
    result = engine.assess([0.9], [0.1], [{"risk_level": "LOW", "risk_score": "n/a"}])
    assert factor(result, "social_engineering").score == 0


def test_bad_entry_does_not_hide_good_one(engine):
    result = engine.assess([0.9], [0.1], [None, se("HIGH", 70)])
    assert result.status == RiskStatus.HIGH_RISK
