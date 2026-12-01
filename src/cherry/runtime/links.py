"""Web links in a reply: found, checked, and opened only when the user says yes."""

import html
import re
from urllib.parse import urlsplit

_URL = re.compile(r"https?://[^\s<>\"'`\[\]{}|\\^]+", re.IGNORECASE)
_TRAILING = ".,;:!?)"
MAXIMUM_LENGTH = 600
YES_WORDS = {
    "yes",
    "yes please",
    "yeah",
    "yep",
    "yup",
    "sure",
    "ok",
    "okay",
    "open",
    "open it",
    "open the link",
    "yes open it",
    "do it",
    "go ahead",
}


def is_safe(url: str) -> bool:
    """An ordinary web address, with nothing that disguises where it goes."""

    if len(url) > MAXIMUM_LENGTH or not url.isascii():
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    # "name@host" and punycode make one site look like another.
    return bool(
        parts.scheme in {"http", "https"}
        and host
        and "@" not in parts.netloc
        and "xn--" not in host
        and "." in host
    )


def find_links(text: str, limit: int = 3) -> list[str]:
    links: list[str] = []
    for match in _URL.finditer(text):
        url = match[0].rstrip(_TRAILING)
        if is_safe(url) and url not in links:
            links.append(url)
    return links[:limit]


def site_name(url: str) -> str:
    return (urlsplit(url).hostname or url).removeprefix("www.")


def as_rich_text(text: str) -> str:
    """The reply escaped for display, with only the checked addresses clickable."""

    safe = set(find_links(text, limit=20))
    pieces: list[str] = []
    end = 0
    for match in _URL.finditer(text):
        url = match[0].rstrip(_TRAILING)
        if url not in safe:
            continue
        pieces.append(html.escape(text[end : match.start()]))
        shown = html.escape(url)
        pieces.append(f'<a href="{shown}" style="color:#8fd0ff">{shown}</a>')
        end = match.start() + len(url)
    pieces.append(html.escape(text[end:]))
    return "".join(pieces).replace("\n", "<br>")


def without_links(text: str) -> str:
    """For speech: nobody wants a web address read aloud."""

    return _URL.sub("the link on screen", text)


def means_yes(text: str) -> bool:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split()) in YES_WORDS
