"""The feed's measurement: what is collected, and what a judgement may count as.

Every number Ignas will read at the end of the week comes through here, so the
rules are the ones that keep a count honest: nothing capped silently, nothing
judged by a route he did not choose, no pass the judge did not justify.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from iblu_keeper.feed import article, claude_code, hn, judge
from iblu_keeper.jobs import feed_measure as M

NOW = datetime.now(timezone.utc)


def hit(ref="1", title="Show HN: I built a thing", **extra):
    return {"objectID": ref, "title": title, "author": "ann", "points": 7,
            "num_comments": 3, "created_at_i": int(NOW.timestamp()),
            "_tags": ["story", "show_hn"], "url": "https://www.example.com/post"} | extra


# ---- Hacker News -------------------------------------------------------------


def test_a_hit_becomes_a_candidate_with_its_source_and_discussion():
    c = hn.to_candidate(hit())
    assert (c["source"], c["source_ref"]) == ("hn", "1")
    assert c["meta"]["kind"] == "show" and c["meta"]["domain"] == "example.com"
    assert c["meta"]["discussion"].endswith("id=1")


def test_a_text_post_links_to_its_own_discussion():
    c = hn.to_candidate(hit(url=None, story_text="<p>hello</p>", _tags=["story", "ask_hn"]))
    assert c["url"] == "https://news.ycombinator.com/item?id=1"
    assert c["meta"]["kind"] == "ask" and c["body"] == "<p>hello</p>"


def test_a_hit_without_a_title_is_not_a_candidate():
    assert hn.to_candidate(hit(title="")) is None


class _Reply:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def test_a_day_is_read_in_slices_and_counts_everything_published():
    calls = []

    def get(url, params, timeout):
        calls.append(params)
        if params["hitsPerPage"] == 0:
            return _Reply({"nbHits": 100})
        return _Reply({"nbHits": 1, "hits": [hit(ref=str(len(calls)))]})

    got, counts = hn.collect(NOW - timedelta(hours=8), NOW, get=get)
    assert len(calls) == 4  # two slices, a count and a read for each
    assert counts == {"published": 200, "taken": 2} and len(got) == 2


def test_a_slice_too_busy_to_read_whole_is_an_error_not_a_silent_cap():
    def get(url, params, timeout):
        return _Reply({"nbHits": 5000, "hits": []})

    with pytest.raises(RuntimeError, match="only 1000 can be read"):
        hn.collect(NOW - timedelta(hours=1), NOW, get=get)


# ---- reading a page ----------------------------------------------------------


def test_html_becomes_the_text_a_person_would_read():
    html = ("<html><head><style>p{}</style><script>x()</script></head><body><nav>Home</nav>"
            "<h1>Why it failed</h1><p>We ran out of   money.</p><footer>(c)</footer></body></html>")
    assert article.html_to_text(html) == "Why it failed\nWe ran out of money."


def test_a_private_address_is_never_fetched():
    def get(*a, **k):
        raise AssertionError("must not be fetched")

    for url in ("http://127.0.0.1:5432/", "http://localhost/", "file:///etc/passwd", "ftp://x.com/"):
        with pytest.raises(article.Unreadable):
            article.fetch_text(url, get=get)


def test_a_redirect_to_a_private_address_is_refused():
    def get(url, **k):
        return SimpleNamespace(status_code=302, headers={"Location": "http://10.0.0.5/"},
                               close=lambda: None)

    with pytest.raises(article.Unreadable, match="not a public"):
        article.fetch_text("https://example.com/", get=get,
                           public=lambda u: "10.0.0.5" not in u)


def test_a_page_with_no_text_is_unreadable_not_empty():
    def get(url, **k):
        return SimpleNamespace(status_code=200, headers={"Content-Type": "text/html"},
                               encoding="utf-8", close=lambda: None,
                               iter_content=lambda n: [b"<html><script>app()</script></html>"])

    with pytest.raises(article.Unreadable, match="no readable text"):
        article.fetch_text("https://example.com/", get=get, public=lambda u: True)


# ---- Claude Code on the subscription ----------------------------------------


def test_the_api_key_never_reaches_claude_code():
    env = claude_code.child_env({"ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_OAUTH_TOKEN": "t", "HOME": "/h"})
    assert "ANTHROPIC_API_KEY" not in env and env["CLAUDE_CODE_OAUTH_TOKEN"] == "t"


def test_ask_runs_without_tools_or_connectors_and_reports_usage():
    seen = {}

    def run(command, **kwargs):
        seen.update(command=command, **kwargs)
        return SimpleNamespace(stderr="", stdout=json.dumps({
            "is_error": False, "result": '{"keep": []}', "total_cost_usd": 0.02,
            "duration_ms": 4200,
            "usage": {"input_tokens": 10, "cache_read_input_tokens": 5, "output_tokens": 3},
        }))

    text, usage = claude_code.ask("p", system="s", model="haiku", run=run)
    assert text == '{"keep": []}'
    assert usage == {"calls": 1, "input_tokens": 15, "output_tokens": 3,
                     "api_equivalent_usd": 0.02, "seconds": 4.2}
    assert seen["input"] == "p" and "ANTHROPIC_API_KEY" not in seen["env"]
    command = seen["command"]
    assert command[command.index("--tools") + 1] == "" and "--strict-mcp-config" in command


def test_an_expired_login_is_named_as_such():
    out = json.dumps({"is_error": True, "result": "Failed to authenticate: this login reached its time limit"})
    with pytest.raises(claude_code.NotSignedIn):
        claude_code.read_result(out)
    with pytest.raises(claude_code.ClaudeCodeError):
        claude_code.read_result("not json")


# ---- the first pass ----------------------------------------------------------

CANDS = [{"id": 1, "title": "Show HN: my app", "body": "", "meta": {"kind": "show", "domain": "a.com"}},
         {"id": 2, "title": "Senate votes", "body": "", "meta": {"kind": "link", "domain": "news.com"}}]


def test_the_first_pass_answers_for_every_candidate_shown_and_no_other():
    got = judge.pass1_apply('{"keep": [1, 99, "x"]}', CANDS)
    assert got == {1: "keep", 2: "drop"}


def test_a_first_pass_answer_without_a_keep_list_is_a_failed_batch():
    with pytest.raises(ValueError):
        judge.pass1_apply('{"kept": [1]}', CANDS)
    with pytest.raises(ValueError):
        judge.pass1_apply("[1]", CANDS)


def test_the_first_pass_prompt_is_one_line_per_candidate():
    prompt = judge.pass1_prompt([CANDS[0] | {"title": "a\nb", "body": "x\n\ny"}])
    assert prompt.splitlines()[1] == "1 | show | a.com | a b | x y"


# ---- the strict pass ---------------------------------------------------------


def verdict(**over):
    base = {"id": 1, "verdict": "pass", "kind": "failure_story", "fails": [],
            "on_his_path": True, "sells": "nothing", "why": "A first-person post-mortem."}
    return json.dumps({"verdicts": [base | over]})


def test_a_justified_pass_is_a_pass():
    got = judge.pass2_apply(verdict(), CANDS)
    assert got[1]["verdict"] == "pass" and got[1]["overruled"] is None
    assert 2 not in got  # the judge skipped it: it stays unjudged, never guessed


@pytest.mark.parametrize("over", [
    {"fails": ["sales_funnel"]},     # passed, and named a broken rule
    {"kind": "inspiring"},           # not one of the four kinds of his mix
    {"sells": ""},                   # every shown post says what the author sells
    {"why": " "},                    # every shown post says why it passed
])
def test_a_pass_the_judge_did_not_justify_is_a_fail(over):
    got = judge.pass2_apply(verdict(**over), CANDS)[1]
    assert got["verdict"] == "fail" and got["overruled"]


def test_an_unknown_fail_code_is_dropped_and_a_fail_stays_a_fail():
    got = judge.pass2_apply(verdict(verdict="fail", fails=["boring", "too_thin"]), CANDS)[1]
    assert got["verdict"] == "fail" and got["fails"] == ["too_thin"] and got["overruled"] is None


def test_the_strict_prompt_carries_his_path_and_stage():
    system = judge.pass2_system("calm 1 to 3 million profit, solo", "choosing an idea")
    assert "calm 1 to 3 million profit, solo" in system and "choosing an idea" in system


# ---- the job -----------------------------------------------------------------


def test_a_post_with_its_own_text_is_read_from_the_post():
    def fetch(url):
        raise AssertionError("must not fetch")

    text = M.text_for({"body": "<p>" + "word " * 60 + "</p>", "url": "u", "meta": {}}, fetch=fetch)
    assert text.startswith("word word")


def test_a_bare_discussion_link_is_unreadable_and_a_link_is_fetched():
    with pytest.raises(article.Unreadable):
        M.text_for({"body": "", "url": "u", "meta": {"domain": "news.ycombinator.com"}})
    assert M.text_for({"body": "", "url": "https://a.com", "meta": {"domain": "a.com"}},
                      fetch=lambda url: "page text") == "page text"


def test_the_report_says_what_it_could_not_measure():
    assert "Nothing to report" in M.render_report([], [], [])
    rows = [{"day": "2026-12-29", "source": "hn", "taken": 400, "pass1_seen": 100,
             "pass1_kept": 30, "unreadable": 2, "pass2_judged": 10, "passed": 1,
             "passed_on_path": 1}]
    text = M.render_report(rows, [], [])
    assert "300 candidates have not been judged at all yet" in text
    assert "cannot be measured" in text and "%" not in text


class _Conn:
    """Records what the job sends; rows come from `pending`."""

    def __init__(self, pending):
        self.pending, self.commits, self.updates = pending, 0, 0

    def execute(self, sql, params=None):
        if sql.lstrip().startswith("SELECT"):
            return SimpleNamespace(fetchall=lambda: self.pending)
        self.updates += 1
        return SimpleNamespace(fetchone=lambda: None)

    def transaction(self):
        import contextlib
        return contextlib.nullcontext()

    def commit(self):
        self.commits += 1


def test_every_judged_batch_is_kept_even_if_a_later_one_kills_the_run(monkeypatch):
    monkeypatch.setattr(judge, "PASS1_BATCH", 1)
    conn = _Conn([dict(c) for c in CANDS])
    calls = []

    def ask(prompt, system, model):
        calls.append(prompt)
        if len(calls) == 2:
            raise KeyboardInterrupt  # the process is killed mid-night
        return '{"keep": [1]}', {"calls": 1}

    with pytest.raises(KeyboardInterrupt):
        M.run_pass1(conn, ask=ask)
    assert conn.updates == 1 and conn.commits == 1


# ---- his decision of 2026-12-30: a product needs a business behind it --------


def test_a_product_nobody_sells_or_lives_from_does_not_pass():
    got = judge.pass2_apply(verdict(kind="admirable_product", business=False), CANDS)[1]
    assert got["verdict"] == "fail" and "no_business_behind_it" in got["fails"]
    assert "business" in got["overruled"]
    # Missing is not yes: the judge has to say it.
    assert judge.pass2_apply(verdict(kind="admirable_product"), CANDS)[1]["verdict"] == "fail"


def test_a_product_someone_sells_passes_and_fun_needs_no_business():
    sold = judge.pass2_apply(verdict(kind="admirable_product", business=True, sells="a repair book"), CANDS)[1]
    assert sold["verdict"] == "pass" and sold["business"] is True
    assert judge.pass2_apply(verdict(kind="fun", business=False), CANDS)[1]["verdict"] == "pass"


def test_on_his_path_needs_a_business_too():
    got = judge.pass2_apply(verdict(kind="fun", business=False, on_his_path=True), CANDS)[1]
    assert got["on_his_path"] is False


def test_the_strict_instructions_state_the_business_rule():
    system = judge.pass2_system("p", "s")
    assert "no_business_behind_it" in system and '"business"' in system


# ---- the page and who may open it -------------------------------------------

from iblu_keeper.feed import access, page  # noqa: E402


@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setattr(access, "settings", SimpleNamespace(ping_signing_secret="s3", use_mock=False))
    access._failures.clear()


def test_a_fresh_code_signs_in_and_an_old_one_does_not(secret):
    now = 1_000_000.0
    assert access.check_code(access.code_at(now), now) == "ok"
    assert access.check_code(access.code_at(now - access.CODE_LIFE), now) == "ok"   # typed slowly
    assert access.check_code(access.code_at(now - 3 * access.CODE_LIFE), now) == "wrong"
    spaced = access.code_at(now)[:4] + " " + access.code_at(now)[4:]
    assert access.check_code(spaced, now) == "ok"


def test_guessing_codes_locks_sign_in_for_everyone_for_a_while(secret):
    now = 1_000_000.0
    for _ in range(access.MAX_FAILURES):
        assert access.check_code("00000000", now) == "wrong"
    assert access.check_code(access.code_at(now), now) == "wait"
    assert access.check_code(access.code_at(now + 700), now + 700) == "ok"


def test_only_the_real_cookie_is_signed_in(secret):
    assert access.is_signed_in(access.session_value())
    assert not access.is_signed_in("") and not access.is_signed_in(None)
    assert not access.is_signed_in("0" * 64)


def test_without_the_secret_nobody_is_signed_in(monkeypatch):
    monkeypatch.setattr(access, "settings", SimpleNamespace(ping_signing_secret=""))
    assert not access.is_signed_in("anything")
    assert access.check_code("12345678", 1_000_000.0) == "wrong"


def post(n=1, kind="fun", path=False, **meta):
    return {"id": n, "url": "https://a.com/p", "author": "ann", "title": f"Post {n}",
            "source": "hn", "day": "2026-12-29",
            "meta": {"domain": "a.com", "excerpt": "First line.\nSecond line.", "image": ""} | meta,
            "report": {"kind": kind, "on_his_path": path, "sells": "a book", "why": "because"}}


def test_a_stranger_cannot_put_markup_or_a_script_link_on_the_page():
    row = post(image="javascript:alert(1)") | {"title": "<script>x</script>", "url": "javascript:alert(1)"}
    row["meta"]["excerpt"] = "<img src=x onerror=alert(1)>"
    html = page.card(row, 1, 1)
    assert "<script>x" not in html and "<img src=x" not in html
    assert "javascript:" not in html


def test_every_card_says_what_the_author_sells_and_tags_the_ai_note():
    html = page.card(post(), 1, 3)
    assert "<b>Sells:</b> a book" in html and "1 / 3" in html
    assert "Written by AI, not by the author: because" in html
    assert 'rel="noopener noreferrer"' in html


def test_the_deck_puts_his_path_first_then_takes_the_kinds_in_turn():
    rows = [post(1, "fun"), post(2, "fun"), post(3, "failure_story"), post(4, "fun", path=True)]
    assert [r["id"] for r in page.take_in_turn(rows)] == [4, 1, 3, 2]


def test_a_short_day_is_shown_short_and_says_so():
    html = page.render("2026-12-29", [post(1), post(2)])
    assert "Only 2 passed; nothing was added to fill the rest." in html
    assert html.count('class="card"') == 2
    assert "Nothing yet" in page.render(None, [])


def test_a_sentence_after_the_json_does_not_cost_the_batch():
    assert judge.pass1_apply('```json\n{"keep": [1]}\n```\nI kept one.', CANDS)[1] == "keep"
    assert judge.pass1_apply('{"keep": [2]}\n\nNote: done.', CANDS) == {1: "drop", 2: "keep"}
    with pytest.raises(ValueError):
        judge.pass1_apply("no json here", CANDS)


def test_the_card_starts_at_the_authors_first_sentence_not_at_the_menu():
    text = "Follow\nAdd to collection\n" + "The author starts here and writes a real sentence about the work. " * 2 + "\nMore."
    assert page.preview(text).startswith("The author starts here")
    assert page.preview("Short\nlines only") == "Short\nlines only"


def test_the_feed_asks_for_a_code_and_opens_with_the_cookie(monkeypatch, secret):
    from starlette.testclient import TestClient

    from iblu_keeper import db, server
    from iblu_keeper.feed import page as feed_page

    class _Ctx:
        def __enter__(self):
            return object()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(db, "get_conn", lambda: _Ctx())
    monkeypatch.setattr(feed_page, "deck", lambda conn: ("2026-12-29", [post(1)]))
    client = TestClient(server.mcp.http_app(), base_url="https://testserver")

    first = client.get("/feed")
    assert first.status_code == 401 and 'name="code"' in first.text and "Post 1" not in first.text
    wrong = client.post("/feed/signin", data={"code": "00000000"}, follow_redirects=False)
    assert wrong.status_code == 401 and "set-cookie" not in wrong.headers
    import time
    good = client.post("/feed/signin", data={"code": access.code_at(time.time())}, follow_redirects=False)
    assert good.status_code == 303
    cookie = good.headers["set-cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "Max-Age=34560000" in cookie
    opened = client.get("/feed")
    assert opened.status_code == 200 and "Post 1" in opened.text
    assert "default-src 'none'" in opened.headers["content-security-policy"]
