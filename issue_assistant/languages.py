"""The languages of the comments: the catalogs of locales/, and a guess of a text's language."""

from __future__ import annotations

import re
import tomllib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .paths import TOOL


@dataclass(frozen=True)
class Locale:
    """A language of the comments, from its catalog in locales/."""

    # The language in English, as the prompt names it to the AI.
    name: str
    # How the comments address a reporter, such as "du", which the AI does too.
    address: str
    # How a comment names a day, with {day}, {month} and {year}; empty for ISO 8601.
    date: str
    months: tuple[str, ...]
    # Frequent words of the language, by which the assistant guesses a reporter's.
    stopwords: frozenset[str]
    texts: dict[str, str]


def load_locales(folder: Path) -> dict[str, Locale]:
    """The catalog of each language in the folder, by its code, such as "de" for
    de.toml. A text that a catalog lacks comes from English, so that a comment never
    fails for want of one; the tests hold every catalog of this repository complete.
    """
    catalogs = {
        path.stem: tomllib.loads(path.read_text(encoding="utf-8"))
        for path in sorted(folder.glob("*.toml"))
    }
    english = catalogs["en"]["text"]
    return {
        code: Locale(
            name=catalog["name"],
            address=catalog.get("address", ""),
            date=catalog.get("date", ""),
            months=tuple(catalog.get("months", ())),
            stopwords=frozenset(catalog.get("stopwords", ())),
            texts=english | catalog["text"],
        )
        for code, catalog in catalogs.items()
    }


# The languages of the comments: a catalog for each in locales/, with its texts, how
# it names a day, and its stopwords. A new language is one more file there; the
# prompt, the schema of the answer and the guess of a reporter's language take it.
LOCALES = load_locales(TOOL / "locales")
TEXT = {code: locale.texts for code, locale in LOCALES.items()}
LANGUAGES = tuple(sorted(LOCALES))
# The language of an answer that no catalog has: the AI writes in the reporter's
# language, and the assistant's own words are English, with days in ISO 8601.
OTHER = "other"
ANSWER_LANGUAGES = [*LANGUAGES, OTHER]
# The letters of a word in any language, for the guess of a reporter's language.
LETTERS = re.compile(r"[^\W\d_]+")
# Letters that only one language of the catalogs writes, each of which counts for it
# as one of its stopwords does: Chinese and Japanese leave no space between their
# words, so the guess counts their letters, and Russian and Ukrainian, which share
# most of the Cyrillic alphabet, each have four that the other lacks. Hangul is
# Korean only and kana are Japanese only; a Chinese character counts for Japanese
# in a text with at least one kana for every ten of them, and for Chinese otherwise,
# in the script that TRADITIONAL and SIMPLIFIED tell.
# The languages of the Latin script share most of their letters as well, and a
# short report has few words: ñ and the marks ¿ and ¡ are Spanish only, ß is
# German, ã and õ are Portuguese, œ is French, ì and ò are Italian, ł, ń, ś, ź and ż
# are Polish, and ğ, ı and ş are Turkish. A letter that two of them write, such as the
# ç of French and Portuguese or the ù of Italian and of the French "où", counts for
# none, and neither does one of a neighbor without a catalog, such as the ą and the ę
# of Lithuanian or the ć of Croatian.
OWN_LETTERS = {
    "de": re.compile("ß"),
    "es": re.compile("[ñ¿¡]"),
    "fr": re.compile("œ"),
    "it": re.compile("[ìò]"),
    "ko": re.compile("[\u1100-\u11ff\u3131-\u318e\uac00-\ud7a3]"),
    "pl": re.compile("[łńśźż]"),
    "pt": re.compile("[ãõ]"),
    "ru": re.compile("[ёъыэ]"),
    "tr": re.compile("[ğış]"),
    "uk": re.compile("[ґєії]"),
}
# Hiragana and katakana, without the middle dot that Chinese writes too.
KANA = re.compile(
    "[\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff\uff66-\uff9d]"
)
# The Chinese characters, which Japanese writes as kanji.
HAN = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
# The characters that only one of the two scripts of Chinese writes, of the words that
# reports have most often, such as "this", "open", "error" and "setting". A character
# that both write in some word, such as 后, 里 and 台, tells nothing. The text is in the
# script of which it has more, and in the simplified one when it has none of either.
TRADITIONAL = re.compile(
    "["
    "這個們來時後無對從會說開關點應該檢視設檔錯誤資訊選項顯現網頁連線機電"
    "腦軟體執動載傳輸內還過請問題發產為與於當讓給沒種樣麼幾幫謝嗎啟閉單雙"
    "擊鍵鈕圖畫標籤類號碼帳戶儲刪變導據庫處裝測試環結構瀏覽鏡務間數寫讀學"
    "實際總經組織統計記錄訪權許證驗確認聯繼續難換轉遠邊調節級優縮滾響鎖滿"
    "亂減獲書貼頭條隱灣簡語雖較"
    "]"
)
SIMPLIFIED = re.compile(
    "["
    "这个们来时无对从会说开关点应该检视设档错误资讯选项显现网页连线机电脑"
    "软体执动载传输内还过请问题发产为与当让给没种样么几帮谢吗启闭单双击键"
    "钮图画标签类号码帐户储删变导据库处装测试环结构浏览镜务间数写读学实际"
    "总经组织统计记录访权许证验确认联继续难换转远边调节级优缩滚响锁满乱减"
    "获书贴头条隐湾简语虽较"
    "]"
)
# The letters of the Cyrillic script that Russian doesn't write, in small letters: a
# text with one, such as the і of Ukrainian and Belarusian or the ј of Serbian and
# Macedonian, is none in Russian. Bulgarian writes no such letter, but these words in
# almost every sentence.
NOT_RUSSIAN = re.compile("[\u0450\u0452-\u052f]")
BULGARIAN = frozenset(
    {"е", "се", "са", "че", "ще", "съм", "това", "този", "след", "със", "във", "няма"}
)
# The languages of the catalogs whose word for a number of days takes a third form,
# "days.few", by the rules of the Unicode CLDR for Russian and Ukrainian: "days.one"
# after 1, 21 and 31, "days.few" after 2 to 4 and 22 to 24, and "days.other" after
# every other number, such as 5, 11 or 25. Every other catalog has "days.one" for 1
# and "days.other" for the rest.
FEW = frozenset({"ru", "uk"})
# Words that tell little of what an issue is about, which the search for older
# issues like it leaves out.
# The stopwords of every catalog are among them, except those that tell what an
# issue is about: common words of technical English titles, such as the Jest test
# framework, a network card (NIC), "ama" and "bile", and words of a subject that
# only one language writes, such as the Spanish "sesión" and the Italian
# "aggiornamento" (update). They still tell their language, but the search keeps
# them. A short word that two languages share, such as the "una" of Spanish and
# Italian, counts for neither and is among them as well.
TECHNICAL_WORDS = frozenset(
    {
        "jest", "nic", "ama", "bile", "sesión", "cuenta", "aggiornamento", "opstarten",
        "configurazione", "caricato", "risponde",
    }
)  # fmt: skip
COMMON_WORDS = frozenset(
    frozenset[str]().union(*(locale.stopwords for locale in LOCALES.values()))
    - TECHNICAL_WORDS
    | {
        "in", "no",
        "are", "was", "were", "from", "into", "doesn", "don", "isn", "won",
        "cannot", "can't", "anymore", "there", "should", "would", "could",
        "issue", "bug", "error", "problem", "feature", "request", "help",
        "please", "work", "working", "any", "all", "new", "use", "using",
        "fuer", "von", "kein", "einen", "einem", "einer", "bitte", "geht",
        "una", "del", "como", "porque", "está", "quando", "mais", "aqui", "sua",
    }
)  # fmt: skip


# Chinese and Japanese leave no blank between their words, so a title in them is one
# word, which the search for older issues finds only where an issue has each of its
# characters: a whole sentence finds nothing. These characters and words say little of
# what an issue is about, as COMMON_WORDS do, and part what lies between them; the
# words of `kept`, such as "download" and "backend", are written with some of them.
UNSPACED = re.compile(f"{HAN.pattern}|{KANA.pattern}")
FILLERS = re.compile(
    "(?P<kept>前端|后端|後端|后台|後台|後臺|下载|下載|上传|上傳|下拉|上下文|中文|在线"
    "|線上|会话|會話|对话|對話|过滤|過濾|时间|時間|定时|定時|性能|智能)|["
    "的了是在和与或就都也很不没无法能会要把被让给对从到时后前中上下有个这"
    "那为什么怎样如何请问吗呢吧啊我你他它们着过还又再但而且因所以之于及等"
    "当時後無對從這個為嗎們還過與於當請問會讓給沒麼"
    "]"
    "|支持|支援|希望|增加|添加|新增|追加|建议|建議|出现|出現"
    "|発生|提供|使用|进行|進行|考虑|考慮|官方|版本|设置|設定"
    "|报错|错误|錯誤|异常|異常|失败|失敗|自动|自動|显示|顯示"
    "|表示|情况|情況|場合|已经|已經|实现|實現|优化|優化|対応"
    "|更新|具合"
)
# A part of such a title: a word of another script, katakana, or Chinese characters.
TITLE_PART = re.compile(
    rf"[A-Za-z0-9_]+|(?:(?![\u3041-\u309f]){KANA.pattern})+|{HAN.pattern}+"
)
# The most characters of a part of Chinese: pieces of four found more than pieces of two
# and than what stands between the fillers as a whole.
LONGEST_PART = 4


def parts_of(word: str) -> list[str]:
    """The parts of a word of a title for GitHub's search: the word itself, or, of one
    with Chinese characters or kana, its words of other scripts and what lies between
    its FILLERS and its hiragana, in pieces of LONGEST_PART characters."""
    if not UNSPACED.search(word):
        return [word]
    parts: list[str] = []
    parted = FILLERS.sub(lambda filler: filler["kept"] or " ", word)
    for run in TITLE_PART.findall(parted):
        # A last character alone stays with the piece before it.
        size = LONGEST_PART if HAN.match(run) else len(run)
        starts = range(0, max(len(run) - 1, 1), size)
        parts += [run[start : start + size] for start in starts[:-1]]
        parts.append(run[starts[-1] :])
    return parts


def plural_form(count: int, language: str) -> str:
    """The form of a word after the number in the language, as FEW describes them:
    "one", "few" or "other"."""
    if language not in FEW:
        return "one" if count == 1 else "other"
    if count % 10 == 1 and count % 100 != 11:
        return "one"
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return "few"
    return "other"


def detect_language(text: str) -> str:
    """The language of the catalog whose stopwords and letters of its own, as
    OWN_LETTERS describes them, the text has the most of; English when no other
    language has more, or fewer than two, so that one stray short word or letter in
    a log or in code doesn't decide. One is enough for Russian in a text whose script
    says the rest (only_russian)."""
    lowered = text.lower()
    words = Counter(LETTERS.findall(lowered))
    letters = own_letters(lowered)
    hits = {
        code: sum(words[word] for word in locale.stopwords) + letters.get(code, 0)
        for code, locale in LOCALES.items()
    }
    best = max(LANGUAGES, key=lambda code: (hits[code], code == "en"))
    enough = 1 if best == "ru" and only_russian(lowered, words) else 2
    return best if hits[best] >= enough and hits[best] > hits["en"] else "en"


def only_russian(text: str, words: Counter[str]) -> bool:
    """Whether a text in small letters with a word of Russian can be in no other
    language of the Cyrillic script: a short report such as "Карта пустая после
    обновления." has one stopword and none of the letters of Russian alone."""
    return not (NOT_RUSSIAN.search(text) or BULGARIAN & words.keys())


def own_letters(text: str) -> dict[str, int]:
    """How many letters of its own the text has of each language that writes some,
    as OWN_LETTERS describes them, with the Chinese characters for Japanese or for
    the script of Chinese that the text is in."""
    counts = {code: len(found.findall(text)) for code, found in OWN_LETTERS.items()}
    kana = len(KANA.findall(text))
    han = len(HAN.findall(text))
    counts |= {"ja": kana, "zh": 0, "zh-Hant": 0}
    if kana * 10 >= han:
        return counts | {"ja": kana + han}
    traditional = len(TRADITIONAL.findall(text)) > len(SIMPLIFIED.findall(text))
    return counts | {"zh-Hant" if traditional else "zh": han}


def format_date(moment: datetime, language: str) -> str:
    """A day as the comments of the language name it, such as "2. November 2026"; in
    ISO 8601 for a language without a catalog or a catalog without a date."""
    locale = LOCALES.get(language)
    if locale is None or not locale.date:
        return moment.date().isoformat()
    return locale.date.format(
        day=moment.day, month=locale.months[moment.month - 1], year=moment.year
    )


def texts(language: str) -> dict[str, str]:
    """The texts of the comments in the language, from its catalog in locales/; in
    English for OTHER, a language without a catalog, whose answer the AI still
    writes in the reporter's language."""
    return TEXT.get(language, TEXT["en"])


def say(language: str, key: str, **values: object) -> str:
    return texts(language)[key].format(**values)
