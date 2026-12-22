"""One attached file: its download from GitHub's own hosts, and its text as the AI may
read it.

The job attachments downloads the file, capped in size, and tells an image by its first
bytes and a text by its encoding; what it keeps of a text is UTF-8, the start and the
end of a long one. Before the AI reads the text, what hides in it and what looks like a
secret goes (cleaned). Which files an issue has, and attachments.md, are in
attachments.py; decisions 0033 and 0034 say why a file comes to the AI this way.
"""

from __future__ import annotations

import codecs
import http.client
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from .answer import LABELED_HEX, NAMED_DIGEST, looks_secret
from .cleaning import EMAIL
from .issues import Visible

# The most characters of a file that the AI reads, as of every text in issue.md: all of
# a shorter one, and the start and the end of a longer one, half of them each, as a log
# says at its start what runs and at its end what broke.
MOST_CHARACTERS = 20_000
# How far a part of a longer file may give way to a whole row, so that no row, and no
# token in it, is cut in two.
LONGEST_ROW = 1_000
# The most bytes of a text file that the job reads: the largest file, other than a
# picture or a video, that GitHub lets anyone attach, so that the end of each is
# known. Of one that is larger all the same, the AI reads its start alone.
MOST_MEGABYTES = 25
MOST_BYTES = MOST_MEGABYTES * 1024 * 1024
# The kinds of images that the engines open, by the bytes that each starts with,
# and the end of the name of the file that the job gives it; WebP, whose start has
# its size in between, is in image_suffix. No SVG, which is a document that may
# hold scripts, and nothing that only its name calls an image.
IMAGE_STARTS = {
    b"\x89PNG\r\n\x1a\n": ".png",
    b"\xff\xd8\xff": ".jpg",
    b"GIF87a": ".gif",
    b"GIF89a": ".gif",
}
# Seconds for each download, after which it counts as failed.
TIMEOUT = 20
# Seconds before a download that GitHub failed for a moment runs once more.
RETRY_WAIT = 2
# The hosts that a download may reach: github.com, where every link of an
# attachment points, and the hosts of GitHub's storage, to which it sends it on: a
# text file to objects, and an image of a public repository to GitHub's bucket at
# Amazon, which the Content-Security-Policy of github.com names among its own.
START_HOST = "github.com"
STORAGE_HOSTS = (
    "objects.githubusercontent.com",
    "private-user-images.githubusercontent.com",
    "user-images.githubusercontent.com",
    "github-production-user-asset-6210df.s3.amazonaws.com",
)
MOST_REDIRECTS = 3
# The characters of an address that GitHub links as they are written: any other,
# such as a backslash, a space, a character outside ASCII or a control character,
# it percent-encodes, so that the page links another address than the text holds.
LINKED_AS_WRITTEN = re.compile(r"[A-Za-z0-9!#$%&'()*+,\-./:;=?@_~]++")

# How a file in UTF-16 starts, as PowerShell of Windows writes one for `> log.txt`.
UTF_16_STARTS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
# The character in the place of bytes that are no UTF-8, such as a degree sign of
# another encoding in a log, and the most of them in a text: one in so many characters.
NOT_UTF_8 = "\ufffd"
CHARACTERS_FOR_ONE = 10

# The escape sequences of a terminal, which colour a log, and the control
# characters, which no text shows, but tabs and line breaks.
TERMINAL_ESCAPE = re.compile(r"\x1b\[[0-9;?]{0,32}[ -/]{0,4}[@-~]")
UNSHOWN_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# A private key as PEM, up to its end where one follows before any other such line. Its
# rows alone would lose only those that look like a key, not the short last one.
PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"
    r"(?:(?:(?!-----)[\s\S])*+-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----)?+"
)
# A word that could be a token or a key, which looks_secret judges, and a character of
# one.
WORD = re.compile(r"[\w+/=-]+")
WORD_CHARACTER = re.compile(r"[\w+/=-]")
SECRET_NOTE = "[secret]"
EMAIL_NOTE = "[e-mail address]"


class Redirects(urllib.request.HTTPRedirectHandler):
    """Follows GitHub to its storage alone: a redirect to any other host, or one
    without TLS, ends the download. The token is never sent on, as urllib sends no
    header that the request added with add_unredirected_header."""

    max_redirections = MOST_REDIRECTS

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        target = urlsplit(newurl)
        if target.scheme != "https" or target.hostname not in STORAGE_HOSTS:
            raise AttachmentError(
                f"GitHub sent the download on to {target.hostname or newurl}, "
                "none of its hosts for attachments"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class AttachmentError(Exception):
    """A download that failed, with the reason that attachments.md names, and whether
    it failed for a moment, so that it may run once more."""

    def __init__(self, reason: str, *, passing: bool = False) -> None:
        super().__init__(reason)
        self.passing = passing


def opener() -> Callable[..., Any]:
    """What opens a request: urllib's, with the redirects of Redirects."""
    return urllib.request.build_opener(Redirects).open


def download(url: str, token: str, most: int = MOST_BYTES) -> tuple[bytes, bool]:
    """The first `most` bytes of an attached file, and whether it has more.

    Only a link to github.com, or the older link of an image to GitHub's storage,
    starts a download, and the token, which a private repository needs, goes to
    github.com alone. An address with a character that a link holds only
    percent-encoded starts none, and every error of the request is an
    AttachmentError, so that no address can end the job. A download that GitHub
    failed for a moment runs once more, as every other read of GitHub does.
    """
    if not LINKED_AS_WRITTEN.fullmatch(url):
        raise AttachmentError("the link holds a character that GitHub encodes")
    host = urlsplit(url).hostname
    if host not in (START_HOST, *STORAGE_HOSTS) or not url.startswith("https://"):
        raise AttachmentError(f"{url} is no link to {START_HOST}")
    request = urllib.request.Request(url, headers={"User-Agent": "issue-assistant"})
    if token and host == START_HOST:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        return answer_to(request, most)
    except AttachmentError as error:
        if not error.passing:
            raise
    time.sleep(RETRY_WAIT)
    return answer_to(request, most)


def answer_to(request: urllib.request.Request, most: int) -> tuple[bytes, bool]:
    """What GitHub answers to one request of a download."""
    try:
        with opener()(request, timeout=TIMEOUT) as response:
            data: bytes = response.read(most + 1)
    except urllib.error.HTTPError as error:
        raise AttachmentError(
            f"GitHub answered {error.code}",
            passing=error.code >= 500 or error.code == 429,
        ) from error
    except (
        urllib.error.URLError,
        OSError,
        http.client.HTTPException,
        ValueError,
    ) as error:
        # An address that urllib can't send, such as one with a port that is no
        # number, fails before it sends anything, as one that GitHub doesn't answer.
        # One that ran out of time doesn't run again: a few of them would take the
        # minutes of the job.
        reason = getattr(error, "reason", error)
        raise AttachmentError(
            f"no answer: {error}",
            passing=isinstance(error, OSError) and not isinstance(reason, TimeoutError),
        ) from error
    return data[:most], len(data) > most


def image_suffix(data: bytes) -> str | None:
    """The end of the name of an image of a kind that the engines open, by the
    bytes that it starts with; None for any other file."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return next(
        (suffix for start, suffix in IMAGE_STARTS.items() if data.startswith(start)),
        None,
    )


def decoded(data: bytes, cut: bool) -> str | None:
    """The text of a file, or None for one that is none.

    A text is UTF-8, or UTF-16 that says so at its start, as PowerShell writes it.
    Bytes that are no UTF-8, such as one of an older encoding in a log, show as
    NOT_UTF_8 while the rest is text, so that they don't take the whole log with them;
    a file with more of them, or with a null character, as almost every binary file
    has, is none. A file that the download cut may end within a character, which goes.
    """
    wide = data.startswith(UTF_16_STARTS)
    decoder = codecs.getincrementaldecoder("utf-16" if wide else "utf-8-sig")(
        errors="strict" if wide else "replace"
    )
    try:
        text = str(decoder.decode(data, final=not cut))
    except UnicodeDecodeError:
        return None
    if "\x00" in text or CHARACTERS_FOR_ONE * text.count(NOT_UTF_8) > len(text):
        return None
    return text


def start_and_end(text: str, cut: bool) -> tuple[str, str]:
    """What the AI reads of the text of a file: all of it and no end, up to
    MOST_CHARACTERS; the start and the end of a longer one; and the start alone of one
    that the download `cut`, whose end nobody knows."""
    if len(text) <= MOST_CHARACTERS:
        return text, ""
    size = MOST_CHARACTERS if cut else MOST_CHARACTERS // 2
    start = text[: whole_row(text, range(size, size - LONGEST_ROW, -1))]
    last = len(text) - size
    end = "" if cut else text[whole_row(text, range(last, last + LONGEST_ROW)) :]
    return start, end


def whole_row(text: str, places: range) -> int:
    """The first of the places in the text at which a row starts, or else at which no
    word goes on, or else the first place."""
    row = next((at for at in places if text[at - 1] == "\n"), None)
    if row is not None:
        return row
    return next(
        (
            at
            for at in places
            if not WORD_CHARACTER.match(text, at - 1)
            or not WORD_CHARACTER.match(text, at)
        ),
        places[0],
    )


def cleaned(text: str, visible: Visible) -> tuple[str, int, int]:
    """The text of a file as the AI reads it: without the escape sequences of a
    terminal, control characters and invisible characters, with Windows' line
    breaks as lines, and with what looks like a token or a key and every e-mail
    address replaced; and how many of each went."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = visible(UNSHOWN_CONTROL.sub("", TERMINAL_ESCAPE.sub("", text)))
    text, secrets = without_secrets(text)
    text, emails = EMAIL.subn(EMAIL_NOTE, text)
    return text, secrets, emails


def without_secrets(text: str) -> tuple[str, int]:
    """The text with SECRET_NOTE in the place of each part that looks like a token or a
    key, by the patterns that refuse an answer, and how many went.

    What takes more than one word goes first: a private key with its rows, and hex
    after the name of a credential, as in `Authorization: token …`. A digest that its
    algorithm names is public and stays, and each other word is judged alone.
    """
    text, keys = PRIVATE_KEY.subn(SECRET_NOTE, text)
    text, labeled = LABELED_HEX.subn(
        lambda match: match[0][: match.start("hex") - match.start()] + SECRET_NOTE, text
    )
    secrets: list[str] = []

    def judged(part: str) -> str:
        return re.sub(r"\S+", lambda match: hidden(match[0], secrets), part)

    pieces, position = [], 0
    for digest in NAMED_DIGEST.finditer(text):
        pieces += [judged(text[position : digest.start()]), digest[0]]
        position = digest.end()
    pieces.append(judged(text[position:]))
    return "".join(pieces), keys + labeled + len(secrets)


def hidden(word: str, secrets: list[str]) -> str:
    """A word of a file with each part that looks like a token or a key replaced,
    or the whole word, when no part alone looks like one, as a link of a webhook;
    `secrets` gets each word that had one."""
    if not looks_secret(word):
        return word
    secrets.append(word)
    parts = WORD.sub(
        lambda match: SECRET_NOTE if looks_secret(match[0]) else match[0], word
    )
    return parts if parts != word else SECRET_NOTE
