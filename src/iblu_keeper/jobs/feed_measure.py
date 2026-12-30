"""The feed's one-week measurement (HANDOFF §37).

    python -m iblu_keeper.jobs.feed_measure collect [--dry]
    python -m iblu_keeper.jobs.feed_measure judge
    python -m iblu_keeper.jobs.feed_measure report
    python -m iblu_keeper.jobs.feed_measure night      # collect, then judge

Before a feed is built, count: how many posts a source offers a day, how many
survive the cheap first pass, how many pass the strict one, and what the
judging used. `report` prints those counts per day and per source and nothing
it did not measure.

Judging runs through Claude Code on the subscription (`feed/claude_code.py`),
never through the paid API. Without a login the candidates are still
collected and wait; nothing is judged by any other route.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .. import db
from ..config import settings
from ..feed import article, claude_code, hn, judge

logger = logging.getLogger("iblu_keeper.jobs.feed_measure")

# A story's points are still moving in its first hours. Collect a day once it
# is at least this old, so "taken" means the same thing every night.
SETTLE = timedelta(hours=12)
FIRST_WINDOW = timedelta(hours=24)
PASS1_MODEL = os.environ.get("FEED_PASS1_MODEL", "haiku")
PASS2_MODEL = os.environ.get("FEED_PASS2_MODEL", "sonnet")
# He sets his stage himself; it is never inferred (his decision, 2026-12-28).
STAGE = os.environ.get("FEED_STAGE", "choosing an idea")
MAX_PASS2_PER_RUN = 400
LOCAL = ZoneInfo("Europe/Zagreb")

SOURCES = {hn.SOURCE: hn.collect}


def _guard() -> str | None:
    if settings.use_mock:
        return "refusing to run in mock mode (DRY_RUN=true): nothing real to measure"
    if not db.is_configured():
        return "refusing to run without DATABASE_URL"
    return None


def _record_run(conn, step: str, source: str | None, counts: dict,
                usage: dict | None = None, error: str | None = None) -> None:
    conn.execute(
        "INSERT INTO feed_runs (step, source, counts, usage, error) VALUES (%s, %s, %s, %s, %s)",
        (step, source, Jsonb(counts), Jsonb(usage or {}), error),
    )


# ---- collect -----------------------------------------------------------------


def window_for(conn, source: str, now: datetime) -> tuple[datetime, datetime]:
    until = now - SETTLE
    row = conn.execute(
        "SELECT max(published_at) AS newest FROM feed_candidates WHERE source = %s", (source,)
    ).fetchone()
    newest = row["newest"] if row else None
    since = newest + timedelta(seconds=1) if newest else until - FIRST_WINDOW
    # A week of downtime is not caught up in one night of judging.
    return max(since, until - timedelta(days=3)), until


def store(conn, candidates: list[dict]) -> int:
    new = 0
    for c in candidates:
        row = conn.execute(
            """
            INSERT INTO feed_candidates
                (source, source_ref, url, author, title, body, published_at, meta)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (source, source_ref) DO NOTHING
            RETURNING id
            """,
            (c["source"], c["source_ref"], c["url"], c["author"], c["title"],
             c["body"], c["published_at"], Jsonb(c["meta"])),
        ).fetchone()
        new += 1 if row else 0
    return new


def collect(dry: bool = False) -> int:
    now = datetime.now(timezone.utc)
    failed = 0
    with db.get_conn() as conn:
        for source, fetch in SOURCES.items():
            since, until = (now - SETTLE - FIRST_WINDOW, now - SETTLE) if dry \
                else window_for(conn, source, now)
            if since >= until:
                logger.info("feed: %s has nothing new to collect yet", source)
                continue
            try:
                candidates, counts = fetch(since, until)
            except Exception as exc:  # noqa: BLE001 - one source must not stop the others
                failed += 1
                logger.error("feed: collecting %s failed: %s", source, exc)
                if not dry:
                    with conn.transaction():
                        _record_run(conn, "collect", source, {}, error=f"{type(exc).__name__}: {exc}"[:500])
                continue
            counts |= {"since": since.isoformat(), "until": until.isoformat()}
            if dry:
                logger.info("feed: [dry] %s %s", source, counts)
                continue
            with conn.transaction():
                counts["new"] = store(conn, candidates)
                _record_run(conn, "collect", source, counts)
            logger.info("feed: %s %s", source, counts)
    # A dry run proves nothing was stored; it must not look like a night that ran.
    return 1 if (failed or dry) else 0


# ---- judge -------------------------------------------------------------------


def his_path(conn) -> str | None:
    """The selection criteria, from the one governed entry that holds them."""
    row = conn.execute(
        """
        SELECT content FROM context_entries
        WHERE 'selection-criteria' = ANY(tags) AND superseded_by IS NULL
        ORDER BY created_at DESC LIMIT 1
        """
    ).fetchone()
    return row["content"] if row else None


EXCERPT_CHARS = 6000


def page_for(candidate: dict, *, fetch=article.fetch_page) -> tuple[str, str]:
    """(what the author wrote, an image address or ""): the post itself when
    it has a body, else the page it links to."""
    body = (candidate.get("body") or "").strip()
    meta = candidate.get("meta") or {}
    if len(body) >= 200:
        return article.html_to_text(body), ""
    if meta.get("domain") == "news.ycombinator.com":
        raise article.Unreadable("the post has no text of its own")
    return fetch(candidate["url"])


def text_for(candidate: dict, *, fetch=None) -> str:
    if fetch is not None:  # a text-only reader
        return page_for(candidate, fetch=lambda url: (fetch(url), ""))[0]
    return page_for(candidate)[0]


def keep_for_the_feed(conn, cid: int, text: str, image: str) -> None:
    """A passed post keeps the author's words and picture: the feed shows the
    author's own content, read inside the feed (his decision, 2026-12-28)."""
    conn.execute(
        "UPDATE feed_candidates SET meta = meta || %s WHERE id = %s",
        (Jsonb({"excerpt": text[:EXCERPT_CHARS], "image": image}), cid),
    )


def enrich(conn, read=page_for) -> int:
    """Passed posts judged before excerpts were kept get theirs now."""
    rows = conn.execute(
        "SELECT id, url, title, body, meta FROM feed_candidates "
        "WHERE pass2 = 'pass' AND NOT (meta ? 'excerpt')"
    ).fetchall()
    done = 0
    for row in rows:
        try:
            text, image = read(row)
        except article.Unreadable:
            continue  # it stays without an excerpt and the feed does not show it
        keep_for_the_feed(conn, row["id"], text, image)
        conn.commit()
        done += 1
    return done


def _batches(items: list, size: int) -> list[list]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def run_pass1(conn, ask=claude_code.ask) -> tuple[dict, dict]:
    pending = conn.execute(
        "SELECT id, title, body, meta FROM feed_candidates WHERE pass1 IS NULL "
        "ORDER BY published_at LIMIT 5000"
    ).fetchall()
    counts = {"seen": 0, "kept": 0, "failed_batches": 0}
    usage: dict = {}
    for batch in _batches(pending, judge.PASS1_BATCH):
        try:
            answer, used = ask(judge.pass1_prompt(batch), system=judge.PASS1_SYSTEM, model=PASS1_MODEL)
            verdicts = judge.pass1_apply(answer, batch)
        except claude_code.NotSignedIn:
            raise
        except Exception as exc:  # noqa: BLE001 - the batch stays pending for the next run
            counts["failed_batches"] += 1
            logger.error("feed: a first-pass batch failed and stays pending: %s", exc)
            continue
        claude_code.add_usage(usage, used)
        with conn.transaction():
            for cid, verdict in verdicts.items():
                conn.execute(
                    "UPDATE feed_candidates SET pass1 = %s, pass1_at = now() "
                    "WHERE id = %s AND pass1 IS NULL", (verdict, cid),
                )
        # Kept at once: a night is an hour of model calls, and a run that dies
        # at batch forty must not lose the thirty-nine it already paid for.
        conn.commit()
        counts["seen"] += len(verdicts)
        counts["kept"] += sum(1 for v in verdicts.values() if v == "keep")
    return counts, usage


def run_pass2(conn, path: str, ask=claude_code.ask, read=page_for) -> tuple[dict, dict]:
    pending = conn.execute(
        "SELECT id, url, title, body, meta FROM feed_candidates "
        "WHERE pass1 = 'keep' AND pass2 IS NULL ORDER BY published_at LIMIT %s",
        (MAX_PASS2_PER_RUN,),
    ).fetchall()
    counts = {"judged": 0, "passed": 0, "unreadable": 0, "overruled": 0, "failed_batches": 0}
    usage: dict = {}
    readable = []
    for candidate in pending:
        try:
            text, image = read(candidate)
            readable.append(dict(candidate) | {"text": text, "image": image})
        except article.Unreadable as exc:
            # Counted and kept, with its reason: an unread post is not a failed one.
            with conn.transaction():
                conn.execute(
                    "UPDATE feed_candidates SET pass2 = 'unreadable', pass2_at = now(), "
                    "pass2_report = %s WHERE id = %s",
                    (Jsonb({"why": str(exc)}), candidate["id"]),
                )
            conn.commit()
            counts["unreadable"] += 1
    system = judge.pass2_system(path, STAGE)
    for batch in _batches(readable, judge.PASS2_BATCH):
        try:
            answer, used = ask(judge.pass2_prompt(batch), system=system, model=PASS2_MODEL)
            reports = judge.pass2_apply(answer, batch)
        except claude_code.NotSignedIn:
            raise
        except Exception as exc:  # noqa: BLE001 - the batch stays pending for the next run
            counts["failed_batches"] += 1
            logger.error("feed: a strict-pass batch failed and stays pending: %s", exc)
            continue
        claude_code.add_usage(usage, used)
        with conn.transaction():
            for cid, report in reports.items():
                conn.execute(
                    "UPDATE feed_candidates SET pass2 = %s, pass2_report = %s, pass2_at = now() "
                    "WHERE id = %s AND pass2 IS NULL", (report["verdict"], Jsonb(report), cid),
                )
                if report["verdict"] == "pass":
                    shown = next(c for c in batch if c["id"] == cid)
                    keep_for_the_feed(conn, cid, shown["text"], shown["image"])
        # Kept at once: a night is an hour of model calls, and a run that dies
        # at batch forty must not lose the thirty-nine it already paid for.
        conn.commit()
        counts["judged"] += len(reports)
        counts["passed"] += sum(1 for r in reports.values() if r["verdict"] == "pass")
        counts["overruled"] += sum(1 for r in reports.values() if r["overruled"])
    return counts, usage


def judge_pending() -> int:
    from ..store import observations

    with db.get_conn() as conn:
        path = his_path(conn)
        if not path:
            logger.error("feed: no selection-criteria entry in memory; refusing to judge without his path")
            return 1
        try:
            counts1, usage1 = run_pass1(conn)
            with conn.transaction():
                _record_run(conn, "pass1", None, counts1, usage1)
            counts2, usage2 = run_pass2(conn, path)
            with conn.transaction():
                _record_run(conn, "pass2", None, counts2, usage2)
            enrich(conn)
        except claude_code.NotSignedIn as exc:
            logger.error("feed: Claude Code is not signed in; nothing judged: %s", exc)
            observations.record_safe(
                source="feed", kind="feed_judge_not_signed_in",
                summary="The feed's judging could not run: Claude Code on the box has no "
                        "usable login. Candidates are collected and wait unjudged",
                detail="Ignas runs `claude setup-token` and stores the result as "
                       "CLAUDE_CODE_OAUTH_TOKEN in /home/ignas/iblu/.env.",
                fp=observations.fingerprint("feed", "judge_not_signed_in"),
            )
            return 1
    logger.info("feed: first pass %s %s", counts1, usage1)
    logger.info("feed: strict pass %s %s", counts2, usage2)
    return 1 if (counts1["failed_batches"] or counts2["failed_batches"]) else 0


# ---- report ------------------------------------------------------------------


def report_rows(conn) -> list[dict]:
    return conn.execute(
        """
        SELECT (published_at AT TIME ZONE 'Europe/Zagreb')::date AS day, source,
               count(*)                                         AS taken,
               count(*) FILTER (WHERE pass1 IS NOT NULL)        AS pass1_seen,
               count(*) FILTER (WHERE pass1 = 'keep')           AS pass1_kept,
               count(*) FILTER (WHERE pass2 = 'unreadable')     AS unreadable,
               count(*) FILTER (WHERE pass2 IN ('pass','fail')) AS pass2_judged,
               count(*) FILTER (WHERE pass2 = 'pass')           AS passed,
               count(*) FILTER (WHERE pass2 = 'pass'
                                AND (pass2_report ->> 'on_his_path')::boolean) AS passed_on_path
        FROM feed_candidates
        GROUP BY 1, 2 ORDER BY 1, 2
        """
    ).fetchall()


def render_report(rows: list[dict], kinds: list[dict], usage: list[dict]) -> str:
    if not rows:
        return "No candidates collected yet. Nothing to report."
    out = ["Posts per day, by the day they were published (Europe/Zagreb):", "",
           "day        source  taken  1st-pass seen/kept  unreadable  strict judged/passed  on his path"]
    for r in rows:
        out.append(
            f"{r['day']}  {r['source']:<6}  {r['taken']:>5}  "
            f"{r['pass1_seen']:>8}/{r['pass1_kept']:<8}  {r['unreadable']:>10}  "
            f"{r['pass2_judged']:>12}/{r['passed']:<6}  {r['passed_on_path']:>11}"
        )
    unjudged = sum(r["taken"] - r["pass1_seen"] for r in rows)
    if unjudged:
        out += ["", f"{unjudged} candidates have not been judged at all yet; the passed "
                    "counts above are a floor, not the day's result."]
    if kinds:
        out += ["", "Passed posts by kind: " + ", ".join(f"{k['kind']} {k['n']}" for k in kinds)]
    out += ["", "What the judging used (Claude Code on the subscription; the dollar figure is "
                "what the same calls would cost on the API, not money spent):"]
    if not usage:
        out.append("  no judging run has completed yet, so this cannot be measured")
    for u in usage:
        out.append(
            f"  {u['step']}: {u['calls'] or 0} calls, {u['input_tokens'] or 0} tokens in, "
            f"{u['output_tokens'] or 0} out, API-equivalent ${float(u['usd'] or 0):.2f}, "
            f"{float(u['seconds'] or 0) / 60:.1f} min"
        )
    return "\n".join(out)


def report() -> int:
    with db.get_conn() as conn:
        rows = report_rows(conn)
        kinds = conn.execute(
            "SELECT pass2_report ->> 'kind' AS kind, count(*) AS n FROM feed_candidates "
            "WHERE pass2 = 'pass' GROUP BY 1 ORDER BY 2 DESC"
        ).fetchall()
        usage = conn.execute(
            """
            SELECT step, sum((usage ->> 'calls')::numeric) AS calls,
                   sum((usage ->> 'input_tokens')::numeric) AS input_tokens,
                   sum((usage ->> 'output_tokens')::numeric) AS output_tokens,
                   sum((usage ->> 'api_equivalent_usd')::numeric) AS usd,
                   sum((usage ->> 'seconds')::numeric) AS seconds
            FROM feed_runs WHERE step IN ('pass1', 'pass2') AND usage <> '{}'::jsonb
            GROUP BY step ORDER BY step
            """
        ).fetchall()
        conn.rollback()
    print(render_report(rows, kinds, usage))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m iblu_keeper.jobs.feed_measure")
    parser.add_argument("step", choices=("collect", "judge", "report", "night"))
    parser.add_argument("--dry", action="store_true",
                        help="collect only: fetch and count, store nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    refusal = _guard()
    if refusal:
        logger.error("feed: %s", refusal)
        return 1
    try:
        if args.step == "collect":
            return collect(dry=args.dry)
        if args.step == "judge":
            return judge_pending()
        if args.step == "report":
            return report()
        collected = collect()
        return judge_pending() or collected
    finally:
        db.close_pool()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
