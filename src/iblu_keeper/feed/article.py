"""Read the page a candidate links to — the author's own words, as text.

The strict pass must judge what the author wrote, not a headline. Pages are
fetched only for candidates that survived the first pass.

The URLs come from strangers, so the fetch refuses anything that is not plain
http(s) to a public address, never follows a redirect to one that is not, and
stops reading at a fixed size.
"""

from __future__ import annotations

import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests

MAX_BYTES = 1_500_000
MAX_CHARS = 12_000
MAX_REDIRECTS = 4
TIMEOUT = 20
USER_AGENT = "Mozilla/5.0 (compatible; personal-feed-reader/0.1)"

_SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside"}
_BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "blockquote", "pre", "section"}


class Unreadable(Exception):
    """The page could not be fetched or held no text. Never a silent empty."""


def is_public(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except OSError:
        return False
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            return False
    return bool(infos)


_MAIN = {"article", "main"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.main_parts: list[str] = []  # what sits inside <article> or <main>
        self.skipping = 0
        self.in_main = 0
        self.image = ""

    def _add(self, piece: str) -> None:
        self.parts.append(piece)
        if self.in_main:
            self.main_parts.append(piece)

    def handle_starttag(self, tag, attrs):
        if tag == "meta" and not self.image:
            a = dict(attrs)
            if (a.get("property") or a.get("name")) in ("og:image", "twitter:image"):
                self.image = (a.get("content") or "").strip()
        if tag in _MAIN:
            self.in_main += 1
        if tag in _SKIP:
            self.skipping += 1
        elif tag in _BLOCK:
            self._add("\n")

    def handle_endtag(self, tag):
        if tag in _MAIN and self.in_main:
            self.in_main -= 1
        if tag in _SKIP and self.skipping:
            self.skipping -= 1
        elif tag in _BLOCK:
            self._add("\n")

    def handle_data(self, data):
        if not self.skipping:
            self._add(data)


def _clean(parts: list[str]) -> str:
    lines = [" ".join(line.split()) for line in "".join(parts).splitlines()]
    return "\n".join(line for line in lines if line)


def parse_html(html: str) -> tuple[str, str]:
    """(text, image). The text is the page's <article> or <main> when it has
    one with something in it: that is the author's part, without the menus."""
    parser = _Text()
    parser.feed(html)
    main = _clean(parser.main_parts)
    text = main if len(main) >= 200 else _clean(parser.parts)
    image = parser.image if parser.image.startswith("https://") else ""
    return text, image


def html_to_text(html: str) -> str:
    return parse_html(html)[0]


def fetch_text(url: str, *, get=requests.get, public=is_public) -> str:
    """The page's readable text, cut to `MAX_CHARS`. Raises `Unreadable`."""
    return fetch_page(url, get=get, public=public)[0]


def fetch_page(url: str, *, get=requests.get, public=is_public) -> tuple[str, str]:
    """(text, image address) of a page. Raises `Unreadable`."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        if not public(current):
            raise Unreadable("not a public http(s) address")
        try:
            response = get(current, timeout=TIMEOUT, stream=True, allow_redirects=False,
                           headers={"User-Agent": USER_AGENT})
        except requests.RequestException as exc:
            raise Unreadable(type(exc).__name__) from None
        if response.status_code in (301, 302, 303, 307, 308):
            target = response.headers.get("Location")
            response.close()
            if not target:
                raise Unreadable("redirect without a target")
            current = urljoin(current, target)
            continue
        break
    else:
        raise Unreadable("too many redirects")

    if response.status_code != 200:
        raise Unreadable(f"HTTP {response.status_code}")
    kind = response.headers.get("Content-Type", "")
    if "html" not in kind and "text/plain" not in kind:
        raise Unreadable(f"not a text page ({kind.split(';')[0] or 'unknown type'})")
    raw = b""
    for chunk in response.iter_content(65536):
        raw += chunk
        if len(raw) >= MAX_BYTES:
            break
    response.close()
    decoded = raw.decode(response.encoding or "utf-8", errors="replace")
    text, image = (decoded, "") if "text/plain" in kind else parse_html(decoded)
    if len(text) < 200:
        raise Unreadable("no readable text (a script-only page, or a paywall)")
    if image:
        image = urljoin(current, image)
    return text[:MAX_CHARS], image
