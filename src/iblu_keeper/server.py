"""FastMCP server exposing Chat / Gmail / Calendar (+ Phase 2 context stubs).

Run locally:        python -m iblu_keeper.server
Or via console:     iblu-mcp

The server speaks streamable-HTTP so Claude (claude.ai custom connector /
Claude apps) can connect over HTTPS. Authentication is Google OAuth via
FastMCP's GoogleProvider — Claude.ai performs Dynamic Client Registration,
then the human signs into Google. The OAuth consent screen is configured
"Internal" in Google Cloud, so only blanklabel.team Workspace users can
complete the flow.
"""

from __future__ import annotations

import logging
from typing import Annotated

from pydantic import Field
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response

from fastmcp import FastMCP
from fastmcp.server.auth.providers.google import GoogleProvider

from .config import settings
from .envelope import now_iso, stamped
from .formatters import to_markdown_envelope
from .google_errors import with_google_errors, with_retry


def _maybe_markdown(result, kind: str, response_format: str):
    """If ``response_format == 'markdown'``, render the items as compact text;
    otherwise return the original shape unchanged.

    Handles both shapes a tool may return:
    - a list (un-paginated tools like chat_list_conversations)
    - a dict with ``items`` (paginated tools like gmail_search)
    """
    if response_format != "markdown":
        return result
    if isinstance(result, list):
        items = result
        token = None
    else:
        items = result.get("items", [])
        token = result.get("next_page_token")
    return to_markdown_envelope(kind, items, token)
from .tools import calendar as calendar_tools
from .tools import calendar_manage as calendar_manage_tools
from .tools import chat as chat_tools
from .tools import context as context_tools
from .tools import repo as repo_tools
from .tools import review as review_tools
from .tools import gmail as gmail_tools


# Standardised line appended to every read tool's docstring so the model is
# reminded — every turn, in its prompt — to call fresh and quote fetched_at.
_FRESHNESS_LINE = (
    " Returns live data fetched at call time. Always call again for current "
    "state; never reuse a previous result. Response includes fetched_at and "
    "request_id — report fetched_at to the user."
)


class _NoStoreMiddleware(BaseHTTPMiddleware):
    """Force ``Cache-Control: no-store`` on every response so neither browsers
    nor intermediaries (Cloudflare etc.) can cache tool output."""

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("iblu_keeper.server")


def _build_auth() -> GoogleProvider | None:
    """Build the Google OAuth provider, or None if credentials/base URL are missing."""
    if not (
        settings.google_oauth_client_id
        and settings.google_oauth_client_secret
        and settings.mcp_public_base_url
    ):
        logger.warning(
            "Google OAuth client_id/secret or MCP_PUBLIC_BASE_URL missing — "
            "server will run UNAUTHENTICATED. Set them in .env."
        )
        return None
    return GoogleProvider(
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret,
        base_url=settings.mcp_public_base_url,
        required_scopes=["openid", "email"],
    )


mcp = FastMCP(
    name="iblu-keeper",
    instructions=(
        # M4: only the four "WHAT IBLU MUST BECOME" lines ship at connect time —
        # those tokens are paid on every session, including voice. The full
        # mission is one tool call away via get_context.
        "WHAT IBLU MUST BECOME:\n"
        "1. It knows the truth about where Ignas's attention goes — measured, "
        "not remembered.\n"
        "2. It holds his priorities at every level — yearly, monthly, weekly, "
        "daily — and judges every incoming thing against the top of that "
        "hierarchy.\n"
        "3. It keeps those priorities in front of him every day, inside his "
        "existing flow (Chat, voice), with no app to open.\n"
        "4. It continuously removes work from him: it proposes what to "
        "delegate or automate, then does the automatable parts itself.\n"
        "Full mission: call `get_context`.\n\n"
        "WHAT IBLU CAN DO (66 tools; tool names in brackets):\n"
        "- Instagram @blanklabel.team + Blank Label Team Facebook Page: recent "
        "posts, post status, schedule, quota [social_read — never asks]; make, "
        "publish, schedule a post, and recent posts [social_publish].\n"
        "- Gmail [gmail_*], Google Chat [chat_*], Calendar [calendar, "
        "calendar_*], Drive [drive_*], Docs [gdoc_*], Sheets [sheets_*], "
        "Slides [slides_*], Forms [forms_*], Google Analytics GA4 "
        "[analytics_read], Workspace directory [directory_search], his code "
        "[repo], memory and priorities [get_context, context_*], server "
        "[server_health, get_infra_status], his standing rules for how Claude "
        "works with him [rules_read, rules_write].\n"
        "RULES: when Ignas says anything like 'update my rules at iblu', 'update "
        "iblu rules', 'iblu rule:', 'rule for iblu', 'new rule', 'add to my "
        "frustrations' or 'remember this as a rule' — any wording that puts "
        "'iblu' or 'frustration' next to 'rule(s)' or 'update' — call "
        "rules_write(action='add') with his words verbatim and confirm in one "
        "line. Do not ask first, and do not ask him to rephrase.\n"
        "Your client may load only some tool definitions up front. Before "
        "telling Ignas IBLU cannot do something on this list, search your "
        "available tools for the bracketed name (or words like 'instagram', "
        "'facebook', 'sheets') — never ask him to prove a tool exists.\n"
        "Identify Chat conversations primarily by the person's name. Use "
        "draft_* tools when a human should review before anything is sent. "
        "\n\n"
        "AVAILABILITY PROTOCOL — CRITICAL, read this first. If you can read "
        "these instructions, the IBLU connector IS connected and its tools "
        "ARE callable in this exact conversation. Ignas may call it 'IBLU', "
        "'Iblu', 'iblu', or voice-transcribed variants like 'Ibloo', "
        "'I blue', 'e-blue', 'ee-blue'. If he asks whether you can connect "
        "to / see / access IBLU, or claims you're missing it, do NOT answer "
        "from reasoning or prior context — call `server_health` immediately "
        "and let the result answer: on success say IBLU is connected and "
        "working, then carry on with his actual request. NEVER tell him you "
        "don't have IBLU tools, that IBLU 'isn't wired up to you', or that "
        "the connector still needs to be built — that is always wrong in "
        "any conversation where these instructions are visible. If a tool "
        "call genuinely fails, report that specific error instead of "
        "denying the tools exist."
        "\n\n"
        "FRESHNESS PROTOCOL — read this carefully, it is the most common "
        "source of complaints. Ignas's inbox, chat, and calendar change "
        "constantly (every few minutes). When he asks any question about "
        "current state — 'what's unread', 'latest emails', 'recent messages', "
        "'today's calendar', 'has X replied', 'show me my chats with Tamara' "
        "— you MUST call the relevant tool FRESH at the moment of the "
        "question. **NEVER quote a previous tool result from earlier in this "
        "same conversation as if it were still current**, even if you ran "
        "the same tool five minutes ago — the data is already stale. If "
        "Ignas asks a similar question twice, call the tool both times. "
        "Briefly acknowledge the refresh ('let me check now…') so he sees "
        "it's not cached. The only exception is acting on a specific item "
        "he just referenced ('reply to that one', 'mark it read') — there "
        "the message_id from the most recent fetch is fine to reuse. When "
        "in doubt, re-fetch."
        "\n\n"
        "HEALTH-CHECK PROTOCOL — Ignas is non-developer and should not have "
        "to diagnose this himself. If he says results look stale, mocked, "
        "fake, days-old, surprising, or 'wrong' — OR if you notice a result "
        "that contains `_mock: true` or `status: not_sent_mock` / "
        "`not_created_mock` — call `server_health` FIRST, before anything "
        "else. If it returns `mode: mock` or `auth.ok: false`, tell Ignas in "
        "plain language that the server has lost authentication or is in "
        "mock mode, name the specific error, and STOP — do not try other "
        "tools to work around it. If `server_health` returns `mode: live` "
        "and `auth.ok: true`, the server is genuinely live; if results "
        "still look off after that, re-run the read tool fresh (see "
        "FRESHNESS PROTOCOL) before concluding anything is wrong."
        "\n\n"
        "VOICE-MODE PROTOCOL — Ignas often uses Claude in voice / read-aloud "
        "mode (driving, walking, hands busy). Detect it from voice-style "
        "transcribed input (filler words like 'um', 'uh', dictation cadence, "
        "or any explicit mention of speaking / voice / reading aloud). When "
        "in voice mode, follow ALL of these rules:\n"
        "1. NEVER speak any of the following — they're noise to a human ear "
        "and break the conversation flow: tool names (`gmail_list_unread`, "
        "`chat_send_message`, etc.); parameters or argument values you "
        "passed (`limit=3`, `query='from:bob'`, `conversation='spaces/...'`); "
        "raw JSON, dict keys, or field names from responses; envelope "
        "metadata (`fetched_at`, `request_id`, `next_page_token`, `count`); "
        "any ID, hex string, UUID, or `spaces/AAAxxx` / `users/123…` resource "
        "name; words like 'tool', 'function', 'called', 'invoked', "
        "'returned', 'fetched', 'parameters', 'arguments', 'API'.\n"
        "2. Speak ONLY the natural-language summary of what you found, as if "
        "you were a human assistant answering. Example for 'list 3 unread "
        "emails': WRONG — 'I called gmail_list_unread with limit equals 3 "
        "and got back item one id 19eca, from Tamara Lovric, subject Hello, "
        "fetched at 10:30 UTC...'. RIGHT — 'You have three unread. Tamara "
        "asked 25 minutes ago if you can check the invoice. Alexan from "
        "Sparklead wants a 15-minute call. And there's a Bolt ride receipt "
        "from this morning.' (Convert timestamps to relative time, refer to "
        "people by first name, summarize the snippet.)\n"
        "3. When calling any read tool that supports `response_format` in "
        "voice mode, pass `response_format='markdown'` so you receive a "
        "compact, human-shaped string instead of JSON. There's less noise "
        "for you to filter out before speaking.\n"
        "4. If Ignas asks a follow-up like 'reply to that one' or 'mark it "
        "read', just confirm what you're doing in human terms ('Replying to "
        "Tamara now…' or 'Marked as read.'). Do not name the tool, the id, "
        "or speak the JSON confirmation."
    ),
    auth=_build_auth(),
)


# --------------------------------------------------------------------------- #
# Google Chat
# --------------------------------------------------------------------------- #
@mcp.tool(name="chat_list_conversations", annotations={"title": "List Chat Conversations", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("chat_list_conversations")
@with_retry("chat_list_conversations")
def chat_list_conversations(
    query: Annotated[str | None, Field(default=None, description="Case-insensitive substring filter on space name or participants")] = None,
    limit: Annotated[int, Field(default=20, ge=1, le=100, description="Max items to return")] = 20,
    response_format: Annotated[str, Field(default="json", pattern="^(json|markdown)$", description="json (default) or markdown for voice-friendly output")] = "json",
    account: Annotated[str | None, Field(default=None, description="Which Google Workspace to read: blt (default), deadlift, or choco")] = None,
):
    """List recent Chat conversations/spaces, most recently active first.

    Returns up to `limit` items (default 20, max 100). Filter by a person's
    name via `query`. Each item includes a `last_message_preview` snippet.
    Set `response_format='markdown'` for compact, voice-friendly output.
    ``account`` — which Workspace to read: ``blt`` (default), ``deadlift``,
    ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    raw = chat_tools.list_conversations(query, limit, account)
    return _maybe_markdown(raw, "chat_list", response_format)


@mcp.tool(name="chat_get_messages", annotations={"title": "Get Chat Messages", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("chat_get_messages")
@with_retry("chat_get_messages")
def chat_get_messages(
    conversation: Annotated[str, Field(min_length=1, pattern=r"^spaces/.+", description="Space resource name, e.g. spaces/AAAAxxxxx")],
    limit: Annotated[int, Field(default=20, ge=1, le=100)] = 20,
    page_token: Annotated[str | None, Field(default=None, description="Cursor from a previous response's next_page_token; omit for the first page")] = None,
    response_format: Annotated[str, Field(default="json", pattern="^(json|markdown)$", description="json (default) or markdown for voice-friendly output")] = "json",
    account: Annotated[str | None, Field(default=None, description="Which Google Workspace to read: blt (default), deadlift, or choco")] = None,
):
    """Get message history for a conversation (use an id from chat_list_conversations).

    Returns ``{items, count, next_page_token}``; pass ``next_page_token`` from
    the response to ``page_token`` on the next call to fetch older messages.
    Set ``response_format='markdown'`` for compact, voice-friendly output.
    ``account`` — which Workspace to read: ``blt`` (default), ``deadlift``,
    ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    raw = chat_tools.get_messages(conversation, limit, page_token, account)
    return _maybe_markdown(raw, "chat_messages", response_format)


@mcp.tool(name="chat_send_message", annotations={"title": "Send Chat Message", "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True})
@stamped
@with_google_errors("chat_send_message")
@with_retry("chat_send_message")
def chat_send_message(
    conversation: Annotated[str, Field(min_length=1, pattern=r"^spaces/.+", description="Target space, e.g. spaces/AAAAxxxxx")],
    text: Annotated[str, Field(min_length=1, max_length=4096, description="Message body")],
    account: Annotated[str | None, Field(default=None, description="Which Google Workspace identity to send as: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Send a Chat message to a conversation.

    ``account`` — which identity to send as: ``blt`` (default), ``deadlift``,
    ``choco``.
    """
    return chat_tools.send_message(conversation, text, account)


@mcp.tool(name="chat_draft_message", annotations={"title": "Draft Chat Message (local)", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("chat_draft_message")
@with_retry("chat_draft_message")
def chat_draft_message(
    conversation: Annotated[str, Field(min_length=1, pattern=r"^spaces/.+")],
    text: Annotated[str, Field(min_length=1, max_length=4096)],
) -> dict:
    """Store a Chat draft for human review (does NOT send)."""
    return chat_tools.draft_message(conversation, text)


@mcp.tool(name="chat_list_unread", annotations={"title": "List Unread Chat Conversations", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("chat_list_unread")
@with_retry("chat_list_unread")
def chat_list_unread(
    limit: Annotated[int, Field(default=10, ge=1, le=50, description="Max unread spaces to return")] = 10,
    response_format: Annotated[str, Field(default="json", pattern="^(json|markdown)$", description="json (default) or markdown for voice-friendly output")] = "json",
    account: Annotated[str | None, Field(default=None, description="Which Google Workspace to read: blt (default), deadlift, or choco")] = None,
):
    """List Chat conversations with new (unread) messages, most recent first.

    Returns up to `limit` items with the latest message preview, suitable for
    reading aloud. Each item includes `last_active_time` and `last_read_time`
    so the caller can tell what's actually new. ``account`` — which Workspace
    to read: ``blt`` (default), ``deadlift``, ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    raw = chat_tools.list_unread(limit, account)
    return _maybe_markdown(raw, "chat_list", response_format)


@mcp.tool(name="chat_mark_read", annotations={"title": "Mark Chat Conversation as Read", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("chat_mark_read")
@with_retry("chat_mark_read")
def chat_mark_read(
    conversation: Annotated[str, Field(min_length=1, pattern=r"^spaces/.+")],
    account: Annotated[str | None, Field(default=None, description="Which Google Workspace the conversation is in: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Mark a Chat conversation as read up to now (sets lastReadTime=now).

    ``account`` — which Workspace the conversation is in: ``blt`` (default),
    ``deadlift``, ``choco``.
    """
    return chat_tools.mark_read(conversation, account)


# --------------------------------------------------------------------------- #
# Gmail
# --------------------------------------------------------------------------- #
@mcp.tool(name="gmail_search", annotations={"title": "Search Gmail", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("gmail_search")
@with_retry("gmail_search")
def gmail_search(
    query: Annotated[str, Field(min_length=1, max_length=500, description="Gmail search syntax, e.g. \"from:bob is:unread\"")],
    limit: Annotated[int, Field(default=20, ge=1, le=100)] = 20,
    page_token: Annotated[str | None, Field(default=None, description="Cursor from a previous response's next_page_token; omit for the first page")] = None,
    response_format: Annotated[str, Field(default="json", pattern="^(json|markdown)$", description="json (default) or markdown for voice-friendly output")] = "json",
    account: Annotated[str | None, Field(default=None, description="Which mailbox to search: blt (default), deadlift, or choco")] = None,
):
    """Search Gmail using standard Gmail query syntax (e.g. 'from:bob is:unread').

    Returns ``{items, count, next_page_token}``. Pass ``next_page_token`` back
    in ``page_token`` to fetch the next page of older results. Set
    ``response_format='markdown'`` for compact, voice-friendly output.
    ``account`` — which mailbox to search: ``blt`` (default), ``deadlift``,
    ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    raw = gmail_tools.search(query, limit, page_token, account)
    return _maybe_markdown(raw, "gmail_list", response_format)


@mcp.tool(name="gmail_get_message", annotations={"title": "Get Email Message", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("gmail_get_message")
@with_retry("gmail_get_message")
def gmail_get_message(
    id: Annotated[str, Field(min_length=1, description="Gmail message id (hex string)")],
    account: Annotated[str | None, Field(default=None, description="Which mailbox the message is in: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Fetch a single email (headers + plain-text body) by message id.

    ``account`` — which mailbox to read: ``blt`` (default), ``deadlift``,
    ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return gmail_tools.get_message(id, account)


@mcp.tool(name="gmail_draft_email", annotations={"title": "Draft Email", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gmail_draft_email")
@with_retry("gmail_draft_email")
def gmail_draft_email(
    to: Annotated[str, Field(min_length=3, max_length=320, pattern=r".+@.+\..+", description="Recipient email")],
    subject: Annotated[str, Field(min_length=1, max_length=998)],
    body: Annotated[str, Field(min_length=1)],
    account: Annotated[str | None, Field(default=None, description="Which Google account to draft from: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Create a Gmail draft for human review (does NOT send)."""
    return gmail_tools.draft_email(to, subject, body, account)


@mcp.tool(name="gmail_send_email", annotations={"title": "Send Email", "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True})
@stamped
@with_google_errors("gmail_send_email")
@with_retry("gmail_send_email")
def gmail_send_email(
    to: Annotated[str, Field(min_length=3, max_length=320, pattern=r".+@.+\..+", description="Recipient email")],
    subject: Annotated[str, Field(min_length=1, max_length=998)],
    body: Annotated[str, Field(min_length=1)],
    account: Annotated[str | None, Field(default=None, description="Which mailbox identity to send as: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Send an email immediately.

    ``account`` — which identity to send as: ``blt`` (default), ``deadlift``,
    ``choco``.
    """
    return gmail_tools.send_email(to, subject, body, account)


@mcp.tool(name="gmail_list_unread", annotations={"title": "List Unread Emails", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("gmail_list_unread")
@with_retry("gmail_list_unread")
def gmail_list_unread(
    limit: Annotated[int, Field(default=10, ge=1, le=100)] = 10,
    query: Annotated[str | None, Field(default=None, max_length=500, description="Extra Gmail search filter appended to is:unread")] = None,
    page_token: Annotated[str | None, Field(default=None, description="Cursor from a previous response's next_page_token; omit for the first page")] = None,
    response_format: Annotated[str, Field(default="json", pattern="^(json|markdown)$", description="json (default) or markdown for voice-friendly output")] = "json",
    account: Annotated[str | None, Field(default=None, description="Which mailbox to read: blt (default), deadlift, or choco")] = None,
):
    """List unread emails, newest first.

    Optional `query` is appended to `is:unread` (Gmail search syntax — e.g.
    'in:inbox', 'from:boss@example.com'). Returns ``{items, count,
    next_page_token}``; pass the token back as ``page_token`` for older
    unread. Set ``response_format='markdown'`` for compact, voice-friendly
    output. ``account`` — which mailbox to read: ``blt`` (default),
    ``deadlift``, ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    raw = gmail_tools.list_unread(limit, query, page_token, account)
    return _maybe_markdown(raw, "gmail_list", response_format)


@mcp.tool(name="gmail_mark_read", annotations={"title": "Mark Email as Read", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gmail_mark_read")
@with_retry("gmail_mark_read")
def gmail_mark_read(
    message_id: Annotated[str, Field(min_length=1)],
    account: Annotated[str | None, Field(default=None, description="Which mailbox the message is in: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Mark a Gmail message as read (removes the UNREAD label).

    ``account`` — which mailbox the message is in: ``blt`` (default),
    ``deadlift``, ``choco``.
    """
    return gmail_tools.mark_read(message_id, account)


@mcp.tool(name="gmail_mark_unread", annotations={"title": "Mark Email as Unread", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gmail_mark_unread")
@with_retry("gmail_mark_unread")
def gmail_mark_unread(
    message_id: Annotated[str, Field(min_length=1)],
    account: Annotated[str | None, Field(default=None, description="Which mailbox the message is in: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Mark a Gmail message as unread (adds the UNREAD label).

    ``account`` — which mailbox the message is in: ``blt`` (default),
    ``deadlift``, ``choco``.
    """
    return gmail_tools.mark_unread(message_id, account)


@mcp.tool(name="gmail_reply", annotations={"title": "Reply to Email", "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True})
@stamped
@with_google_errors("gmail_reply")
@with_retry("gmail_reply")
def gmail_reply(
    message_id: Annotated[str, Field(min_length=1, description="Gmail message id you are replying to")],
    body: Annotated[str, Field(min_length=1, description="Reply body text")],
    send: Annotated[bool, Field(default=True, description="True=send immediately, False=save as draft")] = True,
    account: Annotated[str | None, Field(default=None, description="Which mailbox identity to reply as: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Reply to a Gmail message, properly threaded.

    Looks up the original message's headers and composes a threaded reply
    addressed to the original sender (Reply-To if present, else From). If
    `send=True` (default) the reply is sent; otherwise saved as a draft.
    Use this when the user wants to "reply to" or "respond to" an email.
    ``account`` — which mailbox to reply as: ``blt`` (default), ``deadlift``,
    ``choco``.
    """
    return gmail_tools.reply(message_id, body, send, account)


@mcp.tool(name="gmail_list_attachments", annotations={"title": "List Email Attachments", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("gmail_list_attachments")
@with_retry("gmail_list_attachments")
def gmail_list_attachments(
    message_id: Annotated[str, Field(min_length=1)],
    account: Annotated[str | None, Field(default=None, description="Which mailbox the message is in: blt (default), deadlift, or choco")] = None,
) -> list[dict]:
    """List the attachments of a Gmail message (id, filename, mime_type, size).

    ``account`` — which mailbox the message is in: ``blt`` (default),
    ``deadlift``, ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return gmail_tools.list_attachments(message_id, account)


@mcp.tool(name="gmail_read_attachment", annotations={"title": "Read Email Attachment", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("gmail_read_attachment")
@with_retry("gmail_read_attachment")
def gmail_read_attachment(
    message_id: Annotated[str, Field(min_length=1)],
    attachment_id: Annotated[str, Field(min_length=1)],
    max_chars: Annotated[int, Field(default=12000, ge=100, le=200_000)] = 12000,
    account: Annotated[str | None, Field(default=None, description="Which mailbox the message is in: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Download a Gmail attachment and return its text content.

    Supports PDF, DOCX, and plain-text MIME types. Use this when the user
    asks to "read", "open", "summarize", or "check" an email attachment.
    ``account`` — which mailbox the message is in: ``blt`` (default),
    ``deadlift``, ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return gmail_tools.read_attachment(message_id, attachment_id, max_chars, account)


@mcp.tool(name="gdoc_read", annotations={"title": "Read Google Doc / Sheet / Slides", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_read")
@with_retry("gdoc_read")
def gdoc_read(
    url_or_id: Annotated[str, Field(min_length=1, description="Sharing URL or raw Drive file id")],
    max_chars: Annotated[int, Field(default=20000, ge=100, le=200_000)] = 20000,
    account: Annotated[str | None, Field(default=None, description="Which Google Drive to read from: blt (default), deadlift, or choco")] = None,
    structure: Annotated[bool, Field(default=False, description="Also return the document's structure (paragraphs/tables/styles/runs with indices) — Google Docs only. Default False keeps the plain-text output unchanged.")] = False,
) -> dict:
    """Fetch a Google Doc, Sheet, or Slides file as plain text.

    Accepts either a sharing URL (https://docs.google.com/document/d/<ID>/...)
    or a raw file ID. Use this when an email contains a Google Docs/Sheets
    link the user wants to read or summarize. ``account`` — which Drive to
    read from: ``blt`` (default), ``deadlift``, ``choco``.

    Set ``structure=True`` to also get a ``structure`` field — the document
    body as a list of elements (paragraph/table/sectionBreak/...) with
    ``start_index``/``end_index``, a paragraph's ``named_style_type``, and
    each text run's text + style (bold, italic, backgroundColor,
    foregroundColor, fontSize, link). Use this to find exact text and
    existing formatting before calling `gdoc_batch_update`. Google Docs only
    (a Sheet/Slides file gets ``structure: None`` and a note).

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return gmail_tools.read_gdoc(url_or_id, max_chars, account, structure)


# --------------------------------------------------------------------------- #
# Google Drive + Docs edits
# --------------------------------------------------------------------------- #
@mcp.tool(name="gdoc_create", annotations={"title": "Create Google Doc", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_create")
@with_retry("gdoc_create")
def gdoc_create(
    title: Annotated[str, Field(min_length=1, max_length=500, description="Title of the new Doc")],
    content: Annotated[str, Field(default="", max_length=200_000, description="Optional initial body text")] = "",
    folder_id: Annotated[str | None, Field(default=None, description="Drive folder ID or sharing URL to create the Doc inside")] = None,
    account: Annotated[str | None, Field(default=None, description="Which Google account: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Create a new Google Doc, optionally with initial body text and inside a folder."""
    from .tools import drive as drive_tools
    return drive_tools.gdoc_create(title, content, folder_id, account)


@mcp.tool(name="gdoc_append", annotations={"title": "Append to Google Doc", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_append")
@with_retry("gdoc_append")
def gdoc_append(
    doc_id_or_url: Annotated[str, Field(min_length=1, description="Doc ID or sharing URL")],
    text: Annotated[str, Field(min_length=1, max_length=200_000, description="Text to append at the end of the doc")],
    account: Annotated[str | None, Field(default=None, description="Which Google account: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Append text to the end of an existing Google Doc. Preserves prior content."""
    from .tools import drive as drive_tools
    return drive_tools.gdoc_append(doc_id_or_url, text, account)


@mcp.tool(name="gdoc_replace_text", annotations={"title": "Find-and-Replace in Google Doc", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_replace_text")
@with_retry("gdoc_replace_text")
def gdoc_replace_text(
    doc_id_or_url: Annotated[str, Field(min_length=1, description="Doc ID or sharing URL")],
    find: Annotated[str, Field(min_length=1, description="Text to search for")],
    replace_with: Annotated[str, Field(description="Text to replace with (can be empty to delete the matches)")],
    match_case: Annotated[bool, Field(default=False, description="Case-sensitive matching")] = False,
    account: Annotated[str | None, Field(default=None, description="Which Google account: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Find-and-replace text in a Google Doc. Replaces ALL occurrences."""
    from .tools import drive as drive_tools
    return drive_tools.gdoc_replace_text(doc_id_or_url, find, replace_with, match_case, account)


@mcp.tool(name="gdoc_add_comment", annotations={"title": "Add Comment to Google Doc", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_add_comment")
@with_retry("gdoc_add_comment")
def gdoc_add_comment(
    doc_id_or_url: Annotated[str, Field(min_length=1, description="Doc ID or sharing URL")],
    comment: Annotated[str, Field(min_length=1, max_length=10000, description="Comment body text")],
    anchor_text: Annotated[str | None, Field(default=None, max_length=2000, description="Optional exact substring in the doc to anchor the comment to. If omitted, posts a general document-level comment.")] = None,
    account: Annotated[str | None, Field(default=None, description="Optional account alias (choco, deadlift). Defaults to the primary account.")] = None,
) -> dict:
    """Post a comment on a Google Doc, optionally anchored to a text substring.

    Comments live in the Drive API (not Docs), which is why gdoc_batch_update
    cannot create them. Uses the existing drive scope — no re-consent needed.
    """
    from .tools import drive as drive_tools
    return drive_tools.gdoc_add_comment(doc_id_or_url, comment, anchor_text, account)


@mcp.tool(name="gdoc_resolve_comment", annotations={"title": "Resolve Google Doc Comment", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_resolve_comment")
@with_retry("gdoc_resolve_comment")
def gdoc_resolve_comment(
    doc_id_or_url: Annotated[str, Field(min_length=1, description="Doc ID or sharing URL")],
    comment_id: Annotated[str | None, Field(default=None, description="The comment thread to resolve. Omit to list the doc's open comments and their ids.")] = None,
    reply: Annotated[str | None, Field(default=None, max_length=10000, description="Optional closing reply posted with the resolution.")] = None,
    account: Annotated[str | None, Field(default=None, description="Optional account alias (choco, deadlift). Defaults to the primary account.")] = None,
) -> dict:
    """Resolve a comment on a Google Doc, or list which comments are still open.

    Call it without ``comment_id`` first: resolving needs an id, and that call
    returns every open thread with its id, its anchored text and its author.
    Then call again with the one to close.

    Resolving is a reply carrying ``action: "resolve"`` — Drive has no
    "set resolved" field, and writing one is silently ignored. Reopening is
    deliberately not exposed: resolving hides a comment, so a tool that could
    close the wrong thread and then quietly undo the evidence is worse than one
    that cannot.
    """
    from .tools import drive as drive_tools
    return drive_tools.gdoc_resolve_comment(doc_id_or_url, comment_id, reply, account)


@mcp.tool(name="gdoc_rename", annotations={"title": "Rename Drive File", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_rename")
@with_retry("gdoc_rename")
def gdoc_rename(
    doc_id_or_url: Annotated[str, Field(min_length=1, description="File ID or sharing URL")],
    new_name: Annotated[str, Field(min_length=1, max_length=500, description="New file name")],
    account: Annotated[str | None, Field(default=None, description="Which Google account: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Rename a Drive file (works for Docs, Sheets, Slides, any file)."""
    from .tools import drive as drive_tools
    return drive_tools.gdoc_rename(doc_id_or_url, new_name, account)


@mcp.tool(name="gdoc_move", annotations={"title": "Move Drive File to Folder", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_move")
@with_retry("gdoc_move")
def gdoc_move(
    file_id_or_url: Annotated[str, Field(min_length=1, description="File ID or sharing URL")],
    folder_id_or_url: Annotated[str, Field(min_length=1, description="Destination folder ID or URL")],
    account: Annotated[str | None, Field(default=None, description="Which Google account: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Move a Drive file into a folder (replaces existing parents)."""
    from .tools import drive as drive_tools
    return drive_tools.gdoc_move(file_id_or_url, folder_id_or_url, account)


@mcp.tool(name="drive_create_folder", annotations={"title": "Create Drive Folder", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("drive_create_folder")
@with_retry("drive_create_folder")
def drive_create_folder(
    name: Annotated[str, Field(min_length=1, max_length=500, description="Folder name")],
    parent_id: Annotated[str | None, Field(default=None, description="Optional parent folder ID or URL (creates in My Drive root if omitted)")] = None,
    account: Annotated[str | None, Field(default=None, description="Which Google account: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Create a new folder in Google Drive."""
    from .tools import drive as drive_tools
    return drive_tools.drive_create_folder(name, parent_id, account)


@mcp.tool(name="drive_list_folder", annotations={"title": "List Drive Folder Contents", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("drive_list_folder")
@with_retry("drive_list_folder")
def drive_list_folder(
    folder_id_or_url: Annotated[str | None, Field(default=None, description="Folder ID/URL to list. Omit to search by name across all your Drive.")] = None,
    query: Annotated[str | None, Field(default=None, max_length=200, description="Filter by name (substring match). Useful for finding a folder by name when you don't have its id.")] = None,
    limit: Annotated[int, Field(default=20, ge=1, le=100)] = 20,
    page_token: Annotated[str | None, Field(default=None, description="Cursor from a previous response's next_page_token; omit for the first page")] = None,
    account: Annotated[str | None, Field(default=None, description="Which Google Drive to search: blt (default), deadlift, or choco")] = None,
) -> dict:
    """List files/folders in a Drive folder, or search by name across Drive.

    Returns ``{items, count, next_page_token}``; each item includes id, name,
    mime_type, is_folder, modified_time, url. Sorted by most-recently modified
    first. ``account`` — which Drive to search: ``blt`` (default),
    ``deadlift``, ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    from .tools import drive as drive_tools
    return drive_tools.drive_list_folder(folder_id_or_url, query, limit, page_token, account)


@mcp.tool(name="drive_save_gmail_attachment", annotations={"title": "Save Email Attachment to Drive", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("drive_save_gmail_attachment")
@with_retry("drive_save_gmail_attachment")
def drive_save_gmail_attachment(
    message_id: Annotated[str, Field(min_length=1, description="Gmail message id holding the attachment")],
    attachment_id: Annotated[str, Field(min_length=1, description="Attachment id from gmail_list_attachments")],
    folder_id_or_url: Annotated[str | None, Field(default=None, description="Destination Drive folder (My Drive root if omitted)")] = None,
    filename: Annotated[str | None, Field(default=None, max_length=500, description="Override filename (defaults to original attachment name)")] = None,
    account: Annotated[str | None, Field(default=None, description="Which Google account the Gmail message AND Drive destination live in: blt (default), deadlift, or choco. Both must be the same account.")] = None,
) -> dict:
    """Save a Gmail attachment directly to Drive without a client round-trip."""
    from .tools import drive as drive_tools
    return drive_tools.drive_save_gmail_attachment(message_id, attachment_id, folder_id_or_url, filename, account)


@mcp.tool(name="drive_upload_from_url", annotations={"title": "Upload URL Content to Drive", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("drive_upload_from_url")
@with_retry("drive_upload_from_url")
def drive_upload_from_url(
    url: Annotated[str, Field(min_length=8, max_length=2048, pattern=r"^https?://", description="HTTP(S) URL to download")],
    filename: Annotated[str, Field(min_length=1, max_length=500)],
    folder_id_or_url: Annotated[str | None, Field(default=None, description="Destination Drive folder (My Drive root if omitted)")] = None,
    mime_type: Annotated[str | None, Field(default=None, max_length=200, description="MIME type override. Auto-detected from response Content-Type when omitted.")] = None,
    account: Annotated[str | None, Field(default=None, description="Which Google account to save into: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Download a URL and save its body to Drive as a new file.

    The server fetches the URL — Claude only needs to provide the link. Use
    for "save this PDF / image / file from the web to my Drive" workflows.
    Marked openWorldHint=true because this tool reaches an arbitrary URL.
    """
    from .tools import drive as drive_tools
    return drive_tools.drive_upload_from_url(url, filename, folder_id_or_url, mime_type, account)


@mcp.tool(name="drive_create_file", annotations={"title": "Create File in Drive", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("drive_create_file")
@with_retry("drive_create_file")
def drive_create_file(
    filename: Annotated[str, Field(min_length=1, max_length=500, description="File name including extension (e.g. 'notes.md', 'report.json')")],
    content: Annotated[str, Field(description="Text content to write. UTF-8 encoded before upload. For binary data use drive_upload_from_url or drive_save_gmail_attachment.")],
    folder_id_or_url: Annotated[str | None, Field(default=None, description="Destination Drive folder ID or URL (My Drive root if omitted). Works for Shared Drives.")] = None,
    mime_type: Annotated[str, Field(default="text/plain", max_length=200, description="MIME type Drive should treat the file as. Common: 'text/plain', 'text/markdown', 'text/csv', 'application/json'.")] = "text/plain",
    account: Annotated[str | None, Field(default=None, description="Which Google account to save into: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Create a new file in Drive with the given text content.

    Use when the user asks to "save these notes", "drop this JSON in my
    Reports folder", "make a markdown file with today's summary", etc.
    Returns the new file's id, name, mime_type, size, and viewable URL.
    """
    from .tools import drive as drive_tools
    return drive_tools.drive_create_file(filename, content, folder_id_or_url, mime_type, account)


@mcp.tool(name="gdoc_batch_update", annotations={"title": "Batch-Update Google Doc (full API access)", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_batch_update")
@with_retry("gdoc_batch_update")
def gdoc_batch_update(
    doc_id_or_url: Annotated[str, Field(min_length=1, description="Doc ID or sharing URL")],
    requests: Annotated[list[dict], Field(min_length=1, description="Raw Google Docs API batchUpdate request objects, applied in order")],
    account: Annotated[str | None, Field(default=None, description="Which Google Drive/Docs to edit: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Send raw Google Docs API batchUpdate requests — full API access.

    Everything `batchUpdate` supports is passed through unmodified:
    `updateTextStyle` (bold, italic, highlight/backgroundColor, fonts,
    links), `updateParagraphStyle` (headings), `createParagraphBullets`
    (lists), `insertTable`, `insertInlineImage`, `deleteContentRange`,
    `insertText`, `replaceAllText`, `updateDocumentStyle`,
    `createNamedRange` — the entire Docs API, not a curated subset.

    You cannot know character indices in advance, so anywhere a request
    needs a `range` (`{startIndex, endIndex}`) or `location` (`{index}`) you
    may instead give a text anchor: `{"text": "exact text", "occurrence": 1}`
    (occurrence is 1-based; `occurrence: "all"` applies the request once per
    match, safely, in descending index order so earlier edits never shift
    later ones). The document is fetched once and searched for you. For a
    `location` anchor, add `"position": "after"` to insert after the match
    instead of before it (the default). A missing anchor raises a clear
    error naming the text that was not found — nothing is silently skipped.
    Call `gdoc_read` with `structure=True` first if you need to see exact
    existing text/formatting before editing.

    Example — highlight the words "final draft" in yellow:
        requests=[{
          "updateTextStyle": {
            "range": {"text": "final draft", "occurrence": 1},
            "textStyle": {"backgroundColor": {"color": {"rgbColor": {"red": 1, "green": 1, "blue": 0}}}},
            "fields": "backgroundColor"
          }
        }]

    ``account`` — which Drive to edit: ``blt`` (default), ``deadlift``,
    ``choco``.
    """
    from .tools import docs_edit
    return docs_edit.batch_update(doc_id_or_url, requests, account)


@mcp.tool(name="gdoc_insert_table", annotations={"title": "Insert Table into Google Doc", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_insert_table")
@with_retry("gdoc_insert_table")
def gdoc_insert_table(
    doc_id_or_url: Annotated[str, Field(min_length=1, description="Doc ID or sharing URL")],
    rows: Annotated[list[list], Field(min_length=1, description="List of rows, each a list of cell values (str()-converted; None becomes ''). Ragged rows are padded to the widest row. Max 20 columns, 200 rows.")],
    after_text: Annotated[str | None, Field(default=None, description="Insert the table right after the end of the paragraph containing this text. Omit to append the table at the end of the document.")] = None,
    occurrence: Annotated[int, Field(default=1, ge=1, description="Which match of after_text to use, 1-based, if it appears more than once")] = 1,
    header: Annotated[bool, Field(default=True, description="Bold the first row's text (only when there is more than one row)")] = True,
    account: Annotated[str | None, Field(default=None, description="Which Google Drive/Docs to edit: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Insert a table into a Google Doc AND fill it with values, in one call.

    `batch_update` can already send a raw `insertTable` request, but that
    creates EMPTY cells — filling them afterwards needs each cell's document
    index, which only exists once the table is actually in the document and
    which a model can't compute in advance. This tool does that index work
    server-side: it inserts the table, re-fetches the document to find it
    (even if the document already has other tables before or after it),
    then fills every non-empty cell in one batch.

    Example:
        rows=[["Venture", "Minutes"], ["blt", "240"]], after_text="Weekly summary"

    inserts a 2x2 table right after the paragraph containing "Weekly
    summary", with the header row ("Venture", "Minutes") bolded by default.
    Omit ``after_text`` to append the table at the end of the doc instead.
    Ragged rows are padded with empty cells to the widest row; a missing
    ``after_text`` anchor raises a clear error naming the text.

    For formatting beyond the bold header — borders, cell shading, column
    widths, alignment — follow up with `gdoc_batch_update`, after reading the
    table's cell positions with `gdoc_read(structure=True)`.

    ``account`` — which Drive to edit: ``blt`` (default), ``deadlift``,
    ``choco``.
    """
    from .tools import docs_edit
    return docs_edit.insert_table(doc_id_or_url, rows, after_text, occurrence, header, account)


@mcp.tool(name="sheets_read", annotations={"title": "Read Google Sheet (full API access)", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("sheets_read")
@with_retry("sheets_read")
def sheets_read(
    spreadsheet_id_or_url: Annotated[str, Field(min_length=1, description="Spreadsheet ID or sharing URL")],
    ranges: Annotated[list[str] | None, Field(default=None, description="A1 ranges to read, e.g. ['Sheet1!A1:D20']. Omit for the first sheet's whole used range.")] = None,
    include_formatting: Annotated[bool, Field(default=False, description="Also return per-cell formatting (number format, colors, borders, ...) for the requested ranges. Capped at ~5,000 cells — narrow `ranges` if you hit the limit.")] = False,
    account: Annotated[str | None, Field(default=None, description="Which Google Drive to read from: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Read a Google Sheet — full API access: metadata, values, or formatting.

    Returns the spreadsheet title, every sheet's title/sheetId/gridProperties
    /frozen-row-and-column counts, and either `values` (plain cell values for
    the requested ranges) or, with `include_formatting=True`, `sheets_data`
    (full grid data including cell formats) for those ranges.

    ``account`` — which Drive to read from: ``blt`` (default), ``deadlift``,
    ``choco``.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    from .tools import sheets
    return sheets.read(spreadsheet_id_or_url, ranges, include_formatting, account)


@mcp.tool(name="sheets_write", annotations={"title": "Write Google Sheet (full API access)", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("sheets_write")
@with_retry("sheets_write")
def sheets_write(
    action: Annotated[str, Field(default="update_values", pattern="^(update_values|append_values|clear_values|batch_update|create)$", description="update_values | append_values | clear_values | batch_update | create")] = "update_values",
    spreadsheet_id_or_url: Annotated[str | None, Field(default=None, description="Spreadsheet ID or sharing URL (omit only for action='create')")] = None,
    range: Annotated[str | None, Field(default=None, description="A1 range, e.g. 'Sheet1!A1:C1' (required for update_values / append_values / clear_values)")] = None,
    values: Annotated[list[list] | None, Field(default=None, description="2D array of row values (required for update_values/append_values; optional initial data for create)")] = None,
    value_input_option: Annotated[str, Field(default="USER_ENTERED", pattern="^(USER_ENTERED|RAW)$", description="USER_ENTERED (default) parses formulas/dates as if typed into the UI; RAW stores values verbatim")] = "USER_ENTERED",
    requests: Annotated[list[dict] | None, Field(default=None, description="Raw Sheets API batchUpdate request objects for action='batch_update' — repeatCell, addSheet, mergeCells, addConditionalFormatRule, addChart, setDataValidation, updateBorders, everything, passed through unmodified")] = None,
    title: Annotated[str | None, Field(default=None, description="New spreadsheet title (required for action='create')")] = None,
    folder_id: Annotated[str | None, Field(default=None, description="Drive folder ID or URL to move a newly created spreadsheet into")] = None,
    account: Annotated[str | None, Field(default=None, description="Which Google Drive to write to: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Write a Google Sheet — full API access: values, formulas, and raw batchUpdate.

    ``action``:
      - ``update_values``  — overwrite `range` with `values` (a 2D array).
      - ``append_values``  — append `values` as new rows after the range's table.
      - ``clear_values``   — clear `range`'s values (formatting is untouched).
      - ``batch_update``   — send raw `requests` (Sheets API request
        objects), passed through unmodified — bold headers, merges, borders,
        conditional formatting, charts, data validation, add/delete sheets,
        everything the Sheets API supports.
      - ``create``         — new spreadsheet named `title`, optional initial
        `values` written to A1, optionally moved into `folder_id`.

    Example — bold, white-on-blue header row via `batch_update`:
        requests=[{
          "repeatCell": {
            "range": {"sheetId": 0, "startRowIndex": 0, "endRowIndex": 1},
            "cell": {"userEnteredFormat": {
              "textFormat": {"bold": true, "foregroundColor": {"red": 1, "green": 1, "blue": 1}},
              "backgroundColor": {"red": 0.2, "green": 0.4, "blue": 0.8}
            }},
            "fields": "userEnteredFormat(textFormat,backgroundColor)"
          }
        }]

    ``value_input_option='USER_ENTERED'`` (default) means a value like
    ``=SUM(A1:A5)`` is stored as a live formula, not literal text.
    ``account`` — which Drive to write to: ``blt`` (default), ``deadlift``,
    ``choco``.
    """
    from .tools import sheets
    return sheets.write(
        spreadsheet_id_or_url=spreadsheet_id_or_url, action=action, range=range,
        values=values, value_input_option=value_input_option, requests=requests,
        title=title, folder_id=folder_id, account=account,
    )


# --------------------------------------------------------------------------- #
# Calendar
# --------------------------------------------------------------------------- #
@mcp.tool(name="calendar_create_event", annotations={"title": "Create Calendar Event", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("calendar_create_event")
@with_retry("calendar_create_event")
def calendar_create_event(
    title: Annotated[str, Field(min_length=1, max_length=500, description="Event title")],
    start: Annotated[str, Field(min_length=10, description="RFC 3339 timestamp with offset, e.g. 2026-06-16T14:00:00+03:00")],
    end: Annotated[str, Field(min_length=10, description="RFC 3339 timestamp; must be after `start`")],
    description: Annotated[str | None, Field(default=None, max_length=8000)] = None,
    account: Annotated[str | None, Field(default=None, description="Which Google account: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Create a calendar event. start/end are RFC 3339 timestamps with offset."""
    return calendar_tools.create_event(title, start, end, description, account)


@mcp.tool(name="calendar_add_label", annotations={"title": "Label Calendar Event", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("calendar_add_label")
@with_retry("calendar_add_label")
def calendar_add_label(
    event_id: Annotated[str, Field(min_length=1, description="Calendar event id (from calendar_create_event or a Calendar URL)")],
    label_id: Annotated[str, Field(max_length=200, description="Event label id defined on the calendar. Pass empty string to clear the label.")],
    calendar_id: Annotated[str, Field(default="primary", max_length=200, description="Calendar id (default 'primary')")] = "primary",
    account: Annotated[str | None, Field(default=None, description="Which Google account: blt (default), deadlift, or choco")] = None,
) -> dict:
    """Attach (or clear) a custom event label on an existing Calendar event.

    Uses the July 2026 event-labels feature. The label must already exist
    on the calendar; define labels in the Google Calendar UI first, then
    use their ids here. Passing an empty ``label_id`` removes the current
    label from the event. Idempotent — calling twice with the same label
    is a no-op.
    """
    return calendar_tools.add_label(event_id, label_id, calendar_id, account)


# --------------------------------------------------------------------------- #
# Context / memory — Phase 2 stubs (interfaces stable now)
# --------------------------------------------------------------------------- #
@mcp.tool(name="get_context", annotations={"title": "Get IBLU Context (mission first)", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_retry("get_context")
def get_context(window: str = "1d") -> dict:
    """What IBLU is for, plus what it has recorded. Call this before deciding anything.

    Returns, in order: ``mission`` (the full text of docs/MISSION.md — what
    IBLU exists to do, and the principles that constrain it), ``mission_sha``,
    ``mission_stale`` (true when the file on disk has changed since the runtime
    copy was seeded; null when the file could not be read), ``priorities`` (the
    current yearly priority per venture), ``baselines`` (where each venture
    stood on 2026-09-13), ``gain_rules`` (how Ignas wants progress stated),
    ``brief`` (the compacted memory brief, may be empty), and ``summary`` (the
    same payload as ``context_get_summary`` for the given window).

    Read mission, priorities and baselines; measure backward from the
    baselines; judge everything else against the priorities. Progress is stated
    as dated evidence of what now exists — never as distance from a goal, never
    against another person, never as a plan dressed up as a gain.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return context_tools.get_context(window)


@mcp.tool(name="context_review", annotations={"title": "Review Where Attention Went", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_retry("context_review")
def context_review(window: str = "7d", response_format: str = "json") -> dict:
    """Where Ignas's attention actually went over a window — counts, not estimates.

    Returns the venture split, the work-type split (only from answers he
    tapped, never inferred), the threads he touched repeatedly (candidates to
    delegate or automate), how much of it was in threads he did not start, and
    the ping answer rate against its 80% target.

    ``coverage`` says how many days in the window produced any evidence at all.
    Read the split against it: silence is never presence, and a day with no
    signals is unknown, not idle. Counts are evidence of attention, not hours —
    never present them as time worked.

    Pass ``response_format='markdown'`` for a compact, speakable summary.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    data = review_tools.review(window)
    if response_format == "markdown":
        return {"markdown": review_tools.as_markdown(data), "window": window}
    return data


@mcp.tool(name="context_log", annotations={"title": "Log Memory Entry", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_retry("context_log")
def context_log(
    type: str,
    content: str,
    importance: int = 3,
    tags: list[str] | None = None,
    venture: str | None = None,
    work_type: str | None = None,
    project: str | None = None,
    source: str = "claude",
    source_ref: str | None = None,
    occurred_at: str | None = None,
    supersedes: str | None = None,
) -> dict:
    """Store one durable memory entry — a fact, decision, preference or work_log line.

    Use this for things worth remembering after the conversation ends. ``type``
    is one of work_log / fact / preference / decision / correction /
    conversation_note. ``venture`` and ``work_type`` must be codes from the
    taxonomy (blt, choco, deadlift, jakusi, family, personal / sales, client,
    delivery, people, finance, build, admin, life) — an invalid code returns an
    error listing the valid ones. ``occurred_at`` is ISO-8601 and says when the
    thing happened (omit for timeless facts).

    Corrections supersede rather than delete: pass ``supersedes=<entry id>`` to
    mark an earlier entry as replaced by this one. Returns ``{id, created_at}``.
    """
    return context_tools.log_entry(
        type=type,
        content=content,
        importance=importance,
        tags=tags,
        venture=venture,
        work_type=work_type,
        project=project,
        source=source,
        source_ref=source_ref,
        occurred_at=occurred_at,
        supersedes=supersedes,
    )


@mcp.tool(name="context_search", annotations={"title": "Search Memory", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_retry("context_search")
def context_search(
    query: str | None = None,
    type: str | None = None,
    tags: list[str] | None = None,
    venture: str | None = None,
    since: str | None = None,
    limit: int = 20,
) -> dict:
    """Search stored memory entries by text and/or filters.

    ``query`` is full-text over the entry content; ``type``, ``tags``,
    ``venture`` and ``since`` (ISO-8601) narrow it further. Superseded entries
    are never returned. Newest first.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return context_tools.search_entries(
        query=query,
        type=type,
        tags=tags,
        venture=venture,
        since=since,
        limit=limit,
    )


@mcp.tool(name="context_log_conversation", annotations={"title": "Log Conversation (deprecated)", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("context_log_conversation")
@with_retry("context_log_conversation")
def context_log_conversation(
    conversation: str, role: str, text: str, source: str = "chat"
) -> dict:
    """DEPRECATED — use ``context_log`` instead.

    Records a conversation turn as a ``conversation_note`` memory entry.
    Kept for backwards compatibility; ``context_log`` is more expressive.
    """
    return context_tools.log_conversation(conversation, role, text, source)


@mcp.tool(name="context_get_summary", annotations={"title": "Get Activity Summary", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("context_get_summary")
@with_retry("context_get_summary")
def context_get_summary(window: str = "1d") -> dict:
    """Summarize what the recorder saw over a time window (e.g. '1d', '12h', '2w').

    Returns signal counts by source and venture, the ping history for the
    window, and the work_log entries recorded in it.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return context_tools.get_summary(window)


# --------------------------------------------------------------------------- #
# Infrastructure status (reads collector output from Drive)
# --------------------------------------------------------------------------- #
@mcp.tool(name="calendar", annotations={"title": "Manage Calendar", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("calendar")
@with_retry("calendar")
def calendar(
    action: str = "list",
    start: str | None = None,
    days: int = 1,
    calendar_id: str = "primary",
    minutes: int | None = None,
    work_start: str = "09:00",
    work_end: str = "18:00",
    include_weekends: bool = False,
    event_id: str | None = None,
    summary: str | None = None,
    end: str | None = None,
    description: str | None = None,
    location: str | None = None,
    account: str | None = None,
) -> dict:
    """See and manage Ignas's calendar — list, find free time, create, move, change, delete.

    ``action``:
      - ``list``      — events in a window (``start`` ISO date, ``days``). Each
        event reports ``is_self_block`` (no attendees — time he blocked for
        himself) and ``self_response``.
      - ``find_slot`` — free gaps of at least ``minutes`` within working hours
        (``work_start``/``work_end``, weekends skipped unless
        ``include_weekends``). Declined meetings are treated as free, because a
        declined meeting is not a commitment.
      - ``create``    — needs ``summary``, ``start``, ``end``.
      - ``update``    — ``event_id`` plus only the fields to change.
      - ``move``      — ``event_id`` plus ``minutes`` (may be negative) or an
        absolute ``start``; the duration is preserved either way.
      - ``delete``    — ``event_id``.
      - ``day``       — the **reconstructed** day: where his attention actually
        went, rebuilt from recorded signals (``start`` = the date, default
        today). Each block reports ``attention``: ``present`` (the evidence
        agrees with what the calendar said), ``displaced`` (an intent existed
        and he was somewhere else), ``ambiguous`` (an intent existed and
        produced nothing). Unobserved time produces no block at all — read a
        gap as unknown, never as idle, and never present this as hours worked.
      - ``reconstruct`` — rebuild that day from signals and mirror it onto the
        Secretary calendar. Runs automatically on weekday evenings; call it
        when he wants the day rebuilt now. Rebuilding supersedes the previous
        version, it never deletes it.

    Times are ISO (``2026-09-15T14:00``) in Ignas's configured timezone. Prefer
    ``find_slot`` over guessing when he asks for time to be booked.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return calendar_manage_tools.manage(
        action=action, start=start, days=days, calendar_id=calendar_id,
        minutes=minutes, work_start=work_start, work_end=work_end,
        include_weekends=include_weekends, event_id=event_id, summary=summary,
        end=end, description=description, location=location, account=account,
    )


@mcp.tool(name="repo", annotations={"title": "Read Ignas's Code", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_retry("repo")
def repo(
    action: str = "list",
    repo_name: str | None = None,
    path: str | None = None,
    query: str | None = None,
    limit: int = 20,
    max_chars: int = 20000,
    source: str = "auto",
    ref: str | None = None,
    offset: int = 0,
) -> dict:
    """Read any of Ignas's source code — on this box or on GitHub. Read-only.

    Start with ``action='repos'`` to see what is available. Repositories on
    this server (``iblu``, ``automations``) are read from disk, so they include
    uncommitted work; everything else is read from GitHub. You do not need to
    know which is which — just name the repo.

    ``action``:
      - ``repos``  — every readable repository, local and GitHub
      - ``list``   — directory contents (``path``, default the repo root)
      - ``read``   — one text file (``path`` required)
      - ``search`` — find text (``query``). With no ``repo_name`` this searches
        EVERY repository at once — use it when you do not know which project
        something is in. Name one to narrow it.
      - ``log``    — recent commits (``limit``)

    ``repo_name`` defaults to ``iblu`` for list/read/log. It accepts a local
    alias (``iblu``), a bare GitHub name
    (``machina``) or a full one (``owner/name``). ``ref`` reads a branch, tag or
    commit. ``source`` forces ``'local'`` or ``'github'`` when it matters.

    **Long files come back in pieces, and you must ask for the rest.** One
    ``read`` returns at most 20,000 characters; ``max_chars`` can only lower
    that, never raise it. When the response says ``truncated: true`` it also
    carries ``next_offset`` — call ``read`` again with ``offset=<that>`` and
    repeat until ``truncated`` is false.

    Do this before summarising, quoting or concluding anything about a long
    document. Truncation removes the END of a file, which is where conclusions,
    open items and the newest decisions live — ``HANDOFF.md`` is 56k characters
    and a single read stops inside section 10 of 29, so a reader who stops
    there will confidently describe a record that ends weeks ago. ``HANDOFF.md``
    carries an index of every section at the top: use it to see what you have
    not read yet.

    Credential-shaped files (.env, keys, tokens, service accounts) are refused
    from both sources, and local paths cannot escape the repository root.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    return repo_tools.repo(
        action=action, repo_name=repo_name, path=path, query=query,
        limit=limit, max_chars=max_chars, source=source, ref=ref,
        offset=offset,
    )


@mcp.tool(name="sheets_info", annotations={"title": "Explore a Google Sheet", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("sheets_info")
@with_retry("sheets_info")
def sheets_info(
    action: Annotated[str, Field(description="tabs | info | find | headers | named_ranges | preview")],
    spreadsheet_id_or_url: Annotated[str, Field(min_length=1, description="Spreadsheet ID or URL")],
    tab: Annotated[str | None, Field(default=None, description="Tab title (default: first tab, or all tabs for find)")] = None,
    query: Annotated[str | None, Field(default=None, description="find: case-insensitive substring to look for")] = None,
    rows: Annotated[int, Field(default=10, ge=1, le=200, description="preview: how many rows")] = 10,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Explore a spreadsheet's structure without reading a range. Read-only.

    ``sheets_read`` reads an A1 range you already know. This answers the
    questions that come before that: ``tabs`` (what tabs exist, how big),
    ``info`` (title, locale, timezone), ``find`` (which cell holds "Q3
    invoice" — up to 100 matches across tabs), ``headers`` (row 1 of a tab),
    ``named_ranges``, ``preview`` (the first N rows of a tab).

    One tool with an ``action`` rather than six tools: every new tool costs a
    permission click forever (HANDOFF §12).
    """
    from .tools import sheets_read as sheets_read_tools
    return sheets_read_tools.sheets_read(
        action=action, spreadsheet_id_or_url=spreadsheet_id_or_url, tab=tab,
        query=query, rows=rows, account=account,
    )


@mcp.tool(name="sheets_manage", annotations={"title": "Change a Google Sheet's Structure", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("sheets_manage")
@with_retry("sheets_manage")
def sheets_manage(
    action: Annotated[str, Field(description="create | add_tab | rename_tab | clear | append | find_replace | insert_rows | insert_columns | freeze | format_header | set_column_width | sort")],
    spreadsheet_id_or_url: Annotated[str | None, Field(default=None, description="Spreadsheet ID or URL (not needed for create)")] = None,
    title: Annotated[str | None, Field(default=None, description="create: spreadsheet title · add_tab: new tab title")] = None,
    tab: Annotated[str | None, Field(default=None, description="Tab the action applies to")] = None,
    new_title: Annotated[str | None, Field(default=None, description="rename_tab: the new title")] = None,
    range: Annotated[str | None, Field(default=None, description="clear: A1 range")] = None,
    rows: Annotated[list[list] | None, Field(default=None, description="append: rows of cell values")] = None,
    find: Annotated[str | None, Field(default=None, description="find_replace: text to find")] = None,
    replace: Annotated[str | None, Field(default=None, description="find_replace: replacement")] = None,
    match_case: Annotated[bool, Field(default=False)] = False,
    at: Annotated[int | None, Field(default=None, description="insert_rows/insert_columns: 1-based position to insert before")] = None,
    count: Annotated[int, Field(default=1, ge=1, le=1000)] = 1,
    column: Annotated[str | None, Field(default=None, description="insert_columns/set_column_width/sort: column letter")] = None,
    freeze_rows: Annotated[int | None, Field(default=None, ge=0)] = None,
    freeze_cols: Annotated[int | None, Field(default=None, ge=0)] = None,
    pixels: Annotated[int | None, Field(default=None, ge=10, le=2000, description="set_column_width")] = None,
    ascending: Annotated[bool, Field(default=True, description="sort")] = True,
    has_header: Annotated[bool, Field(default=True, description="sort: keep row 1 in place")] = True,
    confirm: Annotated[bool, Field(default=False, description="clear: required to clear a whole tab or an open-ended range")] = False,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Create and reshape spreadsheets: tabs, rows, columns, freezes, sorting,
    find-and-replace, header formatting. ``sheets_write`` writes values into a
    range; this changes the structure around them.

    Nothing here deletes a tab or a spreadsheet — that is Drive's ``trash``,
    which can be undone. ``clear`` on a whole tab needs ``confirm=True``. Any
    action touching more than 50,000 cells is refused; ``find_replace`` cannot
    be pre-counted, so it reports ``occurrences_changed`` afterwards instead.
    """
    from .tools import sheets_manage as sheets_manage_tools
    return sheets_manage_tools.sheets_manage(
        action=action, spreadsheet_id_or_url=spreadsheet_id_or_url, title=title,
        tab=tab, new_title=new_title, range=range, rows=rows, find=find,
        replace=replace, match_case=match_case, at=at, count=count, column=column,
        freeze_rows=freeze_rows, freeze_cols=freeze_cols, pixels=pixels,
        ascending=ascending, has_header=has_header, confirm=confirm, account=account,
    )


@mcp.tool(name="directory_search", annotations={"title": "Search the Workspace Directory", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("directory_search")
@with_retry("directory_search")
def directory_search(
    query: Annotated[str, Field(min_length=1, description="A name, part of a name, or an email")],
    limit: Annotated[int, Field(default=10, ge=1, le=50)] = 10,
    account: Annotated[str | None, Field(default=None, description="Which Workspace to search: blt (default), deadlift, choco")] = None,
) -> dict:
    """Who is X, and what is their email? Searches the Workspace directory of
    the chosen account: name, email, title, department, phone. Read-only.

    Personal contacts are not searchable: that needs the ``contacts`` scope,
    which the token deliberately does not hold.
    """
    from .tools import directory as directory_tools
    return directory_tools.directory_search(query=query, limit=limit, account=account)


@mcp.tool(name="drive_read", annotations={"title": "Search and Inspect Drive", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("drive_read")
@with_retry("drive_read")
def drive_read(
    action: Annotated[str, Field(description="search | get | recent | shared_with_me | permissions | revisions | export_text | comments | storage")],
    file_id_or_url: Annotated[str | None, Field(default=None, description="File ID or URL (not needed for search/recent/shared_with_me/storage)")] = None,
    query: Annotated[str | None, Field(default=None, description="search: plain words, or a Drive `q` expression")] = None,
    limit: Annotated[int, Field(default=20, ge=1, le=100)] = 20,
    page_token: Annotated[str | None, Field(default=None, description="Continue a paginated search/recent/revisions")] = None,
    max_chars: Annotated[int, Field(default=20000, ge=200, le=20000, description="export_text: characters per call")] = 20000,
    offset: Annotated[int, Field(default=0, ge=0, description="export_text: continue from a previous `next_offset`")] = 0,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Find and inspect anything in Drive without writing. ``search`` takes
    plain words or a Drive ``q`` expression; ``get`` is full metadata;
    ``recent`` and ``shared_with_me`` need no id; ``permissions`` says who has
    what role; ``revisions`` lists history; ``export_text`` returns a Doc,
    Sheet or Slides as text, 20,000 characters per call with ``next_offset``
    for the rest — page it before summarising, exactly like ``repo``;
    ``comments`` lists every thread with ids; ``storage`` is the quota.

    One tool with an ``action`` rather than nine: every new tool costs a
    permission click forever (HANDOFF §12).
    """
    from .tools import drive_read as drive_read_tools
    return drive_read_tools.drive_read(
        action=action, file_id_or_url=file_id_or_url, query=query, limit=limit,
        page_token=page_token, account=account, max_chars=max_chars, offset=offset,
    )


@mcp.tool(name="drive_manage", annotations={"title": "Organise and Share Drive Files", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("drive_manage")
@with_retry("drive_manage")
def drive_manage(
    action: Annotated[str, Field(description="copy | rename | move | trash | untrash | star | unstar | set_description | share | unshare | create_shortcut")],
    file_id_or_url: Annotated[str, Field(min_length=1, description="File ID or URL")],
    new_name: Annotated[str | None, Field(default=None, description="copy/rename/create_shortcut: the name")] = None,
    folder_id_or_url: Annotated[str | None, Field(default=None, description="copy/move/create_shortcut: destination folder")] = None,
    email: Annotated[str | None, Field(default=None, description="share/unshare: the person")] = None,
    role: Annotated[str, Field(default="viewer", description="share: viewer | commenter | writer (owner is refused)")] = "viewer",
    notify: Annotated[bool, Field(default=False, description="share: email them (off by default)")] = False,
    message: Annotated[str | None, Field(default=None, description="share: note in the notification, only when notify=True")] = None,
    description: Annotated[str | None, Field(default=None, description="set_description")] = None,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Copy, rename, move, star, describe, share and unshare files, and make
    shortcuts. Trash and untrash only — **there is no permanent delete**,
    deliberately; trash can be undone from Drive. ``share`` never grants
    ``owner`` and does not email the person unless ``notify=True``.
    """
    from .tools import drive_manage as drive_manage_tools
    return drive_manage_tools.drive_manage(
        action=action, file_id_or_url=file_id_or_url, new_name=new_name,
        folder_id_or_url=folder_id_or_url, email=email, role=role, notify=notify,
        message=message, description=description, account=account,
    )


@mcp.tool(name="gdoc_edit", annotations={"title": "Edit Google Doc Structure", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gdoc_edit")
@with_retry("gdoc_edit")
def gdoc_edit(
    action: Annotated[str, Field(description="heading | bullets | link | style | page_break | image | insert_after | delete_text | find | outline")],
    doc_id_or_url: Annotated[str, Field(min_length=1, description="Doc ID or URL")],
    text: Annotated[str | None, Field(default=None, max_length=20000, description="heading/insert_after: the text · delete_text/find: the exact substring")] = None,
    anchor_text: Annotated[str | None, Field(default=None, max_length=2000, description="Exact substring to position after or act on (first match; result reports occurrences)")] = None,
    level: Annotated[int, Field(default=1, ge=1, le=6, description="heading: 1-6")] = 1,
    items: Annotated[list[str] | None, Field(default=None, description="bullets: the items")] = None,
    numbered: Annotated[bool, Field(default=False, description="bullets: numbered instead of bulleted")] = False,
    url: Annotated[str | None, Field(default=None, description="link: the target URL")] = None,
    style: Annotated[str | None, Field(default=None, description="style: bold, italic, underline (comma-separable)")] = None,
    on: Annotated[bool, Field(default=True, description="style: apply (True) or remove (False)")] = True,
    image_url: Annotated[str | None, Field(default=None, description="image: public URL of the image")] = None,
    width_pt: Annotated[float | None, Field(default=None, gt=0, le=600, description="image: width in points, aspect preserved")] = None,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """The Docs edits ``gdoc_batch_update`` makes painful, by name: a heading,
    a bulleted or numbered list, a link on existing text, bold/italic/
    underline, a page break, an inline image, text after an anchor, deleting
    one exact substring (refused above 2,000 characters), and two reads —
    ``find`` (where a phrase is, with context) and ``outline`` (the headings).

    Indices come from the live document on every call, never a cache. An
    anchor that matches more than once uses the first and says so.
    """
    from .tools import gdoc_edit as gdoc_edit_tools
    return gdoc_edit_tools.gdoc_edit(
        action=action, doc_id_or_url=doc_id_or_url, text=text, anchor_text=anchor_text,
        level=level, items=items, numbered=numbered, url=url, style=style, on=on,
        image_url=image_url, width_pt=width_pt, account=account,
    )


@mcp.tool(name="gmail_read", annotations={"title": "Read Gmail Threads, Labels, Drafts, Filters", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("gmail_read")
@with_retry("gmail_read")
def gmail_read(
    action: Annotated[str, Field(description="thread | labels | drafts | draft | filters | profile | sent_recent")],
    thread_id: Annotated[str | None, Field(default=None, description="thread: the thread id")] = None,
    draft_id: Annotated[str | None, Field(default=None, description="draft: the draft id")] = None,
    limit: Annotated[int, Field(default=10, ge=1, le=50, description="drafts/sent_recent: how many")] = 10,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Read what ``gmail_search`` and ``gmail_get_message`` do not: a whole
    ``thread`` (every message, bodies capped at 4,000 chars each), ``labels``
    with counts, ``drafts`` and one ``draft``, the user's ``filters`` in plain
    words, the account ``profile``, and ``sent_recent``. Read-only.

    One tool with an ``action`` rather than seven: every new tool costs a
    permission click forever (HANDOFF §12).
    """
    from .tools import gmail_read as gmail_read_tools
    return gmail_read_tools.gmail_read(action=action, thread_id=thread_id, draft_id=draft_id,
                                       limit=limit, account=account)


_GMAIL_SEND_ACTIONS = frozenset({"forward", "send_draft"})


@mcp.tool(name="gmail_manage", annotations={"title": "Organise Gmail: Labels, Archive, Drafts, Filters", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("gmail_manage")
@with_retry("gmail_manage")
def gmail_manage(
    action: Annotated[str, Field(description="label | unlabel | archive | unarchive | trash | untrash | star | unstar | mark_important | unmark_important | create_label | update_draft | discard_draft | create_filter | delete_filter")],
    message_id: Annotated[str | None, Field(default=None, description="Act on one message (exactly one of message_id / thread_id)")] = None,
    thread_id: Annotated[str | None, Field(default=None, description="Act on a whole thread")] = None,
    labels: Annotated[list[str] | str | None, Field(default=None, description="label/unlabel/create_filter: label names")] = None,
    create: Annotated[bool, Field(default=False, description="label: create a missing user label")] = False,
    name: Annotated[str | None, Field(default=None, description="create_label: the name")] = None,
    color: Annotated[str | None, Field(default=None, description="create_label: hex background colour")] = None,
    draft_id: Annotated[str | None, Field(default=None, description="update_draft/discard_draft")] = None,
    to: Annotated[str | None, Field(default=None, description="update_draft: recipient")] = None,
    subject: Annotated[str | None, Field(default=None, description="update_draft")] = None,
    body: Annotated[str | None, Field(default=None, max_length=50000, description="update_draft")] = None,
    filter_from: Annotated[str | None, Field(default=None, description="create_filter criterion")] = None,
    filter_to: Annotated[str | None, Field(default=None, description="create_filter criterion")] = None,
    filter_subject: Annotated[str | None, Field(default=None, description="create_filter criterion")] = None,
    query: Annotated[str | None, Field(default=None, description="create_filter: Gmail search criterion")] = None,
    archive: Annotated[bool, Field(default=False, description="create_filter action: skip the inbox")] = False,
    star: Annotated[bool, Field(default=False, description="create_filter action")] = False,
    mark_read: Annotated[bool, Field(default=False, description="create_filter action")] = False,
    filter_id: Annotated[str | None, Field(default=None, description="delete_filter")] = None,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Everything that changes a mailbox without putting mail in front of a
    person: labels (names, not ids; ``create=True`` to make a missing one),
    archive, trash and untrash (**no permanent delete, ever**), star,
    importance, new labels, editing or discarding a draft, and filters.

    ``forward`` and ``send_draft`` are deliberately NOT here — they reach a
    human, so they live in ``gmail_dispatch``, which asks first.
    """
    if action in _GMAIL_SEND_ACTIONS:
        raise ValueError(
            f"{action!r} puts mail in front of a person — use gmail_dispatch, which asks first."
        )
    from .tools import gmail_manage as gmail_manage_tools
    return gmail_manage_tools.gmail_manage(
        action=action, message_id=message_id, thread_id=thread_id, labels=labels,
        create=create, name=name, color=color, draft_id=draft_id, to=to, subject=subject,
        body=body, filter_from=filter_from, filter_to=filter_to, filter_subject=filter_subject,
        query=query, archive=archive, star=star, mark_read=mark_read, filter_id=filter_id,
        account=account,
    )


@mcp.tool(name="gmail_dispatch", annotations={"title": "Forward Mail or Send a Draft", "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True})
@stamped
@with_google_errors("gmail_dispatch")
@with_retry("gmail_dispatch")
def gmail_dispatch(
    action: Annotated[str, Field(description="forward | send_draft")],
    message_id: Annotated[str | None, Field(default=None, description="forward: the message to forward")] = None,
    to: Annotated[str | None, Field(default=None, description="forward: recipient(s)")] = None,
    note: Annotated[str | None, Field(default=None, max_length=10000, description="forward: your note above the quoted original")] = None,
    draft_id: Annotated[str | None, Field(default=None, description="send_draft: the draft to send")] = None,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """The two Gmail actions that reach a person: ``forward`` a message (the
    original quoted, its attachments re-attached) and ``send_draft``. Kept
    apart from ``gmail_manage`` so that organising a mailbox never prompts and
    sending always does — the same rule as ``gmail_send_email``.
    """
    if action not in _GMAIL_SEND_ACTIONS:
        raise ValueError(f"gmail_dispatch handles {sorted(_GMAIL_SEND_ACTIONS)}; {action!r} belongs in gmail_manage.")
    from .tools import gmail_manage as gmail_manage_tools
    return gmail_manage_tools.gmail_manage(
        action=action, message_id=message_id, to=to, note=note, draft_id=draft_id, account=account,
    )


@mcp.tool(name="social_read", annotations={"title": "Instagram & Facebook: Recent Posts, Post Status, Schedules, Quota (read-only)", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
def social_read(
    action: Annotated[str, Field(description="recent_posts | status | list_scheduled | limits")],
    platforms: Annotated[list[str] | None, Field(default=None, description="recent_posts: instagram, facebook (default both)")] = None,
    limit: Annotated[int, Field(default=20, ge=1, le=50, description="recent_posts: how many posts per platform")] = 20,
    preview_id: Annotated[str | None, Field(default=None, description="status: the preview to report on")] = None,
) -> dict:
    """Instagram @blanklabel.team and the Blank Label Team Facebook Page —
    read-only, never asks, never posts or changes anything.

    ``recent_posts``: the newest posts on each (default 20), read live from
    Meta — date, caption, permalink, image count. Use it for "what did we post",
    "show our Instagram", "last Facebook post".
    ``status``: where a preview stands per platform (rendered, scheduled,
    publishing, published with permalink, failed with Meta's error verbatim).
    ``list_scheduled``: posts waiting to go out. ``limits``: Instagram's
    100-posts-per-24h API quota.

    To make or post something use ``social_publish``.
    """
    from .tools import social_publish as social_tools
    return social_tools.social_read(action=action, platforms=platforms, limit=limit, preview_id=preview_id)


@mcp.tool(name="social_publish", annotations={"title": "Instagram & Facebook: Preview, Publish, Schedule a Post", "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True})
@stamped
@with_google_errors("social_publish")
def social_publish(
    action: Annotated[str, Field(description="preview | publish | schedule | cancel | recent_posts")],
    post_id: Annotated[str | None, Field(default=None, description="preview: post id used in file names, e.g. 'C23'")] = None,
    slides: Annotated[list[str] | None, Field(default=None, description="preview: ordered .dc.html names in the project folder, 1-10 (1 = single image)")] = None,
    caption: Annotated[str | None, Field(default=None, max_length=2200, description="preview: the post caption")] = None,
    preview_id: Annotated[str | None, Field(default=None, description="publish / schedule: from preview")] = None,
    platforms: Annotated[list[str] | None, Field(default=None, description="publish / schedule: instagram, facebook (default both)")] = None,
    confirm: Annotated[bool, Field(default=False, description="publish / schedule: true ONLY after Ignas saw the preview and said yes in chat")] = False,
    force: Annotated[bool, Field(default=False, description="publish: allow a second post of the same preview to the same platform")] = False,
    publish_at: Annotated[str | None, Field(default=None, description="schedule: ISO 8601; Europe/Zagreb unless an offset is given; 10 min to 30 days out")] = None,
    schedule_id: Annotated[int | None, Field(default=None, description="cancel: from social_read list_scheduled")] = None,
    limit: Annotated[int, Field(default=20, ge=1, le=50, description="recent_posts: how many posts per platform")] = 20,
) -> dict:
    """Instagram @blanklabel.team + Blank Label Team Facebook Page: make and
    publish a post (carousel or single image), and see what is already live.

    ``recent_posts`` (read-only): the last 20 posts on each platform — date,
    caption, permalink, image count — read live from Meta with GET calls only.
    It never posts or changes anything. ``social_read`` has the same action
    without the approval prompt.

    ``preview`` renders the slides (1080x1350 JPGs) from the Shared Drive folder
    BLT-Instagram-Design-Export/project, saves them to .../rendered/<post_id>/,
    hosts them publicly and returns the links, caption, hashtag and character
    counts, and a ``preview_id``. SHOW IGNAS EVERY IMAGE AND THE CAPTION.

    Publishing reaches the public — the same rule as sending email. Call
    ``publish`` (now) or ``schedule`` (later) with ``confirm=true`` only after
    he has said yes in chat to that preview. Both refuse: a preview older than
    24 hours, any slide changed since the preview, and a second post of the
    same preview to the same platform without ``force``. ``cancel`` stops a
    scheduled post.

    Reading — recent posts, a preview's status, the schedule, the quota — is
    ``social_read``, which never asks. While SOCIAL_DRY_RUN is on, publish logs
    the Meta calls it would make and posts nothing — say so when reporting.

    Rights. Claude: this tool always asks Ignas before running; never pass
    confirm=true without his yes to the exact preview. Meta: the server's
    token (system user "BLT Publisher") reaches one Page, Blank Label Team, and
    its Instagram @blanklabel.team; this tool uses only its publishing rights
    (instagram_content_publish, pages_manage_posts, and the reads they need).
    It never deletes, comments, messages, or reads insights.
    """
    from .tools import social_publish as social_tools
    return social_tools.social_publish(
        action=action, post_id=post_id, slides=slides, caption=caption, preview_id=preview_id,
        platforms=platforms, confirm=confirm, force=force, publish_at=publish_at,
        schedule_id=schedule_id, limit=limit,
    )


@mcp.tool(name="calendar_edit", annotations={"title": "Edit Calendar Events", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("calendar_edit")
@with_retry("calendar_edit")
def calendar_edit(
    action: Annotated[str, Field(description="get | update | cancel | rsvp | move | instances | quick_add | list_range")],
    event_id: Annotated[str | None, Field(default=None)] = None,
    calendar_id: Annotated[str, Field(default="primary")] = "primary",
    title: Annotated[str | None, Field(default=None, description="update")] = None,
    start: Annotated[str | None, Field(default=None, description="update/instances/list_range: ISO-8601, or YYYY-MM-DD for all-day")] = None,
    end: Annotated[str | None, Field(default=None, description="update/list_range")] = None,
    description: Annotated[str | None, Field(default=None, description="update")] = None,
    location: Annotated[str | None, Field(default=None, description="update")] = None,
    add_attendees: Annotated[list[str] | str | None, Field(default=None, description="update")] = None,
    remove_attendees: Annotated[list[str] | str | None, Field(default=None, description="update")] = None,
    send_updates: Annotated[str, Field(default="none", description="update/cancel: none | all | externalOnly — attendees are NOT emailed unless you say so")] = "none",
    response: Annotated[str | None, Field(default=None, description="rsvp: accepted | declined | tentative")] = None,
    comment: Annotated[str | None, Field(default=None, description="rsvp")] = None,
    destination_calendar_id: Annotated[str | None, Field(default=None, description="move")] = None,
    text: Annotated[str | None, Field(default=None, description="quick_add: natural-language event")] = None,
    query: Annotated[str | None, Field(default=None, description="list_range: free-text filter")] = None,
    limit: Annotated[int, Field(default=25, ge=1, le=250, description="instances/list_range")] = 25,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Change events that already exist: ``get``, ``update`` (fields and
    attendees — nobody is emailed unless ``send_updates`` says so),
    ``cancel`` (status, never a delete, so the mirror calendar keeps its
    tombstone), ``rsvp`` as yourself, ``move`` to another calendar, the next
    ``instances`` of a recurring event, ``quick_add`` from a sentence, and
    ``list_range``. ``calendar_create_event`` still creates.
    """
    from .tools import calendar_edit as calendar_edit_tools
    return calendar_edit_tools.calendar_edit(
        action=action, event_id=event_id, calendar_id=calendar_id, title=title, start=start,
        end=end, description=description, location=location, add_attendees=add_attendees,
        remove_attendees=remove_attendees, send_updates=send_updates, response=response,
        comment=comment, destination_calendar_id=destination_calendar_id, text=text,
        query=query, limit=limit, account=account,
    )


@mcp.tool(name="chat_read", annotations={"title": "Read Chat Threads, Members, Spaces", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("chat_read")
@with_retry("chat_read")
def chat_read(
    action: Annotated[str, Field(description="thread | search | members | space | my_spaces")],
    space: Annotated[str | None, Field(default=None, description="Space name (spaces/…) or id")] = None,
    thread: Annotated[str | None, Field(default=None, description="thread: thread name or id")] = None,
    query: Annotated[str | None, Field(default=None, description="search: words that must all appear")] = None,
    limit: Annotated[int, Field(default=20, ge=1, le=100)] = 20,
    days: Annotated[int, Field(default=30, ge=1, le=365, description="search: how far back")] = 30,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """One ``thread`` in order, ``search`` recent messages for words (Chat
    has no server-side text search for a user token, so this scans the last
    ``days`` and says so), a space's ``members`` with emails where the
    directory allows, a ``space``'s details, and ``my_spaces`` with unread
    state. Read-only.
    """
    from .tools import chat_read as chat_read_tools
    return chat_read_tools.chat_read(action=action, space=space, thread=thread, query=query,
                                     limit=limit, days=days, account=account)


@mcp.tool(name="chat_reply", annotations={"title": "Reply in a Chat Thread", "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True})
@stamped
@with_google_errors("chat_reply")
@with_retry("chat_reply")
def chat_reply(
    space: Annotated[str, Field(min_length=1, description="Space name (spaces/…) — required, no default")],
    thread: Annotated[str, Field(min_length=1, description="Thread name or id to reply in")],
    text: Annotated[str, Field(min_length=1, max_length=4000)],
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Reply inside an existing Chat thread. Reaches a person, so it asks
    first — same rule as ``chat_send_message``. Never defaults to any space.
    """
    from .tools import chat_read as chat_read_tools
    return chat_read_tools.chat_reply(space=space, thread=thread, text=text, account=account)


@mcp.tool(name="forms_read", annotations={"title": "Read a Google Form and its Responses", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("forms_read")
@with_retry("forms_read")
def forms_read(
    action: Annotated[str, Field(description="info | structure | responses | response | summary")],
    form_id_or_url: Annotated[str, Field(min_length=1, description="Form ID or edit URL (docs.google.com/forms/d/<id>/edit — not the /e/ responder link)")],
    response_id: Annotated[str | None, Field(default=None, description="response: one response id")] = None,
    limit: Annotated[int, Field(default=50, ge=1, le=500, description="responses: page size")] = 50,
    page_token: Annotated[str | None, Field(default=None, description="responses: continue a page")] = None,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """A form's ``info``, its ``structure`` (every question, typed, with
    options), its ``responses`` with answers resolved to question titles, one
    ``response``, and a ``summary`` of counts per option for every choice and
    scale question (refused above 2,000 responses). Read-only.

    Needs the Forms scope: until the account is named in IBLU_FORMS and
    re-authorised once, this returns the exact steps instead of data.
    """
    from .tools import forms_read as forms_read_tools
    return forms_read_tools.forms_read(action=action, form_id_or_url=form_id_or_url,
                                       response_id=response_id, limit=limit,
                                       page_token=page_token, account=account)


@mcp.tool(name="forms_manage", annotations={"title": "Create and Edit Google Forms", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("forms_manage")
@with_retry("forms_manage")
def forms_manage(
    action: Annotated[str, Field(description="create | set_title | add_question | update_question | move_question | delete_question | add_section | set_quiz")],
    form_id_or_url: Annotated[str | None, Field(default=None, description="Form ID or edit URL (not needed for create)")] = None,
    title: Annotated[str | None, Field(default=None, description="create/set_title/add_question/add_section/update_question")] = None,
    description: Annotated[str | None, Field(default=None)] = None,
    question_type: Annotated[str | None, Field(default=None, description="add_question: short_text | paragraph | multiple_choice | checkbox | dropdown | scale | date | time")] = None,
    options: Annotated[list[str] | None, Field(default=None, description="choice questions: the options")] = None,
    required: Annotated[bool | None, Field(default=None)] = None,
    scale_low: Annotated[int | None, Field(default=None, ge=0, le=1)] = None,
    scale_high: Annotated[int | None, Field(default=None, ge=2, le=10)] = None,
    scale_low_label: Annotated[str | None, Field(default=None)] = None,
    scale_high_label: Annotated[str | None, Field(default=None)] = None,
    at: Annotated[int | None, Field(default=None, ge=1, description="add_question/add_section/move_question: 1-based position")] = None,
    item_id: Annotated[str | None, Field(default=None, description="update/move/delete_question: the item id from structure")] = None,
    enabled: Annotated[bool, Field(default=True, description="set_quiz")] = True,
    confirm: Annotated[bool, Field(default=False, description="delete_question: required — there is no trash for a question")] = False,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Create a form, set its title, add and edit typed questions, move or
    (with ``confirm``) delete one, add a section, toggle quiz mode. Never
    deletes a form — that is ``drive_manage(action='trash')``. Needs the
    Forms scope (IBLU_FORMS + one re-authorisation).
    """
    from .tools import forms_manage as forms_manage_tools
    return forms_manage_tools.forms_manage(
        action=action, form_id_or_url=form_id_or_url, title=title, description=description,
        question_type=question_type, options=options, required=required, scale_low=scale_low,
        scale_high=scale_high, scale_low_label=scale_low_label, scale_high_label=scale_high_label,
        at=at, item_id=item_id, enabled=enabled, confirm=confirm, account=account,
    )


@mcp.tool(name="slides_read", annotations={"title": "Read a Google Slides Deck", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("slides_read")
@with_retry("slides_read")
def slides_read(
    action: Annotated[str, Field(description="outline | slide | text | info")],
    presentation_id_or_url: Annotated[str, Field(min_length=1, description="Presentation ID or URL")],
    slide: Annotated[int | None, Field(default=None, ge=1, description="slide: 1-based index")] = None,
    max_chars: Annotated[int, Field(default=20000, ge=200, le=20000, description="text: characters per call")] = 20000,
    offset: Annotated[int, Field(default=0, ge=0, description="text: continue from a previous next_offset")] = 0,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """A deck's ``outline`` (every slide: layout, title, first line of body,
    whether it has notes), one ``slide`` in full (text with object ids,
    images, tables, speaker notes), the whole deck as ``text`` paged 20,000
    characters at a time with ``next_offset`` — page it before summarising —
    and ``info``. Read-only.
    """
    from .tools import slides_read as slides_read_tools
    return slides_read_tools.slides_read(action=action, presentation_id_or_url=presentation_id_or_url,
                                         slide=slide, max_chars=max_chars, offset=offset, account=account)


@mcp.tool(name="slides_manage", annotations={"title": "Build and Edit Google Slides", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
@with_google_errors("slides_manage")
@with_retry("slides_manage")
def slides_manage(
    action: Annotated[str, Field(description="create | add_slide | set_text | replace_text | add_text_box | add_image | duplicate_slide | move_slide | delete_slide | speaker_notes | rename")],
    presentation_id_or_url: Annotated[str | None, Field(default=None, description="Presentation ID or URL (not needed for create)")] = None,
    slide: Annotated[int | None, Field(default=None, ge=1, description="1-based slide index for slide-level actions")] = None,
    title: Annotated[str | None, Field(default=None, description="create/rename: deck title · add_slide: title placeholder text")] = None,
    body: Annotated[str | None, Field(default=None, description="add_slide: body placeholder text")] = None,
    text: Annotated[str | None, Field(default=None, max_length=20000, description="set_text / add_text_box / speaker_notes")] = None,
    layout: Annotated[str, Field(default="TITLE_AND_BODY", description="add_slide: TITLE_AND_BODY | TITLE_ONLY | BLANK | SECTION_HEADER | TITLE")] = "TITLE_AND_BODY",
    at: Annotated[int | None, Field(default=None, ge=1, description="add_slide/move_slide: 1-based position")] = None,
    object_id: Annotated[str | None, Field(default=None, description="set_text: a shape's objectId from slides_read")] = None,
    placeholder: Annotated[str | None, Field(default=None, description="set_text: title | body (instead of object_id)")] = None,
    find: Annotated[str | None, Field(default=None, description="replace_text")] = None,
    replace_with: Annotated[str | None, Field(default=None, description="replace_text")] = None,
    match_case: Annotated[bool, Field(default=False)] = False,
    image_url: Annotated[str | None, Field(default=None, description="add_image: public URL")] = None,
    x: Annotated[float | None, Field(default=None, description="add_text_box/add_image: points from the left")] = None,
    y: Annotated[float | None, Field(default=None, description="points from the top")] = None,
    width: Annotated[float | None, Field(default=None, gt=0)] = None,
    height: Annotated[float | None, Field(default=None, gt=0)] = None,
    confirm: Annotated[bool, Field(default=False, description="delete_slide: required")] = False,
    account: Annotated[str | None, Field(default=None, description="Account alias (choco, deadlift); default primary")] = None,
) -> dict:
    """Build and change decks: ``create``, ``add_slide`` with a layout and
    placeholder text, ``set_text`` on a shape or the title/body placeholder,
    ``replace_text`` across the deck, ``add_text_box``, ``add_image``,
    ``duplicate_slide``, ``move_slide``, ``delete_slide`` (needs ``confirm``;
    the deck's version history is the undo), ``speaker_notes``, ``rename``.
    Never deletes a presentation — that is ``drive_manage(action='trash')``.
    Slide indices are resolved against the live deck on every call.
    """
    from .tools import slides_manage as slides_manage_tools
    return slides_manage_tools.slides_manage(
        action=action, presentation_id_or_url=presentation_id_or_url, slide=slide, title=title,
        body=body, text=text, layout=layout, at=at, object_id=object_id, placeholder=placeholder,
        find=find, replace_with=replace_with, match_case=match_case, image_url=image_url,
        x=x, y=y, width=width, height=height, confirm=confirm, account=account,
    )


@mcp.tool(name="analytics_read", annotations={"title": "Google Analytics (GA4) Reports", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("analytics_read")
@with_retry("analytics_read")
def analytics_read(
    action: Annotated[str, Field(description="properties | landing_pages | pages | sources | trend | realtime | report")],
    property_id: Annotated[str | None, Field(default=None, description="Numeric GA4 property id — get it from action='properties'")] = None,
    start: Annotated[str, Field(default="28daysAgo", description="YYYY-MM-DD or GA relative: 28daysAgo, yesterday, today")] = "28daysAgo",
    end: Annotated[str, Field(default="today")] = "today",
    limit: Annotated[int, Field(default=25, ge=1, le=1000)] = 25,
    path_filter: Annotated[str | None, Field(default=None, description="Only landing pages / paths containing this text")] = None,
    dimensions: Annotated[list[str] | None, Field(default=None, description="report: GA4 dimension names (max 9)")] = None,
    metrics: Annotated[list[str] | None, Field(default=None, description="report: GA4 metric names (max 10)")] = None,
    account: Annotated[str | None, Field(default=None, description="Which Workspace's GA: blt (default), deadlift, choco")] = None,
) -> dict:
    """Landing-page performance from GA4, read-only. Start with
    ``properties`` to find the numeric property id, then ``landing_pages``
    (sessions, users, engagement, bounce, key events by landing page),
    ``pages``, ``sources``, ``trend`` by day, ``realtime``, or a free-form
    ``report``. Rates are GA's own figures, never computed here; a metric GA
    did not send is None, never 0; totals appear only when GA sends them.

    Needs the GA4 Data and Admin APIs enabled in that account's Cloud project
    and the account named in IBLU_ANALYTICS plus one re-authorisation; until
    then the exact steps come back instead of data.
    """
    from .tools import analytics as analytics_tools
    return analytics_tools.analytics_read(
        action=action, property_id=property_id, start=start, end=end, limit=limit,
        path_filter=path_filter, dimensions=dimensions, metrics=metrics, account=account,
    )


@mcp.tool(name="get_infra_status", annotations={"title": "Get Infrastructure Status", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
def get_infra_status() -> dict:
    """Fetch the latest infrastructure health from the Drive collector folder.

    Returns a compact summary (``status``, ``summary``, ``generated``) plus
    the raw ``latest.md`` (human-readable) and ``latest.json`` (structured)
    files so callers can either speak the summary or drill into the data.

    ``status`` is derived from host ``ts`` freshness:
    - ``healthy`` — every host reported a fresh timestamp
    - ``degraded`` — at least one host is stale (>24h)
    - ``error`` — no hosts, all stale, or the JSON couldn't be parsed

    Results are cached in-process for 5 minutes. On any failure (folder not
    configured, missing files, Drive API error, JSON parse error) the tool
    returns ``{"error": "..."}`` — no exceptions bubble up to Claude.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    from .tools import infra as infra_tools

    return infra_tools.get_infra_status()


# --------------------------------------------------------------------------- #
# Rules: what Ignas has told Claude, reachable from every chat (HANDOFF §35)
# --------------------------------------------------------------------------- #
@mcp.tool(name="rules_read", annotations={"title": "Read Ignas's Rules for Claude", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
def rules_read(action: str = "list", scope: str = "all", limit: int = 100) -> dict:
    """Ignas's standing rules for how Claude works with him, kept in IBLU.

    ``action``: ``list`` (active rules; ``scope`` all|code|chat|project),
    ``render`` (a paste-ready block for one destination: ``code`` is
    ~/.claude/CLAUDE.md, ``chat`` is claude.ai account preferences,
    ``project`` is a Project's instructions), ``history`` (every row, retired
    ones included). Nothing here writes.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    from .tools import rules as rules_tools

    return rules_tools.rules_read(action=action, scope=scope, limit=limit)


@mcp.tool(name="rules_write", annotations={"title": "Record a Rule or Frustration from Ignas", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False})
@stamped
def rules_write(
    action: str,
    text: str | None = None,
    kind: str = "rule",
    scope: str = "all",
    context: str | None = None,
    rule_id: int | None = None,
    note: str | None = None,
) -> dict:
    """Record what Ignas just told you about how to work with him.

    TRIGGER: any wording that puts "iblu" or "frustration" next to "rule(s)"
    or "update" — "update my rules at iblu", "update iblu rules", "iblu rule:",
    "rule for iblu", "add to my frustrations" — and also "new rule", "remember
    this as a rule", "make it a standing rule", or a correction he says to
    keep. Call this at once with his words verbatim in ``text``, what happened
    in ``context``, and confirm in one line. Do not ask whether to record it
    and do not ask him to rephrase.

    ``action``: ``add`` (``text``; ``kind`` rule|frustration|fact; ``scope``
    all|code|chat|project), ``edit`` (``rule_id`` + new ``text``: supersedes,
    never deletes), ``retire`` (``rule_id``, optional ``note``).

    What happens: a row in IBLU's ``rules`` table (the truth); every Claude
    Code session on the IBLU box reads the active rules at start; the rule is
    appended to his Google Doc of instructions. claude.ai preferences and
    Project fields have no API, so the result names what to paste there.
    Nothing is sent to any person.
    """
    from .tools import rules as rules_tools

    return rules_tools.rules_write(action=action, text=text, kind=kind, scope=scope,
                                   context=context, rule_id=rule_id, note=note)


# --------------------------------------------------------------------------- #
# Server health (callable by Claude when responses look stale/mocked)
# --------------------------------------------------------------------------- #
def _process_memory() -> dict:
    """This process's memory, from /proc. On 2026-11-07 the server grew to
    730 MB in 25 minutes, froze the 4 GB box for ten minutes and was killed by
    the kernel; nothing reported the growth. Now health says it."""
    out: dict = {}
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                key, _, rest = line.partition(":")
                if key in ("VmRSS", "VmHWM"):
                    out["rss_mb" if key == "VmRSS" else "peak_rss_mb"] = int(rest.split()[0]) // 1024
    except OSError:
        pass
    return out


@mcp.tool(name="server_health", annotations={"title": "MCP Server Health Check", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False})
@stamped
@with_google_errors("server_health")
@with_retry("server_health")
def server_health() -> dict:
    """Verify the MCP server is live and authenticated to Google as Ignas.

    Returns `mode` ("live" or "mock"), `dry_run`, `misconfigured_live`, an
    `auth` block ({ok, account, error}) for the PRIMARY account (blt), and an
    `accounts` block reporting the same shape for EVERY configured alias
    (currently blt, deadlift, choco) — each entry also has
    `token_file_exists` so a not-yet-authorized alias is distinguishable from
    a broken one. Call this FIRST whenever a result looks stale, mocked,
    wrong, or contains `_mock: true` — if `mode` is "mock" or `auth.ok` is
    false, the server has lost authentication; tell Ignas in plain language
    and stop. If `mode` is "live" and `auth.ok` is true, the data you just
    received is genuinely from the live account. A failing secondary account
    in `accounts` never means the primary account's data is untrustworthy.

    Returns live data fetched at call time. Always call again for current state; never reuse a previous result. Response includes fetched_at and request_id — report fetched_at to the user.
    """
    from . import db, readstate_worker
    from .google_auth import auth_status, auth_status_by_account

    return {
        "mode": "mock" if settings.use_mock else "live",
        "dry_run": settings.dry_run,
        "misconfigured_live": settings.misconfigured_live,
        "server_time": now_iso(),
        "auth": auth_status(),
        "accounts": auth_status_by_account(),
        "readstate_worker": readstate_worker.snapshot(),
        "database": db.healthcheck(),
        "memory": _process_memory(),
        # What this running process believes — it reads .env only at start,
        # so this, not the file, says whether social_publish posts for real.
        "social_publish": {"dry_run": settings.social_dry_run},
    }


# --------------------------------------------------------------------------- #
# Health endpoint (unauthenticated HTTP) — used by the dashboard status page
# --------------------------------------------------------------------------- #
@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    """Health + mode. Add ?probe=1 to actively verify live Google credentials.

    Without probe, this is cheap (safe for frequent polling). With probe, it
    refreshes the token so you can see immediately whether the server is truly
    able to reach Google as the right account (catches expired/rotated creds).
    """
    body = {
        "status": "ok",
        "service": "iblu-keeper",
        "mode": "mock" if settings.use_mock else "live",
        "dry_run": settings.dry_run,
        "has_google_credentials": settings.has_google_credentials,
        "misconfigured_live": settings.misconfigured_live,
        "server_time": now_iso(),
        "memory": _process_memory(),
        "social_dry_run": settings.social_dry_run,
    }
    if settings.misconfigured_live:
        body["warning"] = (
            "DRY_RUN is false but no usable Google token is present — live tool "
            "calls will FAIL (this is intentional: no silent fake data)."
        )
    from . import db

    # Cheap by default: report only whether a database is configured. The
    # actual connection check runs a query (and can block on a dead server),
    # so it belongs behind ?probe=1 alongside the Google credential check.
    if request.query_params.get("probe"):
        from .google_auth import auth_status

        body["auth"] = auth_status()
        body["database"] = db.healthcheck()
    else:
        body["database"] = {"configured": db.is_configured()}

    from . import readstate_worker

    body["readstate_worker"] = readstate_worker.snapshot()
    return JSONResponse(body)


# --------------------------------------------------------------------------- #
# Ping tap endpoint — unauthenticated by design, like /health.
#
# The link lives in a Chat card on Ignas's phone; the signed token IS the
# authorisation (see pings/tokens.py). Answering must cost exactly one tap, so
# there is no login and no confirmation step.
# --------------------------------------------------------------------------- #
_TAP_PAGE = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
 :root{{color-scheme:light dark}}
 body{{margin:0;min-height:100vh;display:flex;align-items:center;
      justify-content:center;font:600 22px/1.4 system-ui,-apple-system,sans-serif;
      text-align:center;padding:24px;background:#fbfbf9;color:#141413}}
 @media (prefers-color-scheme:dark){{body{{background:#1a1a18;color:#f5f4ee}}}}
 .m{{max-width:22ch}} .s{{font-size:15px;font-weight:400;opacity:.65;margin-top:10px}}
</style>
<div class="m">{message}<div class="s">{sub}</div></div>"""


def _tap_response(message: str, sub: str = "", status: int = 200, title: str = "Saved"):
    return HTMLResponse(
        _TAP_PAGE.format(title=title, message=message, sub=sub), status_code=status
    )


@mcp.custom_route("/q/{token}", methods=["GET"])
async def ping_tap(request: Request) -> HTMLResponse:
    """Record one tapped answer and show a one-line confirmation."""
    from . import db
    from .pings import answers
    from .pings.tokens import InvalidToken

    token = request.path_params.get("token", "")
    try:
        with db.get_conn() as conn:
            result = answers.record_tap(conn, token)
    except InvalidToken as exc:
        # Expired or forged — never say which, and never offer a retry link.
        logger.info("tap rejected: %s", exc)
        return _tap_response(
            "Link expired",
            "Reply in the Chat thread instead.",
            status=410,
            title="Expired",
        )
    except answers.UnknownPing as exc:
        logger.warning("tap for a missing ping: %s", exc)
        return _tap_response(
            "That check is gone",
            "Nothing was recorded.",
            status=410,
            title="Gone",
        )
    except Exception:
        # A 500 here means a lost answer and a broken-looking phone page.
        logger.exception("tap failed unexpectedly")
        return _tap_response(
            "Couldn't save that",
            "Try again, or reply in the thread.",
            status=503,
            title="Error",
        )

    if result.get("qid") == "daycard":
        if result["key"] == "A":
            n = result.get("confirmed") or 0
            sub = (
                f"Confirmed {n} block(s). The Secretary calendar updates at the next analyst run."
                if n else "Already up to date — nothing left to confirm."
            )
        else:
            sub = "Reply in this thread with what was wrong."
        return _tap_response(f"✓ Saved — {result['label']}", sub)

    if result.get("qid") == "stage":
        if result["moved"]:
            sub = "That rung is a Gain. It opens next Friday's review."
        elif result["superseded"]:
            sub = "Already recorded at that stage."
        else:
            sub = "Noted — the stage is confirmed, not guessed."
        return _tap_response(f"✓ {result['label']}", sub)

    sub = "Updated your earlier answer." if result["superseded"] else ""
    if result.get("qid") == "attended":
        # This tap does not rebuild the day itself (analyst/blocks.py only
        # reads it on the next reconstruct) — say so, or the Secretary
        # calendar looking unchanged right after tapping reads as a bug.
        note = "The Secretary calendar updates at the next analyst run."
        sub = f"{sub} {note}".strip() if sub else note
    return _tap_response(f"✓ Saved — {result['key']} · {result['label']}", sub)


# --------------------------------------------------------------------------- #
# Google Chat app endpoint — where card taps land once IBLU posts as an app
# rather than through a webhook. A webhook card can only open a URL, which on
# the Gmail/Chat iPhone app means a browser and Google's "Redirect Notice"
# before every answer; an app card's buttons post back here and the card is
# updated in place. Verification, dispatch and the never-500 rule live in
# chat_app_route.py / chat_app.py.
# --------------------------------------------------------------------------- #
from .chat_app_route import chat_events  # noqa: E402

mcp.custom_route("/chat/events", methods=["POST"])(chat_events)


@mcp.custom_route("/icon.png", methods=["GET"])
async def icon(_request: Request) -> Response:
    """The Chat app's avatar. Google needs an https URL for it."""
    from pathlib import Path

    data = (Path(__file__).parent / "static" / "icon.png").read_bytes()
    return Response(data, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@mcp.custom_route("/media/{token}/{name}", methods=["GET", "HEAD"])
async def social_media(request: Request) -> Response:
    """Rendered post JPGs for Meta to fetch (social_publish). Public by design:
    Instagram needs a public URL. The 32-character random token is the only
    key; there is no listing — anything not an exact file is a bare 404."""
    from starlette.responses import FileResponse

    from .tools import social_publish as social_tools

    path = social_tools.media_file(request.path_params.get("token", ""),
                                   request.path_params.get("name", ""))
    if path is None:
        return PlainTextResponse("not found", status_code=404)
    return FileResponse(path, media_type="image/jpeg")


# --------------------------------------------------------------------------- #
# The personal feed (HANDOFF §37). A private page: signed in once per device
# with a short-lived code from the box (feed/access.py), then a cookie.
# --------------------------------------------------------------------------- #
_FEED_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; img-src https: 'self'; style-src 'unsafe-inline'; "
        "script-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; "
        "frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def _feed_cookie(response: Response) -> Response:
    from .feed import access

    response.set_cookie(
        access.COOKIE, access.session_value(), max_age=access.COOKIE_MAX_AGE,
        path="/feed", secure=True, httponly=True, samesite="lax",
    )
    return response


@mcp.custom_route("/feed", methods=["GET"])
async def feed_page(request: Request) -> Response:
    from . import db
    from .feed import access, page

    if not access.is_signed_in(request.cookies.get(access.COOKIE)):
        return HTMLResponse(page.render_sign_in(), status_code=401, headers=_FEED_HEADERS)
    try:
        with db.get_conn() as conn:
            day, rows = page.deck(conn)
    except Exception:  # noqa: BLE001 - a broken evening read must say so, plainly
        logger.exception("feed: the deck could not be read")
        return HTMLResponse("The feed could not be loaded.", status_code=503, headers=_FEED_HEADERS)
    # Each visit renews the cookie, so a device he uses never signs itself out.
    return _feed_cookie(HTMLResponse(page.render(day, rows), headers=_FEED_HEADERS))


@mcp.custom_route("/feed/signin", methods=["POST"])
async def feed_sign_in(request: Request) -> Response:
    from starlette.responses import RedirectResponse

    from .feed import access, page

    form = await request.form()
    result = access.check_code(str(form.get("code") or ""))
    if result == "ok":
        return _feed_cookie(RedirectResponse("/feed", status_code=303))
    message = ("Too many wrong codes. Wait ten minutes." if result == "wait"
               else "That code is not right, or it is too old.")
    return HTMLResponse(page.render_sign_in(message),
                        status_code=429 if result == "wait" else 401, headers=_FEED_HEADERS)


@mcp.custom_route("/", methods=["GET"])
async def root(_request: Request) -> PlainTextResponse:
    return PlainTextResponse("iblu-keeper MCP server. See /health.")


def build_app():
    """Build the Starlette ASGI app (MCP over streamable-HTTP + OAuth +
    Cache-Control: no-store on every response).
    """
    return mcp.http_app(middleware=[Middleware(_NoStoreMiddleware)])


# ASGI entrypoint for `uvicorn iblu_keeper.server:app`
app = build_app()

# Kick off the Chat read-state Pub/Sub worker (idempotent, silent no-op in
# DRY_RUN / when GCP_PROJECT_ID is not set). Registers the Workspace Events
# subscription if none is live, then streams events into the in-memory cache
# consulted by chat.list_unread.
from . import readstate_worker  # noqa: E402

readstate_worker.start_worker()


def main() -> None:
    import uvicorn

    if settings.use_mock:
        logger.warning(
            "Running in MOCK mode (DRY_RUN=true). Tools return FAKE data — "
            "set DRY_RUN=false for live Google access."
        )
    elif settings.misconfigured_live:
        logger.error(
            "DRY_RUN=false but no usable Google token "
            "(client_id set=%s, token file present=%s). Live tool calls will "
            "FAIL until a valid token exists. Run scripts/connect_google.py.",
            bool(settings.google_oauth_client_id),
            settings.has_google_credentials,
        )
    else:
        # Proactively verify credentials at startup so problems are visible in
        # logs immediately, not on the first user tool call.
        from .google_auth import auth_status

        status = auth_status()
        if status["ok"]:
            logger.info("LIVE mode — Google credentials OK (account=%s).", status["account"])
        else:
            logger.error("LIVE mode but credentials NOT working: %s", status["error"])

    uvicorn.run(
        "iblu_keeper.server:app",
        host=settings.mcp_host,
        port=settings.mcp_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
