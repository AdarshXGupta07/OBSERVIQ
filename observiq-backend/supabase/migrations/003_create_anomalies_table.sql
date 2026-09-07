-- Anomalies detected by the Groq-powered analyzer in app/routers/anomalies.py.
-- Each row is one issue found across a team's recent traces.
CREATE TABLE anomalies (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,

  team_id UUID NOT NULL REFERENCES teams(id) ON DELETE CASCADE,

  -- 'low' | 'medium' | 'high' — enforced here as well as in the API,
  -- since the severity originates from an LLM response.
  severity TEXT NOT NULL DEFAULT 'medium'
    CHECK (severity IN ('low', 'medium', 'high')),

  title TEXT NOT NULL,
  description TEXT NOT NULL,

  -- Traces this anomaly was inferred from. Not a foreign key: traces may
  -- be pruned while the anomaly is still worth showing.
  affected_trace_ids UUID[] DEFAULT '{}',

  resolved BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- The dashboard's default query: unresolved anomalies for one team, newest first.
CREATE INDEX idx_anomalies_team_resolved
  ON anomalies(team_id, resolved, created_at DESC);

ALTER TABLE anomalies ENABLE ROW LEVEL SECURITY;
