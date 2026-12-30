# iblu-keeper — Handoff and decision record

_Started 2026-06-10. Newest section: §37, 2026-12-30 — see the index below._

This began as the handoff after the first build session and became the decision
record: what exists, what was validated against the real Google account, and —
mostly — the rules that were learned by getting something wrong first. Written
so both Ignas (non-developer) and any future Claude Code session can pick up
cleanly.

The header said "Last updated: 2026-06-10" until 2026-10-25, four months and
nineteen sections out of date, which is its own small lesson about a date
maintained by hand. The index below is generated from the headings and from git,
and `tests/test_handoff_index.py` fails if it drifts.

---

## Index

Every section, oldest first. **The newest decisions are at the bottom of
this file**, so a tool that truncates a long read removes exactly the part
that binds you. This index is at the top so that even a truncated read can
see what it is missing and ask for it.

Reading it through IBLU's own `repo` tool: one `read` returns 20,000
characters of a 56,000-character file. When the result says
`truncated: true` it carries `next_offset` — call `read` again with that
`offset` until `truncated` is false. Do not summarise before then.

| § | Date | What it settles |
|---|---|---|
| 1 | 2026-06-10 | What iblu-keeper is |
| 2 | 2026-06-10 | Current status — ✅ working & validated |
| 3 | 2026-06-10 | Key decisions made this session |
| 4 | 2026-06-10 | Google Cloud setup (done) |
| 5 | 2026-06-10 | ⚠️ Important: the token is NOT yet on a server |
| 6 | 2026-06-10 | Known limitations / open items |
| 7 | 2026-06-10 | What's left to do — DEPLOYMENT (next session) |
| 8 | 2026-06-10 | How to run things (reference) |
| 9 | 2026-06-10 | Repo map (where things live) |
| 10 | 2026-09-13 | Corrections from the Phase 2 build (2026-09-12 / 13) |
| 12 | 2026-09-13 | Tool surface: one tool per domain × side-effect class |
| 13 | 2026-09-13 | Never delete a `calendar_seen` row for an event that still exists |
| 14 | 2026-09-13 | "Not written by me" has two different causes — do not conflate them |
| 15 | 2026-09-13 | One mirror calendar, on BLT, covering every venture |
| 16 | 2026-09-13 | `blocks` — the reconstructed day, and the three rules it encodes |
| 17 | 2026-09-13 | Slack is collected with a USER token, not a bot token |
| 18 | 2026-09-13 | The judge relabels; it never reshapes |
| 19 | 2026-09-13 | Gap warnings advise; they never block |
| 20 | 2026-09-13 | Sessions 5–8 vs. the brief: what the repo already had |
| 21 | 2026-09-13 | IBLU keeps a log of what it caught itself getting wrong |
| 22 | 2026-09-13 | What the 2026-09-13 code review found |
| 23 | 2026-09-15 | A calendar title is not evidence, and nobody was watching the watchman |
| 24 | 2026-09-17 | Where a day's plan comes from, and when silence counts as family time |
| 25 | 2026-09-25 | The ping asked about other people's mail, in the wrong timezone |
| 26 | 2026-09-27 | Two detectors that are not unit tests, and the day card |
| 27 | 2026-09-30 | The mirror calendar is a record of the past, and it is silent |
| 28 | 2026-09-30 | The observation log addresses itself to a Claude Code session |
| 29 | 2026-10-01 | A password change, and the subsystem that was never watched |
| 30 | 2026-10-25 | The Gain is a rung, and nothing was asking |
| 31 | 2026-10-26 | Seventeen tools in a day, and the two rules that made it safe |
| 32 | 2026-11-07 | social_publish: what he saw is what goes live |
| 33 | 2026-11-08 | The night the box ran out of memory, and social_read |
| 34 | 2026-11-08 | Live publishing switched on, and recent_posts in social_publish |
| 35 | 2026-11-24 | Rules: what Ignas tells Claude becomes a row, and every session reads it |
| 36 | 2026-12-28 | The digest: his chats reach memory overnight, and only his quoted words become fact |
| 37 | 2026-12-30 | The personal feed: measure for a week before building anything |

There is no §11: the number was taken by a list item inside §10 and the
sections carried on from 12. Code comments cite these numbers (`HANDOFF
§24`, `§25`, `§3.1`), so they are never renumbered — a stable wrong number
beats a correct one that invalidates every reference to it.

---
## 1. What iblu-keeper is

A self-hosted personal AI assistant for Ignas. Claude connects to a custom
**MCP server** that can read/send Google Chat, read/draft/send Gmail, and create
Calendar events. A **Streamlit dashboard** ("command center") is the review UI.
Full vision and phased plan are in `README.md`.

This session delivered **Phase 1** (stateless: no memory yet).

---

## 2. Current status — ✅ working & validated

All three integrations were tested **against Ignas's real `ignas@blanklabel.team`
account** and confirmed working:

| Capability | Status | Notes |
|---|---|---|
| **Gmail** | ✅ Working | Read inbox, get message, draft, send |
| **Calendar** | ✅ Working | Read & create events on primary calendar |
| **Google Chat** | ✅ Working | Lists 100 spaces, reads & sends messages |
| MCP server (FastMCP) | ✅ Working | HTTP, bearer-token auth, `/health` endpoint |
| Dashboard (Streamlit) | ✅ Built | Google login, health/status, test forms |
| Mock / dry-run mode | ✅ Working | Runs with fake data when `DRY_RUN=true` |
| Smoke tests | ✅ 10/10 pass | `pytest -q` (mock mode, no creds) |

Code is on the **`main`** branch of `ignas-hub/Iblu` (also on
`claude/new-session-1mbyla`).

---

## 3. Key decisions made this session

1. **Auth: single-user OAuth, NOT service account + domain-wide delegation.**
   Per a security review, we avoided downloadable service-account keys and
   domain-wide delegation. The assistant now uses a normal OAuth **refresh
   token** that can act **only** as the one account that approved it — no
   domain-wide power, no Workspace-admin dependency.
   - Implemented in `src/iblu_keeper/google_auth.py`.
   - Created once via a browser "Allow"; token stored at `data/token.json`.

2. **Domain: `iblugames.com`.**
   - Dashboard → `keeper.iblugames.com`
   - MCP server → `mcp.iblugames.com`
   - OAuth redirect URI registered: `https://keeper.iblugames.com/`

3. **Google Chat requires an app "Configuration"** (Cloud console → Chat API →
   Configuration) even for personal read access. This was completed; before it,
   the API returned "Chat app not found." This was the handover's "open
   question" — now resolved: **Chat works via user OAuth + configured app.**

---

## 4. Google Cloud setup (done)

- **Project:** `iblu-keeper`
- **APIs enabled:** Gmail, Calendar, Google Chat, (People API still OFF — see §6)
- **OAuth consent screen:** Internal
- **OAuth client (Web):** Client ID `751405989189-shlh26ll...apps.googleusercontent.com`
  - Redirect URIs include `https://keeper.iblugames.com/`
- **Chat app:** configured (name, avatar, functionality, placeholder endpoint)
- **Granted scopes:** userinfo.email, openid, chat.spaces.readonly,
  chat.memberships.readonly, chat.messages, gmail.modify, gmail.send,
  calendar.events (plus drive & gmail.readonly that the account already had).

> 🔐 **Secrets handling:** The OAuth **client secret** and the **refresh token**
> were handled during setup. The client secret was shared in chat during setup —
> **recommend rotating it** (Cloud console → Credentials → the client →
> *Reset secret*) before/at production, then update `.env`.

---

## 5. ⚠️ Important: the token is NOT yet on a server

The working `data/token.json` was generated in a **temporary cloud workspace**
that is ephemeral. It is **git-ignored** (never committed). Before the assistant
can run 24/7, the token must exist on the real server. Two options:
- **Re-run the consent on the server** once deployed (cleanest), or
- Copy a freshly generated `token.json` to the server at deploy time.

This is handled as part of deployment (§7).

---

## 6. Known limitations / open items

1. **DM names show as IDs.** Google's Chat API returns only `users/<id>` (no
   display name) for human members of 1:1 and group DMs via user OAuth.
   *Named spaces are unaffected.* To resolve DM people→names later:
   enable the **People API** (or Admin Directory API) on the project and add a
   `directory.readonly` scope, then map IDs→names. Tracked as a future
   enhancement; `GoogleChatBackend` already degrades gracefully.

2. **Token portability** — see §5.

3. **Client secret rotation** — see §4 note.

4. **Phase 2 (memory) & Phase 3 (goals)** — not built. Stubs and DB schema
   sketch are in place (`tools/context.py`, `db/schema.sql`).

---

## 7. What's left to do — DEPLOYMENT (next session)

Goal: get the MCP server + dashboard running on Ignas's **Hetzner** box
(`ignas@178.104.122.152`) behind HTTPS so Claude can connect 24/7.

Full step-by-step is in **`README.md` → "Deployment — Hetzner"**. In short:

1. **DNS (Cloudflare):** point `keeper.iblugames.com` and `mcp.iblugames.com`
   A-records at `178.104.122.152`.
2. **On the server:** clone repo to `/opt/iblu-keeper`, create venv,
   `pip install -e .`.
3. **Config:** create `.env` (set `MCP_API_KEY`, `GOOGLE_OAUTH_CLIENT_ID/SECRET`,
   dashboard OAuth, `DRY_RUN=false`). `chmod 600 .env`.
4. **Token:** put a valid `data/token.json` on the box (re-run consent or copy).
5. **systemd:** enable `iblu-mcp` and `iblu-dashboard` services
   (`deploy/*.service`).
6. **HTTPS:** Caddy (`deploy/Caddyfile`) or nginx (`deploy/nginx.conf.example`)
   with the iblugames.com hostnames. Cloudflare SSL mode "Full (strict)".
7. **Connect Claude:** add a custom connector pointing at
   `https://mcp.iblugames.com/mcp` with header
   `Authorization: Bearer <MCP_API_KEY>`.
8. **Verify:** open `https://keeper.iblugames.com/` (dashboard) and
   `https://mcp.iblugames.com/health`.

### Step-by-step things ONLY Ignas can do (non-dev)
- Add the two Cloudflare DNS records.
- Confirm SSH access to the Hetzner box (and whether it already runs Caddy/nginx,
  since the box is shared with other projects).
- Approve a fresh "Allow" on the server if we re-run consent there.
- (Optional but recommended) rotate the OAuth client secret.

Everything else (code, services, proxy config) can be driven by a Claude session
over SSH.

---

## 8. How to run things (reference)

```bash
# Local dev (mock mode, no Google):
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
cp .env.example .env            # leave DRY_RUN=true
python -m iblu_keeper.server    # http://127.0.0.1:8000/health
streamlit run dashboard/app.py  # http://localhost:8501

# Authorize the real account (browser needed):
python scripts/connect_google.py

# Confirm Chat access:
python scripts/test_chat_access.py

# Tests:
pytest -q
```

---

## 9. Repo map (where things live)

- `src/iblu_keeper/server.py` — MCP server + tools + bearer auth + `/health`
- `src/iblu_keeper/google_auth.py` — single-user OAuth (load/refresh token)
- `src/iblu_keeper/tools/{chat,gmail,calendar,context}.py` — tool logic
- `src/iblu_keeper/tools/chat.py` — **swappable** Chat backend (Mock / Google)
- `dashboard/app.py` — Streamlit command center
- `scripts/connect_google.py` — one-time account authorization
- `scripts/test_chat_access.py` — Chat access probe
- `deploy/` — systemd units, Caddyfile, nginx example
- `db/schema.sql` — Phase 2 Postgres sketch
- `README.md` — full setup + deployment guide

---

## 10. Corrections from the Phase 2 build (2026-09-12 / 13)

Nine things a later session must not rediscover the hard way. Sections 1–9 above
describe the June state; these supersede it where they conflict.

**Infrastructure**

1. **Postgres is a Docker container, not a host install.** There is no host
   Postgres on the box and no passwordless sudo, so IBLU has its own container
   `iblu-db` (`postgres:16-alpine`, volume `iblu-pgdata`, `--restart
   unless-stopped`, bound to `127.0.0.1:5432` only). The unrelated `radovi-db-1`
   container is not touched. The v1 plan's `apt install postgresql` path was
   **not** used. `pg_dump` therefore runs *inside* the container — there is no
   client on the host — which is why `deploy/iblu-backup.sh` shells through
   `docker exec`.

2. **`.env` values containing `&` must be single-quoted.** The Secretary webhook
   URL has `?key=...&token=...`; unquoted, `set -a; . ./.env` splits the line and
   silently drops everything after the ampersand, leaving a URL that 401s at send
   time. `python-dotenv` parses it correctly, which is exactly what made this
   invisible. systemd's `EnvironmentFile` strips matching outer quotes, so one
   quoting style satisfies all three consumers.

3. **`/q`, `tools/` and `server.py` run inside `iblu-mcp`** — changes there need
   `sudo systemctl restart iblu-mcp`. The tick job is a separate process that
   re-reads `.env` on every run, so collector, composer and delivery changes go
   live without a restart.

**Anthropic API**

4. **Never pass `temperature` (or any sampling parameter).** They were removed on
   `claude-sonnet-5` and return HTTP 400. The v1 plan §7.3 specifies
   `temperature=0`; it cannot be followed. Determinism comes from
   `output_config={"effort": ...}` plus a strict schema.

**Collectors**

5. **Gmail `in:sent` is not the same as "I wrote it".** Google Group traffic
   (`contracts@`, `finance@`) is filed under Sent for group members. Six of the
   first seven collected messages were written by other people — one was a
   colleague's invoice reply, recorded as 355 characters of Ignas's attention.
   The collector compares the *parsed* `From` address against the account; a
   substring check is not enough (`not-ignas@blanklabel.team.evil.com`).

6. **The Secretary Chat space is excluded from `chat_sent`.** Answering a ping is
   not work. Left in, the recorder would eventually report talking to itself as
   Ignas's biggest attention sink.

**Pings**

7. **Migration 002's unique index is scoped to `source='chat_reply'` and must
   stay narrow.** Free-text replies were being recorded once per tick, because
   `read_thread_replies` used `ON CONFLICT DO NOTHING` with no constraint to
   conflict on and watermarks deliberately rewind 5 minutes. A unique index
   across all sources would break corrections: taps intentionally write several
   rows per `source_ref` to form the supersede chain (plan D9).

8. **`deliver.send()` preflights the `/q` route and refuses to send on a 404.**
   The tick and the server are separate processes, so the timer can be live while
   the server runs a build without the tap route — the card sends, the buttons
   404, and nothing says so until Ignas taps one on his phone. Better no card
   than a card with dead buttons. A healthy route answers 410 to a bad token.

9. **Failed pings are retryable.** Plan §7.4 requires retry on the next tick with
   the same row, but `_already_handled` originally treated any non-pending status
   as done, so one webhook outage would have cost the whole day's ping.

**Question design**

10. **There is a fourth question type, `work_type`,** beyond the plan's §7.2 set.
    All three original types asked about *venture*; nothing asked what kind of
    work it was. Venture is recoverable after the fact from an email domain —
    `work_type` never is, so an unasked classification is lost permanently and
    "where does my sales time go?" becomes unanswerable. It is captured by tap,
    not inferred; an option carrying `verdict='classify'` without a `work_type`
    code fails validation. Two wording rules are enforced by schema validation
    rather than prompt alone, so a regressing model falls through to the
    deterministic templates: internal qids (`sink`) must not appear in the text a
    human reads, and unnamed references ("a gmail thread") are rejected.

**Testing**

11. **`tests/conftest.py` pins `DRY_RUN=true` for the whole suite.** `config.py`
    calls `load_dotenv()` at import and the live `.env` has `DRY_RUN=false`, so
    isolation depended on which module imported `iblu_keeper` first — adding a
    test file broke it and a test wrote a real row into the live database.
    `Settings` is a frozen dataclass: substitute the module-level `settings`
    object, never patch its attributes.

### 12. Tool surface: one tool per domain × side-effect class

Restated 2026-09-13 evening by Ignas, superseding the earlier "prefer a
parameter, a tool costs a click" framing. The rule is now:

> **One MCP tool per domain × side-effect class.** Reads for a domain live in
> one tool; sends and writes for that domain live in another. Never a god tool.
> A new tool costs one Allow click, once — and that click never shapes
> architecture. New capabilities over existing data go in as parameters or
> views of the read tool for that domain.

The click is real but it is a one-time cost, and paying it is the right trade
when the alternative is a read tool that can also send, or a single `do()` with
a twenty-value `action` enum. What the click must never do is push a *write*
into a read tool to avoid a prompt.

The mechanics behind the click, verified 2026-09-13, still hold and are worth
keeping straight:

1. **claude.ai does not derive Allow/Ask from MCP annotations.** Five tools with
   byte-identical annotations showed different states in the connector UI, split
   purely by when each was first registered: tools present when the connector
   was last configured were Allow, tools that appeared afterwards defaulted to
   Ask. This is by design — the MCP spec says clients "MUST consider tool
   annotations to be untrusted unless they come from trusted servers", and
   Anthropic's permission docs state that MCP toolsets "default to always_ask …
   so that new tools added to an MCP server do not execute without approval".
   There is no server-side override: no annotation, no `_meta`, no capability.
2. **Annotations still matter — they drive the *grouping*.** The tools with
   `readOnlyHint: true` are exactly the "Read-only tools" group, which is what
   makes the group-level "always allow" control usable in one action instead of
   tool by tool. That grouping is the reason the domain × side-effect split
   above is the right shape: it keeps every read in the group Ignas can allow
   once. `tests/test_tool_permissions.py` keeps the annotations honest; it
   cannot enforce client behaviour and says so.
3. **Changing an existing tool's definition appears to reset it to Ask, too.**
   Observed 2026-09-17: after a restart, Ignas's "needs approval" list held
   the three genuinely new tools *and* seven old ones — `gdoc_read`,
   `get_context`, `gmail_list_attachments`, `gmail_read_attachment`,
   `gmail_mark_unread`, `chat_mark_read`, `server_health`. Every one of those
   had a changed schema or docstring since it was last approved (the
   `account` parameter, `structure`, the priorities in `get_context`). Treat a
   parameter change as costing the same click as a new tool, and say so.
4. **When a tool ships or changes, say so in the handover**, with the words "you will
   need to set this to Always allow in Settings > Connectors", rather than
   claiming a restart or reconnect will apply it. It will not.
5. **Three tools ask**, and only these three, because each puts a message in
   front of another human and cannot be taken back: `gmail_send_email`,
   `chat_send_message`, `gmail_reply`. A threaded reply lands in someone's inbox
   exactly as a new mail does — the thread makes it more likely to be read, not
   less.

### 13. Never delete a `calendar_seen` row for an event that still exists

Found 2026-09-13. Cleaning up after a calendar acceptance test, the test event
was deleted from Google AND its `calendar_seen` baseline row was deleted. The
next tick fetched the calendar with `showDeleted=True`, found an event it had no
baseline for, saw its `created` timestamp was within 24 h, and emitted a fresh
`created` signal — re-creating exactly the row the cleanup had removed.

`calendar_seen` is the memory of what has already been reported. Deleting a row
does not erase history; it makes the collector forget it ever saw the event, so
the event gets reported again. To remove a test event: delete it in Google,
let one tick run so the collector records the cancellation, then delete the
`signals` rows only — and leave the baseline alone.

### 14. "Not written by me" has two different causes — do not conflate them

A mailbox sends under aliases, and a Google Group alias appears in that same
send-as list. Both produce a From address that is not the primary one, and they
need opposite treatment:

- **Alias send — keep.** The Choco mailbox invoices as `ap@chocoagency.com`;
  BLT sends as `finance@blanklabel.team`. Ignas wrote these. Checking only the
  primary address discarded all of them.
- **Group delivery — drop.** Mail delivered through a Google Group to a member
  is filed in that member's Sent with the group in From. Someone else wrote it.

The discriminator is Google's own rewrite of the From display name:
`'Original Author' via GroupName`. Only a Group does that.

Do NOT key this on `list-unsubscribe` / `precedence: list`, even though group
mail carries them: forwarding a newsletter preserves the original's list
headers, so that rule discards genuine forwards. One was found in the Choco
mailbox the moment aliases were switched on.

Measured over 90 days: BLT keeps 14 and drops 26, Choco keeps 14 and drops 26,
Deadlift keeps all 40 (single address, no groups).

### 15. One mirror calendar, on BLT, covering every venture

Decided 2026-09-13 by Ignas. The Secretary calendar that mirrors `blocks` is a
single calendar on blanklabel.team covering all ventures — not one per
Workspace. The analyst writes Deadlift- and Choco-detected work into it.

One place to look, and cross-venture questions ("did Deadlift eat my BLT week?")
are answered by reading one calendar rather than joining three.

Two consequences:

- IBLU needs multi-account calendar **reads** — each Workspace's meetings are
  evidence of where attention went — but **not** multi-account calendar writes.
  The `calendar` tool stays primary-only until something actually needs
  otherwise.
- The mirror must be a **separate calendar, never the BLT primary**. It will
  contain Choco and Deadlift work, and a shared primary would expose one
  client's activity to another's colleagues. `SECRETARY_CALENDAR_ID` names it.

### 16. `blocks` — the reconstructed day, and the three rules it encodes

Built 2026-09-13. `python -m iblu_keeper.jobs.analyst` clusters a day's signals
into blocks and mirrors them onto `SECRETARY_CALENDAR_ID`. Timer: weekdays
17:00 and 20:15 Europe/Zagreb (the later run supersedes the earlier one, so the
evening's signals are not lost).

Three things in there are deliberate and must survive any rewrite:

**Silence produces no block.** An unobserved hour is unknown, not idle. The
only time IBLU emits a block with no evidence is where the *calendar* claimed
the time and nothing happened — that block is `ambiguous`, and it is named
after the event it failed to account for ("? Womanizer alignment"), because
"unattributed" says nothing a human can act on.

**An intent's venture comes from the event, never from whose calendar it is.**
`venture_hints.infer` falls back to "whose mailbox was this", so calling it
with the account would give every event on Ignas's calendar `venture='blt'` —
making a flight, a dentist appointment and a client call all claim BLT's time,
and making `displaced` fire at random. `load_intents` passes `account=""` on
purpose. The consequence is the right one: an intent with no venture of its own
can never cause displacement. A flight is not a claim on his attention; a
client meeting is.

**Evidence belongs to the slice it happened in.** A cluster cut at an intent
boundary must split its signals, not hand the whole cluster's signals to each
half — the first version did, and a 15-minute block claimed the 32 messages of
the three hours around it. `build()` selects by timestamp; the reasoning line
is written *after* merging so its minutes are the surviving block's own.

Rebuilding a day never deletes: old blocks get `superseded_by`, and `_clear()`
removes only mirror events whose id IBLU itself recorded in
`blocks.calendar_event_id` — so a human's own entry on that calendar, or a row
whose event was already deleted by hand, can never turn into a wrong deletion.

### 17. Slack is collected with a USER token, not a bot token

Slack exposes `search.messages` only to a user token (`xoxp-`) — a bot token
cannot search at all, and no app install substitutes for it. So IBLU
authenticates as Ignas in each workspace. One scope: `search:read`.

`after:` is date-granular, so the query searches from the day *before* the
watermark and filters precisely in Python; `UNIQUE(source, source_ref)` makes
the overlap free. The search result already carries the channel's id, name and
type, so no `conversations.info` call per message — and therefore no
`channels:read`/`users:read` scope.

Venture attribution is inverted relative to the other collectors: a keyword hit
is `inferred`, but the **workspace itself** is `fact` (`SLACK_VENTURE_<ALIAS>`).
Deadlift's Slack *is* Deadlift; that is stronger evidence than a word in a
message.

### 18. The judge relabels; it never reshapes

Built 2026-09-13 (`analyst/judge.py`). The reconstruction is split in two on
purpose: `blocks.build()` decides *where* the day's boundaries are, and an LLM
decides *what each stretch was*. Boundaries are arithmetic over timestamps and
must be reproducible; "Re: Noshinku 3PL training is BLT client work, not Choco
delivery" is a judgement no rule table will ever make well. "Scripts fetch; the
LLM judges" is this line, drawn concretely.

Four things the judge may not do, each enforced *after* the call rather than
asked for politely in the prompt:

- **Move a boundary.** Start and end come back unchanged or the whole response
  is rejected. A model that can reshape the timeline can invent an hour of work.
- **Upgrade confidence.** Only a tap makes a block a `fact`.
- **Invent a code.** Every venture, work type and project it returns must
  already exist. (Projects are the exception while the registry is empty —
  before there is a registry there is nothing to contradict.)
- **Fill in an untracked stretch.** An untracked block has no evidence at all;
  guessing what an unobserved hour was would make every other number in IBLU
  unbelievable. This one is checked first, before any other field is applied.

The duration stays IBLU's: the judge supplies only the "why", and the `N min ·`
prefix is prepended afterwards. Letting it rewrite the whole reasoning line lost
the minutes, which is the one number a glance at the card actually needs.

Any violation, timeout or malformed response is a silent no-op — the computed
day stands and `llm=false` is recorded, so a later reader can tell which days
were judged and which were merely counted.

### 19. Gap warnings advise; they never block

Built 2026-09-13 (`store/gap_check.py`). When a `decision` or `preference` is
written in Gap language — a superlative, a comparison to another company, a
race, an obligation, a distance from an ideal — `context_log` returns a
`gap_warning` alongside the id, suggesting a backward-measurable rewrite.

**The entry is always written first.** A warning that could block would make
IBLU a grader, and IBLU measures; it does not grade. Ignas's goals are his to
phrase; the tool only says once what that phrasing will cost him when the year
is up and there is nothing to measure backward to.

The stricter "names no observable end state" check applies only to entries
tagged `priority`. An ordinary decision is allowed to be a sentence about a
choice.

Note there are two language checkers and they have different jobs: this one
guards what *Ignas writes into IBLU*; `jobs/review_language.py` guards what
*IBLU writes back to him*. Keep them separate — the first advises, the second
rejects and falls back to a deterministic template.

### 20. Sessions 5–8 vs. the brief: what the repo already had

The Sessions 5–8 brief (`docs/plans/2026-09-13-sessions5-8.md`) was written
against `d1e8958`, eight commits behind `main` at the time it was executed. Rule
1 of that brief says the repo wins. Where it won, for anyone reading the brief
later and wondering why the code does not match:

| The brief says | The repo had | Resolution |
|---|---|---|
| stages/projects = migration 004 | 004 is multi-account calendar | stages/projects became **007** |
| build `blocks` as migration 005 | 005 built, 006 added `intent_title` | extended, not rebuilt |
| `blocks.start_at` / `end_at` / `created_by` | `starts_at` / `ends_at` / `source` | repo names kept |
| `IBLU_ACCOUNTS='blanklabel:…'` | `GOOGLE_ACCOUNTS='blt,deadlift,choco'` + per-alias `GOOGLE_ACCOUNT_<ALIAS>_*` | repo names kept; primary alias is `blt`, not `blanklabel` |
| Session 6 = build multi-account | all three Workspaces already authorized and collecting | only the read tools' `account` parameter and per-account health remained |
| create the Secretary calendar | created and wired (`129b3fa`) | nothing to do |
| weekly review on Sunday | Sunday 18:00 | moved to **Friday 18:00** per the brief; window Mon 00:00 → Fri 18:00 |

One place the brief won over the repo, deliberately: **untracked blocks.** The
repo emitted no block at all for an unobserved stretch, on the reasoning that
inventing one invents a fact. The brief wants a `venture=NULL`, `ambiguous`
block for any unaccounted stretch of at least 30 minutes inside 07:00–20:00 —
and it is right, because the evening ping's `gap` question needs something to
supersede when Ignas says what the hour was. Both readings honour "silence is
never presence"; only the brief's gives him a way to answer.

### 21. IBLU keeps a log of what it caught itself getting wrong

Built 2026-09-13, after Ignas asked "do we have some log of observations?" The
answer was no, and the gap was bigger than it looked: roughly thirty places
noticed something real — an LLM response rejected, a collector erroring for one
account, a review failing its own language check — and wrote a `logger.warning`
that rotated out of the journal. Nobody could answer "what has IBLU been quietly
catching?", which is the first question any later session has.

`observations` (migration 008) is that answer, and `store/observations.py` is
the only way in. Four things about it are deliberate:

**Recording must never break the thing being observed.** `record_safe`
swallows every exception including the database being down. A watchdog that can
take down what it watches is worse than no watchdog.

**A rule and a model are different witnesses.** `detected_by='rule'` means an
invariant failed — a fact. `detected_by='llm'` means the sense-check pass
thought something looked wrong — a lead. Nothing downstream may merge them, and
the generated document says so at the top, because a later reader will act on
these.

**Deduplicated on a caller-supplied fingerprint**, never on the message text.
An exception string usually carries a timestamp or an id, so fingerprinting on
it opens a fresh row every run. For LLM findings the fingerprint is
`(kind, date)` only — the same problem described in slightly different words is
the same problem. This is also why `run_llm` forces `kind` into a closed list:
the first version let the model invent slugs and got `venture_misattribution`
and `misattributed_venture` as two separate findings of the same thing.

**Resolving is a state change**, never a delete, with a required note saying
what was done.

`analyst/sensecheck.py` runs both passes at the end of every analyst run.
`docs/OBSERVATIONS.md` is generated from the table (untracked — the database is
the source of truth) for a session that would rather read a file than query.

The check model is separate from the composer model: `IBLU_CHECK_MODEL`
defaults to `claude-opus-5` while `IBLU_LLM_MODEL` stays on Sonnet. The composer
runs every tick and writes four short questions — frequent, cheap, and wrong in
a way Ignas sees immediately. The judge and the sense-check run twice a day and
decide what the record *says* he did; a mistake there is silent and becomes the
history everything later is measured against.

**It earned its place on the first run.** It found a signal built from an
acceptance test — a mail to `a@b.com` titled "subj" — being counted as fifteen
minutes of Saturday admin, and it found that `analyst_blocks` had owned a
`collector_state` row since migration 005 and never written to it, so "has the
analyst run?" had no answer. Both are fixed; see migration 009 for why the test
signal was excluded rather than deleted.

### 22. What the 2026-09-13 code review found

Two reviewers over the analyst/review layer and the pings/data-integrity layer.
Eleven findings, all real, all fixed the same evening. Four are worth carrying
forward as rules rather than as fixes.

**One collector's database error used to roll back the whole tick.** Every
collector ran inside one shared transaction. `run_all` caught each exception and
carried on — which works for a Python error, but a Postgres error (a bad venture
code violating the foreign key, say) poisons the transaction: every later
statement raises `InFailedSqlTransaction`, *including* the `set_state` that
tries to record the failure, and the final `commit()` silently rolls back every
signal the earlier collectors had already inserted, while the tick's log line
still reports them as collected. "A failing collector never stops the others"
was true only for Python-level errors. Each collector now runs in its own
`SAVEPOINT` (`with conn.transaction():`), and so does each day of a multi-day
analyst backfill.

> **Rule: any loop that must survive one iteration failing needs a savepoint,
> not just a `try`.** A shared connection makes `except` a lie at the database
> level.

**The gains validator was defeated by its own truncation.** Labels are cut to
40 characters by a Pydantic *field* validator, which runs before the *model*
validator that checks whether the text is a plan. So "Signed three clients,
**will** announce the plan next month" became a 40-character prefix with the
disqualifying word chopped off, passed the gate, and would have reached his
phone as a gain. Two fixes: validate the full text before truncating, and
refuse any gains option that arrives already truncated — a sentence with its
ending removed cannot be checked, and a gain that does not fit on a button was
never a good option.

> **Rule: validate before you truncate.** Anywhere else this pattern appears,
> assume the same bug.

**The webhook key could reach the log and the database.** `requests` embeds the
failing request in a connection error, and `SECRETARY_WEBHOOK_URL` carries its
key in the query string. That message was logged *and* persisted into
`pings.meta`, so one DNS hiccup put the secret in two durable places. The
status-code branch had always been careful; the connection-error branch was
not. `pings.deliver._scrub` now redacts absolute URLs, anything introduced as
`url: `, and the value of any obviously secret parameter — three passes,
because the first version only caught absolute URLs and urllib3 actually
reports the *path*.

> **Rule: never interpolate an exception from an HTTP client into a message
> that is stored or logged without scrubbing it.**

**`occurred_at::date` truncates in the session timezone, which is UTC.**
Compared against a Zagreb date, anything logged between midnight and 02:00
local landed on the previous day and vanished from that evening's gains. Both
occurrences now compare against an explicit local-day range.

The rest, fixed without needing a rule: `_carve_out` copied reasoning and
evidence onto both halves of a split block (reintroducing the exact bug
`build()` exists to avoid, one step later); `_supersede` left old blocks live
when a rebuild produced no rows; `reconstruct` had no lock, so the 17:00 and
20:15 runs could overlap into two live generations; a 23:58 signal produced a
block ending at 00:15 filed under the wrong `local_date`; `mirror._clear`
treated a 503 as "already gone" and orphaned the event permanently; `review()`
ignored its own `until` bound; `minutes_from_blocks` counted a block that
straddled the window edge in full; the judge's free-text `reasoning` was the one
thing IBLU writes back that skipped the language gate — and email subjects are
interpolated into that prompt; the weekly review appended its low-signal
disclaimer *after* the final gate; migration 007 was not re-runnable.

**And one finding about the tests themselves.** `tests/test_ping_cards.py`'s
`FakeConn` matched on the first words of each statement and then applied its own
hand-written supersede logic — so if the real SQL lost `AND superseded_by IS
NULL`, every one of those tests would still have passed. The tap path had never
run against a real database. `tests/test_tap_roundtrip.py` now does, inside a
transaction that rolls back.

> **Rule: a fake that reimplements the logic under test proves nothing.** When
> the behaviour *is* the SQL, test the SQL.

### 23. A calendar title is not evidence, and nobody was watching the watchman

Two fixes on 2026-09-15, both traceable to the same root: IBLU could be wrong
for days without anything noticing.

**The judge was labelling blocks it had no evidence for.** "Go pickup Emory",
"Emory hosting" and "dinner with emory" came back as 420 minutes of
`blt/client`. Every one of those blocks had zero signals: `build()` never
assigns a work type or project to a calendar-derived block, so the labels came
from the model reading the title. The untracked guard missed it because a block
*with* an intent is not untracked — the intent is exactly what made it look
attributable.

The judge is now graded per block by what is behind it:

| grade | behind it | it may set |
|---|---|---|
| `none` | a calendar title only | the reasoning line, nothing else |
| `silent` | signals with no readable text | venture only |
| `full` | at least one signal with a subject or body | everything |

The grade is shown in the prompt *and* enforced after the response, because a
rule asked for politely is not a rule. A sense-check invariant checks it is
still working — scoped to calendar-derived blocks, since a cluster cut at an
intent boundary can legitimately leave a slice with no signals of its own while
inheriting the surrounding stretch's attribution. That is a continuation, not an
invention.

> **Rule: a title says what was meant to happen. Only a signal says what did.**

**And the watchdog.** `jobs/watchdog.py` checks the machine — units, disk, tick
freshness, backups, per-account token refresh, analyst freshness — and posts
open errors to the Secretary space. It exists because Deadlift and Choco were
dead for 135 consecutive ticks while logging the error correctly every time.

Four things about it are deliberate:

- **Checks become observations; alerts are a view of the log.** One pipeline —
  check, record, announce — not a second alarm system with its own memory.
- **Errors only.** A warning is something to read on Sunday. An error means
  IBLU is not recording.
- **Announce once, then only after six hours, and never between 21:00 and
  08:00.** An alert that repeats every half hour is muted within a day, which
  is the same as no alert at all, only louder. An error found at 03:00 is
  queued, not lost.
- **A failed send does not stamp `alerted_at`.** The next run must try again;
  a silent alerter is the exact thing being guarded against.

The tick is Mon–Fri 07:00–19:50, so `check_tick_freshness` only complains
inside that window. A quiet Sunday is the timer working.

### 24. Where a day's plan comes from, and when silence counts as family time

Built 2026-09-17, after Ignas looked at the Secretary calendar and judged about
half of it wrong or unaccounted. Measured on 2026-09-16: 210–270 unaccounted
minutes a day, and nearly all evidence was BLT chat and BLT mail.

**Intents now come from every calendar that describes his plan.** The three
workspace primaries, plus `INTENT_CALENDARS` (format
`venture:calendar_id[|account]`, comma-separated — `|` because calendar ids
contain `@`). Both configured calendars are `family`, never `personal`:
`personal` is the venture "Own tooling & infra", which is work. That mix-up has
now been caught twice.

The Deadlift and Choco primaries default to their own venture — they are work
calendars. **The BLT primary gets no account default**, because it holds
flights and school runs; an event there has a venture only if its title,
attendees or the classifier say so. The same meeting on two calendars counts
once (same `iCalUID`, or same title and times; primaries win).

**An Opus classifier labels events nothing else could** (`analyst/intents.py`):
venture, whether it is work, and — for the family calendars — whether it is
Ignas's own commitment. Results are cached in `intent_labels`, keyed on
calendar + event + title, so a rebuild cannot flip a label.

**A shared family calendar is mostly other people's plans.** "Greta nicoj" is
his wife's; "Futbolas" is his son's football; "Ignas LT" is a note of where he
is. None of those is an activity he committed to, and treating them as intents
would mark his work `displaced` whenever his wife had an appointment. So every
`INTENT_CALENDARS` event is *context* — no block, no displacement, no minutes —
unless the classifier says, at high confidence, that it is an activity he takes
part in. Whereabouts markers stay context even when they name him. Any event
longer than 12 hours is context on every calendar.

**The one place IBLU turns silence into presence** — Ignas's rule, and the
mission now says so: a family commitment, on a day the recorder was watching,
with little or no work during it, is inferred to have happened. The quiet parts
of the span become `present / family / inferred`, reasoning always saying
"assumed". Four guard-rails, each of which leaves the remainder `ambiguous`:

- work covering 60% or more of the span (then it probably did not happen) —
  counting every non-family slice with evidence, not only `displaced` ones,
  because work with no clear venture is never marked displaced;
- a remainder under 20 minutes (a gap between two bursts of chat);
- no work signal anywhere else that day (a quiet afternoon and a dead
  collector look identical);
- anything after the newest collected signal (the evening may not be in yet —
  which is also why the analyst now rebuilds yesterday as well as today).

Work meetings are untouched: silence during one stays `ambiguous`.

**Labels need agreement, not a plurality.** A project or work type needs 60%
of the slice's opinions and those opinions must cover half the slice; venture
needs a real majority. A 135-minute stretch of invoices, company setup and one
client thread had been tagged `email-writer` because that was the busiest chat
space. A zero-signal slice inside a meeting is `ambiguous`, not an inherited
`present`. And the judge may not quote a calendar title that is neither its own
block's intent nor in its own evidence.

**Git commits are evidence** (`collectors/git_commits.py`, migration 011):
local checkouts and GitHub, author-matched against `GIT_AUTHOR_EMAILS` — which
must include `ignas.ignas@gmail.com`, an address that is not one of his Google
accounts. Venture comes from the repo (`REPO_VENTURES`), confidence fact.
Commits AUTHORED by an agent (`noreply@anthropic.com`) are skipped — a cloud
session committing at 03:00 is output, not attention — while commits he made
with a Claude co-author are kept and flagged. A commit marks the END of a
stretch, so coding time is still under-counted; that is known.

**And a migration lesson, the second of its kind.** `db migrate` applied every
pending file, so applying a finished 011 also applied a 012 another worker was
still writing. `migrate --only <version>` now exists and `migrate` warns when
more than one is pending.

### 25. The ping asked about other people's mail, in the wrong timezone

Found 2026-09-25 by Ignas: the midday ping asked "Opera/DixiVobis contract
thread (PandaDoc, Sofie, 13:10–13:41) … Was that yours to do?" It was not his.
Two independent bugs in one question.

**Inbound mail counted as his attention.** `pings.runner._window_signals`
selected every signal in the window with no `actor = 'me'` filter. Twelve
PandaDoc notifications to the `contracts@blanklabel.team` group — all recorded
correctly as `actor='other'` by the collector, which did its job — became the
biggest "thread" of his window. The review has separated demand from attention
since it was written (`WHERE actor = 'me'`, and a separate `inbound_demand`);
the composer never did. Roughly 50 of 794 signals a week were other people's,
and they were competing to be the day's headline.

> **Rule: anything that claims to describe HIS attention filters
> `actor = 'me'`.** The collectors label it correctly; every consumer must
> honour the label.

**Times were rendered in UTC.** `signal_lines` formatted `occurred_at`
straight from Postgres, so the model was told 13:10 for a message that arrived
at 15:10 in Zagreb — and wrote that time into the question. `_local()` already
existed and was used elsewhere.

Three of his tapped answers rest on questions built this way. Today's was
superseded by a `correction` entry rather than deleted; the two from 09-15 were
left for him to judge, since "was chasing that signature yours to do?" may
still be a question he meant to answer.

**And a test that aged out.** Every test in `tests/test_git_commits.py` failed
on 2026-09-25 without anyone touching the code: the fixtures used hard-coded
mid-September dates and the collector only looks back seven days. Fixture
timestamps are now relative to `now`.

> **Rule: a fixture that carries a date is a fixture with an expiry.** Anchor
> it to `now` unless the test is specifically about a fixed point in time.

### 26. Two detectors that are not unit tests, and the day card

Built 2026-09-27 after Ignas said the daily experience was poor and asked how
the accuracy could be improved. The honest starting point is in
`docs/reports/2026-09-27-accuracy-review.md`: across 26 commits he found six
classes of wrong output, the sense-check four, a commissioned review eleven —
and the suite, 236 tests grown to 746 and green throughout, found none.

**Scenarios** (`src/iblu_keeper/testing/scenarios.py`, data in
`scenario_data.py`, run by `tests/test_scenarios.py` or
`python -m iblu_keeper.testing.scenarios`). A whole day written as data —
signals at local times, calendar intents — run through the REAL
`cluster_signals`/`build`/`compose`, asserting on the blocks and questions that
come out. **Every scenario is a defect that actually reached him.** Adding one
is three lines; the rule is that a bug he reports becomes a scenario before it
is fixed.

**The audit** (`python -m iblu_keeper.jobs.audit [--days N] [--json]
[--no-record] [--section ...]`). The same question asked of real data:
structural invariants over stored blocks, a question audit over the stored ping
snapshots (evidence that is actually his, times that are actually local, no
internal codes), and the shadow-calendar accuracy figure. Findings become
`observations`, so the watchdog raises them. It refuses to print an accuracy
percentage with an empty denominator — "not enough confirmed spans yet (0)" is
the correct output and was the honest one on the day it shipped.

What the first run said, and it is worth keeping: **every ping between 14 and
25 September carried UTC times**, because `signal_lines` formatted
`occurred_at` straight from Postgres. One bug, every question for eleven days,
and only the audit made the scale of it visible.

**The day card** (`jobs/daycard.py`, migration 014, Mon–Fri 20:30). The day as
lettered lines with two buttons. "All correct" writes a `source='human'`,
`confidence='fact'` block for every line — the first mechanism in this system
that can make a day confirmed, and therefore the first that lets the audit
measure accuracy at all. Replies are parsed into corrections ("C was Deadlift ·
Machina", "I skipped Futbolas", "13:00-14:00 was Blank Label").

Two rendering rules learned immediately from a real day: **merge across short
gaps** (a real Friday rendered as ten lines of "Blank Label" separated by
15-minute holes, which are an artefact of how evidence lands and not something
he can act on), and **the example reply must suggest changing something that is
wrong** — the first version generated `"B was Blank Label"` for a line already
labelled Blank Label.

> **Rule: when he reports something wrong, it becomes a scenario or an audit
> invariant first.** The unit tests were never going to find these.

### 27. The mirror calendar is a record of the past, and it is silent

Both reported by Ignas on 2026-09-30, and both were the mirror behaving as a
calendar rather than as a record.

**It described the future.** At 17:00 he saw an event on the Secretary calendar
ending at 18:00. The 17:00 analyst run filled the remainder of the workday with
"unaccounted" and turned the evening's calendar entries into ambiguous blocks —
a prediction dressed as a record. `reconstruct` now clamps everything to `now`:
the workday window ends at `min(workday_end, now)` and every row is clipped to
`min(day_end, now)`. A past day is unaffected.

> **Rule: the reconstruction only ever describes time that has already
> happened.** If a block ends in the future, something is predicting.

**It rang his phone.** Every mirror event is written with
`reminders={"useDefault": False, "overrides": []}`, so no event alarm can fire
— that was never the cause. The cause was churn: each run DELETED every event
for the day and recreated it, roughly thirty events twice a day, and Google
notifies on created, changed and cancelled events for a calendar you own.
`mirror_day` is now a diff — it matches existing events by span, patches only
what a human would see differently, inserts what is new and deletes only what
the day no longer claims. Verified on a real day: the second run of an
unchanged day reported `unchanged=21, written=0, updated=0, removed=0`.

The per-calendar notification switches (New/Changed/Cancelled events) live in
Google Calendar's settings for that calendar and cannot be set with the
`calendar.events` scope IBLU holds — turning them off is a one-time UI action.
With the diff in place they should have nothing to fire on anyway.

---

## 28. The observation log addresses itself to a Claude Code session (2026-09-30)

> "I want that these error messages and alerts would go into a log and that log
> would be woken up once any Claude Code session starts working on IBLU. And
> then Claude Code would read the errors and propose changes how to fix them
> for good."

**First, a correction to §27.** That section says the mirror calendar rang his
phone because of churn — thirty events deleted and recreated twice a day, and
Google notifying on each. That diagnosis was wrong, and the evidence refutes
it: all five per-calendar notification switches were already **None**, all 281
mirror events between 1 Sep and 30 Sep carried
`reminders={"useDefault": False, "overrides": []}`, there were **zero**
calendar-notification emails in 21 days, and **zero** mirror-style events had
leaked onto his primary calendar. The incremental diff is still worth having —
it removed ~120 pointless API writes a day — but it fixed a different problem.

The alerts were `jobs/watchdog.py` posting into the Secretary Chat space. And
every one he complained about was an **LLM lead**, not a machine fault:

| what he saw | `detected_by` | could he act on it? |
|---|---|---|
| a 780-minute block | `llm` | no — a code change |
| blocks labelled `email-writer` | `llm` | no — a code change |
| 04:45 "rests on automated Machina alerts" | `llm` | no — a code change |
| tick 644 minutes stale (17 Sep) | `rule` | yes |
| `gmail_sent:deadlift` failed (17 Sep) | `rule` | yes |

`alertable()` selected on severity alone, and the sense-check's LLM pass picks
its own severity — so a suspicion could call itself an error and reach his
phone at 04:45 with something only a developer could fix. The genuine machine
faults had all stopped on 17 Sep.

> **Rule: a rule finding is a fact and some facts are his; an LLM finding is a
> lead and every lead is a coding task.** Chat carries what only he can fix —
> a dead unit, an expired token, a full disk. Everything else goes to the next
> Claude Code session. Never widen the Chat alert to leads.

**The mechanism.** `jobs/session_brief.py` formats the open findings; the
`SessionStart` hook in `.claude/settings.json` runs it and injects the output
before the session's first prompt; `CLAUDE.md` says what to do with it
(reproduce before believing, failing scenario before fix, close with what was
done, say so when you did not check). `.claude/settings.json` is now tracked —
a hook that lives on one checkout silently stops working in a worktree.

The brief is silent about everything: no `.env`, no database, a pending
migration, its own formatting bug. Each prints nothing and exits 0. **A
session-start hook that can refuse to let you start working is worse than no
hook.** It caps at six facts and six leads and stays under 5k characters,
because every one of them is spent from the session's context before the first
prompt is read.

**What the first brief found, in its own first output.** All three open "facts"
were false: a 13-day-old credit-balance rejection, a 6-day-old vague-question
rejection, and a 20-second burst of "ANTHROPIC_API_KEY is not set" from a
manual run with no environment loaded. Nothing retires a rule finding that
describes a *moment* — `retire_cleared` knows only the watchdog's own kinds and
`age_out_llm_leads` only touches leads. `age_out_transient_facts` closes them
after three days, and claims more than a lead's ageing-out does, honestly:
every recurrence would have bumped the row, so a stale timestamp is evidence it
stopped.

**Two real defects, worked as the first examples of the loop.**

`_thread_context` referenced `my_addresses`, a local of `collect`, and so raised
`NameError` on every thread holding a message older than mine — which is every
reply. Live on the box; it fired three times on 30 Sep alone. The caller
swallowed it and returned `(None, "me", 1)`, so the signal was still written and
the timeline still looked complete. What was silently always empty was
`ask_snippet` and `initiator` — the two columns that make "unplanned, someone
else's agenda" answerable. The only record was a `logger.warning`, which is how
it survived for days.

> **Rule: a `logger.warning` that reports a defect is itself a defect.** It is
> addressed to nobody and rotates out of the journal. Record an observation.

`machina@deadlift.io` is a verified send-as alias on the admin@deadlift.io
mailbox, so the Machina monitoring job's output lands in `in:sent` and the
alias list — added so Choco's `ap@chocoagency.com` invoices count as his work —
admits it as his. The mail carries no `Auto-Submitted`, `Precedence` or `List-*`
header, so no header rule can catch it. Two mechanisms instead:
`config.automated_senders` names the identity, and
`collectors/automated.mark_fan_out` excludes any burst of 3+ identical-subject
messages from one mailbox inside two minutes — the one thing a human cannot do,
and the five arrived across three seconds. Nine signals marked over thirty days
of real data, no false positives. The window is deliberately two minutes and not
five: five would also have swallowed a genuine morning of forwarding one
contract to three people, under-reporting his work in order to fix
over-reporting it.

And the sense-check was reading signals the analyst had deliberately ignored, so
it re-raised the same lead on every rebuild — a finding that could never be
closed, because fixing the cause did not change what the model was shown.

> **Rule: the sense-check judges the day that was BUILT.** Exclusions go in as
> a count with "object if wrong", because the model is the oversight on a
> judgement the scripts made and cannot object to what it is never told.

---

## 29. A password change, and the subsystem that was never watched (2026-10-01)

**`ignas@blanklabel.team` went offline at 08:30 because he changed his Google
password that morning.** Google revokes a refresh token when the account
password changes. The error — `invalid_grant: Token has been expired or
revoked` — took an afternoon to interpret, and IBLU's own message actively
misled: "if the OAuth client secret was rotated, update it in .env" describes a
different failure. `google_auth.reauth_hint` now answers by failure shape, and
the watchdog alert carries that text to his phone.

> **Ordering rule: test `invalid_rapt` BEFORE `invalid_grant`.** Google reports
> session-control reauth as `invalid_grant: reauth related error
> (invalid_rapt)` — the string contains `invalid_grant`, so the obvious order
> blames a password change for a Workspace policy.

Re-authorising needs a browser sign-in, which is the one part Claude cannot do,
and it broke while he was away from his Mac. `connect_google.py --manual` now
works from a phone: it lets Google's redirect to `http://localhost:8765/` fail,
because the authorisation code is a string in the URL rather than something the
loopback server computes. The browser shows "cannot connect" and the code is
still in the address bar. PKCE survives because one process both builds the URL
and exchanges the code.

**Then I nearly broke something while cleaning up.** I proposed dropping the
`pubsub` scope from the primary account as unused. Three checks agreed it was
dormant and all three were wrong in the same way — I looked for a process, and
it is a thread:

| check | said | why it was wrong |
|---|---|---|
| `systemctl is-active iblu-readstate.service` | inactive | no such unit; it is a thread inside `iblu-mcp.service` |
| `pgrep -af readstate_worker` | nothing | a thread has no process name |
| `collector_state` rows | 0 | it keeps none; its state is an in-memory cache |

The journal settled it: three `readstate event:` lines in the three minutes it
took to look. The worker feeds `chat.py::_get_last_read_time`, and across 277
spaces a cache miss costs one Chat API call each.

> **Rule: before removing a capability, find the evidence it is unused in the
> journal of the process that would use it.** A missing unit, a missing process
> and a missing database row are all consistent with a thread working perfectly.

So the Cloud-session-control risk is a real cost buying a real benefit, on the
one account that can afford it: BLT's Workspace does not enforce that policy,
which is why BLT ran three months on one sign-in while Deadlift and Choco
failed every refresh. `test_the_primary_keeps_pubsub_and_the_others_do_not`
fails if a future cleanup takes either half of that away.

**And the gap it exposed is now closed.** The worker had no unit, so nothing
watched it, and its failure mode is silent: `chat_list_unread` keeps working and
merely gets slow. `watchdog.check_readstate` asks the MCP server's own health
endpoint — over `settings.mcp_host`, which on this box is a docker bridge
address and not 127.0.0.1, and deliberately not via the public URL, where a
reverse-proxy outage would be reported as a worker fault.

Severity is split three ways on purpose: a dead thread is an `error` because
only a restart fixes it; an unreachable endpoint is a `warn` because
`check_units` already raises the error when the server is down, and two findings
for one cause is how the watchdog cried wolf before; and silence is only
reported when a recent chat signal proves he has been in Chat at all, because
readstate events arrive when he READS a space and overnight silence is correct.

Also closed: the watchdog was watching five of seven units. It now watches the
day card (`error`) and the dashboard (`warn` — recording carries on without it),
and `test_every_installed_unit_is_watched` reads `deploy/` and fails until
`UNITS` is told about any new unit file. `iblu-watchdog.timer` stays absent by
design: a dead watchdog cannot report its own death.

---

## 30. The Gain is a rung, and nothing was asking (2026-10-25)

> "all of these options are low value and dont tell me much, they dont show
> progress, they are just random tasks closed. They do not show how I'm getting
> closer to my goals, they dont make it strong 'gain' feeling"

He said this about three layouts of the same data, and he was right about all
three. They were activity. The mission already defines what a Gain is —
*"an initiative reaching 'autonomous' is the largest gain"*, measured back from
the 2026-09-13 baselines — and the ladder (`stages`), the baselines and 28
`projects` all existed from day one. What did not exist, six weeks later, was a
single row in `project_stage_history`. No project had moved a rung since it was
seeded, and 0 of 28 had a `done_means`. The weekly listed tasks because tasks
were the only movement anything recorded.

Nothing recorded a rung because nothing asked. So:

> **Rule: the unit of progress is a rung toward autonomous, and only Ignas can
> confirm one.** Scripts propose; a proposal lives in the card snapshot and is
> never written to `projects`. His tap is the only path that moves a stage,
> writes `project_stage_history (changed_by='ignas')` and sets
> `stage_confidence='fact'`.

`jobs/stage_check.py` sends the question each Friday after the review: the
projects with ≥8 attributed signals that week, each with its current rung, how
long it has held it, the week's evidence, and the rung the evidence suggests —
three taps: moved up, stayed, autonomous. The card already carries the value
("Email Writer: deliver since 13 Sep, 106 signals this week, looks like →
maintain"); the tap only makes it count. The following Friday's review opens
with the rung as a Gain. His tap produces the thing he reads — the exchange the
day card never offered, and the reason ten of those went unanswered.

The weekly's Gains section is now the ladder, deterministic: rungs climbed this
week, rungs since the baseline, how many projects are autonomous, which are one
rung from it. The week's work — commits, closed threads, threads quieter than
last week — appears beneath as *evidence* for the climb, never as the headline.
Truth lost "target is 80%" (measuring 0 against 80 is Gap framing in substance)
and caps the unmoved list at three.

Also fixed on the way: the weekly review had sent nothing since 2026-09-13 —
two functions appended below `raise SystemExit(main())` and a language gate
that rejected his own quoted words (§29 territory, recorded there); `review()`
clustered git commits as threads, so a commit subject appeared as a delegation
candidate; `achievements.closed` claimed he started every thread because
`min(initiator)` sorts `'me'` before `'other'`.

What this cannot yet do, honestly: 248 of the week's 411 signals carry no
project, so the card asked about 2 projects, not the 4 it allows. That is the
tagging's limit, and the card says how much evidence it stands on rather than
padding.


---

## 31. Seventeen tools in a day, and the two rules that made it safe (2026-10-26)

> "It's crazy how many times I have to ask to add tools — please add as many
> tools as possible from google workspace"

He was right about the cadence: `gdoc_insert_table`, `gdoc_add_comment`,
`gdoc_resolve_comment`, one per request. This section is the batch that ended
it — 45 tools to 62 in one day, ~130 actions, built by five worktree agents in
parallel against the conventions in `tools/drive.py`, registered and
documented by hand. The two rules that kept it from being 130 tools:

> **Rule (§12, held): one read tool and one write tool per domain, each
> dispatching on `action`.** Every `@mcp.tool` costs a permission click
> forever. `drive_read` carries nine actions and costs one click.

> **Rule: send-to-a-human is its own side-effect class.** `forward` and
> `send_draft` put mail in front of a person; the permission test insists
> anything that does so must prompt, and making all of `gmail_manage` prompt
> would make every label change ask. So those two actions live in
> `gmail_dispatch`, which asks, and `gmail_manage` refuses them by name.
> `chat_reply` asks for the same reason. `MUST_ASK` in
> `tests/test_tool_permissions.py` is the list.

**What is reachable, and what is not, was probed before anything was built**
(§12 territory, now with numbers): Sheets, Drive, Docs, Gmail incl. filters,
Calendar events, Chat, and the Workspace directory needed no new consent.
Slides needed only an API switch — the `drive` scope already covers it.
Forms and GA4 needed both a switch and a scope.

> **Rule: widening a token's requested scopes is the direction that breaks.**
> Narrowing was verified safe on 2026-10-01. Requesting a scope the grant
> does not hold fails every refresh with "Not all requested scopes were
> granted" — an account offline with no change he made to explain it. So
> optional scopes live in `google_auth.OPTIONAL_SCOPES` behind per-account
> flags (`IBLU_FORMS`, `IBLU_ANALYTICS`: an alias list, or `true` for the
> primary), and naming an account means re-authorising it once. A non-primary
> account named in a flag gains that scope and nothing else — `pubsub`, the
> Cloud scope that broke Deadlift daily, cannot come back through a flag
> (pinned).

**Cloud APIs are not Workspace APIs.** He enabled Speech-to-Text and
Translate on the way; both need a Cloud Platform scope (the `invalid_rapt`
hazard), both are billed, and Claude does both natively. Enabled and unused is
harmless; the rule of thumb is in the conversation and here: if the API is
named after a Workspace product it belongs in IBLU, if it is a Cloud product
it does not. `analytics.googleapis.com` was the Universal Analytics API, shut
down in 2023-24; GA4 is `analyticsdata` + `analyticsadmin`, enabled per Cloud
project — BLT's is 751405989189, Deadlift's 691086881287, Choco's
211391710406, all read off the OAuth client ids.

**Never-delete, everywhere.** Drive: trash only, pinned by a test that
`files().delete` does not appear. Sheets: no tab or spreadsheet delete.
Slides: `delete_slide` with `confirm`, never a presentation. Forms:
`delete_question` with `confirm`, never a form. Gmail: trash only. Calendar:
`cancel` sets status, never `events.delete`, so the mirror keeps its
tombstone (§13).

**Honest limits recorded in the code rather than discovered later:** Chat has
no server-side text search for a user token, so `chat_read search` scans a
bounded window and says so; GA `rates` are GA's own, never computed, and an
absent metric is None not 0; `find_replace` in Sheets cannot be pre-counted;
Slides' `deleteText ALL` on an empty shape and `insertionIndex` semantics are
from the reference and not yet seen live; `drivemcp.googleapis.com` is
Google's own hosted MCP for Drive and a fair side-by-side once this is live,
but it is one account per connector and knows none of his rules.

Also found: `_file_id` in drive.py names document|spreadsheets|presentation
and not forms, so `forms_read.form_id()` exists; and the readstate worker
rebuilds its cache from empty on every restart, which the watchdog
deliberately does not flag.


## 32. social_publish: what he saw is what goes live (2026-11-07)

Built from the spec Doc "IBLU — social_publish tool (Instagram + Facebook) —
build spec for Claude Code" (7 Nov 2026), in dry-run. One tool, seven actions:
`preview`, `publish`, `schedule`, `list_scheduled`, `cancel`, `status`,
`limits`. Code: `tools/social_publish.py` (actions, rules, Drive, store),
`tools/social_render.py` (port of the export's `tools/render.py`),
`tools/social_meta.py` (Graph API), `jobs/social_worker.py` (every minute),
migration 016, `deploy/iblu-social.{service,timer}`.

> **Rule: publishing to the public is send-class.** `social_publish` is in
> `MUST_ASK`. Its preview asks too — the spec chose one tool, and a tool cannot
> ask for some actions only. `confirm=true` is refused unless literally `True`,
> and is only ever passed after Ignas has seen the preview and said yes.

> **Rule: what he saw is what goes live.** A preview stores the SHA-256 of
> each hosted JPG and of each slide's source (the `.dc.html` plus every image
> it references). `publish`, `schedule` and the worker at fire time re-hash
> both; a difference is a refusal naming the slide. The source is re-read from
> Drive rather than re-rendered, so the check does not depend on Chromium
> producing byte-identical JPEGs twice.

> **Rule: a dry run never goes live.** `SOCIAL_DRY_RUN=true` (the default)
> runs render, Drive, hosting and the database for real and records every Meta
> POST instead of sending it; GETs still run when a token exists, which proves
> the token without posting. A schedule made in dry run stays dry run at fire
> time even if the switch has since been turned off. Dry runs never write a
> work_log entry — nothing happened.

**Where it departs from the spec, and why.**
- *SQLite → Postgres.* The rest of IBLU is in Postgres, backed up nightly and
  migrated by one runner; a second database file would have neither, and the
  natural place for it, `data/`, is off-limits to sessions.
- *nginx static location → a `/media/<token>/<file>` route on the MCP app.*
  TLS on this box is terminated by `radovi-nginx-1`, a container of `~/Radovi`,
  which sessions must not touch. That proxy already forwards
  mcp.iblugames.com to the MCP server, so the route serves from
  `SOCIAL_MEDIA_ROOT` on the same domain: exact token + file name, no listing.
- *The 24-hour preview rule is checked when he confirms,* not at fire time —
  a schedule can be 30 days out and could never pass it then. The hash rules
  are checked at both.
- *Media cleanup waits for pending schedules.* "Delete 7 days after creation
  if never published" would delete the images of a post scheduled 8+ days out.
- *A process that dies mid-publish is never retried.* After 15 minutes a row
  still `publishing` is marked failed with "Meta may or may not have posted
  it"; a retry could be a duplicate on a public account.

**The Meta side, done 2026-11-07.** Token in `.env` belongs to the system
user "BLT Publisher". Ignas ticked 15 permissions and `GET /me/permissions`
returned all 15 `granted`: business_management, instagram_basic,
instagram_branded_content_brand, instagram_content_publish,
instagram_manage_comments, instagram_manage_contents,
instagram_manage_insights, instagram_manage_messages,
pages_manage_engagement, pages_manage_metadata, pages_manage_posts,
pages_read_engagement, pages_read_user_content, pages_show_list,
read_insights. social_publish uses six; the rest cover the out-of-scope
comments / DMs / insights without a new token. It sees one Page, Blank Label
Team (`META_PAGE_ID=106540705843642`), linked to @blanklabel.team
(`META_IG_USER_ID=17841455747003000`). Quota read: 0 of 100 used.

**Not verified yet.** No POST has reached Meta — only the read-only checks
above. `tools/gen23.py`
(acceptance test 1) is not in the export bundle in Drive, so post C23 could
not be generated. The renderer was checked against the designer's own JPGs
(`rendered/01-brands-1.jpg`: mean difference 2/255, fonts and layout match)
and the B22 carousel was previewed end to end.


## 33. The night the box ran out of memory, and social_read (2026-11-08)

**What happened, 7 Nov 2026 (UTC).** At 20:51:47 the proxy logged the last
completed `/mcp` request (200, zero bytes). For ten minutes nothing completed:
load average reached 80, memory pressure `full avg300` 53%, no swap. At
21:01:21 Claude gave up on a call (499); at 21:01:25 the Radovi container
`radovi-app-1` exited (exit 0, its first death that night; 46 restarts in five
months) and the box recovered within seconds. At 21:19:13 the IBLU server died
with no traffic, and systemd restarted it (`NRestarts=1`). At 21:01 that
process held 730 MB (peak 745 MB), 25 minutes after starting at ~140 MB; its
replacement held 138 MB after 2.5 hours.

**What is known and what is not.** The kernel's OOM killer has 57 kills since
boot, but this account cannot read the journal (not in `systemd-journal`), so
neither the 21:19 kill nor the call that grew the server to 730 MB could be
identified. Measured in a separate process: 30 ordinary tool calls add ~45 MB;
three full social_publish previews add ~25 MB (Chromium runs as its own
process). So social_publish did not cause it — nothing had been previewed,
published or scheduled — and the cause is **unidentified**. The box runs six
long-lived Claude CLI sessions (~1.3 GB together), Radovi's Next.js dev
server, Postgres ×3 and IBLU on 3.8 GB with no swap: any spike tips it.

> **Rule: one runaway must not take the box.** `deploy/iblu-mcp.service.d/memory.conf`
> (a drop-in, so the installed unit's paths are untouched): `MemoryHigh=800M`,
> `MemoryMax=1100M`. A repeat costs a ~3 s restart of IBLU alone.
> `server_health` and `/health` now report `memory: {rss_mb, peak_rss_mb}`.

> **Rule: the agent must be able to read the logs.** Until `ignas` is in
> `systemd-journal`, every incident like this one ends at "cause unknown".

**social_read.** Ignas asked for `recent_posts` with no approval. Ask/Allow is
per tool, so it could not live in `social_publish` (which asks). Split per
§31: `social_read` (read-only, never asks) holds `recent_posts`, `status`,
`list_scheduled`, `limits`; `social_publish` keeps `preview`, `publish`,
`schedule`, `cancel`, and each refuses the other's actions by name.
`recent_posts` is GET only (the client is built with `dry_run=True`, so a
POST could not leave even by mistake) and returns per platform: date,
caption, permalink, image_count, item_count. First live read: Instagram 15
posts, Facebook 17; the newest, a 5-image carousel posted 7 Nov 19:59 UTC,
was not posted by IBLU.

**Claude chats denied the Instagram tool exists.** The connect-time
instructions still described IBLU as "Chat, Gmail, Docs, Calendar"; with 64
tools a client loads only some definitions up front, and a model that read
the summary concluded the capability was missing. The instructions now carry
a map of every domain with its tool names and a rule to search before saying
a tool is missing; `test_the_instructions_map_names_every_tool` fails when a
tool is added without updating it, or the stated count drifts.

**Code review of §32–33 (9 findings, all fixed, tests first-failing):** the
duplicate guard is now keyed on `post_id`, not `preview_id` (a re-preview
could post the same post twice) — a deliberate tightening of the spec; a
crash on the first platform no longer strands the second in `publishing`;
the worker's claimed schedule can no longer be stranded by a setup error; a
second schedule for the same preview and platform is refused; two Drive files
with one name are refused instead of picked at random; a non-dict Meta error
body is a MetaError; the interrupted-publish observation has a fixed
fingerprint; Drive is listed once per pass, not once per slide; the confirm
check lives in one place. Drive also connects on first use now, not on every
call.


## 34. Live publishing switched on, and recent_posts in social_publish (2026-11-08)

**`SOCIAL_DRY_RUN=false`, set 2026-11-08 18:57 UTC at Ignas's explicit request.**
From here a `publish` with `confirm=true` posts for real to Instagram
@blanklabel.team and the Blank Label Team Facebook Page. Checked before the
switch: no schedules at all, two previews and two publications, both
`dry_run`. A schedule made earlier in dry run would have stayed dry run
(§32); there were none.

What reads the switch, and when:
- `iblu-social.service` (the every-minute worker) loads `.env` on each run,
  so it was live from 18:58; its first run after the change exited 0.
- `iblu-mcp` (the MCP server) reads it once at start, so `publish` from a
  Claude chat stays dry run until the server is restarted. The restart needs
  sudo, which a session on this box does not have (NoNewPrivileges): Ignas
  runs it.

Rules unchanged: Claude never passes `confirm=true` without Ignas's yes to the
exact preview; a dry run never becomes live retroactively; the duplicate
guard is keyed on post_id.

**`recent_posts` in `social_publish` as well.** Ignas asked for it there.
It is the same GET-only read as in `social_read` (§33): last 20 posts per
platform, with date, caption, permalink, image_count. The trade-off is
recorded rather than hidden: `social_publish` is in the asking class, so
from that tool the Claude app asks before running it; `social_read` keeps it
prompt-free. `social_publish` still refuses the other reads (status,
list_scheduled, limits) by name and points to `social_read`. Test:
`test_social_publish_also_answers_recent_posts_and_never_writes` asserts
GET-only with live publishing on and identical output to `social_read`.


## 35. Rules: what Ignas tells Claude becomes a row, and every session reads it (2026-11-24)

**The problem.** A rule Ignas states in one chat ("never ask me which remote")
lived in that chat. Reaching the next session meant a Google Doc, then
`~/.claude/CLAUDE.md` on each machine, then the claude.ai preference field and
each Project's instructions, all by hand. On 20 October a 115,000-character
"requirements and frustrations" document and a 25,000-character rulebook were
distilled from months of this; on 24 November he asked for a system instead:
"when I'm in some chat and type 'update my rules at iblu', this would trigger
IBLU tool that would register my frustration / instructions."

**What exists now.**
- `rules` table (migration 017): text, kind (rule / frustration / fact),
  scope (all / code / chat / project), context in his words, status. D9
  applies: `edit` inserts the new wording and retires the old row with
  `superseded_by`; `retire` keeps the row. Nothing is deleted.
- `rules_write` (add / edit / retire) and `rules_read` (list / render /
  history) in `tools/rules.py`, store in `store/rules.py`. `rules_write` is
  not in the asking class: it writes a row and reaches no person. The server
  instructions carry the trigger phrases so a chat calls it without asking.
- **Automatic reach.** Every write to the table (`add`, `edit`, `retire`,
  from the tool or the CLI) re-renders the `code` rules into
  `RULES_RENDER_PATH` (default `~/.iblu-rules.md`), and the user-level
  `~/.claude/CLAUDE.md` and `~/.claude-rc/CLAUDE.md` are one line each:
  `@/home/ignas/.iblu-rules.md`. So every Claude Code session on this box,
  in any folder, loads the current rules at start. **Why not a hook:** until
  2026-12-07 the hook lived only in this repo's `.claude/settings.json`, so
  three sessions started in `~/automations` and `~/Radovi` got no rules and
  handed Ignas placeholder commands for a secret. A project hook reaches one
  project; the import file reaches the machine.
  Each `add` is also appended to the Google Doc in `RULES_DOC_ID` under a
  "NEW RULES" heading (header written once, tracked by `doc_synced_at`).
  The mirror never fails the write; a failed append is reported in the result
  and the row stays the truth.
- **By hand, and said so.** claude.ai account preferences and Project
  instructions have no API. `rules_read(action="render", scope=...)` returns
  the block to paste, and `rules_write`'s result names those two places.
  Other machines' `~/.claude/CLAUDE.md`: same render, scope `code`.

**Rules.** His words verbatim in `text`; the why in `context`; never
paraphrase a rule into something softer. The hook prints nothing when there
is nothing or when the database is unreachable: a hook that can stop a
session is worse than none (same contract as `session_brief`). Tool count
66; README and the server map updated.

---

## 36. The digest: his chats reach memory overnight, and only his quoted words become fact (2026-12-28)

**What he asked for.** Iblu should know what he is working through in Claude
chats without him re-telling it, and act on it (first use: the personal feed).
Iblu cannot read a Claude conversation. So the Claude app project "NEW" writes
a raw log into memory as it goes: `context_entries` rows tagged `raw-log`,
one line per item, each labelled `DECIDED`, `THINKING` or `SUGGESTED`.
`jobs/digest.py` reads them every night (`iblu-digest.timer`, 03:40).

**What it writes.** One `decision`/`fact` entry per decision (tag `digest`,
source `analyst`), one `conversation_note` per open question (tags `digest`,
`open-question`, content prefixed `OPEN QUESTION (not decided):`), and a
`digest_runs` row (migration 018) holding everything it did. The raw rows are
stamped `meta.digested_at`, given `expires_at` 30 days out, and never deleted.

**The rules, all enforced in code after the model answers** (`analyst/digest.py`):

| rule | why |
|---|---|
| a `DECIDED` line counts only if it quotes him; otherwise it is treated as `SUGGESTED` | the label is written by the chat's model, which can file its own unanswered suggestion as his decision |
| a durable entry may cite `DECIDED` lines only, or it is refused whole | a thought must never come back to him as a fact |
| the digest supersedes only entries it was shown, never one tagged `priority`, `baseline`, `gain`, `selection-criteria`, `scorecard` or `mission` | those have deliberate routes; the chat that changes the criteria writes the new version itself. A decision about them is still written as its own entry, tagged `about-governed`, and the note says the master was not rewritten |
| an open question may replace only another open question | tidying must not hide a fact |
| a failed model call writes nothing | the raw rows stay unread and the next run takes them |

**Raw logs are not memory.** `context_search` and the `get_context` summary
skip `raw-log` rows unless the caller passes that tag. Without this the
unverified lines outrank the digested ones in every search.

**The note.** No message of its own. `digest_runs.note` (three lines at most,
empty when nothing changed) is appended to the text of the next ping that was
going out anyway, then marked delivered. Reading the note can never stop a ping.

**Not built.** Step 4 of his list, adjusting the feed. There is no feed yet.
The model's `feed_hints` are stored in `digest_runs.report` with
`applied: false` for the feed to read once it exists.

**Known gap.** Coverage depends on the chat following its project instruction.
Voice chats load no connectors and leave no log. A conversation can be missing
and nothing here can detect that.

**Review, 2026-12-30, before merge.** Four defects fixed, each with a test.
(1) The quote rule paired quote marks wrongly: on a line naming two quoted
things (the real logs say `project "NEW"` on most lines) the words between
them counted as his quote, so an unquoted decision passed. Quotes are now
paired in order. (2) An answer cut off at the token limit, or not a JSON
object, is refused by name. (3) One run takes at most 120 labelled lines
(`fit_batch`); a backlog sent whole would be cut off and fail every night
after. (4) A failed note read is an observation, not a journal line.

`context_log` now accepts `source="claude-project-new"`; rows already written
with `source="claude"` are found by tag, so nothing needs back-filling.

---

## 37. The personal feed: measure for a week before building anything (2026-12-30)

**What he decided (28 Dec 2026, brief handed over 30 Dec).** A feed of his own
to replace evening Instagram: 15 posts a day and then it ends, one per phone
screen, the author's own content as the post, every post showing what the
author sells, his own dated progress as the last one. Sources X, Instagram and
YouTube; data budget 20 US dollars a month, never raised; judging through
Claude Code on the subscription, not the paid API; and one week of measurement
before the app is built. The full brief is in the session of 30 Dec; the
decisions reach memory through the digest (§36).

**What exists.** Only the measurement. `feed/hn.py` collects, `feed/judge.py`
holds the two passes, `feed/claude_code.py` asks through Claude Code,
`jobs/feed_measure.py` runs `collect`, `judge`, `report`, `night`. Migration
019: `feed_candidates` (every post offered, with both verdicts and the reasons)
and `feed_runs` (counts and model usage per step).

| rule | why |
|---|---|
| the first pass keeps when unsure | a post it drops is never read again |
| a strict "pass" counts only with one of his four kinds, no broken rule, what the author sells, and a reason | the model words the judgement; the code decides whether it counts |
| a candidate the judge skipped stays unjudged | never a guessed verdict |
| an unreadable page is `unreadable`, not `fail` | the report must not count a paywall as a bad post |
| `ANTHROPIC_API_KEY` is removed from Claude Code's environment | with it set the calls bill the API and "cost: 0" would be false |
| a product post passes only when the text shows somebody sells it or lives from it (`business`), and "on his path" needs that too | his decision, 30 Dec 2026, after the first run passed 57 of 162 and 39 of them were free developer tools: "Products pass only if someone sells them or lives from them; hobby tools fail" |
| his path is read from the governed `selection-criteria` entry at run time; without it nothing is judged | the criteria have one master |
| pages are fetched only from public http(s) addresses, redirects re-checked | the URLs come from strangers |

**Measured 2026-12-30.** Hacker News, one day: 1,106 stories published, 781
with two or more points. Reddit's public endpoints answer 403 from this box.
Neither Claude Code login on the box (`~/.claude`, `~/.claude-rc`) can run an
unattended job: both report "not logged in", which is also why
`iblu-remote-control.service` has been restarting. Unattended judging needs
`CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`.

**Not his decision yet.** Hacker News is a source the design session proposed
and he has not confirmed. It is measured because it costs nothing and shows
him nothing; whether it feeds the app is his call when the week's numbers exist.

**The page, first version (30 Dec 2026).** `https://mcp.iblugames.com/feed`,
routes in `server.py`, HTML in `feed/page.py`, sign-in in `feed/access.py`.
One post per screen, at most 15, then an end card; a short day is shown short
and says so. Each card: picture when the page has one, the author's own text
(kept in `meta.excerpt` when a post passes), what the author sells, the link,
and the judge's reason behind a closed "AI note". The deck is the newest
complete day. Sign-in is once per device: a code printed on the box
(`python -m iblu_keeper.feed.access`, valid 10 to 20 minutes), then a cookie
for 400 days renewed on every visit. Code and cookie are derived from
`PING_SIGNING_SECRET`; nothing is stored. Five wrong codes lock sign-in for
ten minutes. An iPhone home-screen icon has its own cookies: the code is
typed into the page opened from the icon.

**Known weak.** The excerpt is the page's `<article>`/`<main>` or all its
text; some pages still lead with menu words. With Hacker News as the only
source the deck is mostly "fun" (11 of 16 passes on 29 Dec).

**Not built.** X, Instagram, YouTube collectors (each needs a key from him);
the feed hints; the daily "yours" post; the mood tap; save and the weekly inbox.

