"""Ask a model through Claude Code on this box — the subscription, not the API.

Ignas's decision (brief of 2026-12-28): judging runs through Claude Code on
the subscription he already pays for, not through paid API calls. So this
never lets `ANTHROPIC_API_KEY` reach the child process: with that variable
set, Claude Code bills the API and the measurement's "cost: 0" would be false.

Unattended use needs `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`).
An interactive login on the box expires and cannot renew itself.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile

BINARY = os.environ.get("CLAUDE_CODE_BIN", "claude")
TIMEOUT = 600


class ClaudeCodeError(Exception):
    pass


class NotSignedIn(ClaudeCodeError):
    """Claude Code has no usable login. Only Ignas can fix that."""


def child_env(env: dict | None = None) -> dict:
    out = dict(os.environ if env is None else env)
    out.pop("ANTHROPIC_API_KEY", None)
    out.pop("ANTHROPIC_AUTH_TOKEN", None)
    return out


def read_result(stdout: str) -> tuple[str, dict]:
    """Claude Code's `--output-format json` result as (text, usage)."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        raise ClaudeCodeError(f"unreadable output: {stdout[:200]!r}") from None
    text = str(data.get("result") or "")
    if data.get("is_error"):
        lowered = text.lower()
        if "authenticate" in lowered or "auth login" in lowered or "not logged in" in lowered:
            raise NotSignedIn(text[:300])
        raise ClaudeCodeError(text[:300] or "Claude Code reported an error")
    usage = data.get("usage") or {}
    return text, {
        "calls": 1,
        "input_tokens": int(usage.get("input_tokens") or 0)
        + int(usage.get("cache_creation_input_tokens") or 0)
        + int(usage.get("cache_read_input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        # What the same call would have cost on the API. Not money spent.
        "api_equivalent_usd": float(data.get("total_cost_usd") or 0),
        "seconds": round(float(data.get("duration_ms") or 0) / 1000, 1),
    }


def ask(prompt: str, *, system: str, model: str, run=subprocess.run) -> tuple[str, dict]:
    """One question, no tools, no connectors, nothing saved. Raises on failure."""
    command = [
        BINARY, "-p", "--model", model, "--system-prompt", system,
        "--tools", "", "--strict-mcp-config", "--setting-sources", "",
        "--no-session-persistence", "--output-format", "json",
    ]
    # An empty folder: no project CLAUDE.md, no hooks, nothing to read.
    with tempfile.TemporaryDirectory(prefix="feed-judge-") as cwd:
        try:
            done = run(command, input=prompt, capture_output=True, text=True,
                       timeout=TIMEOUT, cwd=cwd, env=child_env())
        except FileNotFoundError:
            raise ClaudeCodeError(f"{BINARY} is not installed on this box") from None
        except subprocess.TimeoutExpired:
            raise ClaudeCodeError(f"no answer within {TIMEOUT} seconds") from None
    if not (done.stdout or "").strip():
        raise ClaudeCodeError((done.stderr or "no output")[:300])
    return read_result(done.stdout)


def add_usage(total: dict, usage: dict) -> dict:
    for key, value in usage.items():
        total[key] = round(total.get(key, 0) + value, 4)
    return total
