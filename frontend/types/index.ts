export type RiskLevel = 'SAFE' | 'UNCERTAIN' | 'HIGH_RISK' | 'INITIAL';

export interface SessionResponse {
  session_id: string;
  user_id: string;
  agent_prompt: string;
}

export type FactorLevel = 'unavailable' | 'ok' | 'warning' | 'alert';

// One signal's contribution to the verdict (computed by the backend risk engine)
export interface RiskFactor {
  signal: 'voice_match' | 'deepfake' | 'social_engineering';
  level: FactorLevel;
  score: number | null;
  detail: string;
}

export interface RiskResponse {
  match_score: number;
  fake_score: number;
  status: RiskLevel;
  status_reason: string;
  num_verifications?: number;
  se_risk_score?: number;
  se_risk_level?: string;
  se_flagged_phrases?: string[];
  se_reason?: string;
  factors?: RiskFactor[];
}

export interface SessionStatus {
  session_id: string;
  user_id: string;
  status: 'active' | 'completed' | 'error';
  active: boolean;
  start_time: number;
  elapsed_time: number;
}

export interface AudioConfig {
  sampleRate: number;
  channels: number;
  chunkSize: number;
}
