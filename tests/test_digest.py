"""What a night's raw log is allowed to become — and, mostly, what it is not.

The digest turns lines a chat's model wrote into entries Iblu will repeat to
Ignas for months. Every rule here exists because the alternative is a thought
he had once, or a suggestion he never answered, coming back to him as a fact.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from iblu_keeper.analyst import digest as D
from iblu_keeper.pings import deliver
from iblu_keeper.tools import context


def raw(content: str, project: str = "new-business-search") -> dict:
    return {"id": uuid.uuid4(), "content": content, "project": project, "tags": ["raw-log"]}


LOG = """RAW LOG, 28 December 2026, feed and target
DECIDED: The target is a calm 1 to 3 million dollars of profit a year. Ignas said: "I would always choose calm 1-3M profit over a shot at 50M."
THINKING: Ignas suspects the memory videos idea is heavy on computing cost
 and is unsure it can be made cost-effective.
SUGGESTED: Claude proposed a waiting-list page. Ignas has not answered.
DECIDED: The feed shows 15 cards a day."""


def lines():
    return D.parse_raw([raw(LOG)])


def cand(content="old", tags=(), type="decision"):
    return {"id": uuid.uuid4(), "type": type, "content": content, "tags": list(tags)}


# ---- parsing ----------------------------------------------------------------


def test_header_is_dropped_and_lines_are_numbered():
    got = lines()
    assert [l.ref for l in got] == ["L1", "L2", "L3", "L4"]
    assert got[0].label == "DECIDED" and "calm 1 to 3 million" in got[0].text


def test_a_line_with_no_label_continues_the_one_above():
    assert lines()[1].text.endswith("can be made cost-effective.")


def test_a_decision_without_his_words_is_not_a_decision():
    last = lines()[3]
    assert last.label == "SUGGESTED" and last.downgraded


def test_a_quoted_product_name_is_not_a_quote_of_him():
    got = D.parse_raw([raw('DECIDED: The app is called "Iblu".')])
    assert got[0].label == "SUGGESTED"


def test_curly_quotes_count():
    got = D.parse_raw([raw("DECIDED: Fifteen a day. Ignas said: “yes, fifteen cards a day is right.”")])
    assert got[0].label == "DECIDED"


# ---- what the model's answer may do ----------------------------------------


def test_a_quoted_decision_becomes_an_entry():
    plan = D.apply_plan(
        {"entries": [{"from": ["L1"], "type": "decision", "content": "Target: calm $1-3M profit."}]},
        lines(), [],
    )
    assert len(plan.entries) == 1 and plan.entries[0]["supersedes"] is None
    assert plan.refused == []


def test_an_entry_resting_on_a_thought_is_refused_whole():
    plan = D.apply_plan(
        {"entries": [{"from": ["L1", "L2"], "content": "Memory videos are too expensive."}]},
        lines(), [],
    )
    assert plan.entries == []
    assert plan.refused[0]["why"] == "rests on a line that is not a quoted decision"


def test_an_entry_resting_on_an_unquoted_decision_is_refused():
    plan = D.apply_plan({"entries": [{"from": ["L4"], "content": "15 cards a day."}]}, lines(), [])
    assert plan.entries == []


def test_an_entry_citing_a_line_that_does_not_exist_is_refused():
    plan = D.apply_plan({"entries": [{"from": ["L1", "L99"], "content": "x"}]}, lines(), [])
    assert plan.entries == []


def test_supersede_only_an_entry_it_was_shown():
    plan = D.apply_plan(
        {"entries": [{"from": ["L1"], "content": "x", "supersedes": "E7"}]}, lines(), [cand()],
    )
    assert plan.entries[0]["supersedes"] is None
    assert "unknown entry" in plan.refused[0]["why"]


def test_supersede_an_ordinary_entry():
    old = cand("Target: $50M revenue.")
    plan = D.apply_plan(
        {"entries": [{"from": ["L1"], "content": "x", "supersedes": "E1"}]}, lines(), [old],
    )
    assert plan.entries[0]["supersedes"] == str(old["id"])


def test_never_supersede_the_selection_criteria_or_a_priority():
    for tag in ("selection-criteria", "priority", "baseline", "gain"):
        plan = D.apply_plan(
            {"entries": [{"from": ["L1"], "content": "x", "supersedes": "E1", "about_governed": True}]},
            lines(), [cand(tags=[tag])],
        )
        # The decision is still written; only the replacement is refused.
        assert len(plan.entries) == 1 and plan.entries[0]["supersedes"] is None
        assert plan.entries[0]["about_governed"] is True
        assert plan.refused[0]["why"] == "tried to supersede a governed entry"


def test_an_open_question_cannot_replace_a_fact():
    plan = D.apply_plan(
        {"open_questions": [{"from": ["L2"], "content": "Is it cost-effective?", "supersedes": "E1"}]},
        lines(), [cand("Memory videos idea named.")],
    )
    assert plan.open_questions[0]["supersedes"] is None and plan.refused


def test_an_open_question_can_replace_an_open_question():
    old = cand("OPEN QUESTION", tags=["digest", "open-question"], type="conversation_note")
    plan = D.apply_plan(
        {"open_questions": [{"from": ["L2", "L3"], "content": "q", "supersedes": "E1"}]},
        lines(), [old],
    )
    assert plan.open_questions[0]["supersedes"] == str(old["id"])


def test_one_entry_is_superseded_at_most_once():
    old = cand()
    plan = D.apply_plan(
        {"entries": [{"from": ["L1"], "content": "a", "supersedes": "E1"},
                     {"from": ["L1"], "content": "b", "supersedes": "E1"}]},
        lines(), [old],
    )
    assert [e["supersedes"] for e in plan.entries] == [str(old["id"]), None]


def test_feed_hints_may_come_from_a_thought_are_capped_and_never_applied():
    hints = [{"from": ["L2"], "topic": f"t{i}", "why": "w"} for i in range(9)]
    plan = D.apply_plan({"feed_hints": hints}, lines(), [])
    assert len(plan.feed_hints) == D.MAX_FEED_HINTS
    assert all(h["applied"] is False for h in plan.feed_hints)


def test_a_malformed_answer_writes_nothing():
    plan = D.apply_plan({"entries": "nope", "open_questions": [1, None]}, lines(), [])
    assert plan.entries == [] and plan.open_questions == []


def test_governed_entries_are_marked_in_the_prompt():
    prompt = D.build_prompt(lines(), [cand(tags=["selection-criteria"]), cand()])
    assert "E1 [decision GOVERNED]" in prompt and "E2 [decision]" in prompt
    assert "L4 [SUGGESTED]" in prompt  # the unquoted decision reaches the model demoted


# ---- the note ---------------------------------------------------------------


def test_no_note_when_nothing_happened():
    assert D.compose_note(D.Plan()) == ""


def test_the_note_is_three_lines_at_most_and_says_what_was_not_counted():
    plan = D.apply_plan(
        {"entries": [{"from": ["L1"], "content": "x", "about_governed": True},
                     {"from": ["L2"], "content": "y"}],
         "open_questions": [{"from": ["L2"], "content": "q"}]},
        lines(), [],
    )
    note = D.compose_note(plan).splitlines()
    assert len(note) == 3
    assert note[0].startswith("Digest: 1 decision written")
    assert "master entry was not rewritten" in note[0]
    assert note[1] == "Still open: 1 question."
    assert note[2].startswith("2 items were logged as decided without your words")


def test_the_ping_carries_the_note_and_is_unchanged_without_one():
    empty = SimpleNamespace(questions=[])  # build_card only walks .questions
    plain = deliver.build_card(1, "midday", empty, "", "https://x", "s")
    noted = deliver.build_card(1, "midday", empty, "", "https://x", "s", note="Digest: 1 decision.")
    assert noted["text"] == plain["text"] + "\n\nDigest: 1 decision."
    assert deliver.build_card(1, "midday", empty, "", "https://x", "s", note="  ") == plain


# ---- raw logs stay out of memory search -------------------------------------


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class _Conn:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        return _Result([])

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _search(monkeypatch, live_settings, **kwargs):
    conn = _Conn()
    monkeypatch.setattr(context, "settings", live_settings())
    monkeypatch.setattr(context.db, "get_conn", lambda: conn)
    context.search_entries(**kwargs)
    return next((sql, params) for sql, params in conn.calls if "FROM context_entries" in sql)


def test_search_skips_raw_logs_by_default(monkeypatch, live_settings):
    sql, params = _search(monkeypatch, live_settings, query="feed")
    assert "NOT (%s = ANY(tags))" in sql and "raw-log" in params


def test_search_returns_raw_logs_when_asked_for_the_tag(monkeypatch, live_settings):
    sql, _ = _search(monkeypatch, live_settings, tags=["raw-log"])
    assert "NOT (%s = ANY(tags))" not in sql


def test_the_project_source_is_accepted():
    assert "claude-project-new" in context.ENTRY_SOURCES


# ---- review of 2026-12-30 ---------------------------------------------------


def test_the_text_between_two_quoted_names_is_not_a_quote_of_him():
    # The real logs say `project "NEW"` on most lines. Paired wrongly, the
    # words BETWEEN two short quoted names read as one long quote of him.
    got = D.parse_raw([raw('DECIDED: The project "NEW" pays through "Stripe" from now on.')])
    assert got[0].label == "SUGGESTED" and got[0].downgraded


def test_his_words_after_a_quoted_name_still_count():
    got = D.parse_raw([raw(
        'DECIDED: Logging from the project "NEW" must be automatic. '
        'Ignas said: "I want this logging to be automatic."'
    )])
    assert got[0].label == "DECIDED"


def _response(text, stop_reason="end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)], stop_reason=stop_reason
    )


def test_an_answer_that_is_not_an_object_is_a_failed_read():
    import pytest

    with pytest.raises(ValueError):
        D.read_answer(_response('["entries"]'))
    assert D.read_answer(_response('```json\n{"entries": []}\n```')) == {"entries": []}


def test_an_answer_cut_off_by_the_token_limit_is_a_failed_read():
    import pytest

    with pytest.raises(ValueError, match="cut off"):
        D.read_answer(_response('{"entries": [', stop_reason="max_tokens"))


def test_a_backlog_is_taken_a_night_at_a_time_and_never_jams():
    from iblu_keeper.jobs import digest as J

    many = "\n".join(f"THINKING: thought {n}" for n in range(50))
    backlog = [raw(many) for _ in range(5)]
    batch = J.fit_batch(backlog)
    assert batch == backlog[:2]  # 100 lines fit, 150 do not
    # One oversized entry still goes, alone, or it would block the queue forever.
    huge = raw("\n".join(f"THINKING: thought {n}" for n in range(500)))
    assert J.fit_batch([huge, backlog[0]]) == [huge]


def test_the_note_counts_only_what_lacked_his_words():
    plan = D.apply_plan(
        {"entries": [{"from": ["L99"], "content": "cites a line that is not there"}]},
        lines(), [],
    )
    # L4 was logged as decided with no quote: 1. The made-up citation is a
    # model error, recorded in `refused`, and is not his to hear about.
    assert len(plan.refused) == 1
    assert D.compose_note(plan).startswith("1 item was logged as decided")
