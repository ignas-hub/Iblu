-- 018 — the nightly digest of raw conversation logs (HANDOFF §36).
--
-- Claude chats write `context_entries` rows tagged 'raw-log': one line per
-- item, each labelled DECIDED, THINKING or SUGGESTED. Those rows are a staging
-- area, not memory. Each night `jobs/digest.py` turns the DECIDED lines into
-- durable entries, keeps the rest as open questions, and records here what it
-- did, so the run is auditable and the next ping can carry three lines of it.

CREATE TABLE IF NOT EXISTS digest_runs (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ran_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    raw_entry_ids     UUID[] NOT NULL DEFAULT '{}',
    report            JSONB NOT NULL DEFAULT '{}'::jsonb,
    note              TEXT NOT NULL DEFAULT '',
    note_delivered_at TIMESTAMPTZ
);
COMMENT ON TABLE digest_runs IS
    'One row per digest run that had something to read. report holds what was '
    'written, superseded, refused and left open; note is the short text the '
    'next ping carries.';

-- The job asks "which raw logs have I not read yet" every night.
CREATE INDEX IF NOT EXISTS ce_raw_log_pending_idx
    ON context_entries (created_at)
    WHERE 'raw-log' = ANY(tags) AND NOT (meta ? 'digested_at');
