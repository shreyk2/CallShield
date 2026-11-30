"""Risk Engine - Compute risk scores and status"""
from dataclasses import dataclass
from typing import Any, Optional, Tuple
from ..models.schemas import RiskStatus

# Each signal gets one of these levels. Order matters: higher = more severe.
UNAVAILABLE = "unavailable"  # no result yet, or the detector failed
OK = "ok"
WARNING = "warning"
ALERT = "alert"
_SEVERITY = {UNAVAILABLE: 0, OK: 1, WARNING: 2, ALERT: 3}

# Gemini returns one of these risk levels for social engineering
_SE_LEVELS = {"SAFE": OK, "LOW": OK, "MEDIUM": WARNING, "HIGH": ALERT}

# Hard limits that trigger an alert regardless of the configurable thresholds
_VOICE_ALERT_BELOW = 0.5
_FAKE_ALERT_ABOVE = 0.6

_MAX_PHRASES = 5

_SIGNAL_NAMES = {
    "voice_match": "voice verification",
    "deepfake": "the deepfake check",
    "social_engineering": "conversation analysis",
}


@dataclass
class RiskFactor:
    """One signal's contribution to the verdict, with a plain-English reason."""
    signal: str            # "voice_match" | "deepfake" | "social_engineering"
    level: str             # UNAVAILABLE | OK | WARNING | ALERT
    score: Optional[int]   # 0-100, None when unavailable
    detail: str


@dataclass
class RiskAssessment:
    """Full verdict: overall status, headline reason, and per-signal factors."""
    status: RiskStatus
    reason: str
    mean_match: float
    mean_fake: float
    factors: list[RiskFactor]
    # Worst social-engineering result so far (cleaned up), or None
    social_engineering: Optional[dict]


def _clean_se_result(result: Any) -> Optional[dict]:
    """
    Validate one social-engineering result from Gemini.

    LLM output is not guaranteed to match the format we asked for, so convert
    and clamp what we can and drop entries we can't use instead of crashing.
    """
    if not isinstance(result, dict):
        return None

    level = str(result.get("risk_level", "")).strip().upper()
    if level not in _SE_LEVELS:
        return None

    try:
        score = int(float(result.get("risk_score", 0)))
    except (TypeError, ValueError):
        score = 0
    score = max(0, min(100, score))

    phrases = result.get("flagged_phrases") or []
    if not isinstance(phrases, list):
        phrases = []
    phrases = [str(p).strip() for p in phrases if str(p).strip()]

    return {
        "risk_level": level,
        "risk_score": score,
        "flagged_phrases": phrases,
        "reason": str(result.get("reason") or "").strip(),
    }


class RiskEngine:
    """Analyze risk based on voice matching, deepfake detection and social engineering"""

    def __init__(self, match_threshold: float = 0.8, fake_threshold: float = 0.2):
        self.match_threshold = match_threshold
        self.fake_threshold = fake_threshold

    def assess(
        self,
        match_scores: list[float],
        fake_scores: list[float],
        se_results: list[dict],
    ) -> RiskAssessment:
        """
        Combine all three signals into one verdict.

        Rules:
        - Any signal at ALERT   -> HIGH_RISK
        - Any signal at WARNING -> UNCERTAIN
        - All three OK          -> SAFE
        - Otherwise (something still unavailable) -> UNCERTAIN
        The headline reason is the detail of the most severe signal.
        """
        voice, mean_match = self._voice_factor(match_scores)
        deepfake, mean_fake = self._deepfake_factor(fake_scores)
        social, worst_se = self._social_engineering_factor(se_results)
        factors = [voice, deepfake, social]

        if all(f.level == UNAVAILABLE for f in factors):
            return RiskAssessment(
                RiskStatus.INITIAL, "Waiting for caller audio...",
                mean_match, mean_fake, factors, worst_se,
            )

        # max() keeps the first factor on ties, so voice > deepfake > social
        worst = max(factors, key=lambda f: _SEVERITY[f.level])

        if worst.level == ALERT:
            status, reason = RiskStatus.HIGH_RISK, worst.detail
        elif worst.level == WARNING:
            status, reason = RiskStatus.UNCERTAIN, worst.detail
        elif all(f.level == OK for f in factors):
            status = RiskStatus.SAFE
            reason = "Voice verified. No synthetic speech or scam tactics detected."
        else:
            missing = [f for f in factors if f.level == UNAVAILABLE]
            status = RiskStatus.UNCERTAIN
            if voice.level == UNAVAILABLE:
                reason = "Waiting for voice verification."
            else:
                names = " and ".join(_SIGNAL_NAMES[f.signal] for f in missing)
                verb = "is" if len(missing) == 1 else "are"
                reason = f"Voice verified, but {names} {verb} not available yet."

        return RiskAssessment(status, reason, mean_match, mean_fake, factors, worst_se)

    def _voice_factor(self, match_scores: list[float]) -> Tuple[RiskFactor, float]:
        """Average of the last 5 voice match scores (smooths out noisy windows)."""
        if not match_scores:
            return RiskFactor("voice_match", UNAVAILABLE, None,
                              "Waiting for caller audio to verify the voice."), 0.0

        recent = match_scores[-5:]
        mean = sum(recent) / len(recent)
        pct = self.normalize_to_100(mean)
        needed = self.normalize_to_100(self.match_threshold)

        if mean < _VOICE_ALERT_BELOW:
            level = ALERT
            detail = f"Voice match is only {pct}%. Caller may not be the enrolled customer."
        elif mean < self.match_threshold:
            level = WARNING
            detail = f"Voice match is {pct}%, below the {needed}% needed to verify."
        else:
            level = OK
            detail = f"Voice matches the enrolled customer ({pct}%)."
        return RiskFactor("voice_match", level, pct, detail), mean

    def _deepfake_factor(self, fake_scores: list[float]) -> Tuple[RiskFactor, float]:
        """Latest deepfake probability only, so a new detection shows up immediately."""
        if not fake_scores:
            return RiskFactor("deepfake", UNAVAILABLE, None,
                              "Deepfake check has not returned a result."), 0.0

        latest = fake_scores[-1]
        pct = self.normalize_to_100(latest)

        if latest > _FAKE_ALERT_ABOVE:
            level, detail = ALERT, f"{pct}% likely to be an AI-generated voice."
        elif latest > self.fake_threshold:
            level, detail = WARNING, f"{pct}% chance of synthetic speech."
        else:
            level, detail = OK, f"No sign of AI-generated speech ({pct}%)."
        return RiskFactor("deepfake", level, pct, detail), latest

    def _social_engineering_factor(
        self, se_results: list[dict]
    ) -> Tuple[RiskFactor, Optional[dict]]:
        """
        Worst result so far in the call, not just the latest, so a scam tactic
        early in the call is not forgotten when a later window sounds normal.
        Flagged phrases are collected across the whole call.
        """
        cleaned = [c for c in (_clean_se_result(r) for r in se_results) if c]
        if not cleaned:
            return RiskFactor("social_engineering", UNAVAILABLE, None,
                              "Waiting for conversation analysis."), None

        worst = max(
            cleaned,
            key=lambda r: (_SEVERITY[_SE_LEVELS[r["risk_level"]]], r["risk_score"]),
        )

        phrases: list[str] = []
        for r in cleaned:
            for p in r["flagged_phrases"]:
                if p not in phrases:
                    phrases.append(p)
        worst = {**worst, "flagged_phrases": phrases[:_MAX_PHRASES]}

        level = _SE_LEVELS[worst["risk_level"]]
        reason = worst["reason"]
        if level == ALERT:
            detail = f"High-risk scam tactics: {reason}" if reason else "High-risk scam tactics detected."
        elif level == WARNING:
            detail = f"Possible scam tactics: {reason}" if reason else "Possible scam tactics detected."
        else:
            detail = "No scam tactics detected in the conversation."
        return RiskFactor("social_engineering", level, worst["risk_score"], detail), worst

    def compute_risk(
        self,
        match_scores: list[float],
        fake_scores: list[float],
    ) -> Tuple[float, float, RiskStatus, str]:
        """
        Compute overall risk assessment.
        
        Args:
            match_scores: List of voice similarity scores [0, 1]
            fake_scores: List of AI-generated probabilities [0, 1]
            
        Returns:
            (mean_match, mean_fake, RiskStatus, reason_text)
        """
        # Handle initial state - no scores yet
        if not match_scores and not fake_scores:
            return 0.0, 0.0, RiskStatus.INITIAL, "Waiting for caller audio..."
        
        # Match scores: Average last 3-5 scores for recent trend
        recent_match_scores = match_scores[-5:] if len(match_scores) > 5 else match_scores
        mean_match = sum(recent_match_scores) / len(recent_match_scores) if recent_match_scores else 0.0
        
        # Fake scores: Use LAST score only (no averaging) for immediate AI detection
        mean_fake = fake_scores[-1] if fake_scores else 0.0
        
        # Determine status and generate reason
        status, reason = self._assess_risk(mean_match, mean_fake)
        
        return mean_match, mean_fake, status, reason
    
    def _assess_risk(self, mean_match: float, mean_fake: float) -> Tuple[RiskStatus, str]:
        """
        Apply threshold rules to determine risk status.
        
        Rules:
        - HIGH_RISK: Low match (<0.5) OR high fake (>0.6)
        - SAFE: High match (≥0.8) AND low fake (≤0.2)
        - UNCERTAIN: Everything else
        """
        # HIGH RISK conditions - immediate red flags
        if mean_match < 0.5:
            return (
                RiskStatus.HIGH_RISK,
                f"Voice match too low ({mean_match:.1%}). Caller may not be enrolled user."
            )
        
        if mean_fake > 0.6:
            return (
                RiskStatus.HIGH_RISK,
                f"High probability ({mean_fake:.1%}) of AI-generated voice. Possible deepfake attack."
            )
        
        # SAFE conditions - both metrics pass thresholds
        if mean_match >= self.match_threshold and mean_fake <= self.fake_threshold:
            return (
                RiskStatus.SAFE,
                f"Voice verified ({mean_match:.1%} match). No synthetic speech detected."
            )
        
        # UNCERTAIN - middle ground, needs monitoring
        reasons = []
        if mean_match < self.match_threshold:
            reasons.append(f"match score {mean_match:.1%}")
        if mean_fake > self.fake_threshold:
            reasons.append(f"synthetic likelihood {mean_fake:.1%}")
        
        reason_text = "Moderate risk: " + " and ".join(reasons)
        return RiskStatus.UNCERTAIN, reason_text
    
    def normalize_to_100(self, score: float) -> int:
        """Convert [0, 1] score to [0, 100] integer for UI display"""
        return int(round(score * 100))
