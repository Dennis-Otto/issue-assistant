"""The language of a report, the catalogs in locales/ and the area of a form."""

import dataclasses
import re
import string
import tomllib
from datetime import UTC, datetime

import pytest

import issue_assistant as assistant
from scenes import LOCALES
from support import (
    NOW,
    FakeGitHub,
    make_answer,
    make_comment,
    make_follow_up,
    make_issue,
    make_release,
)


def test_the_area_of_the_form_becomes_a_label(config):
    assert assistant.form_labels(make_issue(), config) == ["area: cards"]
    assert assistant.form_labels(make_issue(body="### Area\n\nOther\n"), config) == []
    assert assistant.form_labels(make_issue(body=None), config) == []


def test_every_answer_of_a_multiple_choice_area_becomes_a_label(config):
    """GitHub joins the options of a dropdown with `multiple: true` with ", "."""
    body = "### Area\n\nLive card, X01 game, Other\n"
    assert assistant.form_labels(make_issue(body=body), config) == [
        "area: cards",
        "area: games",
    ]
    # An option that holds ", " itself is still one answer.
    labels = (
        *config.labels,
        assistant.Label("area: ui", "bfdadc", "UI", "area", ("Cards, menus",)),
    )
    with_comma = dataclasses.replace(config, labels=labels)
    body = "### Area\n\nCards, menus\n"
    assert assistant.form_labels(make_issue(body=body), with_comma) == ["area: ui"]


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("", "en"),
        ("404 :-(", "en"),
        # A tie goes to English, and every word counts as often as it stands there.
        ("the und", "en"),
        ("the die die", "de"),
        # One stray short word of a log or of code doesn't make another language.
        ("Plot x y axis swapped", "en"),
        ("Error: ECONNREFUSED 127.0.0.1:8123 (al retry 3)", "en"),
        # Chinese and Japanese leave no space between their words: each letter of a
        # script of its own counts as a stopword does, and one alone decides nothing.
        ("错", "en"),
        ("登录后页面一片空白", "zh"),
        ("ログイン後、画面が真っ白になります", "ja"),
        ("로그인 후 화면이 비어 있습니다", "ko"),
        # Kanji count for Japanese beside kana, also in a text of many of them; a
        # stray kana in Chinese makes no Japanese.
        ("管理者権限で実行すると起動しない", "ja"),
        ("这个の设置页面打不开了，点击保存按钮也没有反应", "zh"),
        # At least one kana for every ten Chinese characters.
        ("の" + "漢" * 10, "ja"),
        ("の" + "漢" * 11, "zh"),
        # A Chinese report with an English log is Chinese, and an English one that
        # quotes a label of the screen is English.
        (
            "点击保存后页面没有反应。\n```\nError: the request failed with status 500\n```",
            "zh",
        ),
        ("The button 保存 does nothing when I click it, and the log is empty.", "en"),
        # The traditional script has a catalog of its own; what both scripts write
        # alike reads as the simplified one.
        ("登入後頁面一片空白，按鈕也沒有反應", "zh-Hant"),
        ("更新之後無法開啟設定", "zh-Hant"),
        ("更新之后无法打开设置", "zh"),
        ("更新失敗", "zh"),
        ("ダッシュボードが更新されない、設定も開けない", "ja"),
        # Russian and Ukrainian share most of their letters, but not all.
        ("После обновления карточка пустая, и ничего не работает", "ru"),
        # A short report has one stopword of Russian and no letter that only Russian
        # writes; one word is enough where no neighbor of it can be meant.
        ("Карта пустая после обновления.", "ru"),
        ("Кнопка не нажимается, что делать?", "ru"),
        ("Карта пустая.", "en"),
        # Bulgarian and Serbian have no catalog.
        ("Картата е празна и не се зарежда.", "en"),
        ("Картица је празна и не ради.", "en"),
        # A log with more English than that stays English.
        ("The card is empty: что", "en"),
        ("Після оновлення картка порожня", "uk"),
        # Spanish shares many short words with Italian, such as "una", "mi" and
        # "del": they count for neither, so a Spanish report isn't Italian.
        (
            "Hola, la sincronización falla al subir un documento del escáner. "
            "Mi servidor es una Synology.",
            "es",
        ),
        ("Error al iniciar sesión con mi cuenta", "es"),
        ("El panel no carga al abrir una partida del torneo", "es"),
        # A report of one short sentence has enough words of its language.
        ("L'application plante au démarrage après la mise à jour.", "fr"),
        ("Impossible de synchroniser mes documents depuis hier, erreur 500.", "fr"),
        ("Le tableau ne se met plus à jour, la carte reste vide.", "fr"),
        ("L'app si blocca all'avvio dopo l'aggiornamento.", "it"),
        ("Synchronisierung schlägt fehl seit Version 1.2", "de"),
        ("App crasht bij opstarten na update", "nl"),
        # A letter that only one language of the Latin script writes counts for it
        # as a stopword does, and one alone decides nothing.
        ("¿Contraseña?", "es"),
        ("Straße", "en"),
        ("Größe beim Schließen", "de"),
        ("Não são", "pt"),
        ("Cœur de l'œuvre", "fr"),
        ("Così può", "it"),
    ],
)
def test_the_language_is_guessed_from_the_words(text, language):
    assert assistant.detect_language(text) == language


# Everyday sentences of reports in each language of the Latin script. Each is
# guessed as its own, so that a stopword of one catalog that is a common word of
# another language, such as the Italian "una" in Spanish, fails here.
EVERYDAY = {
    "de": [
        "Seit dem Update startet die App nicht mehr.",
        "Ich bekomme beim Hochladen immer einen Fehler.",
        "Die Synchronisierung schlägt fehl.",
        "Danke für die schnelle Hilfe!",
        "Beim Schließen gehen meine Einstellungen verloren.",
    ],
    "en": [
        "The sync fails after the last update.",
        "Sync broken since 1.2",
        "App crashes on startup",
        "Uploading a PDF returns error 500",
        "Nothing happens when I click the button.",
        "Not all files are uploaded, plus the log is empty.",
    ],
    "es": [
        "Hola, desde ayer la página no carga y muestra un error.",
        "No puedo iniciar sesión desde la última actualización.",
        "¿Por qué no se guardan los cambios?",
        "La sincronización con el servidor falla cada vez.",
        "Los archivos PDF no se suben al servidor.",
        "La contraseña de mi cuenta no funciona.",
        "Gracias, ahora funciona como antes.",
    ],
    "fr": [
        "Bonjour, depuis la mise à jour l'application ne démarre plus.",
        "Je n'arrive pas à me connecter avec mon compte.",
        "Les documents ne s'affichent plus dans la liste.",
        "Le bouton ne fait rien quand je clique dessus.",
        "Merci pour votre aide, le problème est résolu.",
        "Il y a une erreur au chargement, mais seulement sur mobile.",
        "Mais rien ne marche",
    ],
    "it": [
        "Ciao, dopo l'aggiornamento non riesco più ad accedere.",
        "Il pulsante non fa niente quando lo premo.",
        "Grazie per il lavoro, funziona tutto perfettamente.",
        "Non vedo più i miei documenti nella cartella.",
        "Così non si può usare.",
        "Ma il problema è ancora lì, anche con la nuova versione.",
        "Il server non risponde",
        "Il mio account è bloccato",
        "Il file non viene caricato",
        "Quando apro il file non succede nulla",
        "Il mio telefono non si connette al server",
        "Il plugin non salva la sua configurazione.",
    ],
    "nl": [
        "Sinds de update start de app niet meer op.",
        "Ik krijg een foutmelding bij het uploaden.",
        "De knop doet niets als ik erop klik.",
        "Bedankt voor de snelle hulp!",
    ],
    "pl": [
        "Po aktualizacji aplikacja nie działa.",
        "Nie mogę się zalogować na swoje konto.",
        "Przycisk zapisu nic nie robi.",
        "Błąd połączenia po aktualizacji.",
    ],
    "pt": [
        "Olá, depois da atualização o aplicativo não abre mais.",
        "Não consigo fazer login com a minha conta.",
        "O botão de sincronizar não faz nada.",
        "Obrigado pela ajuda, agora está funcionando.",
        "Quando abro o painel, aparece uma mensagem de erro.",
    ],
    "tr": [
        "Bu sürüm ile senkronizasyon çalışmıyor.",
        "Bir hata var ve uygulama açılmıyor.",
        "Güncellemeden sonra kart boş kalıyor.",
    ],
}


@pytest.mark.parametrize(
    ("language", "text"),
    [(language, text) for language, texts in EVERYDAY.items() for text in texts],
)
def test_everyday_sentences_are_guessed_as_their_language(language, text):
    assert assistant.detect_language(text) == language


@pytest.mark.parametrize("code", assistant.LANGUAGES)
def test_every_language_of_the_catalogs_is_guessed_from_its_sample(code):
    catalog = tomllib.loads((LOCALES / f"{code}.toml").read_text("utf-8"))
    assert assistant.detect_language(catalog["sample"]) == code


@pytest.mark.parametrize(
    ("language", "letters"),
    [
        ("de", "ß"),
        ("es", "ñ¿¡"),
        ("fr", "œ"),
        ("it", "ìò"),
        ("ko", "가힣ᄀㄱ"),
        ("pl", "łńśźż"),
        ("pt", "ãõ"),
        ("ru", "ёъыэ"),
        ("tr", "ğış"),
        ("uk", "ґєії"),
        ("ja", "ぁんゝァンー"),
        ("zh", "漢"),
    ],
)
def test_each_letter_of_one_language_alone_tells_it(language, letters):
    """Spelled out here: a report of a few words often has one such letter and no
    stopword. A letter that two of the languages write counts for neither."""
    for letter in letters:
        counted = assistant.languages.own_letters(letter * 2)
        assert {code for code, count in counted.items() if count} == {language}, letter
    assert not any(assistant.languages.own_letters("çùéäöüąęć").values())


def test_the_chinese_characters_count_for_japanese_beside_kana_or_else_for_chinese():
    letters = assistant.languages.own_letters
    # A tenth as much kana as Chinese characters makes them Japanese.
    assert (letters("ひらがな漢字")["ja"], letters("ひらがな漢字")["zh"]) == (6, 0)
    text = "漢" * 11 + "か"
    assert (letters(text)["ja"], letters(text)["zh"]) == (1, 11)


def test_the_language_of_the_last_analysis_wins():
    comments = [
        make_comment(1, "bot", assistant.render_marker("analysis", lang="de"), 2),
        make_comment(2, "reporter", "The card is empty.", 1),
    ]
    assert assistant.issue_language(make_issue(), comments) == "de"
    # The marker decides over the words of the reporter, for every language of
    # the answers, so that the sweep needs no AI to write in it.
    for language in assistant.ANSWER_LANGUAGES:
        marker = assistant.render_marker("follow-up", lang=language, questions=0)
        marked = [make_comment(1, "bot", marker, 2)]
        issue = make_issue(
            body="De kaart toont niets als ik een pijl gooi, en dat is niet goed."
        )
        assert assistant.issue_language(issue, marked) == language
    odd = [make_comment(1, "bot", assistant.render_marker("analysis", lang="xx"), 2)]
    assert assistant.issue_language(make_issue(), odd) == "en"


def test_without_an_analysis_the_reporter_s_words_decide():
    german = make_issue(
        body="### What happened?\n\nDie Karte bleibt leer, wenn ich werfe.\n"
    )
    comments = [
        make_comment(1, "reporter", "Ich habe das auch mit der neuen Version.", 1)
    ]
    assert assistant.issue_language(german, comments) == "de"
    assert (
        assistant.issue_language(make_issue(body="Plain text, not a form."), []) == "en"
    )


def test_a_bystander_s_words_decide_no_language():
    """Only the reporter's: someone else who writes in German doesn't make the
    assistant answer the reporter in German."""
    issue = make_issue(body="Die Karte bleibt leer.")
    comments = [
        make_comment(
            1, "reporter", "It is not the card but the board, and it does not help.", 1
        ),
        make_comment(
            2,
            "someone",
            "Bei mir ist das auch so, ich habe keine Lösung und das nervt.",
            1,
        ),
    ]
    assert assistant.issue_language(issue, comments) == "en"


@pytest.mark.parametrize(
    ("language", "named"),
    [
        ("de", "22. Oktober 2026"),
        ("en", "October 22, 2026"),
        ("es", "22 de octubre de 2026"),
        ("fr", "22 octobre 2026"),
        ("it", "22 ottobre 2026"),
        ("nl", "22 oktober 2026"),
        ("pt", "22 de outubro de 2026"),
        ("ja", "2026年10月22日"),
        ("ko", "2026년 10월 22일"),
        ("pl", "22 października 2026"),
        ("ru", "22 октября 2026 г."),
        ("tr", "22 Ekim 2026"),
        ("uk", "22 жовтня 2026 р."),
        ("zh", "2026年10月22日"),
        # A language without a catalog gets ISO 8601, which reads the same anywhere.
        ("other", "2026-10-22"),
    ],
)
def test_dates_read_naturally(language, named):
    assert assistant.format_date(datetime(2026, 10, 22, tzinfo=UTC), language) == named


CATALOGS = sorted(LOCALES.glob("*.toml"), key=lambda path: path.stem)


ENGLISH = tomllib.loads((LOCALES / "en.toml").read_text("utf-8"))


# The languages that leave no space between their words: no word of theirs can be
# counted, so their catalogs have no stopwords, and the guess counts their letters.
UNSPACED = {"ja", "zh", "zh-Hant"}


def fields(template):
    """The names of the placeholders that str.format fills into a text; a brace
    that format can't read fails here."""
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


@pytest.mark.parametrize("path", CATALOGS, ids=lambda path: path.stem)
def test_every_catalog_has_each_text_of_english_with_its_placeholders(path):
    catalog = tomllib.loads(path.read_text("utf-8"))
    assert set(catalog) == {
        "name",
        "address",
        "date",
        "months",
        "stopwords",
        "sample",
        "text",
    }
    # The texts in the order of English, so that a review sees each beside it, with
    # the third form of a number of days where the language has one.
    keys = list(ENGLISH["text"])
    if path.stem in assistant.FEW:
        keys.insert(keys.index("days.other"), "days.few")
    assert list(catalog["text"]) == keys
    for key, template in catalog["text"].items():
        english = ENGLISH["text"].get(key, ENGLISH["text"]["days.other"])
        assert fields(template) == fields(english), (path.stem, key)
    assert (
        re.fullmatch(r"[a-z]{2}(-[A-Z][a-z]{3})?", path.stem)
        and catalog["name"].replace(" ", "").isalpha()
    )
    assert len(set(catalog["months"])) == 12
    assert fields(catalog["date"]) == {"day", "month", "year"}
    stopwords = catalog["stopwords"]
    if path.stem in UNSPACED:
        assert stopwords == []
    else:
        assert len(stopwords) >= 20 and len(set(stopwords)) == len(stopwords)
    assert all(assistant.LETTERS.fullmatch(word.lower()) for word in stopwords)
    assert all(word == word.lower() for word in stopwords)
    # No stopword has a letter that only another language writes.
    for code, letters in assistant.OWN_LETTERS.items():
        if code != path.stem:
            assert not any(letters.search(word) for word in stopwords), code
    # Its license, also for a copy that leaves this repository.
    assert path.read_text("utf-8").startswith(
        "# SPDX-FileCopyrightText: 2026 Dennis Otto\n# SPDX-License-Identifier: AGPL-3.0-or-later\n"
    )


def test_each_catalog_of_chinese_keeps_to_its_script():
    """A comment that mixes the scripts reads as a machine's, and a reporter's own
    script tells which catalog they get: so no character counts for both."""
    simplified, traditional = assistant.SIMPLIFIED, assistant.TRADITIONAL
    for code, other in (("zh", traditional), ("zh-Hant", simplified)):
        for key, text in assistant.TEXT[code].items():
            assert not other.search(text), (code, key)
    pairs = [
        re.sub(r"[^\u4e00-\u9fff]", "", item.pattern)
        for item in (simplified, traditional)
    ]
    assert all(pairs) and not set(pairs[0]) & set(pairs[1])


def test_each_stopword_counts_for_one_language():
    owners = {}
    for code, locale in assistant.LOCALES.items():
        for word in locale.stopwords:
            assert owners.setdefault(word, code) == code, word


# Another word for an issue than the one of the catalog, which a text beside the
# others would leave the reporter to take for something else: the English word where
# the language has its own, or a second one.
OTHER_ISSUE_WORDS = {
    "es": "issue",
    "fr": "issue",
    "it": "issue",
    "ko": "issue",
    "pl": "issue",
    "ru": "обращени",
    "tr": "issue",
    "uk": "звернен",
    "zh": "issue",
    "zh-Hant": "issue",
}


@pytest.mark.parametrize(
    ("code", "other"),
    sorted(OTHER_ISSUE_WORDS.items()),
    ids=sorted(OTHER_ISSUE_WORDS),
)
def test_a_catalog_has_one_word_for_an_issue(code, other):
    for key, text in assistant.TEXT[code].items():
        assert other not in text.lower(), key


# Words of the other form of address than the one of the catalog: a reporter whom one
# comment calls "siz" and the next one "sen" hears two writers.
OTHER_ADDRESS = {
    "de": r"\bIhr(?:e[mnrs]?)?\b|\bIhnen\b",
    "es": r"\busted(?:es)?\b",
    "fr": r"\b(?:tu|te|toi|ton|ta|tes)\b",
    "it": r"\b(?:Lei|Suo|Sua|voi|vostr[aeio])\b",
    "nl": r"\b(?:u|uw)\b",
    "pl": r"\bPa(?:n|ni|ństw\w*)\b",
    "pt": r"\b(?:tu|teu|tua|vós)\b",
    "ru": r"\b(?:ты|тебя|тебе|тво\w+)\b",
    "tr": r"\b(?:sen|senin|yaz)\b|\w(?:[td][iıuü]ğ[iıuü]n|m[iıuü]şs[iıuü]n|bilirsin)\b",
    "uk": r"\b(?:ти|тебе|тобі|тво\w+|твій)\b",
    "zh": "你",
    "zh-Hant": "你",
}


@pytest.mark.parametrize(
    ("code", "other"), sorted(OTHER_ADDRESS.items()), ids=sorted(OTHER_ADDRESS)
)
def test_a_catalog_addresses_a_reporter_in_one_way(code, other):
    assert assistant.LOCALES[code].address
    for key, text in assistant.TEXT[code].items():
        assert not re.search(other, text), key


@pytest.mark.parametrize("code", assistant.LANGUAGES)
def test_github_links_every_reference_of_a_catalog(code):
    """GitHub links no `#12` that a letter follows, in any script, as in the Korean
    `#12의` (`gh api markdown`, 2026-12-22): a reporter whom a comment sends to
    another issue would find no way there, and that issue no mention of theirs."""
    for key, text in assistant.TEXT[code].items():
        assert not re.search(r"\{(?:number|pulls?)\}\w", text), key


def test_french_writes_a_space_that_never_breaks_before_its_high_marks():
    """Before `!`, `?`, `;` and `:`; not in the name of an alert, such as [!NOTE]."""
    for key, text in assistant.TEXT["fr"].items():
        assert not re.search(r"(?<![\u00a0\[])[!?;:]", text), key


def test_a_catalog_takes_what_it_lacks_from_english(tmp_path, monkeypatch):
    (tmp_path / "en.toml").write_bytes((LOCALES / "en.toml").read_bytes())
    (tmp_path / "xx.toml").write_text('name = "Example"\n[text]\nsummary = "Gist"\n')
    locales = assistant.load_locales(tmp_path)
    example = locales["xx"]
    assert example.texts["summary"] == "Gist"
    assert example.texts["intro"] == locales["en"].texts["intro"]
    assert (example.address, example.date, example.months) == ("", "", ())
    assert example.stopwords == frozenset()
    monkeypatch.setattr(assistant.languages, "LOCALES", locales)
    moment = datetime(2026, 10, 22, tzinfo=UTC)
    assert assistant.format_date(moment, "xx") == "2026-10-22"


@pytest.mark.parametrize(
    "mode", ["triage", "follow-up", "release-reply", "maintainer-question"]
)
def test_an_answer_names_a_language_of_the_catalogs_or_other(config, mode):
    schema = assistant.answer_schema(mode, config)
    codes = [path.stem for path in CATALOGS]
    assert schema["properties"]["language"]["enum"] == [*codes, "other"]


def test_the_prompt_lists_the_languages_of_the_catalogs(config, root):
    github = FakeGitHub(config, make_issue())
    assistant.write_context(github, 12, "triage", config)
    # The template passes the rules as the system prompt, so they list the languages.
    prompt = (config.root / ".issue-assistant" / "rules.md").read_text("utf-8")
    assert "{languages}" not in prompt
    for code, locale in assistant.LOCALES.items():
        assert f'  - `"{code}"`: {locale.name}' in prompt
    assert '  - `"en"`: English\n' in prompt
    assert '`"de"`: German, addressing the reporter with "du"\n' in prompt
    assert 'set `language` to `"other"`' in prompt


@pytest.mark.parametrize(
    "path",
    sorted((assistant.TOOL / "prompts").glob("*.md")),
    ids=lambda path: path.stem,
)
def test_no_prompt_hard_wires_english_and_german(path):
    # The catalogs decide the languages; a task of its own can't narrow them again.
    text = path.read_text("utf-8")
    assert '`"de"` when' not in text
    assert "English and German" not in text
    assert "German reporters" not in text


@pytest.mark.parametrize("language", assistant.ANSWER_LANGUAGES)
def test_every_comment_is_written_in_every_language(config, language):
    lifecycle = dataclasses.replace(config.lifecycle, lock_closed_after_days=90)
    config = dataclasses.replace(config, lifecycle=lifecycle)
    texts = assistant.texts(language)
    first = assistant.render_analysis(
        make_answer(language=language, sensitive_data="secret"),
        "reporter",
        assistant.Findings(
            duplicate={"number": 7}, duplicate_reason="The same.", numbers={7}
        ),
        ["The version"],
        ["bug"],
        config,
    )
    follow = assistant.render_follow_up(
        make_follow_up(language=language, sensitive_data="personal"),
        "reporter",
        [],
        ["The log"],
        config,
    )
    answer = assistant.render_answer(
        {"language": language, "answer": "Because.", "references": []},
        "maintainer",
        12,
        99,
        [],
        config,
    )
    closes = datetime(2026, 11, 2, tzinfo=UTC)
    release = make_release()
    comments = {
        "analysis": first,
        "follow-up": follow,
        "answer": answer,
        "reminder": assistant.render_reminder("reporter", language, closes),
        "closed": assistant.render_closed_unanswered("reporter", language, lifecycle),
        "closed-duplicate": assistant.render_closed_duplicate(7, language, lifecycle),
        "duplicate": assistant.render_duplicate(7, "reporter", language, config),
        "reopened": assistant.render_reopened("reporter", language),
        "let-in": assistant.render_let_in("reporter", language, NOW),
        "fixed": assistant.render_fixed(5, "main", language),
        "released": assistant.render_released("reporter", release, [5], language),
        "reopened-release": assistant.render_reopened_release("reporter", language),
        "locked": assistant.render_locked(language, lifecycle),
    }
    for kind, body in comments.items():
        assert body.startswith("<!-- issue-assistant:"), kind
        assert "{" not in body and "}" not in body, kind
    assert first.startswith(f"<!-- issue-assistant:analysis lang={language} ")
    assert follow.startswith(f"<!-- issue-assistant:follow-up lang={language} ")
    assert f"### {texts['duplicate']}\n" in first
    assert texts["sensitive.secret"] in first
    assert assistant.format_date(closes, language) in comments["reminder"]
    assert assistant.days(90, language) in comments["locked"]


def test_an_answer_in_another_language_keeps_english_around_it(config):
    """A reporter who writes in a language without a catalog gets the AI's words in
    that language, between the assistant's own words in English, and the sweep
    keeps to English with days in ISO 8601."""
    summary = "Die kaart bly leeg na elke gooi."
    body = assistant.render_analysis(
        make_answer(language="other", summary=summary),
        "reporter",
        assistant.Findings(),
        [],
        [],
        config,
    )
    assert body.startswith("<!-- issue-assistant:analysis lang=other ")
    assert f"### Summary\n\n{summary}" in body
    assert "Thanks for the report, @reporter!" in body
    marked = [make_comment(1, "bot", body, 2)]
    language = assistant.issue_language(
        make_issue(body="Die Karte zeigt nichts an, wenn ich einen Dart werfe."), marked
    )
    reminder = assistant.render_reminder(
        "reporter", language, datetime(2026, 11, 2, tzinfo=UTC)
    )
    assert "a friendly reminder" in reminder and "on 2026-11-02." in reminder
