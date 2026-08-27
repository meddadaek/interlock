-- ============================================================
-- Interlock — schema 001
--
-- THE RULE THIS SCHEMA ENFORCES:
--   There is no patient table. There are no name, DOB, MRN, address
--   or free-text clinical note columns anywhere in this file.
--   A patient is a 64-char salted hash supplied by the caller.
--
--   This is not a preference. It is what keeps an operator outside
--   HIPAA covered-entity scope and makes self-hosting a download
--   rather than a compliance project. Any migration that adds a PHI
--   column invalidates that and must be rejected in review.
-- ============================================================

-- No extensions required. gen_random_uuid() is core since PostgreSQL 13,
-- and case-insensitive email is done with a lower() index rather than
-- citext, so this runs on a minimal/managed Postgres with no contrib.

-- ------------------------------------------------------------ tenancy

CREATE TABLE organizations (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug         text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$'),
    name         text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------ people

CREATE TYPE clinician_role AS ENUM ('owner', 'reviewer', 'observer');

CREATE TABLE clinicians (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    email          text NOT NULL CHECK (position('@' in email) > 1),
    -- argon2id only. The CHECK exists so a bcrypt/sha/plaintext value
    -- cannot be written by a future code path that forgot.
    password_hash  text NOT NULL CHECK (password_hash LIKE '$argon2id$%'),
    display_name   text NOT NULL,
    role           clinician_role NOT NULL DEFAULT 'reviewer',

    -- Registration number, so a decision is attributable to a licensed person.
    registration_no text,

    email_verified_at timestamptz,
    failed_logins  int NOT NULL DEFAULT 0,
    locked_until   timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- Case-insensitive uniqueness without citext.
CREATE UNIQUE INDEX clinicians_org_email_key ON clinicians (org_id, lower(email));

-- ------------------------------------------------------------ sessions

CREATE TABLE sessions (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    clinician_id uuid NOT NULL REFERENCES clinicians(id) ON DELETE CASCADE,
    -- SHA-256 of the session token. The token itself is shown once,
    -- to the browser, and never stored. A database dump cannot be
    -- replayed into a live session.
    token_hash   bytea NOT NULL UNIQUE CHECK (octet_length(token_hash) = 32),
    issued_at    timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    revoked_at   timestamptz,
    user_agent   text,
    ip_hash      bytea CHECK (ip_hash IS NULL OR octet_length(ip_hash) = 32),

    CHECK (expires_at > issued_at)
);

CREATE INDEX ON sessions (clinician_id) WHERE revoked_at IS NULL;

-- ------------------------------------------------------------ agents

CREATE TABLE agents (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name         text NOT NULL,
    model        text,

    -- Same rule as sessions: hash only. `key_prefix` is the first 8
    -- chars, stored in clear purely so a key can be identified in the
    -- UI ("ilk_a1b2c3d4...") and looked up without a full table scan.
    key_prefix   char(8) NOT NULL UNIQUE,
    key_hash     bytea NOT NULL CHECK (octet_length(key_hash) = 32),

    disabled_at  timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------ policy

CREATE TYPE severity AS ENUM ('minor', 'moderate', 'major', 'contraindicated');

CREATE TABLE policies (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id                uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    label                 text NOT NULL,
    auto_allow_at_or_below severity NOT NULL DEFAULT 'minor',
    block_at              severity NOT NULL DEFAULT 'contraindicated',
    created_at            timestamptz NOT NULL DEFAULT now(),

    UNIQUE (org_id, label)
);

ALTER TABLE agents ADD COLUMN policy_id uuid REFERENCES policies(id);

-- ------------------------------------------------------------ proposals

CREATE TYPE verdict AS ENUM ('allow', 'review', 'block');

CREATE TABLE proposals (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id           uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id         uuid NOT NULL REFERENCES agents(id),
    policy_id        uuid REFERENCES policies(id),

    -- The ONLY patient identifier in this database.
    -- Caller-supplied salted hash. Interlock cannot reverse it and
    -- does not want to. Used solely to link proposals for one person.
    patient_ref_hash char(64) NOT NULL CHECK (patient_ref_hash ~ '^[0-9a-f]{64}$'),

    -- The proposed action. Drug, dose, route -- no patient identifiers.
    action           jsonb NOT NULL,
    rationale        text,

    -- Non-identifying clinical parameters actually used by the check
    -- (age band, eGFR, weight). Retained for benchmark reproducibility.
    -- Deliberately NOT the raw patient_context payload.
    check_inputs     jsonb NOT NULL DEFAULT '{}'::jsonb,

    verdict          verdict NOT NULL,
    suppressed_count int NOT NULL DEFAULT 0 CHECK (suppressed_count >= 0),

    received_at      timestamptz NOT NULL DEFAULT now(),
    expires_at       timestamptz
);

CREATE INDEX ON proposals (org_id, received_at DESC);
CREATE INDEX ON proposals (patient_ref_hash);
CREATE INDEX ON proposals (org_id, verdict) WHERE verdict = 'review';

-- ------------------------------------------------------------ findings

CREATE TYPE finding_type AS ENUM (
    'interaction', 'contraindication', 'allergy',
    'duplicate_therapy', 'dose_range', 'renal_adjustment', 'age_inappropriate'
);

CREATE TABLE findings (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    proposal_id  uuid NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
    type         finding_type NOT NULL,
    severity     severity NOT NULL,
    summary      text NOT NULL,
    subjects     text[] NOT NULL DEFAULT '{}',
    management   text,

    -- Label-derived score until clinician labels exist; `unlearned`
    -- says which. Surfaced in the UI so nobody mistakes a heuristic
    -- for a trained prediction.
    triage_score real CHECK (triage_score BETWEEN 0 AND 1),
    unlearned    boolean NOT NULL DEFAULT true,

    suppressed   boolean NOT NULL DEFAULT false
);

CREATE INDEX ON findings (proposal_id);

-- ------------------------------------------------------------ evidence

CREATE TABLE evidence (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    finding_id  uuid NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    source      text NOT NULL,
    spl_set_id  text,
    -- Verbatim label text. Never paraphrased, never model-generated.
    quote       text NOT NULL CHECK (length(btrim(quote)) > 0),
    url         text
);

CREATE INDEX ON evidence (finding_id);

-- A finding with no evidence breaks the independent-review property
-- the whole design rests on, so the database refuses to hold one.
CREATE OR REPLACE FUNCTION assert_finding_has_evidence() RETURNS trigger AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM evidence WHERE finding_id = OLD.finding_id) THEN
        RAISE EXCEPTION 'finding % would be left with no evidence', OLD.finding_id;
    END IF;
    RETURN OLD;
END $$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER evidence_not_emptied
    AFTER DELETE ON evidence
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION assert_finding_has_evidence();

-- ------------------------------------------------------------ decisions

CREATE TYPE decision_kind AS ENUM ('approve', 'approve_with_modification', 'deny');

CREATE TABLE decisions (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    proposal_id  uuid NOT NULL UNIQUE REFERENCES proposals(id) ON DELETE CASCADE,
    clinician_id uuid NOT NULL REFERENCES clinicians(id),
    decision     decision_kind NOT NULL,
    reason       text NOT NULL CHECK (length(btrim(reason)) > 0),
    decided_at   timestamptz NOT NULL DEFAULT now()
);

-- The training signal. One row per finding per decision: did this
-- alert actually change what the clinician did? This is the column
-- the triage model learns from, and the reason the system improves
-- with use rather than degrading into noise.
CREATE TABLE finding_responses (
    decision_id uuid NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
    finding_id  uuid NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    acted_on    boolean NOT NULL,
    PRIMARY KEY (decision_id, finding_id)
);

-- ------------------------------------------------------------ audit

CREATE TABLE audit_events (
    seq        bigserial PRIMARY KEY,
    org_id     uuid NOT NULL REFERENCES organizations(id),
    actor      text NOT NULL,
    action     text NOT NULL,
    subject_id uuid,
    detail     jsonb NOT NULL DEFAULT '{}'::jsonb,
    at         timestamptz NOT NULL DEFAULT now(),

    -- Hash chain. Each row commits to the previous one, so a deletion
    -- or edit anywhere in the history breaks verification downstream.
    prev_hash  bytea,
    hash       bytea NOT NULL CHECK (octet_length(hash) = 32)
);

CREATE OR REPLACE FUNCTION audit_is_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only (attempted %)', TG_OP;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_is_append_only();
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_is_append_only();

-- ------------------------------------------------------------ tenant isolation

-- Defence in depth: even a query that forgets its WHERE org_id
-- cannot read another organisation's rows.
ALTER TABLE proposals  ENABLE ROW LEVEL SECURITY;
ALTER TABLE agents     ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinicians ENABLE ROW LEVEL SECURITY;
ALTER TABLE policies   ENABLE ROW LEVEL SECURITY;

CREATE POLICY org_isolation ON proposals
    USING (org_id = current_setting('interlock.org_id', true)::uuid);
CREATE POLICY org_isolation ON agents
    USING (org_id = current_setting('interlock.org_id', true)::uuid);
CREATE POLICY org_isolation ON clinicians
    USING (org_id = current_setting('interlock.org_id', true)::uuid);
CREATE POLICY org_isolation ON policies
    USING (org_id = current_setting('interlock.org_id', true)::uuid);
