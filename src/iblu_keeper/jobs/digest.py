"""The nightly digest — raw conversation logs become memory (HANDOFF §36).

    python -m iblu_keeper.jobs.digest [--dry]

Run by `iblu-digest.timer` every night. It reads the `raw-log` entries Claude
chats wrote since the last run, asks the checking model what they amount to,
enforces the rules in `analyst/digest.py`, and writes:

- one durable entry per quoted decision (superseding what it replaces),
- one open-question entry per thing still being thought about,
- a `digest_runs` row with everything it did and the note for the next ping.

The raw entries are then stamped as digested and given an expiry 30 days out.
They are never deleted (D9); memory search just stops returning them.

A night the model could not read is a night nothing is written: the raw
entries stay unread and the next run takes them again.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from .. import db
from ..analyst import digest as D
from ..config import settings

logger = logging.getLogger("iblu_keeper.jobs.digest")

RAW_RETENTION = timedelta(days=30)
MAX_RAW_PER_RUN = 60
# What one model call can answer in full. A backlog longer than this (the timer
# was down for a week) is taken a night at a time; sent whole, the answer is
# cut off, nothing is written, and the same batch fails every night after.
MAX_LINES_PER_RUN = 120
MAX_CANDIDATES = 40


def _guard() -> str | None:
    if settings.use_mock:
        return "refusing to run in mock mode (DRY_RUN=true) — nothing real to digest"
    if not db.is_configured():
        return "refusing to run without DATABASE_URL"
    if not settings.anthropic_api_key:
        return "refusing to run without ANTHROPIC_API_KEY — the digest is a model's reading"
    return None


def pending_raw(conn) -> list[dict]:
    return conn.execute(
        """
        SELECT id, content, project, tags, created_at
        FROM context_entries
        WHERE %s = ANY(tags)
          AND NOT (meta ? 'digested_at')
          AND superseded_by IS NULL
        ORDER BY created_at
        LIMIT %s
        """,
        (D.RAW_TAG, MAX_RAW_PER_RUN),
    ).fetchall()


def fit_batch(raw: list[dict]) -> list[dict]:
    """The oldest entries whose labelled lines fit one model call.

    Always at least one: an entry too long for the budget still has to leave
    the queue, or it blocks everything behind it.
    """
    batch: list[dict] = []
    used = 0
    for entry in raw:
        size = len(D.parse_raw([entry]))
        if batch and used + size > MAX_LINES_PER_RUN:
            break
        batch.append(entry)
        used += size
    return batch


def candidates_for(conn, projects: list[str]) -> list[dict]:
    """Existing entries the night's lines may repeat or replace: everything
    open in the same projects, plus earlier open questions."""
    return conn.execute(
        """
        SELECT id, type, content, tags, project
        FROM context_entries
        WHERE superseded_by IS NULL
          AND NOT (%s = ANY(tags))
          AND type IN ('decision', 'fact', 'preference', 'conversation_note')
          AND (project = ANY(%s) OR %s = ANY(tags))
        ORDER BY created_at DESC
        LIMIT %s
        """,
        (D.RAW_TAG, projects, D.OPEN_TAG, MAX_CANDIDATES),
    ).fetchall()


def _project_of(raw_ids: list[str], raw: list[dict]) -> str | None:
    projects = {str(r["id"]): r["project"] for r in raw}
    found = {projects.get(i) for i in raw_ids} - {None}
    return found.pop() if len(found) == 1 else None


def write_plan(conn, plan: D.Plan, raw: list[dict], now: datetime) -> dict:
    """Write the plan in the caller's transaction. Returns ids for the report."""
    written: dict[str, list[str]] = {"entries": [], "open_questions": [], "superseded": []}

    def insert(type_: str, content: str, tags: list[str], importance: int, item: dict) -> str:
        row = conn.execute(
            """
            INSERT INTO context_entries
                (type, content, importance, tags, project, source, occurred_at, meta)
            VALUES (%s, %s, %s, %s, %s, 'analyst', %s, %s)
            RETURNING id
            """,
            (
                type_, content, importance, tags,
                _project_of(item["raw_entry_ids"], raw), now,
                Jsonb({"digest": {"lines": item["from"], "raw_entry_ids": item["raw_entry_ids"]}}),
            ),
        ).fetchone()
        new_id = row["id"]
        if item.get("supersedes"):
            done = conn.execute(
                "UPDATE context_entries SET superseded_by = %s "
                "WHERE id = %s AND superseded_by IS NULL RETURNING id",
                (new_id, item["supersedes"]),
            ).fetchone()
            if done:
                written["superseded"].append(str(item["supersedes"]))
        return str(new_id)

    for entry in plan.entries:
        tags = [D.DIGEST_TAG] + (["about-governed"] if entry["about_governed"] else [])
        written["entries"].append(insert(entry["type"], entry["content"], tags, 4, entry))
    for question in plan.open_questions:
        written["open_questions"].append(
            insert(
                "conversation_note",
                f"OPEN QUESTION (not decided): {question['content']}",
                [D.DIGEST_TAG, D.OPEN_TAG], 2, question,
            )
        )

    conn.execute(
        """
        UPDATE context_entries
        SET meta = meta || %s, expires_at = %s
        WHERE id = ANY(%s)
        """,
        (Jsonb({"digested_at": now.isoformat()}), now + RAW_RETENTION, [r["id"] for r in raw]),
    )
    return written


def run(dry: bool = False) -> int:
    refusal = _guard()
    if refusal:
        logger.error("digest: %s", refusal)
        return 1

    now = datetime.now(timezone.utc)
    with db.get_conn() as conn:
        pending = pending_raw(conn)
        if not pending:
            logger.info("digest: no new raw-log entries")
            return 0
        raw = fit_batch(pending)
        if len(raw) < len(pending):
            logger.info("digest: taking %d of %d pending entries tonight",
                        len(raw), len(pending))

        lines = D.parse_raw(raw)
        projects = sorted({r["project"] for r in raw if r["project"]})
        candidates = candidates_for(conn, projects)

        if lines:
            try:
                answer = D.call_model(lines, candidates)
            except Exception as exc:  # noqa: BLE001 — see the module docstring
                logger.error("digest: the model call failed, nothing written: %s", exc)
                from ..store import observations

                observations.record_safe(
                    source="digest",
                    detected_by="rule",
                    kind="digest_failed",
                    summary="The nightly digest could not read the raw-log entries; "
                            "they stay unread until the next run",
                    detail=f"{type(exc).__name__}: {str(exc)[:600]}",
                    evidence={"raw_entries": len(raw), "lines": len(lines)},
                    fp=observations.fingerprint("digest", "digest_failed"),
                )
                return 1
            plan = D.apply_plan(answer, lines, candidates)
        else:
            # Entries tagged raw-log with no labelled line: nothing to digest,
            # but they must still leave the queue or they block it forever.
            plan = D.Plan()

        note = D.compose_note(plan)
        logger.info(
            "digest: %d raw entries, %d lines -> %d entries, %d open, %d feed hints, "
            "%d refused, %d downgraded%s",
            len(raw), len(lines), len(plan.entries), len(plan.open_questions),
            len(plan.feed_hints), len(plan.refused), len(plan.downgraded),
            " [dry]" if dry else "",
        )
        if dry:
            for entry in plan.entries:
                logger.info("  WRITE %s: %s%s", entry["type"], entry["content"],
                            f" (supersedes {entry['supersedes']})" if entry["supersedes"] else "")
            for question in plan.open_questions:
                logger.info("  OPEN: %s", question["content"])
            for refused in plan.refused:
                logger.info("  REFUSED (%s): %s", refused["why"], refused.get("content"))
            logger.info("  NOTE:\n%s", note or "(none)")
            conn.rollback()
            return 0

        with conn.transaction():
            written = write_plan(conn, plan, raw, now)
            report = plan.as_report() | {"written": written, "lines": len(lines)}
            conn.execute(
                "INSERT INTO digest_runs (ran_at, raw_entry_ids, report, note) "
                "VALUES (%s, %s, %s, %s)",
                (now, [r["id"] for r in raw], Jsonb(report), note),
            )
    return 0


# --------------------------------------------------------------------------
# the note's way out — read by the ping runner
# --------------------------------------------------------------------------


def undelivered_note(conn) -> tuple[list[int], str]:
    """Notes no ping has carried yet, oldest first, capped at three lines."""
    rows = conn.execute(
        "SELECT id, note FROM digest_runs "
        "WHERE note <> '' AND note_delivered_at IS NULL ORDER BY ran_at"
    ).fetchall()
    lines = [line for row in rows for line in row["note"].splitlines() if line.strip()]
    return [row["id"] for row in rows], "\n".join(lines[-D.MAX_NOTE_LINES:])


def mark_delivered(conn, run_ids: list[int]) -> None:
    if run_ids:
        conn.execute(
            "UPDATE digest_runs SET note_delivered_at = now() WHERE id = ANY(%s)",
            (run_ids,),
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m iblu_keeper.jobs.digest",
        description="Digest the raw conversation logs Claude chats wrote into memory.",
    )
    parser.add_argument("--dry", action="store_true",
                        help="print what would be written and write nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    try:
        return run(dry=args.dry)
    finally:
        db.close_pool()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
