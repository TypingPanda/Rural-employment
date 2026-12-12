-- Rural Employment Connect: B2 schema. Runs automatically on first `docker compose up`.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE employers (
  employer_id   SERIAL PRIMARY KEY,
  name          TEXT NOT NULL,
  phone         TEXT,
  email         TEXT,
  business_proof TEXT,                         -- GST / Udyam / shop licence number, as given
  -- set ONLY after a real check (OTP, document seen, ITI vouching); never assume
  verification_status TEXT NOT NULL DEFAULT 'unverified'
    CHECK (verification_status IN ('unverified','otp_verified','document_provided','iti_vouched')),
  trust_score   INT NOT NULL DEFAULT 50 CHECK (trust_score BETWEEN 0 AND 100),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE candidates (
  candidate_id  SERIAL PRIMARY KEY,
  phone_hash    TEXT NOT NULL UNIQUE,          -- hashed phone, never the raw number (deck: hashed phone numbers)
  name          TEXT,
  skills        TEXT[] NOT NULL DEFAULT '{}',
  experience_years NUMERIC(4,1) CHECK (experience_years >= 0),
  district      TEXT,
  preferred_job TEXT,
  min_pay       INT,                           -- pay floor (deck stage 1 filter)
  start_date    DATE,                          -- can start from (deck stage 1 filter)
  availability  TEXT CHECK (availability IN ('full_time','part_time')),
  language      TEXT,
  is_adult      BOOLEAN NOT NULL DEFAULT FALSE,   -- 18+ only
  consent_at    TIMESTAMPTZ,                      -- consent logged
  embedding     vector(384),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Draft profile waiting for the candidate's "Yes" (deck: confirm, then save)
CREATE TABLE pending_profiles (
  phone_hash TEXT PRIMARY KEY,
  draft      JSONB NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE jobs (
  job_id        SERIAL PRIMARY KEY,
  employer_id   INT NOT NULL REFERENCES employers(employer_id),
  title         TEXT NOT NULL,
  description   TEXT NOT NULL,
  district      TEXT NOT NULL,
  salary        INT,
  experience_required NUMERIC(4,1) NOT NULL DEFAULT 0,
  skills_required TEXT[] NOT NULL DEFAULT '{}',
  job_type      TEXT CHECK (job_type IN ('full_time','part_time')),
  start_date    DATE,
  -- low risk -> live | medium -> needs_info (ask employer) | high -> held (human review)
  status        TEXT NOT NULL DEFAULT 'pending_check'
    CHECK (status IN ('pending_check','live','needs_info','held','rejected')),
  embedding     vector(384),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX jobs_filter_idx ON jobs (district, status);

CREATE TABLE fraud_records (
  fraud_id      SERIAL PRIMARY KEY,
  job_id        INT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
  rules_score   INT, ai_score INT, trust_component INT,
  risk_score    INT NOT NULL CHECK (risk_score BETWEEN 0 AND 100),
  risk_level    TEXT NOT NULL CHECK (risk_level IN ('low','medium','high')),
  reasons       TEXT[] NOT NULL DEFAULT '{}',
  review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','approved','rejected','hold')),
  reviewed_by   TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_logs (
  audit_id   BIGSERIAL PRIMARY KEY,
  actor      TEXT NOT NULL,          -- 'system', 'reviewer:<name>', 'candidate:<id>'
  action     TEXT NOT NULL,
  entity     TEXT NOT NULL,
  entity_id  TEXT,
  old_value  JSONB,
  new_value  JSONB,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Deck: "every call logged with inputs, outputs, latency"
CREATE TABLE tool_calls (
  call_id    BIGSERIAL PRIMARY KEY,
  tool       TEXT NOT NULL,
  inputs     JSONB, outputs JSONB,
  latency_ms INT, error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Deck: search_jobs uses a READ-ONLY database role. No access to candidates.
CREATE ROLE app_readonly LOGIN PASSWORD 'readonly_dev';
GRANT CONNECT ON DATABASE rec TO app_readonly;
GRANT USAGE ON SCHEMA public TO app_readonly;
GRANT SELECT ON jobs, employers TO app_readonly;
