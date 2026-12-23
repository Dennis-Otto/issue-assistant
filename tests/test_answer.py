"""The engine's answer: its schema, its JSON, and the secrets that stop it."""

import dataclasses
import json
import shlex
import subprocess

import pytest

import issue_assistant as assistant
from scenes import BIDI, HIDDEN, SERVER, ZERO_WIDTH, offering, related, routed
from support import answer_of, make_answer, make_follow_up

# The engine's answer


@pytest.mark.parametrize("mode", assistant.MODES)
def test_the_schemas_fit_into_the_engine_arguments(config, mode):
    guide = assistant.Label("area: user's guide", "bfdadc", "The guide", "area")
    config = dataclasses.replace(config, labels=(*config.labels, guide))
    schema = assistant.schema_json(mode, config)
    # The workflow wraps the schema in single quotes, and the engine's action splits
    # its arguments as a shell does; an apostrophe of a label would end the quotes.
    assert "'" not in schema and "\n" not in schema
    arguments = shlex.split(f"--max-turns 40\n--json-schema '{schema}'")
    assert arguments[:3] == ["--max-turns", "40", "--json-schema"]
    assert json.loads(arguments[3]) == assistant.answer_schema(mode, config)
    assert assistant.validate(json.loads(schema), None) == ["answer is not an object"]


def test_a_complete_answer_fits_the_schema(config):
    for mode, answer in (
        ("triage", make_answer()),
        # #1 is an issue too: the least number that the schema allows.
        (
            "triage",
            make_answer(
                duplicates=[{"number": 1, "confidence": "high", "reason": "Same."}]
            ),
        ),
        ("follow-up", make_follow_up()),
        ("maintainer-reply", {"waiting_for_reporter": True, "reason": "Asked."}),
        (
            "release-reply",
            {"language": "de", "problem_persists": False, "reason": "Thanks."},
        ),
    ):
        assert assistant.validate(assistant.answer_schema(mode, config), answer) == []


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"kind": "feature"}, "answer.kind is not one of"),
        ({"areas": ["area: cards"] * 4}, "answer.areas has more than 3 items"),
        ({"areas": ["area: nowhere"]}, "answer.areas[0] is not one of"),
        ({"summary": "x" * 701}, "answer.summary is longer than 700 characters"),
        ({"summary": 5}, "answer.summary is not text"),
        ({"next_steps": "Reload"}, "answer.next_steps is not a list"),
        ({"sensitive_data": True}, "answer.sensitive_data is not text"),
        (
            {"sensitive_data": "token"},
            "answer.sensitive_data is not one of none, personal, secret",
        ),
        ({"security_report": "no"}, "answer.security_report is not true or false"),
        ({"extra": 1}, "answer.extra is not expected"),
        # A key that the engine made up can't add a line to the message.
        (
            {"y\n::warning title=Injected::x": 1},
            'answer["y\\n::warning title=Injected::x"] is not expected',
        ),
        ({"k" * 41: 1}, f'answer["{"k" * 40}..."] is not expected'),
        (
            {"duplicates": [{"number": 0, "confidence": "high", "reason": "x"}]},
            "answer.duplicates[0].number is below 1",
        ),
        (
            {"duplicates": [{"number": True, "confidence": "high", "reason": "x"}]},
            "answer.duplicates[0].number is not a whole number",
        ),
    ],
)
def test_an_answer_that_breaks_the_schema_is_refused(config, change, problem):
    answer = make_answer(**change)
    problems = assistant.validate(assistant.answer_schema("triage", config), answer)
    assert any(item.startswith(problem) for item in problems), problems
    with pytest.raises(assistant.AssistantError, match="breaks the schema"):
        assistant.parse_answer("triage", json.dumps(answer), config)


def test_a_missing_field_is_refused(config):
    answer = make_answer()
    del answer["summary"]
    assert "answer.summary is missing" in assistant.validate(
        assistant.answer_schema("triage", config), answer
    )


def test_an_answer_in_a_code_fence_is_accepted(config):
    # Engines that can't enforce the schema may wrap the JSON in a fence.
    for fence in ("```json", "```"):
        raw = "\n".join([fence, json.dumps(make_answer()), "```"])
        assert assistant.parse_answer("triage", raw, config) == make_answer()


@pytest.mark.parametrize(
    "template",
    [
        "Here is the analysis:\n\n{answer}",
        "{answer}\n\nI read the issue and three files.",
        "The answer:\n```json\n{answer}\n```\nThat is all.",
    ],
)
def test_a_sentence_around_the_answer_is_left_out(config, template):
    """An engine that is only asked for the JSON may say something before or after
    it; apply takes the object and checks it like any other."""
    raw = template.format(answer=json.dumps(make_answer(), indent=2))
    assert assistant.parse_answer("triage", raw, config) == make_answer()
    # The object alone, whatever the sentence holds: it still meets the schema.
    with pytest.raises(assistant.AssistantError, match="breaks the schema"):
        assistant.parse_answer("triage", "Here it is: {}", config)


@pytest.mark.parametrize(
    "template",
    [
        "I read `{{config}}`.\n\n```json\n{answer}\n```\n",
        "```\n{answer}\n```\n\nThe card reads {{entity}} here.",
        "```python\nx = {{1: 2}}\n```\n\n```json \n{answer}\n```",
    ],
)
def test_the_answer_in_a_fence_counts_among_sentences_with_braces(config, template):
    """The sentence of an engine may name a placeholder of the code: the analysis that
    was paid for isn't lost to its braces."""
    raw = template.format(answer=json.dumps(make_answer(), indent=2))
    assert assistant.parse_answer("triage", raw, config) == make_answer()


def test_of_two_answers_in_fences_none_counts(config):
    """Either may be a quote, as of the text of the issue."""
    fenced = f"```json\n{json.dumps(make_answer())}\n```"
    with pytest.raises(assistant.AssistantError, match="no JSON"):
        assistant.parse_answer("triage", f"{fenced}\n\nand\n\n{fenced}", config)
    # A list in a fence is no answer, so the object beside it counts.
    both = f"```\n[1]\n```\n\n{fenced}"
    assert assistant.parse_answer("triage", both, config) == make_answer()


@pytest.mark.parametrize(
    "raw", ["No answer.", "Here it is: {not json}", "} and {", '{"kind": ']
)
def test_a_text_without_an_object_of_json_is_refused(config, raw):
    with pytest.raises(assistant.AssistantError, match="no JSON"):
        assistant.parse_answer("triage", raw, config)


def test_an_answer_that_is_no_json_is_refused(config):
    with pytest.raises(assistant.AssistantError, match="no JSON"):
        assistant.parse_answer("triage", "", config)


# The examples are put together at runtime, so that the secret scan of the
# repository doesn't take them for real secrets.
@pytest.mark.parametrize(
    "secret",
    [
        "ghp_" + "a1B2" * 9,
        "github_pat_" + "a1B2" * 9,
        "sk-ant-oat01-" + "abcd" * 10,
        "sk-proj-" + "aB3d" * 8,
        "xoxb-1234567890-abcdef",
        "AKIA" + "ABCDEFGHIJKLMNOP",
        # Tokens shorter than 40 characters, or split by dots: of a bot of Discord, of
        # GitLab's runners, of Docker Hub, of an app of Shopify and the secret of an
        # OAuth client of Google; and a private key of PGP.
        "MTk4NjIyNDgzNDcxOTI1MjQ4" + ".Cl2FMQ." + "ZnCjm1XVW7vRze4b7Cq4se7kKWs",
        "glrt-" + "a1B2c3D4e5" * 2,
        "dckr_pat_" + "a1B2c3D4e5" * 2,
        "shpat_" + "0123456789abcdef" * 2,
        "GOCSPX-" + "a1B2c3D4e5" * 2,
        "-----BEGIN PGP PRIVATE KEY " + "BLOCK-----",
        ".".join(
            [
                "eyJ" + "hbGciOiJIUzI1NiJ9",
                "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0",
                "c2ln" * 5,
            ]
        ),
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        # A key of the Google APIs, as the Gemini engine holds, and the tokens of
        # GitLab, Stripe, Hugging Face and Telegram bots. Each is split, so that no
        # scanner of secrets takes the test for a leak.
        "AI" + "zaSy" + "a1B2c3D4e5" * 3 + "_-x",
        "gl" + "pat-" + "a1B2c3D4e5" * 2,
        "sk_" + "live_" + "a1B2" * 6,
        "rk_" + "live_" + "a1B2" * 6,
        "hf" + "_" + "a1B2c3D4e5" * 3 + "f6G7",
        "1234567890" + ":AA" + "a1B2c3D4e5" * 3 + "f6_",
        # Runs of one case and digits: hex as long as a SHA-256, lower case and
        # digits, and Base32.
        "9f86d081884c7d65" * 4,
        "k3j9x2m7q1z8w4v6" * 4,
        "JBSWY3DPEHPK3PXP" * 3 + "MFRG",
        "AWS_SECRET=" + "9f86d081884c7d65" * 4,
        "Zx8Kq2mP9vL4tR7wY1bN6cJ3hF5gD0sA8eU2iO4p",
        # Secret keys of AWS: with a slash alone, with a slash and a plus, and as
        # the value of a variable.
        "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY",
        "u4Rk/Tn8Vq2Lw9ZsJ1" + "fXc+P7hMb3YgKd6NeQo5Ay",
        "AWS_SECRET_ACCESS_KEY=" + "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY",
        "q2V+Lk9sN3/xB7Rz1Pw4Yt8G" + "h5Cm0Ju6Ea2Df9Kb3Lr+Vs7Qn1Ox==",
        # A key at the end of a path, or of a link into a repository on GitHub.
        "config/secrets/" + "Zx8Kq2mP9vL4tR7wY1bN6cJ3hF5gD0sA8eU2iO4p",
        "custom_components/autodarts/frontend/"
        + "Zx8Kq2mP9vL4tR7wY1bN6cJ3hF5gD0sA8eU2iO4p",
        "https://github.com/owner/project/blob/main/"
        + "Zx8Kq2mP9vL4tR7wY1bN6cJ3hF5gD0sA8eU2iO4p",
        # A key in the place of the repository or the branch of such a link.
        "https://github.com/owner/" + "Zx8Kq2mP9vL4tR7wY1bN6cJ3hF5gD0sA8eU2iO4p",
        "https://github.com/owner/project/blob/"
        + "Zx8Kq2mP9vL4tR7wY1bN6cJ3hF5gD0sA8eU2iO4p/README.md",
        # Hex as long as a commit after a name that says it is a credential: a
        # token of GitHub's old kind in a header, and a key or a password of hex
        # in a variable, JSON, an option or a sentence.
        "Authorization: token " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "Authorization: Bearer " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "GITHUB_TOKEN=" + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        '{"api_key": "' + "677B136666DC555B" + "19B50D237C5234F66D2847E8" + '"}',
        "X-Api-Key:" + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "os.environ['CLIENT_SECRET'] = '"
        + "677b136666dc555b"
        + "19b50d237c5234f66d2847e8'",
        "--password " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "the token " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        # The same after a longer name, in a list, and after a short word.
        "secret_key_base: " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "apiKeyId=" + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "passwords_file: " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "apiKeysId=" + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        '"key": [ "' + "677b136666dc555b" + "19b50d237c5234f66d2847e8" + '" ]',
        "password is " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "The password was set to " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        # And after a name that ends in a digit, as one of several keys does.
        "key1=" + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "token2: " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        "apiKey2Id=" + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        # A public fingerprint right after the word key is refused as well: it
        # costs an answer, never a secret.
        "the GPG key " + "677b136666dc555b" + "19b50d237c5234f66d2847e8",
        # Webhooks of Slack and Microsoft Teams, which post as their owner.
        "https://hooks.slack"
        + ".com/services/TY1Z2IXGC/BI5NQ1T06YW/ILALo5vR67b2rMQSkS3u9I5K",
        "https://hooks.slack"
        + ".com/triggers/T0AB12CDE/7591234567890/4f1c2a9b8e7d6c5b4a39281706f5e4d3",
        "https://contoso.webhook.office"
        + ".com/webhookb2/368932ff-2b2d-409d-d311-ca871902316d"
        + "@9841aab4-ccec-38d7-9d89-a0da0c41aebb/IncomingWebhook/"
        + "8f010b8e9a5b5ab89c3049787a5d33aa/7e52a6e8-7316-a58a-2b4d-98ebd9dd1d46",
    ],
)
def test_an_answer_with_something_like_a_secret_is_never_posted(config, secret):
    answer = make_answer(analysis=f"The token is {secret}.")
    assert assistant.looks_secret(secret)
    with pytest.raises(assistant.AssistantError, match="looks like a token"):
        assistant.parse_answer("triage", json.dumps(answer), config)


# How the tokens of each vendor begin, with how many characters after it, and of which: a
# token counts from the shortest on, and of any one of the characters alone, "a" for each
# small letter, "A" for each capital and "0" for each digit.
KINDS_OF_TOKENS = [
    ("ghp_ gho_ ghu_ ghs_ ghr_", 20, "aA0"),
    ("github_pat_", 20, "aA0_"),
    ("sk-ant-", 8, "aA0_-"),
    ("sk-", 20, "aA0_-"),
    # The name of its kind counts among the 20.
    ("sk-proj-", 15, "aA0_-"),
    ("xoxa- xoxb- xoxp- xoxo- xoxs- xoxr-", 10, "aA0-"),
    ("AKIA", 16, "A0"),
    ("AIza", 35, "aA0_-"),
    (
        "glpat- gldt- glrt- glcbt- glptt- glft- glsoat- glagent- gloas- glimt-",
        20,
        "aA0_-",
    ),
    ("sk_live_ rk_live_", 20, "aA0"),
    ("hf_", 30, "aA0"),
    ("12345678: 1234567890:", 35, "aA0_-"),
    ("MTAwMDAwMDAwMDAwMDAwMDAw.Gabcde.", 27, "aA0_-"),
    ("dckr_pat_", 20, "aA0_-"),
    ("shpat_ shpca_ shppa_ shpss_", 32, "aA0"),
    ("GOCSPX-", 20, "aA0_-"),
    ("eyJhbGciOiJ.eyJzdWIiOiI.", 8, "aA0_-"),
    ("https://hooks.slack.com/services/T0/B0/", 20, "aA0"),
    ("https://hooks.slack.com/triggers/T0/", 20, "aA0"),
    ("https://hooks.slack.com/workflows/T0/A0/", 20, "aA0"),
]


# Those that count within a word as well.
WITHIN_A_WORD = ("gh", "github_pat_", "xox", "AKIA", "eyJ", "https:")


@pytest.mark.parametrize(
    ("start", "least", "letters"),
    [
        (start, least, letters)
        for starts, least, letters in KINDS_OF_TOKENS
        for start in starts.split()
    ],
)
def test_a_token_of_each_kind_is_a_secret_from_its_shortest_on(start, least, letters):
    """One character again and again, so that nothing but the start of the token tells
    it: a token of a vendor's own letters looks like a secret by its mixture too."""
    for letter in letters:
        token = start + letter * least
        assert assistant.looks_secret(f"See {token}."), token
        assert not assistant.looks_secret(f"See {token[:-1]}."), token[:-1]
    # Not the end of a word, as in task-runner-configuration-for-tests.
    # A digit more only makes the number of a bot longer.
    for end in "xX" if start[0].isdigit() else "xX9":
        word = f"See {end}{start}{letters[0] * least}."
        assert assistant.looks_secret(word) is start.startswith(WITHIN_A_WORD), word


@pytest.mark.parametrize(
    "kind", ["", "RSA ", "EC ", "DSA ", "ENCRYPTED ", "OPENSSH ", "PGP "]
)
def test_the_first_row_of_a_private_key_is_a_secret(kind):
    # Put together at runtime, as the examples below.
    block = " BLOCK" if kind == "PGP " else ""
    assert assistant.looks_secret(f"-----BEGIN {kind}PRIVATE " + f"KEY{block}-----")
    assert not assistant.looks_secret(f"-----BEGIN {kind}PUBLIC " + f"KEY{block}-----")


class OneText:
    """The choices of answer_of() in support.py: every field and one item of each list,
    with `special` as the text at the `place`, counted from 0, and a word in each other."""

    def __init__(self, special, place):
        self.special, self.place, self.texts = special, place, []

    def text(self, key, most):
        self.texts.append(key)
        return self.special if len(self.texts) - 1 == self.place else "word"

    def count(self, key, most):
        return min(most, 1)

    def one_of(self, key, values):
        return values[0]

    def number(self, key, least):
        return least

    def boolean(self, key):
        return False

    def present(self, key):
        return True


# The texts of an answer of each task, in the order of its schema.
TEXTS_OF_AN_ANSWER = {
    "triage": "label_rationale priority_rationale summary maintainer_summary analysis "
    "next_steps missing_information reason reason path anchor reason reason",
    "follow-up": "label_rationale priority_rationale reply maintainer_summary "
    "missing_information path anchor reason",
    "maintainer-reply": "reason",
    "release-reply": "reason",
    "maintainer-question": "answer path anchor reason",
    "discussion-answer": "answer maintainer_summary missing_information path anchor "
    "reason",
}


@pytest.mark.parametrize("mode", assistant.MODES)
def test_a_secret_is_found_in_every_text_of_an_answer(config, mode):
    """Also in the items of a list and the reasons in them: the schema gives the
    places, so that a new field is one of them."""
    config = offering(related(routed(config), SERVER))
    schema = assistant.answer_schema(mode, config)
    harmless = OneText("", -1)
    answer = answer_of(schema, harmless)
    assert harmless.texts == TEXTS_OF_AN_ANSWER[mode].split()
    assert assistant.parse_answer(mode, json.dumps(answer), config)
    for place, key in enumerate(harmless.texts):
        raw = json.dumps(answer_of(schema, OneText("ghp_" + "a1B2" * 9, place)))
        with pytest.raises(assistant.AssistantError, match="looks like a token"):
            assistant.parse_answer(mode, raw, config)
            pytest.fail(f"The secret in text {place}, {key}, was not found.")


@pytest.mark.parametrize(
    "harmless",
    [
        "677b136666dc555b19b50d237c5234f66d2847e8",
        "custom_components/autodarts/frontend/autodarts-card.js",
        "test_the_assistant_never_posts_text_that_looks_like_a_secret",
        "sensor.autodarts_board_practice_legs_played_in_the_last_session",
        "a skeleton key",
        # Links to issues, releases, lines and runs of other repositories on GitHub,
        # whose owner and name people choose, with capitals and digits.
        "https://github.com/Dennis-Otto/paperless-unified-search/issues/12",
        "https://github.com/Dennis-Otto/paperless-unified-search/releases/tag/v1.2.3",
        "https://github.com/MyOrgX/SomeRepoName2/releases/tag/v1.2.3",
        "https://github.com/Dennis-Otto/ha-autodarts/blob/"
        "677b136666dc555b19b50d237c5234f66d2847e8/"
        "custom_components/autodarts/coordinator.py#L100",
        "https://github.com/Dennis-Otto/issue-assistant/actions/runs/"
        "12345678901/job/34567890123",
        # Paths and names in Java, Python and PHP, in camel case with digits.
        "src/main/java/com/example/OAuth2ClientConfiguration.java",
        "custom_components/autodarts/AutodartsBoardManager2Coordinator.py",
        "lib/Migration/Version000100Date20260826000000.php",
        "OAuth2AuthorizationCodeAuthenticationProvider",
        # Words that end in "sk" before a dash, unlike the keys that start with sk-.
        "flask-sqlalchemy-integration-tests",
        "the task-continuation-guidance-by-default capture",
        # A word that ends in "hf" before an underscore, unlike the tokens of
        # Hugging Face.
        "shelf_" + "a1B2c3D4e5" * 3,
        # Names in three parts, as those of the token of a bot of Discord but longer or
        # shorter, and a public key.
        "Microsoft.AspNetCore.Authentication.JwtBearerConfiguration",
        "MyApplicationConfiguration.Server.AuthenticationProviderOptions",
        "NotificationServiceExtension1.Module.NotificationServiceExtensionTests",
        "-----BEGIN PGP PUBLIC KEY BLOCK-----",
        # A date before a name longer than the secret of a token of a Telegram bot.
        "20261112:" + "handle_the_event_of_the_issue_assistant_now",
        # Digests that their algorithm names: of an image, a hash of pip and the
        # checksum of a release; a fingerprint of a signing key and a commit, which are
        # 40 characters of hex in one case.
        "ghcr.io/dennis-otto/issue-assistant@sha256:" + "9f86d081884c7d65" * 4,
        "--hash=sha256:" + "9f86d081884c7d65" * 4,
        "SHA-256: `" + "9F86D081884C7D65" * 4 + "`",
        "sha512-" + "9f86d081884c7d65" * 8,
        "fingerprint 4AEE18F83AFDEB23ABCDEF0123456789ABCDEF01",
        "commit 677b136666dc555b19b50d237c5234f66d2847e8",
        # A commit in a link, or after a credential that the sentence names elsewhere,
        # and a commit in a repository or a branch named after one.
        "https://github.com/Dennis-Otto/ha-autodarts/commit/"
        "677b136666dc555b19b50d237c5234f66d2847e8",
        "The token was rotated in commit 677b136666dc555b19b50d237c5234f66d2847e8",
        "https://github.com/owner/api-key/tree/677b136666dc555b19b50d237c5234f66d2847e8",
        "keys/677b136666dc555b19b50d237c5234f66d2847e8",
        "The key is in commit 677b136666dc555b19b50d237c5234f66d2847e8",
        # A word that only begins with the name of a credential.
        "The keyboard works since 677b136666dc555b19b50d237c5234f66d2847e8",
        "The keyboard1 works since 677b136666dc555b19b50d237c5234f66d2847e8",
        # A digest whose algorithm ends in a digit, which names no credential.
        "sha1 677b136666dc555b19b50d237c5234f66d2847e8",
        # The name of a credential before hex shorter than a commit.
        "token " + "677b136",
        # Placeholders for the address of a webhook, without its secret.
        "Set SLACK_WEBHOOK_URL to https://hooks.slack.com/services/YOUR/WEBHOOK/URL",
        "https://hooks.slack.com/services/T000/B000/XXXX",
        "https://outlook.webhook.office.com/webhookb2/xxx/IncomingWebhook/yyy",
    ],
)
def test_ordinary_long_words_links_and_paths_are_no_secrets(config, harmless):
    assert not assistant.looks_secret(harmless)
    # The whole answer is posted, not refused for one of them.
    answer = make_answer(
        analysis=f"See {harmless}.",
        references=[{"path": harmless, "reason": "It is there."}],
    )
    assert assistant.parse_answer("triage", json.dumps(answer), config) == answer


# Files of a project with random names, as the test devices of Home Assistant have.
FIXTURES = "tests/components/tuya/fixtures"


RANDOM_NAME = f"{FIXTURES}/cl_rD7uqAAgQOpSA2RxV9eKw3Lm.json"


RANDOM_FOLDER = f"{FIXTURES}/eb_Kq2mP9vL4tR7wY1bN6cJ"


COMMIT = "677b136666dc555b19b50d237c5234f66d2847e8"


LOWER_CASE_NAME = f"dist/chunk-{'k3j9x2m7q1z8w4v6' * 3}.js"


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        (RANDOM_NAME, False),
        (f"See ./{RANDOM_NAME}, line 3.", False),
        (f"https://github.com/owner/project/blob/abc1234/{RANDOM_NAME}#L3", False),
        (f"https://github.com/owner/project/blob/{COMMIT}/{RANDOM_NAME}#L3", False),
        ("tuya/fixtures/cl_rD7uqAAgQOpSA2RxV9eKw3Lm", False),
        (f"{RANDOM_FOLDER}/", False),
        # Only a whole part of a path, between slashes and dots, is the file's.
        (f"{FIXTURES}/cl_rD7uqAAgQOpSA2RxV9eKw3Lm2", True),
        (f"{FIXTURES}/xcl_rD7uqAAgQOpSA2RxV9eKw3Lm", True),
        (f"{FIXTURES}/" + "Zx8Kq2mP9vL4tR7wY1bN6cJ3hF5gD0sA8eU2iO4p", True),
        # Names of one case and digits, as a bundler gives its chunks.
        (LOWER_CASE_NAME, False),
        (f"dist/{'k3j9x2m7q1z8w4v6' * 3}.js", True),
    ],
)
def test_a_file_that_git_tracks_is_no_secret(text, secret):
    """A path of the repository is public, whatever its name looks like."""
    files = {RANDOM_NAME, f"{RANDOM_FOLDER}/device.json", "src/app.py", LOWER_CASE_NAME}
    assert assistant.looks_secret(text)
    assert assistant.looks_secret(text, files) is secret


def test_an_answer_that_names_a_tracked_file_is_posted(root, config):
    answer = make_answer(
        analysis=f"The fixture {config.blob}/HEAD/{RANDOM_NAME} shows the device.",
        references=[{"path": RANDOM_NAME, "reason": "The device."}],
    )
    with pytest.raises(assistant.AssistantError, match="looks like a token"):
        assistant.parse_answer("triage", json.dumps(answer), config)
    file = root / RANDOM_NAME
    file.parent.mkdir(parents=True)
    file.write_text("{}\n", encoding="utf-8")
    subprocess.run(["git", "add", RANDOM_NAME], cwd=root, check=True)
    assert assistant.parse_answer("triage", json.dumps(answer), config) == answer


def test_the_answer_loses_its_invisible_characters_before_the_checks(config, capsys):
    answer = make_answer(
        summary=f"The card{HIDDEN} is empty.",
        next_steps=[f"Ask @{ZERO_WIDTH}octocat."],
        duplicates=[{"number": 7, "confidence": "high", "reason": f"Same{BIDI}."}],
    )
    parsed = assistant.parse_answer("triage", json.dumps(answer), config)
    assert parsed["summary"] == "The card is empty."
    assert parsed["next_steps"] == ["Ask @octocat."]
    assert parsed["duplicates"][0] == {
        "number": 7,
        "confidence": "high",
        "reason": "Same.",
    }
    count = len(HIDDEN) + len(ZERO_WIDTH) + len(BIDI)
    assert capsys.readouterr().out == (
        f"::notice::Removed {count} invisible characters from the engine's answer.\n"
    )
    # A token that invisible characters split is still a token.
    token = "ghp_" + "\u200b".join(["A1b2C3d4E5", "f6G7h8I9j0", "K1l2M3n4O5"])
    with pytest.raises(assistant.AssistantError, match="looks like a token"):
        assistant.parse_answer(
            "triage", json.dumps(make_answer(analysis=f"Use {token}.")), config
        )
    # And the cleaning removes them from any text of the engine, too.
    assert assistant.sanitize(f"Ask @{ZERO_WIDTH}octocat.", config) == (
        "Ask `@octocat`."
    )
