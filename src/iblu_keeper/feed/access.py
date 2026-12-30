"""Who may open the feed: one person, signed in once per device.

    python -m iblu_keeper.feed.access        # print a sign-in code

The feed is a private page on a public address. A device signs in once with a
short-lived code printed on the box; after that a cookie keeps it signed in.
Nothing is stored: both the code and the cookie are derived from
`PING_SIGNING_SECRET`, so changing that secret signs every device out.

An iPhone home-screen icon keeps its own cookies, apart from Safari's, so the
code is typed into the page opened FROM THE ICON.
"""

from __future__ import annotations

import hashlib
import hmac
import time

from ..config import settings

COOKIE = "iblu_feed"
COOKIE_MAX_AGE = 400 * 24 * 3600  # browsers cap a cookie's life at about this
CODE_LIFE = 600                   # seconds; a code also works in the window after its own
MAX_FAILURES = 5                  # per CODE_LIFE, across everyone, then all sign-ins wait

_failures: list[float] = []


def _mac(label: str) -> bytes:
    secret = settings.ping_signing_secret
    if not secret:
        raise RuntimeError("PING_SIGNING_SECRET is not set; the feed cannot be opened")
    return hmac.new(secret.encode("utf-8"), label.encode("utf-8"), hashlib.sha256).digest()


def session_value() -> str:
    return _mac("feed-session-v1").hex()


def is_signed_in(cookie_value: str | None) -> bool:
    try:
        return bool(cookie_value) and hmac.compare_digest(cookie_value, session_value())
    except RuntimeError:
        return False


def code_at(moment: float) -> str:
    window = int(moment // CODE_LIFE)
    number = int.from_bytes(_mac(f"feed-code:{window}")[:8], "big") % 100_000_000
    return f"{number:08d}"


def check_code(given: str, now: float | None = None) -> str:
    """'ok', 'wrong' or 'wait'. Too many wrong codes and every attempt waits."""
    now = time.time() if now is None else now
    _failures[:] = [t for t in _failures if now - t < CODE_LIFE]
    if len(_failures) >= MAX_FAILURES:
        return "wait"
    digits = "".join(ch for ch in (given or "") if ch.isdigit())
    try:
        good = any(hmac.compare_digest(digits, code_at(now - back)) for back in (0, CODE_LIFE))
    except RuntimeError:
        good = False
    if not good:
        _failures.append(now)
        return "wrong"
    return "ok"


def main() -> int:  # pragma: no cover - prints a live credential
    if settings.use_mock:
        print("refusing in mock mode (DRY_RUN=true)")
        return 1
    now = time.time()
    left = int(CODE_LIFE - now % CODE_LIFE) + CODE_LIFE
    code = code_at(now)
    print(f"Sign-in code: {code[:4]} {code[4:]}  (works for the next {left // 60} minutes)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
