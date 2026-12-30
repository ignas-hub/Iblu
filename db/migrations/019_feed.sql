-- 019 — the personal feed's measurement tables (HANDOFF §37).
--
-- Before any feed is built, one week of counting: how many candidate posts a
-- source yields a day, how many survive the cheap first pass, how many pass
-- the strict one, and what the judging cost. Every candidate is kept with the
-- verdict and its reasons, so a number in the report can be opened and read.

CREATE TABLE IF NOT EXISTS feed_candidates (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source        TEXT NOT NULL,
    source_ref    TEXT NOT NULL,
    url           TEXT,
    author        TEXT,
    title         TEXT NOT NULL DEFAULT '',
    body          TEXT NOT NULL DEFAULT '',
    published_at  TIMESTAMPTZ,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    meta          JSONB NOT NULL DEFAULT '{}'::jsonb,
    pass1         TEXT CHECK (pass1 IN ('keep', 'drop')),
    pass1_at      TIMESTAMPTZ,
    pass2         TEXT CHECK (pass2 IN ('pass', 'fail', 'unreadable')),
    pass2_report  JSONB,
    pass2_at      TIMESTAMPTZ,
    UNIQUE (source, source_ref)
);
COMMENT ON TABLE feed_candidates IS
    'One row per post a feed source offered. pass1 is the cheap junk filter, '
    'pass2 the strict judgement; pass2_report holds why, and what the author sells.';

CREATE INDEX IF NOT EXISTS feed_candidates_pending1_idx
    ON feed_candidates (published_at) WHERE pass1 IS NULL;
CREATE INDEX IF NOT EXISTS feed_candidates_pending2_idx
    ON feed_candidates (published_at) WHERE pass1 = 'keep' AND pass2 IS NULL;

CREATE TABLE IF NOT EXISTS feed_runs (
    id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ran_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    step    TEXT NOT NULL CHECK (step IN ('collect', 'pass1', 'pass2')),
    source  TEXT,
    counts  JSONB NOT NULL DEFAULT '{}'::jsonb,
    usage   JSONB NOT NULL DEFAULT '{}'::jsonb,
    error   TEXT
);
COMMENT ON TABLE feed_runs IS
    'One row per step of a measurement run: what it counted and what the model '
    'calls used. The cost figures in the weekly report are sums over this table.';
