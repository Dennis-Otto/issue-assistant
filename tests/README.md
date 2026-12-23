# The tests

`bash scripts/check.sh` runs them with every other check, and `.venv/bin/python -m pytest` runs them alone. They need no network and no `gh`: GitHub is a fake, and so is `gh`. `CONTRIBUTING.md` says what a change needs; this page says how the tests stand in for GitHub, and how to work with the golden files.

| File | What it holds |
| --- | --- |
| `support.py` | Builders of issues, comments and answers, the fake GitHub, the fake `gh`, `assert_golden` and `growth`, which times a reading on a text and on its eighth, with `GROWTH`, how much it may grow, and `CEILING`, how long it may take, `harmless`, which spares a reading its measurement that is quick on the longest text, and `too_slow`, which judges a slow reading of `fuzz/fuzz_issue_text.py` and a slow conversion of `fuzz/fuzz_converter.py` by their growth, in the tries of `plain_growth` that their timeouts count. A test that times a reading with them carries `@pytest.mark.mutation_unsafe`, since in mutmut's copy the time is mutmut's, which `test_mutation_safety.py` checks |
| `scenes.py` | Issues in the middle of their life, such as one that waits for its reporter or that a release closed, and the words and settings that more than one test module shares |
| `fake_gh.py` | The program that the tests of the class `GitHub` start in place of `gh` |
| `golden/` | What the assistant writes, word for word: comments, contexts, plans and job summaries |
| `test_golden.py` | The tests that compare those texts with their golden files |
| `test_events.py` | The events of an issue: what each starts, and what reopens a closed one |
| `test_commands.py` | The commands of maintainers and reporters, such as /assistant again |
| `test_opt_out.py` | The box of the forms that keeps the AI out of an issue, and the forms themselves |
| `test_limits.py` | The limits of the AI runs of a day, of a reporter and after a release |
| `test_context.py` | The context of a task: the files that the engine reads |
| `test_invisible_characters.py` | Characters that nobody sees, and texts that pass for the structure of issue.md |
| `test_hidden_html.py` | What GitHub hides of HTML: tags, markup, elements, and what they hold |
| `test_html_comments.py` | Where an HTML comment starts and ends, and the info strings of fences |
| `test_titles_and_definitions.py` | Titles of links, link reference definitions and footnotes, which GitHub hides |
| `test_structures.py` | Tables, fenced code, drawings and math, and what GitHub shows of each |
| `test_depth.py` | How deep a text nests, below which GitHub drops the rest |
| `test_shown_words.py` | What the assistant decides from the words that GitHub shows of a text |
| `test_languages.py` | The language of a report, the catalogs in locales/ and the area of a form |
| `test_answer.py` | The engine's answer: its schema, its JSON, and the secrets that stop it |
| `test_sanitize.py` | The cleaning of the engine's text, and its links into the repository |
| `test_first_analysis.py` | The first analysis: its comment, its duplicates and its runs again |
| `test_labels.py` | The labels: kinds, priorities, owners, issue types, and labels as code |
| `test_related_repositories.py` | The related repositories, whose issues a first analysis searches and links |
| `test_follow_ups.py` | Follow-ups, replies after a release and the questions of maintainers |
| `test_collapsed_comments.py` | Comments that GitHub shows collapsed, and what still counts them |
| `test_sweeps.py` | The daily sweep: reminders, closings, duplicates, locks and long lists |
| `test_releases.py` | Fixed issues, which close with the release that ships the fix |
| `test_digests.py` | The digest, the numbers of the quality, the candidates and the issue of the digest |
| `test_learning.py` | What a first analysis learns from the maintainers' corrections |
| `test_gh.py` | The calls of gh: the commands, the errors, and what runs again |
| `test_command_line.py` | The commands of the script, its engines, fixtures, outputs and log |
| `test_timing.py` | How long the readings take: no text makes one slow, in time linear in the text |
| `test_by_hand.py` | A run by hand: who may start one, the override of the one-comment rule and the instruction that steers it |
| `test_decisions.py` | What the assistant decides by itself, the area of a form with its owners, the language of its comments and the denial of a fix, on both readings: each follows GitHub's rendering on `rendered`, on the texts of `fixtures/rendered-decisions.json`, and the cleaned source on `cleaned`; a text without a rendering decides nothing; each rendering is read once for each command, at the cost of one or two requests, and the sweep and the digest have limits of their own |
| `test_discussions.py` | The first answers in Discussions: the event, the limits, the context, the checks of the answer and the set-up |
| `test_graphql_contract.py` | Every GraphQL document against the copy of GitHub's schema in `github/`, and against what GitHub refuses besides it: a list without a page of up to 100 items, and more than 500,000 nodes |
| `test_rest_contract.py` | Every REST request against the copy of GitHub's OpenAPI description in `github/`, the version that every call asks for, and `scripts/github_schemas.py`, which keeps the copies current |
| `test_properties.py` | Property tests of the cleaning, of the answers of the engine and of whole comments |
| `test_lifecycle_properties.py` | The life of an issue in any order of events, as three state machines: the waiting for its reporter, the notice of a duplicate, and the way from the fix to the release. Each checks what the comments of the assistant promise |
| `oracle.py`, `test_oracle.py` | The Markdown parser that judges the cleaning, held to what GitHub's renderer does |
| `test_converter.py` | The converter of way D, `markdown_of`: each row of its closed list, what fails closed, the references and addresses, its bounds and its speed, on GitHub's HTML of the texts of `fixtures/renderings.json` and of the fixtures of marker words |
| `test_reading.py` | The switch `reading`: its two values, `rendered` the default, the input before `[context] reading` and the default, the discussion assistant on `cleaned`, the requests of the sources the same on both, each reader on both values, uploaded pictures, the attachments of the two steps, a fixture with its recorded renderings and a text of it without one, and the Canary's issue on both values |
| `test_renderings.py` | The renderings of way D, read by their numbers: the estimate against what GitHub rendered, the budget of a request, the windows of comments and their cursors, each shape of a failed request and its halves, and the limits of a command, on `GitHubOfRenderings` and on GitHub's answers to two real requests in `fixtures/renderings-by-number.json` |
| `test_findings.py` | The findings of code scanning |
| `test_setup.py`, `test_templates.py` | `install`, `check`, the settings and the workflow templates |
| `test_engines.py` | The engines next to Claude: their schemas, rules and firewall policies, and the command lines that `analyze` runs |
| `test_evaluate.py` | `evaluate`: the choice of the closed issues, GitHub as it was when each was opened, the replays with a fake engine, the precision and recall and the report |
| `test_docs.py` | The website and the README: every page and heading that a page, the code or a workflow names, and the German pages, which name the same keys, numbers and links as their English twins |
| `test_coach.py` | The explanations of the checks of this project, which the PR coach shows when a job of the Action test fails |
| `test_renovated_values.py` | No test names a value that Renovate moves, such as the commit of an action, the tag or digest of an image or a version below `# renovate:`, so that an update passes on Renovate's own branch |
| `test_workflow_test.py` | The Workflow test: its calls of the reusable workflows, the smoke test and `scripts/workflow_test.py` |
| `test_real_attachments.py` | `scripts/real_attachments.py`, with which the Action test tells an attachment that didn't come from one that its reporter took out of the issue |
| `test_repository_settings.py` | The settings as code of this repository: every action that a workflow runs is one that `[actions.selected]` allows |
| `conftest.py`, `sample/` | The sample repository with the assistant installed, which most tests read; it also takes the variables that point Git at a repository, such as `GIT_DIR`, from every test |
| `fixtures/` | The issue that the canary analyzes, the answer that the smoke test of the Workflow test checks in place of the engine's, texts with GitHub's HTML of them for the cleaning and the converter, and GitHub's answers to requests of renderings |

## The fake GitHub

`FakeGitHub` in `support.py` answers the REST and GraphQL calls of the script from what a test puts into its stores, such as `comment_store[12]` for the comments of issue #12. The rest of the class `GitHub` runs as it is, so a test reaches the same requests as a run on GitHub. The fake is as strict as GitHub where a mistake would show only there:

- **A request has to be in GitHub's description.** A method, a path or a query parameter that the copy of GitHub's OpenAPI description in `github/` doesn't have, or that it deprecates, fails the test, as `described` in `support.py` checks.
- **Lists come in pages.** A list of the REST API has pages of 30 items, or of up to 100 that the path asks for with `per_page`. A reader that pages, with `pages=True` as `gh api --paginate` does, gets every item; one that doesn't gets the page that the path names, the first unless it names another. `make_comments(150)` builds a thread longer than a page, and `test_every_list_is_read_to_its_last_page` holds each reader to the last one.
- **A write has the body that GitHub reads.** A body without a key that GitHub needs, with one that it ignores, with a reaction, a colour or a reason for closing that it doesn't know, or with a text or a rationale longer than GitHub takes fails the test.
- **A write leaves its event.** What the assistant labels, assigns, closes, reopens or locks stands on the timeline, `event_store`, and moves `updated_at`, as on GitHub: a second run in a test reads what the first one did.
- **An account is one that GitHub knows.** `account` and `author_node` give a name that ends in `[bot]` the type `Bot`, which GraphQL names without its `[bot]`.
- **A failure is one call away.** `github.fail("^POST issues/12/comments")` lets every matching call fail, with a rate limit or with the error that it is given.

`github.calls` lists every call, and `github.writes_made()` those that change something.

## The fake gh

The tests of the class `GitHub` itself check the commands that it builds. `fake_gh(monkeypatch, tmp_path, *answers)` lets Python's real `subprocess.run` start `fake_gh.py` with the options of the script, in place of `gh`. Each answer is a dict with its `stdout`, `stderr` and exit `status`; the last one repeats. The call returns the list of the calls so far, each as the whole command and the text that `gh` read from its input, which it reads only for `--input -`. Every `gh api` has to end with the header of the version of GitHub's API, which the list leaves out, and a REST request has to be in GitHub's description:

```python
calls = fake_gh(
    monkeypatch, tmp_path, {"stdout": '{"number": 1}', "stderr": "", "status": 0}
)
assistant.GitHub("owner/project").issue(1)
assert calls == [(["gh", "api", "repos/owner/project/issues/1"], None)]
```

The tests start the stand-in with their own Python, never through the `PATH`, so they can't reach the `gh` of the computer that runs them, and on Windows no `cmd.exe` reads the `&` of a query as the end of a command.

## Golden files

`assert_golden(name, text)` compares a text with the file `golden/<name>`, which holds the text and one line break more, so that it ends with one as every text file of the repository does. A change of a comment, of the context of a task, of the plan of an event or of a job summary fails until its golden file shows it. When the change is meant, write the files anew and read their diff, which is what readers see differently:

```sh
UPDATE_GOLDEN=1 .venv/bin/python -m pytest tests/test_golden.py
git diff tests/golden/
```

The names end in `.txt`, so that the checks of Markdown and of links leave the texts alone: a comment links the demo project of the website, which doesn't exist. `UPDATE_GOLDEN` refuses to run in CI, where it would let every text pass, and `test_every_golden_file_has_its_test` fails for a file that no test compares any more, such as one of a comment that was renamed.

The comments come from the examples of the page *What reporters see* of the website, in `scripts/mkdocs_hooks.py`, so a new kind of comment gets its golden files with its example.
