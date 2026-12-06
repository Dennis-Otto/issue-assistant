"""What the assistant decides by itself from the texts of an issue, as GitHub shows
them: the area label of a form with its owners, and the language of its comments.

On the reading `rendered`, each reads the converter's Markdown of GitHub's rendering
of its texts, which a `TextReader` of its command reads once, by number, as the AI
reads them; a text left out decides nothing, and nothing falls back to its cleaned
source, since anyone can write a text too large to render. On `cleaned`, each reads
the source cleaned by `as_shown`, as before. The denial of a fix in the description
of a merged pull request reads the same way, in the sweep (`description_denies`).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from .github import GitHub
from .issues import (
    Visible,
    as_shown,
    collapsed,
    form_fields,
    marker,
    text_of,
)
from .languages import ANSWER_LANGUAGES, detect_language
from .reading import LeftOut, Read, TextReader, issue_texts
from .renderings import Text
from .settings import Config
from .values import command, login

# The comments among which the language looks for the reporter's on the reading
# `rendered`: their ids and cursors fit on one page, so that their renderings take
# one request, or two when the reporter's comments don't stand together.
LANGUAGE_COMMENTS = 99


def shown_by(read: Read, source: str) -> str | LeftOut:
    """A text as what the assistant decides by itself reads it, from what a reader
    gave for it: the converter's Markdown of GitHub's rendering, read with a space
    for each note, as `as_shown` has it; the text left out, which decides nothing;
    or, for None, on `cleaned` and for a text that is never asked for, such as an
    empty one, its source as `as_shown` cleans it."""
    if read is None:
        return as_shown(source)
    if isinstance(read, str):
        return Visible()(read)
    return read


def form_labels(
    issue: dict[str, Any], config: Config, reader: TextReader | None = None
) -> list[str]:
    """The labels that the answer of the area field chooses, as GitHub shows it: on
    `rendered`, from the rendering of the text that `reader` holds, so that its
    form chooses no area label, and no owners, when that is left out; a notice
    says so, with the reason."""
    area = form_area(issue, config, reader)
    if isinstance(area, list):
        return area
    command(
        "notice",
        f"#{issue['number']}: GitHub's rendering of its text couldn't be read "
        f"({area.reason}), so its form chooses no area label and no owners.",
    )
    return []


def form_area(
    issue: dict[str, Any], config: Config, reader: TextReader | None = None
) -> list[str] | LeftOut:
    """The labels that the answer of the area field chooses, as `reader` gives the
    text of the issue (shown_by), or the text left out, which chooses none.

    GitHub joins the options of a dropdown with `multiple: true` with ", "; an
    option that holds ", " itself stays one answer.
    """
    read = None if reader is None else reader.issue(issue, notes=False)
    shown = shown_by(read, text_of(issue))
    if not isinstance(shown, str):
        return shown
    area = form_fields(shown).get(config.area_field, "")
    options = {option for label in config.labels for option in label.form_options}
    answers = {area} if area in options else set(area.split(", "))
    return [label.name for label in config.labels if answers & set(label.form_options)]


def recorded_language(comments: list[dict[str, Any]]) -> str | None:
    """The language that the marker of the assistant's last analysis or follow-up
    records, also when GitHub shows it collapsed; None without one."""
    for comment in reversed(comments):
        found = marker(comment)
        if found and found[0] in {"analysis", "follow-up"} and "lang" in found[1]:
            language = found[1]["lang"]
            return language if language in ANSWER_LANGUAGES else "en"
    return None


def language_texts(
    reader: TextReader, issue: dict[str, Any], comments: list[dict[str, Any]]
) -> list[Text]:
    """The texts that issue_language reads with `reader` for the issue: the issue
    and its reporter's comments among the first LANGUAGE_COMMENTS, none a text of
    the task; none when a marker records the language. A step of the sweep reads
    them for all its comments in one go, so that issue_language finds them held."""
    if recorded_language(comments) is not None:
        return []
    return issue_texts(
        reader.repository,
        issue,
        comments[:LANGUAGE_COMMENTS],
        reporter_only=True,
        first=False,
    )


def issue_language(
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    reader: TextReader | None = None,
    github: GitHub | None = None,
) -> str:
    """The language of the assistant's last analysis, or the one the reporter writes
    in, as GitHub shows their words: a comment of theirs that GitHub shows collapsed
    chooses nothing. The marker of an analysis counts also when it is collapsed,
    and reads no rendering.

    On `rendered`, `reader` reads with `github` the renderings of the text and of
    the reporter's comments among the first LANGUAGE_COMMENTS, unless it holds them
    already, and a text left out counts as no words, with a notice of counts and
    reasons alone; English when no text gives any. On `cleaned`, every comment of
    the reporter counts, cleaned by `as_shown`."""
    language = recorded_language(comments)
    if language is not None:
        return language
    author = login(issue.get("user"))
    if reader is None or not reader.renders:
        body = as_shown(text_of(issue))
        texts = [" ".join(form_fields(body).values()) or body] + [
            as_shown(text_of(comment))
            for comment in comments
            if login(comment.get("user")) == author and not collapsed(comment)
        ]
        return detect_language(" ".join(texts))
    comments = comments[:LANGUAGE_COMMENTS]
    if github is not None:
        reader.read_reporter(github, issue, comments)
    mine = [
        comment
        for comment in comments
        if login(comment.get("user")) == author and not collapsed(comment)
    ]
    reasons: Counter[str] = Counter()
    texts = []
    shown = shown_by(reader.issue(issue, notes=False), text_of(issue))
    if isinstance(shown, str):
        texts.append(" ".join(form_fields(shown).values()) or shown)
    else:
        reasons[shown.reason] += 1
    for comment in mine:
        read = reader.comment(issue["number"], comment, notes=False)
        shown = shown_by(read, text_of(comment))
        if isinstance(shown, str):
            texts.append(shown)
        else:
            reasons[shown.reason] += 1
    if reasons:
        command(
            "notice",
            f"The language of #{issue['number']} reads {reasons.total()} texts "
            "without GitHub's rendering as no words: "
            + "; ".join(f"{reason}: {count}" for reason, count in reasons.items())
            + ".",
        )
    return detect_language(" ".join(texts))
