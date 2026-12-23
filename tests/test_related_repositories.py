"""The related repositories, whose issues a first analysis searches and links."""

import json

import pytest

import issue_assistant as assistant
from oracle import problems
from scenes import SERVER, read_lines, related, with_server
from support import REPOSITORY, FakeGitHub, at, make_answer, make_issue, server_error

LINK_31 = "[owner/server#31](https://github.com/owner/server/issues/31)"


def test_only_valid_related_repositories_other_than_this_one_are_searched(config):
    names = (
        "owner/server",
        "Owner/Server",
        "owner/project",
        "OWNER/PROJECT",
        "not a repository",
        "-owner/x",
        "owner/..",
        *(f"owner/app{number}" for number in range(6)),
    )
    assert assistant.siblings(related(config, *names)) == [
        "owner/server",
        *(f"owner/app{number}" for number in range(4)),
    ]
    assert assistant.siblings(config) == []


@pytest.mark.usefixtures("root")
def test_a_first_analysis_also_searches_the_related_repositories(config, capsys):
    config = related(config, SERVER, "owner/private", "owner/broken")
    new = make_issue(title="Live card stays empty", body="TypeError: x is undefined")
    found = make_issue(
        31, title="Empty card", body="Same\u200b here.\n\n<!-- hidden -->", labels=()
    )
    found.update(state="closed", state_reason="completed", closed_at=at(4))
    github = with_server(config, found)
    github.store[12] = new
    github.sibling_store["owner/broken"] = FakeGitHub(config, repository="owner/broken")
    query = "is:issue (typeerror OR live OR card OR stays OR empty)"
    github.sibling_store[SERVER].search_store[f"repo:{SERVER} {query}"] = [found]
    github.sibling_store["owner/broken"].fail("^SEARCH", server_error())
    written = assistant.write_context(github, 12, "triage", config)
    folder = config.root / ".issue-assistant"
    (line,) = read_lines(folder / "related-issues.jsonl")
    assert line == {
        "repository": SERVER,
        "number": 31,
        "title": "Empty card",
        "state": "closed",
        "state_reason": "completed",
        "labels": [],
        "opened": found["created_at"][:10],
        "closed": at(4)[:10],
        "comments": 0,
        "excerpt": "Same here.",
    }
    text = (folder / "related" / "owner" / "server" / "31.md").read_text("utf-8")
    assert text == "# Issue owner/server#31: Empty card\n\n```\nSame here.\n```\n"
    # The issues of this repository stay apart.
    assert 31 not in [item["number"] for item in read_lines(folder / "issues.jsonl")]
    out = capsys.readouterr().out
    assert (
        "::warning::[related] owner/private is no public repository, so the analysis "
        "reads none of its issues.\n"
    ) in out
    assert "::warning::The search in owner/broken failed: gh api: HTTP 502\n" in out
    # One invisible character of the issue of owner/server, counted once.
    assert "1 from other issues and discussions" in out
    task = written["task"]
    assert (
        "- `.issue-assistant/related-issues.jsonl`: the issues of the related "
        "repositories `owner/server`, `owner/private`, `owner/broken`, which share"
    ) in task
    assert "never one of the `duplicates`" in task
    assert "otherwise `owner/project`" in task
    assert "{related" not in task
    assert "`.issue-assistant/related/`" in written["prompt"]
    # A follow-up reads none of them, and nothing is left of the analysis.
    calls = len(github.calls)
    task = assistant.write_context(github, 12, "follow-up", config)["task"]
    assert not (folder / "related-issues.jsonl").exists()
    assert not (folder / "related").exists()
    assert "related-issues" not in task and "belongs_in" not in task
    assert ("SIBLING", SERVER, None) not in github.calls[calls:]
    # An issue without a telling word searches nowhere, and the file is empty.
    github.store[12].update(title="Bug", body="")
    calls = len(github.calls)
    assistant.write_context(github, 12, "triage", config)
    assert (folder / "related-issues.jsonl").read_text("utf-8") == ""
    assert not [call for call in github.calls[calls:] if call[0] == "SIBLING"]


# The context is written into config.root, which is then a copy of the sample.
@pytest.mark.usefixtures("root")
def test_a_first_analysis_reads_what_the_search_finds_in_each_related_repository(
    config,
):
    names = ("owner/server", "owner/app")
    config = related(config, *names)
    github = FakeGitHub(config, make_issue(title="Live card", body=""))
    for number, name in enumerate(names, start=31):
        found = make_issue(number, title=f"Card of {name}")
        github.sibling_store[name] = FakeGitHub(config, found, repository=name)
        query = f"repo:{name} is:issue (live OR card)"
        github.sibling_store[name].search_store[query] = [found]
    assistant.write_context(github, 12, "triage", config)
    lines = read_lines(config.root / ".issue-assistant" / "related-issues.jsonl")
    assert [(line["repository"], line["number"]) for line in lines] == [
        ("owner/server", 31),
        ("owner/app", 32),
    ]


RELEASE = "https://github.com/owner/project/releases/tag/v1"


@pytest.mark.parametrize(
    ("text", "edges", "cleaned"),
    [
        # An address at the start of the text follows what comes before the text.
        (f"{RELEASE} x", {}, f"{RELEASE} x"),
        (f"{RELEASE} x", {"before": "x"}, f"`{RELEASE}` x"),
        # One at its end what comes after it; a space after it in the text counts.
        (f"x {RELEASE}", {}, f"x {RELEASE}"),
        (f"x {RELEASE}", {"after": "X"}, f"x `{RELEASE}`"),
        (f"{RELEASE} x", {"after": "`"}, f"{RELEASE} x"),
        # The target of a link is checked also as Markdown reads its entities.
        ("[a](https://github.com/owner/project/releases/&#46;&#46;/x)", {}, "a"),
        # A table needs a second line, which a text of many lines has.
        ("a\n---", {}, "a\n\\---"),
        # A cross reference at the start follows the character before the text.
        ("owner/server#12!", {}, None),
        ("owner/server#12!", {"before": "!"}, "`owner/server#12`!"),
    ],
)
def test_the_edges_of_a_text_decide_what_its_edges_may_link(
    config, text, edges, cleaned
):
    numbers = {"owner/server#12"}
    linked = "[owner/server#12](https://github.com/owner/server/issues/12)!"
    result = assistant.cleaning.clean_prose(text, numbers, config, **edges)
    assert result == (linked if cleaned is None else cleaned)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Owner/Server#12", "owner/server#12"),
        # The largest number of an issue, which has ten digits, and none above.
        (f"owner/server#{assistant.MAX_NUMBER}", f"owner/server#{2**31 - 1}"),
        (f"owner/server#{assistant.MAX_NUMBER + 1}", None),
        ("owner/server#0", None),
        ("owner/server#00000000012", None),
        # The number follows the last `#`.
        ("owner/server#1#2", None),
        ("owner/other#12", None),
    ],
)
def test_a_reference_names_an_issue_of_a_related_repository(text, found):
    names = {"owner/server": "owner/server"}
    assert assistant.cleaning.cross_reference(text, names) == found


@pytest.mark.usefixtures("root")
def test_without_related_repositories_the_analysis_is_as_before(config):
    github = FakeGitHub(config, make_issue())
    written = assistant.write_context(github, 12, "triage", config)
    assert not (config.root / ".issue-assistant" / "related-issues.jsonl").exists()
    assert "related-issues" not in written["task"]
    assert "belongs_in" not in written["schema"]
    assert not [call for call in github.calls if call[0] == "SIBLING"]


def test_only_a_repository_with_related_repositories_asks_where_an_issue_belongs(
    config,
):
    schema = assistant.answer_schema("triage", config)
    assert "belongs_in" not in schema["properties"]
    item = schema["properties"]["related"]["items"]
    assert list(item["properties"]) == ["kind", "number", "reason"]
    schema = assistant.answer_schema("triage", related(config, SERVER))
    repositories = {"type": "string", "enum": [REPOSITORY, SERVER]}
    assert schema["properties"]["belongs_in"] == repositories
    assert "belongs_in" in schema["required"]
    item = schema["properties"]["related"]["items"]
    assert item["properties"]["repository"] == repositories
    assert item["required"] == ["repository", "kind", "number", "reason"]
    # A follow-up names no related issues.
    follow_up = assistant.answer_schema("follow-up", related(config, SERVER))
    assert "belongs_in" not in follow_up["properties"]


def server_answer(**changes):
    """An answer of the AI in a repository with the related owner/server."""
    return make_answer(**{"belongs_in": REPOSITORY, **changes})


def test_issues_of_related_repositories_are_checked_and_linked_never_closed(config):
    config = related(config, SERVER, "owner/private")
    pull = make_issue(32, pull_request={"url": "x"})
    github = with_server(config, make_issue(31), pull)
    answer = server_answer(
        analysis="Like owner/server#31 and OWNER/server#031, not owner/server#34, "
        "someone/else#1 or owner/private#1.",
        duplicates=[{"number": 31, "confidence": "high", "reason": "The same."}],
        related=[
            {
                "repository": SERVER,
                "kind": "issue",
                "number": 31,
                "reason": "The same drop, see #3.",
            },
            {"repository": SERVER, "kind": "issue", "number": 31, "reason": "Twice."},
            {"repository": SERVER, "kind": "issue", "number": 32, "reason": "A pull."},
            {"repository": SERVER, "kind": "issue", "number": 33, "reason": "None."},
            {
                "repository": SERVER,
                "kind": "discussion",
                "number": 5,
                "reason": "Elsewhere.",
            },
        ],
    )
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(answer), config, "abc"
    )
    (body,) = github.posted(12)
    link = "[owner/server#31](https://github.com/owner/server/issues/31)"
    assert f"- {link}: The same drop, see #3.\n" in body
    assert f"Like {link} and {link}, not `owner/server#34`, `someone/else#1` or " in (
        body
    )
    assert "`owner/private#1`." in body
    for left_out in ("Twice", "A pull", "None.", "Elsewhere"):
        assert left_out not in body
    # #31 of owner/server is no duplicate of this repository's #31, which doesn't
    # exist: nothing closes, and no suggestion goes into GitHub's panel.
    assert "Possible duplicate" not in body
    assert assistant.POSSIBLE_DUPLICATE not in github.labels_of(12)
    assert not github.suggestions
    assert "may belong" not in body and len(done) == 1
    # The related repository is only read.
    assert github.sibling_store[SERVER].writes_made() == []
    assert ("SIBLING", "owner/private", None) in github.calls


@pytest.mark.parametrize(
    ("belongs_in", "said"),
    [(SERVER, True), ("owner/private", False), (REPOSITORY, False)],
)
def test_an_issue_that_belongs_elsewhere_gets_a_sentence_for_the_maintainers(
    config, belongs_in, said
):
    config = related(config, SERVER, "owner/private")
    github = with_server(config)
    answer = server_answer(belongs_in=belongs_in)
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(answer), config, "abc"
    )
    (body,) = github.posted(12)
    sentence = (
        "This may belong in `owner/server` rather than here; if so, a maintainer can "
        "transfer the issue there."
    )
    assert (f"\n\n{sentence}\n\n" in body) is said
    assert (
        "#12 may belong in owner/server; a maintainer can transfer it." in done
    ) is said
    # Nothing moves or closes on its own.
    assert github.issue(12)["state"] == "open"
    assert "transferIssue" not in str(github.writes_made())


def test_a_possible_vulnerability_says_nothing_of_where_it_belongs(config):
    config = related(config, SERVER)
    github = with_server(config)
    answer = server_answer(belongs_in=SERVER, security_report=True)
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "owner/server" not in body
    assert not [call for call in github.calls if call[0] == "SIBLING"]


@pytest.mark.parametrize(
    ("text", "cleaned"),
    [
        ("See owner/server#31.", f"See {LINK_31}."),
        ("OWNER/Server#031", LINK_31),
        ("(owner/server#31)", f"({LINK_31})"),
        # Only the checked issue of a related repository.
        ("owner/server#32", "`owner/server#32`"),
        ("owner/other#31", "`owner/other#31`"),
        ("x_owner/server#31", "`x_owner/server#31`"),
        ("owner/server#0", "`owner/server#0`"),
        ("owner/server#2147483648", "`owner/server#2147483648`"),
        ("owner/server#00000000031", "`owner/server#00000000031`"),
        # An ! before it would make the link an image.
        ("!owner/server#31", "!`owner/server#31`"),
        ("`code`!owner/server#31", "`code`!`owner/server#31`"),
        # A link of its own, so that no emphasis around it splits the reference.
        ("_a owner/server#31_", f"_a {LINK_31}_"),
        ("[x](https://evil.example) owner/server#31", f"x {LINK_31}"),
        # The case of docs/security.md: a name that ends in `_` would end the
        # emphasis and leave #5, a reference to this repository.
        (
            "_see owner/app_#5_",
            "_see [owner/app_#5](https://github.com/owner/app_/issues/5)_",
        ),
    ],
)
def test_only_checked_issues_of_related_repositories_stay_links(config, text, cleaned):
    checked = {7, "owner/server#31", "owner/app_#5"}
    output = assistant.sanitize(text, config, checked)
    assert output == cleaned
    assert problems(output, checked, config) == []
