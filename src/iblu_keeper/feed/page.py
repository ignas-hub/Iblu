"""The feed as he sees it: one post per phone screen, and then it ends.

His decisions of 2026-12-28 that this page carries: at most 15 posts a day and
no more; one post per screen; the author's own words are the post and can be
read inside the feed; every post says what the author sells and links to the
original; anything a model wrote is tagged and stays closed until tapped.

Not here yet, and not faked: the daily post of his own, the energised /
neutral / drained tap, and the save button.

Everything shown was written by strangers, so every piece is escaped, links
are http(s) only, and pictures load without sending where they are shown.
"""

from __future__ import annotations

from html import escape

DECK_SIZE = 15
KIND_LABEL = {
    "failure_story": "Builder story",
    "ordinary_day": "An ordinary day",
    "admirable_product": "Product",
    "fun": "Fun",
}


def deck(conn) -> tuple[str | None, list[dict]]:
    """The newest complete day that has passed posts, and up to 15 of them.

    The order is fixed for the day: posts on his path first, then the kinds
    taken in turn so one kind cannot fill the deck.
    """
    rows = conn.execute(
        """
        WITH newest AS (
            -- The newest day collected is still filling up (a post is taken
            -- once it is twelve hours old), so the deck is the day before it.
            SELECT max((published_at AT TIME ZONE 'Europe/Zagreb')::date) AS d FROM feed_candidates
        ), day AS (
            SELECT max((c.published_at AT TIME ZONE 'Europe/Zagreb')::date) AS d
            FROM feed_candidates c, newest
            WHERE c.pass2 = 'pass' AND c.meta ? 'excerpt'
              AND (c.published_at AT TIME ZONE 'Europe/Zagreb')::date < newest.d
        )
        SELECT c.id, c.url, c.author, c.title, c.source, c.meta, c.pass2_report AS report,
               (c.published_at AT TIME ZONE 'Europe/Zagreb')::date AS day
        FROM feed_candidates c, day
        WHERE c.pass2 = 'pass' AND c.meta ? 'excerpt'
          AND (c.published_at AT TIME ZONE 'Europe/Zagreb')::date = day.d
        ORDER BY (c.pass2_report ->> 'on_his_path')::boolean DESC,
                 (c.meta ->> 'points')::int DESC NULLS LAST, c.id
        """
    ).fetchall()
    if not rows:
        return None, []
    return str(rows[0]["day"]), take_in_turn(rows)[:DECK_SIZE]


def take_in_turn(rows: list[dict]) -> list[dict]:
    on_path = [r for r in rows if (r["report"] or {}).get("on_his_path")]
    rest = [r for r in rows if not (r["report"] or {}).get("on_his_path")]
    by_kind: dict[str, list[dict]] = {}
    for row in rest:
        by_kind.setdefault((row["report"] or {}).get("kind") or "", []).append(row)
    mixed = []
    while any(by_kind.values()):
        for kind in list(by_kind):
            if by_kind[kind]:
                mixed.append(by_kind[kind].pop(0))
    return on_path + mixed


def _link(url: str | None) -> str:
    url = (url or "").strip()
    return escape(url, quote=True) if url.startswith(("https://", "http://")) else ""


def _paragraphs(text: str) -> str:
    return "".join(f"<p>{escape(line)}</p>" for line in (text or "").splitlines() if line.strip())


def preview(excerpt: str, limit: int = 700) -> str:
    """The card's first lines: from the first real sentence on. Many pages
    open with menu words ("Follow", "Add to collection") before the author
    starts; "Read" still shows everything the feed holds."""
    lines = [line for line in (excerpt or "").splitlines() if line.strip()]
    for index, line in enumerate(lines):
        if len(line) >= 80:
            return "\n".join(lines[index:])[:limit]
    return "\n".join(lines)[:limit]


def card(row: dict, position: int, total: int) -> str:
    meta, report = row["meta"] or {}, row["report"] or {}
    image = meta.get("image") or ""
    picture = (
        f'<img class="pic" src="{escape(image, quote=True)}" alt="" loading="lazy" '
        'referrerpolicy="no-referrer">'
        if image.startswith("https://") else '<div class="pic none"></div>'
    )
    link = _link(row["url"])
    original = f'<a class="orig" href="{link}" target="_blank" rel="noopener noreferrer">Original</a>' if link else ""
    excerpt = meta.get("excerpt") or ""
    return f"""
<section class="card">
  {picture}
  <div class="body">
    <div class="top"><span class="kind">{escape(KIND_LABEL.get(report.get("kind"), ""))}</span>
      <span class="count">{position} / {total}</span></div>
    <h2>{escape(row["title"] or "")}</h2>
    <div class="by">{escape(row["author"] or "")} · {escape(meta.get("domain") or "")}</div>
    <div class="text">{_paragraphs(preview(excerpt))}</div>
    <div class="sells"><b>Sells:</b> {escape(report.get("sells") or "")}</div>
    <div class="row">
      <button type="button" onclick="openRead({position})">Read</button>
      {original}
      <details class="ai"><summary>AI note</summary>
        <div>Written by AI, not by the author: {escape(report.get("why") or "")}</div></details>
    </div>
  </div>
  <template id="full-{position}"><h2>{escape(row["title"] or "")}</h2>{_paragraphs(excerpt)}
    <p class="cut">This is the part of the author's text the feed holds. {original}</p></template>
</section>"""


STYLE = """
:root{color-scheme:dark}*{box-sizing:border-box}
html,body{margin:0;height:100%;background:#0e0e0d;color:#f3f1ea;
 font:17px/1.45 -apple-system,system-ui,sans-serif;-webkit-text-size-adjust:100%}
main{height:100dvh;overflow-y:scroll;scroll-snap-type:y mandatory;overscroll-behavior:none}
.card{height:100dvh;scroll-snap-align:start;scroll-snap-stop:always;display:flex;flex-direction:column;overflow:hidden}
.pic{width:100%;height:38dvh;object-fit:cover;background:#1c1c1a;flex:none}
.pic.none{height:14dvh;background:linear-gradient(135deg,#2a2a26,#16161a)}
.body{flex:1;min-height:0;display:flex;flex-direction:column;padding:14px 18px calc(14px + env(safe-area-inset-bottom))}
.top{display:flex;justify-content:space-between;font-size:13px;opacity:.7;text-transform:uppercase;letter-spacing:.06em}
h2{font-size:22px;line-height:1.2;margin:8px 0 4px}
.by{font-size:14px;opacity:.6;margin-bottom:8px}
.text{flex:1;min-height:0;overflow:hidden;-webkit-mask-image:linear-gradient(#000 70%,transparent)}
.text p{margin:0 0 .6em}
.sells{font-size:15px;margin:8px 0;padding:8px 10px;background:#1c1c1a;border-radius:10px}
.row{display:flex;gap:10px;align-items:flex-start;flex-wrap:wrap}
button,.orig{font:inherit;font-size:15px;color:#0e0e0d;background:#f3f1ea;border:0;border-radius:999px;padding:8px 18px;text-decoration:none}
.orig{background:#2a2a26;color:#f3f1ea}
.ai{font-size:13px;opacity:.75;flex-basis:100%}.ai summary{cursor:pointer}
.end{align-items:center;justify-content:center;text-align:center;padding:24px}
.end b{font-size:26px;display:block;margin-bottom:8px}.end span{opacity:.6}
#read{position:fixed;inset:0;background:#0e0e0d;overflow-y:auto;padding:18px 18px 80px;display:none;z-index:5}
#read.on{display:block}#read p{margin:0 0 .8em}#read .cut{opacity:.6;font-size:14px}
#close{position:fixed;right:14px;bottom:calc(14px + env(safe-area-inset-bottom));z-index:6;display:none}
#read.on + #close{display:block}
form{display:flex;flex-direction:column;gap:12px;max-width:280px;margin:30dvh auto 0;padding:0 18px;text-align:center}
input{font:inherit;font-size:26px;text-align:center;letter-spacing:.12em;padding:10px;border-radius:12px;border:1px solid #444;background:#1c1c1a;color:inherit}
.err{color:#ff9d8a;font-size:15px}
"""

SCRIPT = """
function openRead(n){var r=document.getElementById('read');
 r.innerHTML=document.getElementById('full-'+n).innerHTML;r.scrollTop=0;r.classList.add('on');}
function closeRead(){document.getElementById('read').classList.remove('on');}
"""

HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Feed">
<meta name="robots" content="noindex,nofollow"><meta name="referrer" content="no-referrer">
<link rel="apple-touch-icon" href="/icon.png">
<title>Feed</title><style>{style}</style></head><body>"""


def render(day: str | None, rows: list[dict]) -> str:
    head = HEAD.format(style=STYLE)
    if not rows:
        return (head + '<main><section class="card end"><div><b>Nothing yet</b>'
                "<span>No post has passed the judging so far.</span></div></section></main></body></html>")
    cards = "".join(card(row, n, len(rows)) for n, row in enumerate(rows, start=1))
    short = "" if len(rows) >= DECK_SIZE else f" Only {len(rows)} passed; nothing was added to fill the rest."
    end = (f'<section class="card end"><div><b>That is all for today</b>'
           f"<span>{len(rows)} posts, published {escape(day or '')}.{short}</span></div></section>")
    return (f'{head}<main>{cards}{end}</main><div id="read"></div>'
            f'<button id="close" type="button" onclick="closeRead()">Close</button>'
            f"<script>{SCRIPT}</script></body></html>")


def render_sign_in(message: str = "") -> str:
    error = f'<div class="err">{escape(message)}</div>' if message else ""
    return (HEAD.format(style=STYLE) +
            '<form method="post" action="/feed/signin"><b>Feed</b>'
            '<input name="code" inputmode="numeric" autocomplete="one-time-code" '
            'placeholder="code" maxlength="9" autofocus>'
            f'{error}<button type="submit">Sign in</button></form></body></html>')
