"""Pydantic models for API requests and responses"""
from enum import Enum
from pydantic import BaseModel, Field


class RiskStatus(str, Enum):
    """Risk status levels"""
    INITIAL = "INITIAL"
    SAFE = "SAFE"
    UNCERTAIN = "UNCERTAIN"
    HIGH_RISK = "HIGH_RISK"


class SessionCreate(BaseModel):
    """Request to create a new session"""
    user_id: str = Field(default="demo_user", description="User identifier for enrollment")


class SessionResponse(BaseModel):
    """Response after creating a session"""
    session_id: str = Field(description="Unique session identifier")
    user_id: str = Field(description="User identifier for this session")
    agent_prompt: str = Field(description="Initial agent greeting")


class RiskFactor(BaseModel):
    """One signal's contribution to the verdict"""
    signal: str = Field(description="voice_match, deepfake or social_engineering")
    level: str = Field(description="unavailable, ok, warning or alert")
    score: int | None = Field(default=None, ge=0, le=100, description="Signal score (0-100), null if unavailable")
    detail: str = Field(description="Plain-English reason for this signal's level")


class RiskResponse(BaseModel):
    """Real-time risk analysis response"""
    match_score: int = Field(ge=0, le=100, description="Voice match score (0-100)")
    fake_score: int = Field(ge=0, le=100, description="AI synthetic likelihood (0-100)")
    status: RiskStatus = Field(description="Overall risk status")
    status_reason: str = Field(description="Explanation of risk assessment")
    
    # Social Engineering
    se_risk_score: int = Field(default=0, ge=0, le=100, description="Social engineering risk score (0-100)")
    se_risk_level: str = Field(default="SAFE", description="Social engineering risk level")
    se_flagged_phrases: list[str] = Field(default=[], description="Suspicious phrases detected")
    se_reason: str = Field(default="", description="Reason for social engineering flag")

    # Why the status was chosen: one entry per signal
    factors: list[RiskFactor] = Field(default=[], description="Per-signal breakdown of the verdict")


class ErrorResponse(BaseModel):
    """Error response"""
    detail: str = Field(description="Error message")
