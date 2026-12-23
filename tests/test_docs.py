"""The pictures of the documentation, the hooks of its website, how the project
presents itself on GitHub and its Marketplace, and what its documentation says."""

import dataclasses
import importlib.util
import inspect
import json
import posixpath
import re
import subprocess
import sys
import textwrap
import tomllib
from datetime import date, datetime, timedelta
from html import escape as html_escape
from operator import attrgetter
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import issue_assistant as assistant
from support import replace_everywhere

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "docs" / "images"
# The screenshots and the animation of docs/images; scripts/diagrams.sh draws and
# checks the pictures of the diagrams in docs/images/diagrams.
SCREENSHOTS = sorted(path for path in IMAGES.iterdir() if path.name != "diagrams")
RAW = "https://raw.githubusercontent.com/Dennis-Otto/issue-assistant/main/"
DOCUMENTS = [
    ROOT / "README.md",
    ROOT / "README.de.md",
    *sorted((ROOT / "docs").rglob("*.md")),
]
PICTURE = (
    "<picture>\n"
    '  <source media="(prefers-color-scheme: dark)" srcset="{dark}">\n'
    '  <img src="{light}" alt="A demo">\n'
    "</picture>"
)
# The variants of the animation at the top of the README and of the home page, in the
# order of their <source>s: the first one whose condition holds is shown.
HERO = [
    (
        "(prefers-reduced-motion: reduce) and (max-width: 600px) and "
        "(prefers-color-scheme: dark)",
        "hero-mobile-still-dark.webp",
    ),
    (
        "(prefers-reduced-motion: reduce) and (max-width: 600px)",
        "hero-mobile-still-light.webp",
    ),
    (
        "(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)",
        "hero-still-dark.webp",
    ),
    ("(prefers-reduced-motion: reduce)", "hero-still-light.webp"),
    (
        "(max-width: 600px) and (prefers-color-scheme: dark)",
        "hero-mobile-dark.webp",
    ),
    ("(max-width: 600px)", "hero-mobile-light.webp"),
    ("(prefers-color-scheme: dark)", "hero-dark.webp"),
]

_spec = importlib.util.spec_from_file_location(
    "mkdocs_hooks", ROOT / "scripts" / "mkdocs_hooks.py"
)
assert _spec and _spec.loader
hooks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hooks)
# The pages of the pictures in docs/images, which scripts/images/render.py takes in a
# browser: built here without one.
_spec = importlib.util.spec_from_file_location(
    "pages", ROOT / "scripts" / "images" / "pages.py"
)
assert _spec and _spec.loader
pages = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pages)
RENDER = "run bash scripts/render-images.sh and commit docs/images and scripts/images/manifest.json"


# The headers of pictures, as far as the hook reads them.


def png(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
    )


def webp(chunk: bytes, data: bytes) -> bytes:
    size = len(data).to_bytes(4, "little")
    return (
        b"RIFF" + (12 + len(data)).to_bytes(4, "little") + b"WEBP" + chunk + size + data
    )


def extended(width: int, height: int) -> bytes:
    """A WebP with the chunk VP8X, as an animation has it."""
    canvas = (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    return webp(b"VP8X", b"\x12\x00\x00\x00" + canvas)


def lossless(width: int, height: int) -> bytes:
    bits = (width - 1) | (height - 1) << 14 | 1 << 28
    return webp(b"VP8L", b"\x2f" + bits.to_bytes(4, "little"))


def lossy(width: int, height: int, scale: int = 0) -> bytes:
    sizes = (width | scale << 14).to_bytes(2, "little") + (
        height | scale << 14
    ).to_bytes(2, "little")
    return webp(b"VP8 ", b"\x50\x09\x00\x9d\x01\x2a" + sizes)


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    """A folder of pages with the pictures that the tests of the hook show."""
    (tmp_path / "images").mkdir()
    for name, header in {
        "a-light.png": png(1600, 900),
        "a-dark.png": png(1600, 900),
        "b-light.webp": lossless(1200, 800),
        "b-dark.webp": lossless(1200, 800),
        "hero-light.webp": extended(1395, 1251),
        "hero-dark.webp": extended(1395, 1251),
        "hero-mobile-light.webp": extended(860, 1700),
        "hero-mobile-dark.webp": extended(860, 1700),
        "hero-still-light.webp": lossless(1395, 1251),
        "hero-still-dark.webp": lossless(1395, 1251),
        "hero-mobile-still-light.webp": lossless(860, 1700),
        "hero-mobile-still-dark.webp": lossless(860, 1700),
    }.items():
        (tmp_path / "images" / name).write_bytes(header)
    return tmp_path


def sources(text: str) -> list[list[tuple[str, str]]]:
    """The <source>s of each picture of a page: their conditions and their files."""
    return [
        [
            (source["media"], source["srcset"].rsplit("/", 1)[-1])
            for source in hooks.SOURCE.finditer(picture["sources"])
        ]
        for picture in hooks.PICTURE.finditer(text)
    ]


def hero(prefix: str) -> str:
    """The hero of the README, with its files in the folder at prefix."""
    lines = "".join(
        f'  <source media="{media}" srcset="{prefix}{name}">\n' for media, name in HERO
    )
    return f'<picture>\n{lines}  <img src="{prefix}hero-light.webp" alt="A demo">\n</picture>'


# The pictures themselves.


def test_every_picture_that_the_documentation_shows_on_main_exists():
    # The link check skips these addresses, since a pull request can't show them yet.
    shown = [
        (document.name, match[1])
        for document in DOCUMENTS
        for match in re.finditer(
            rf'{re.escape(RAW)}([^")\s]+)', document.read_text("utf-8")
        )
    ]
    assert shown
    for name, path in shown:
        assert (ROOT / path).is_file(), f"{name} shows {path}, which doesn't exist"


def test_every_page_that_the_documentation_links_on_main_exists():
    # The link check skips these addresses too, since a pull request that adds a page
    # can't link it yet. The README links them in full, since the Marketplace shows it.
    linked = [
        (document.name, match[2])
        for document in DOCUMENTS
        for match in re.finditer(
            r"https://(github\.com/Dennis-Otto/issue-assistant/blob|"
            r"raw\.githubusercontent\.com/Dennis-Otto/issue-assistant)/main/"
            r"(docs/[^#?\")\s]+\.md|README\.de\.md)",
            document.read_text("utf-8"),
        )
    ]
    assert ("README.md", "docs/comparison.md") in linked
    assert ("README.md", "README.de.md") in linked
    for name, path in linked:
        assert (ROOT / path).is_file(), f"{name} links {path}, which doesn't exist"


def website_page(source: Path) -> str:
    # docs/faq.md is faq.html and docs/faq.de.md de/faq.html, as the site builds them.
    page = source.relative_to(ROOT / "docs").with_suffix("").as_posix()
    if page.endswith(".de"):
        return f"de/{page.removesuffix('.de')}.html"
    return f"{page}.html"


@pytest.mark.mutation_unsafe
def test_every_address_of_the_website_names_a_page_and_a_heading_that_it_has():
    # The website is built with use_directory_urls: false, so a page is
    # troubleshooting.html, and troubleshooting/ is a 404. The workflows name these
    # addresses in their errors, the templates and the code in what they post, such as
    # getting-started.html#turn-on-updates, and no link check reads either.
    site = "https://dennis-otto.github.io/issue-assistant/"
    folders = (".github", "docs", "issue_assistant", "locales", "templates", "prompts")
    texts = [
        path
        for folder in (*folders, "scripts")
        for path in (ROOT / folder).rglob("*")
        if path.suffix in {".md", ".py", ".toml", ".yml", ".yaml", ".json", ".sh"}
    ]
    # The changelog names what an earlier website had.
    texts += [path for path in ROOT.glob("*.md") if path.name != "CHANGELOG.md"]
    texts.append(ROOT / "action.yml")
    linked = {
        (path.relative_to(ROOT).as_posix(), match[1].rstrip(".,:;"), match[2])
        for path in texts
        for match in re.finditer(
            rf"{re.escape(site)}([^\s\"'`)<>#?*]*)(?:#([\w-]+))?",
            path.read_text("utf-8"),
        )
    }
    assert ("README.de.md", "de/", None) in linked
    updates = ("getting-started.html", "turn-on-updates")
    assert ("issue_assistant/paths.py", *updates) in linked
    pages = {
        website_page(source): slugs(source.read_text("utf-8"))
        for source in (ROOT / "docs").rglob("*.md")
    }
    # The start pages answer at their folder as well.
    pages |= {"": pages["index.html"], "de/": pages["de/index.html"]}
    for name, page, anchor in sorted(linked, key=str):
        assert page in pages, f"{name} links {site}{page}, which the website lacks"
        assert anchor is None or anchor in pages[page], (
            f"{name} links {site}{page}#{anchor}, a heading that the page lacks"
        )


def test_the_readme_links_only_full_addresses():
    # The Marketplace shows the README on a page of its own, where a relative link leads
    # nowhere.
    readme = (ROOT / "README.md").read_text("utf-8")
    relative = re.findall(r"\]\((?!https?://|mailto:|#)([^)]+)\)", readme)
    assert not relative, f"the README links {relative} relatively"


def test_every_picture_is_a_webp_that_comes_light_and_dark_and_is_shown():
    shown = "\n".join(document.read_text("utf-8") for document in DOCUMENTS)
    for picture in SCREENSHOTS:
        match = re.fullmatch(r"([a-z-]+)-(light|dark)\.webp", picture.name)
        assert match, f"{picture.name} isn't named name-light.webp or name-dark.webp"
        other = "dark" if match[2] == "light" else "light"
        assert (IMAGES / f"{match[1]}-{other}.webp").is_file()
        assert hooks.size(picture) == hooks.size(IMAGES / f"{match[1]}-{other}.webp")
        assert f"images/{picture.name}" in shown, f"no page shows {picture.name}"


def test_only_the_heroes_move_and_the_still_pictures_are_lossless():
    for picture in SCREENSHOTS:
        data = picture.read_bytes()
        assert data[:4] == b"RIFF" and data[8:12] == b"WEBP", picture.name
        animated = data[12:16] == b"VP8X" and data[20] & 0x02
        if re.fullmatch(r"hero(-mobile)?-(light|dark)\.webp", picture.name):
            assert animated, f"{picture.name} is no animation"
        else:
            assert not animated, f"{picture.name} moves"
            # Lossless WebP keeps every pixel of the screenshot, as a PNG does.
            assert b"VP8L" in data[12:40] and b"VP8 " not in data, picture.name


def stale_pictures() -> list[str]:
    committed = json.loads(pages.MANIFEST.read_text("utf-8"))
    current = pages.manifest(pages.sources(), pages.CAMERA.read_text("utf-8"))
    return pages.stale(committed, current)


def test_the_pictures_show_what_the_assistant_posts():
    # The pages of the pictures come from the texts of the assistant, its cleaning,
    # pages.py and style.css, and render.py takes them: when one of them changed since
    # the pictures were rendered, they show what the assistant no longer posts.
    text = pages.MANIFEST.read_text("utf-8")
    current = pages.manifest_text(pages.sources(), pages.CAMERA.read_text("utf-8"))
    stale = pages.stale(json.loads(text), json.loads(current))
    assert not stale, (
        f"The pictures of {', '.join(stale)} in docs/images were rendered from "
        f"other texts or pages than this commit has: {RENDER}."
    )
    # As render.py writes it.
    assert text == current


def test_a_changed_text_of_the_assistant_leaves_its_picture_behind(monkeypatch):
    monkeypatch.setitem(assistant.TEXT["en"], "fixed", "Fixed by #{pull}.")
    assert stale_pictures() == ["hero"]


def test_a_changed_cleaning_leaves_the_pictures_of_steered_answers_behind(
    monkeypatch,
):
    replace_everywhere(monkeypatch, "sanitize", lambda text, *_: text)
    assert stale_pictures() == ["cleaning", "steered"]


def test_the_manifest_names_what_differs():
    current = {"camera": "a", "pages": {"analysis": "b", "steered": "c"}}
    assert pages.stale(current, current) == []
    assert pages.stale({}, current) == ["analysis", "steered", "render.py"]
    committed = {"camera": "a", "pages": {"analysis": "b", "old": "d"}}
    assert pages.stale(committed, current) == ["old", "steered"]
    assert pages.manifest({"analysis": "x\r\ny"}, "z") == pages.manifest(
        {"analysis": "x\ny"}, "z"
    )


def test_every_picture_belongs_to_a_page_of_the_manifest():
    names = json.loads(pages.MANIFEST.read_text("utf-8"))["pages"]
    for picture in SCREENSHOTS:
        page = re.sub(r"(-mobile)?(-still)?-(light|dark)\.webp$", "", picture.name)
        assert page in names, (
            f"no page of scripts/images/pages.py renders {picture.name}"
        )
    for name in names:
        assert (IMAGES / f"{name}-light.webp").is_file(), f"{name}: {RENDER}"


def test_the_pages_are_built_without_a_browser():
    # The tests build the pages with the tools of requirements-dev.txt; only render.py
    # needs Pillow and Playwright, in the image of scripts/render-images.sh.
    source = (ROOT / "scripts" / "images" / "pages.py").read_text("utf-8")
    assert not re.search(r"^\s*(from|import) (PIL|playwright)\b", source, re.M)
    camera = pages.CAMERA.read_text("utf-8")
    assert "import pages" in camera and "pages.sources()" in camera


def test_the_steered_issues_show_what_the_ai_reads_and_what_is_posted():
    found = pages.sources()["steered"]
    # The HTML comment never reaches the AI, and nothing that apply posts links
    # elsewhere or mentions anyone.
    assert pages.read_by_the_ai(pages.STEERED[0][1]) == (
        "The export of the history stops after 30 seconds."
    )
    for _, issue, answer, _ in pages.STEERED:
        assert html_escape(issue) in found and html_escape(answer) in found
    posted = re.findall(r'class="cell posted"><div class="markdown">(.*?)</div>', found)
    assert len(posted) == len(pages.STEERED)
    assert not any("<a " in text or "mention" in text for text in posted)
    assert "<code>@sam-demo</code>" in posted[1]


def test_the_demo_token_must_look_like_a_secret(monkeypatch, tmp_path):
    config = pages.demo_repository(tmp_path)
    monkeypatch.setattr(assistant, "looks_secret", lambda *_: False)
    with pytest.raises(SystemExit, match="no longer looks like a secret"):
        pages.cleaning(config)


def test_phones_get_a_portrait_hero_and_less_motion_a_still_one():
    for theme in ("light", "dark"):
        width, height = hooks.size(IMAGES / f"hero-{theme}.webp")
        assert width > height
        assert hooks.size(IMAGES / f"hero-still-{theme}.webp") == (width, height)
        width, height = hooks.size(IMAGES / f"hero-mobile-{theme}.webp")
        assert height > width
        assert hooks.size(IMAGES / f"hero-mobile-still-{theme}.webp") == (
            width,
            height,
        )


def test_the_readme_and_the_home_page_show_every_variant_of_the_hero():
    for document in (ROOT / "README.md", ROOT / "docs" / "index.md"):
        assert sources(document.read_text("utf-8"))[0] == HERO, document.name


# The hooks of the website.


def test_the_website_runs_the_hooks_of_the_blueprint_too():
    # The hooks of mkdocs.yml replace those of .github/mkdocs-blueprint.yml, whose
    # hook tries a failed download again: without it, one slow answer of the server
    # of a font fails the strict build of a pull request.
    blueprint = (ROOT / ".github" / "mkdocs-blueprint.yml").read_text("utf-8")
    # Read as text: the file has tags of Python that a safe loader refuses.
    block = re.search(r"^hooks:\n((?:  - .+\n)+)", blueprint, re.MULTILINE)
    assert block
    inherited = re.findall(r"^  - (.+)$", block[1], re.MULTILINE)
    assert inherited == [".github/mkdocs_blueprint.py"]
    own = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))["hooks"]
    assert own == [*inherited, "scripts/mkdocs_hooks.py"]
    assert all((ROOT / hook).is_file() for hook in own)


def test_the_website_shows_its_own_copies_of_the_pictures(docs: Path):
    html = f'<img src="{RAW}docs/images/a-light.png" alt="A">'
    assert (
        hooks.localized(html, "guide.html", docs)
        == '<img src="images/a-light.png" alt="A">'
    )
    assert (
        hooks.localized(html, "decisions/0001-record-decisions.html", docs)
        == '<img src="../images/a-light.png" alt="A">'
    )


def test_other_addresses_stay_as_they_are(docs: Path):
    html = (
        f'<img src="{RAW}.github/social-preview.png" alt="A">'
        f'<a href="{RAW}docs/images/a-light.png">the picture</a>'
    )
    assert hooks.localized(html, "guide.html", docs) == html


def test_the_switch_between_light_and_dark_chooses_the_picture(docs: Path):
    html = PICTURE.format(
        dark=f"{RAW}docs/images/a-dark.png", light=f"{RAW}docs/images/a-light.png"
    )
    # Lazy: the browser doesn't load the copy that the theme hides. The size keeps
    # the space for the picture while it loads.
    assert hooks.localized(html, "index.html", docs) == (
        '<img src="images/a-light.png#only-light" alt="A demo" loading="lazy" '
        'decoding="async" width="1600" height="900">'
        '<img src="images/a-dark.png#only-dark" alt="A demo" loading="lazy" '
        'decoding="async" width="1600" height="900">'
    )
    html = PICTURE.format(dark="../images/b-dark.webp", light="../images/b-light.webp")
    assert hooks.localized(html, "decisions/0001-record-decisions.html", docs) == (
        '<img src="../images/b-light.webp#only-light" alt="A demo" loading="lazy" '
        'decoding="async" width="1200" height="800">'
        '<img src="../images/b-dark.webp#only-dark" alt="A demo" loading="lazy" '
        'decoding="async" width="1200" height="800">'
    )


def test_each_theme_keeps_the_variants_of_its_picture(docs: Path):
    def copy(theme: str) -> str:
        def source(media: str, name: str, width: int, height: int) -> str:
            return (
                f'<source media="{media}" srcset="images/{name}-{theme}.webp" '
                f'width="{width}" height="{height}">'
            )

        return (
            "<picture>"
            + source(
                "(prefers-reduced-motion: reduce) and (max-width: 600px)",
                "hero-mobile-still",
                860,
                1700,
            )
            + source("(prefers-reduced-motion: reduce)", "hero-still", 1395, 1251)
            + source("(max-width: 600px)", "hero-mobile", 860, 1700)
            + f'<img src="images/hero-{theme}.webp#only-{theme}" alt="A demo" '
            'loading="lazy" decoding="async" width="1395" height="1251" '
            'class="off-glb"></picture>'
        )

    assert hooks.localized(hero(f"{RAW}docs/images/"), "index.html", docs) == (
        copy("light") + copy("dark")
    )
    assert hooks.localized(hero("images/"), "index.html", docs) == (
        copy("light") + copy("dark")
    )


def test_what_the_documentation_sets_itself_stays(docs: Path):
    html = (
        "<picture>"
        '<source media="(prefers-color-scheme: dark)" srcset="images/a-dark.png">'
        '<source media="(max-width: 600px)" srcset="images/b-light.webp">'
        '<img src="images/a-light.png" alt="A" width="800" loading="eager" class="wide">'
        "</picture>"
    )
    assert hooks.localized(html, "index.html", docs) == (
        '<picture><source media="(max-width: 600px)" srcset="images/b-light.webp" '
        'width="1200" height="800"><img src="images/a-light.png#only-light" alt="A" '
        'width="800" loading="eager" class="wide off-glb" decoding="async"></picture>'
        '<img src="images/a-dark.png#only-dark" alt="A" width="800" loading="eager" '
        'class="wide" decoding="async">'
    )


def test_a_picture_without_a_dark_variant_stays_as_it_is(docs: Path):
    html = (
        "<picture>"
        '<source media="(max-width: 600px)" srcset="images/b-light.webp">'
        '<img src="images/a-light.png" alt="A">'
        "</picture>"
    )
    assert hooks.localized(html, "index.html", docs) == html


def test_a_picture_on_another_server_has_no_size_to_read(docs: Path):
    html = PICTURE.format(
        dark="https://example.com/a-dark.png", light="https://example.com/a-light.png"
    )
    assert hooks.localized(html, "index.html", docs) == (
        '<img src="https://example.com/a-light.png#only-light" alt="A demo" '
        'loading="lazy" decoding="async">'
        '<img src="https://example.com/a-dark.png#only-dark" alt="A demo" '
        'loading="lazy" decoding="async">'
    )


def test_the_size_of_a_picture_comes_from_the_header_of_its_file(tmp_path: Path):
    for header, expected in (
        (png(1768, 2210), (1768, 2210)),
        (extended(1395, 1251), (1395, 1251)),
        (extended(16384, 1), (16384, 1)),
        (lossless(860, 1700), (860, 1700)),
        (lossless(16384, 16384), (16384, 16384)),
        # The two bits of scaling above the width and the height are no part of them.
        (lossy(640, 480, scale=3), (640, 480)),
    ):
        path = tmp_path / "picture"
        path.write_bytes(header)
        assert hooks.size(path) == expected


def test_a_picture_that_is_neither_png_nor_webp_fails_the_build(tmp_path: Path):
    for header in (b"GIF89a\x10\x00\x10\x00" + bytes(20), webp(b"ALPH", bytes(10))):
        path = tmp_path / "picture.gif"
        path.write_bytes(header)
        with pytest.raises(ValueError, match="neither a PNG nor a WebP"):
            hooks.size(path)


def test_a_missing_picture_fails_the_build(docs: Path):
    html = PICTURE.format(dark="images/c-dark.png", light="images/c-light.png")
    with pytest.raises(FileNotFoundError):
        hooks.localized(html, "index.html", docs)


def test_a_page_in_german_shows_the_pictures_of_docs(docs: Path):
    # The i18n plugin serves in de/ only the pictures in German, NAME.de.png as
    # de/images/NAME.png; a page in de/ shows the others from images/ of the default
    # language, which the build of the website found missing in de/images/ before.
    (docs / "images" / "a-dark.de.png").write_bytes(png(800, 450))
    html = PICTURE.format(dark="images/a-dark.png", light="images/a-light.png")
    shown = hooks.localized(html, "de/index.html", docs)
    assert 'src="images/a-dark.png#only-dark"' in shown
    assert 'src="../images/a-light.png#only-light"' in shown
    assert 'width="1600" height="900"' in shown
    assert 'width="800" height="450"' in shown
    # So does the English page that the plugin shows in de/ when it has no German one.
    deeper = html.replace('"images/', '"../images/')
    fallback = hooks.localized(deeper, "de/features/index.html", docs)
    assert 'src="../../images/a-light.png#only-light"' in fallback
    assert 'src="../images/a-dark.png#only-dark"' in fallback
    # The pages of the default language, and addresses elsewhere, stay as they are.
    other = '<img src="https://example.com/a.png"><img src="/images/a.png">'
    assert hooks.localized(other, "de/index.html", docs) == other
    assert 'src="images/a-light.png#only-light"' in hooks.localized(
        html, "index.html", docs
    )
    # A folder of pages that is no language finds nothing there.
    with pytest.raises(FileNotFoundError):
        hooks.localized(html, "features/index.html", docs)
    with pytest.raises(FileNotFoundError):
        hooks.localized(html.replace("a-", "c-"), "de/index.html", docs)


def test_a_source_that_the_hook_cannot_read_fails_the_build(docs: Path):
    # Each would be lost in both copies of the picture.
    for source in (
        '<source type="image/avif" srcset="images/a-light.avif">',
        '<source srcset="images/b-light.webp" media="(max-width: 600px)">',
    ):
        html = (
            "<picture>"
            '<source media="(prefers-color-scheme: dark)" srcset="images/a-dark.png">'
            f'{source}<img src="images/a-light.png" alt="A">'
            "</picture>"
        )
        with pytest.raises(ValueError, match="unsupported <source>"):
            hooks.localized(html, "index.html", docs)


def test_diagrams_scroll_sideways_on_small_screens():
    diagram = '<pre class="mermaid"><code>flowchart TB\n  a --&gt; b</code></pre>'
    html = f"<p>Before</p>\n{diagram}\n<pre><code>code</code></pre>"
    # On the finished page, since the hook of the blueprint draws a diagram only
    # after the hooks of the content.
    assert hooks.on_post_page(html, None, None) == (
        f'<p>Before</p>\n<div class="diagram" tabindex="0">{diagram}</div>\n'
        "<pre><code>code</code></pre>"
    )
    settings = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    assert "stylesheets/diagrams.css" in settings["extra_css"]
    style = (ROOT / "docs" / "stylesheets" / "diagrams.css").read_text("utf-8")
    assert ".diagram" in style and "min-width" in style and "overflow-x" in style


def test_the_pictures_of_a_diagram_stay_for_the_hook_of_the_blueprint(docs: Path):
    # The folder of the fixture has no picture of a diagram: the hook reads no size.
    # A page gives the path from its folder, and the README from the root;
    # the page of the automation, which the hook of the blueprint writes, shows the
    # pictures that it serves from .github/, which docs/ lacks.
    for folder in (
        "images/diagrams/",
        "../images/diagrams/",
        "docs/images/diagrams/",
        "assets/images/automation/",
    ):
        html = PICTURE.format(dark=f"{folder}a-b.dark.svg", light=f"{folder}a-b.svg")
        assert hooks.localized(html, "index.html", docs) == html


@pytest.mark.parametrize(
    ("folder", "served", "outside"),
    [
        # The README gives the path from the root of the repository.
        ("docs/images/diagrams/", "images/diagrams/", False),
        # The page of the automation, whose pictures the blueprint keeps in .github/.
        ("assets/images/automation/", "assets/images/automation/", True),
    ],
)
def test_the_website_shows_each_diagram_in_the_scheme_of_the_reader(
    tmp_path: Path, folder: str, served: str, outside: bool
):
    # The hooks in the order of MkDocs: by its priority, the content hook of this
    # project before that of the blueprint, which shows the pictures of a diagram as
    # one picture for each scheme, sized from the root of its SVG, and the finished
    # page last, which leaves them as they are.
    docs = tmp_path / "docs"
    pictures = tmp_path / ".github" / "pictures" if outside else docs / served
    pictures.mkdir(parents=True)
    files = []
    for name in ("a-b.svg", "a-b.dark.svg"):
        (pictures / name).write_text(
            '<svg width="949.1" height="995.74" viewBox="-12 -12 949.1 995.74" '
            'xmlns="http://www.w3.org/2000/svg"></svg>',
            "utf-8",
        )
        files.append(
            SimpleNamespace(
                dest_uri=f"{served}{name}", abs_src_path=str(pictures / name)
            )
        )
    spec = importlib.util.spec_from_file_location(
        "mkdocs_blueprint", ROOT / ".github" / "mkdocs_blueprint.py"
    )
    assert spec and spec.loader
    blueprint = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(blueprint)
    page = SimpleNamespace(
        file=SimpleNamespace(
            url="architecture.html",
            src_uri="architecture.md",
            dest_uri="architecture.html",
        ),
        meta={},
    )
    html = PICTURE.format(dark=f"{folder}a-b.dark.svg", light=f"{folder}a-b.svg")
    content = hooks.on_page_content(
        f"<p>{html}</p>", page, {"docs_dir": str(docs)}, None
    )
    content = blueprint.on_page_content(
        content, page, SimpleNamespace(docs_dir=str(docs), plugins={}), files
    )
    shown = (
        '<img src="{served}a-b{scheme}.svg#only-{name}" alt="A demo" width="949" '
        'height="996" loading="lazy" decoding="async">'
    )
    assert hooks.on_post_page(content, None, None) == (
        "<p>"
        + shown.format(served=served, scheme="", name="light")
        + shown.format(served=served, scheme=".dark", name="dark")
        + "</p>"
    )


def test_the_hook_changes_the_html_of_each_page(docs: Path):
    page = SimpleNamespace(
        file=SimpleNamespace(url="security.html", src_uri="security.md")
    )
    html = PICTURE.format(dark="images/b-dark.webp", light="images/b-light.webp")
    assert hooks.on_page_content(html, page, {"docs_dir": str(docs)}, None) == (
        '<img src="images/b-light.webp#only-light" alt="A demo" loading="lazy" '
        'decoding="async" width="1200" height="800">'
        '<img src="images/b-dark.webp#only-dark" alt="A demo" loading="lazy" '
        'decoding="async" width="1200" height="800">'
    )


def test_the_theme_of_the_system_applies_before_the_pictures_load():
    # Material sets the theme of a first visit only when its script has loaded, at
    # the end of the page; until then the light copies would show, and load.
    page = (
        '<body data-md-color-scheme="default"><header><form><input '
        'data-md-color-media="(prefers-color-scheme: dark)"></form></header>'
        "<main><img></main><header>a heading</header></body>"
    )
    assert hooks.on_post_page(page, None, None) == page.replace(
        "</header>", "</header>" + hooks.SCHEME, 1
    )
    # A theme chosen with the switch stays the stored one.
    assert hooks.SCHEME.startswith('<script>try{if(!__md_get("__palette"))')
    assert "matchMedia" in hooks.SCHEME and hooks.SCHEME.endswith("</script>")
    # The automatic entry of the switch always holds and names no scheme; the
    # entry for the scheme of the system that holds comes after it.
    assert 'media!=="(prefers-color-scheme)"&&matchMedia(media)' in hooks.SCHEME
    assert hooks.on_post_page("<p>No header</p>", None, None) == "<p>No header</p>"


def test_the_hook_knows_every_picture_of_the_documentation():
    for document in DOCUMENTS:
        text = document.read_text("utf-8")
        # The READMEs, which no page includes, as the hook would treat them, and a
        # German page where the website shows it, in de/.
        url = (
            "guide.html"
            if document.parent == ROOT
            else re.sub(
                r"^(.+?)(\.de)?\.md$",
                lambda page: ("de/" if page[2] else "") + f"{page[1]}.html",
                document.relative_to(ROOT / "docs").as_posix(),
            )
        )
        html = hooks.localized(text, url, ROOT / "docs")
        assert text.count("<picture>") == len(hooks.PICTURE.findall(text)), url
        # The hook of the blueprint draws each diagram live from its pictures, which
        # stay as they are until then.
        figures = drawn(text)
        assert all(picture in html for _, picture in figures), url
        count = text.count("<picture>") - len(figures)
        assert html.count("#only-light") == html.count("#only-dark") == count
        assert html.count('loading="lazy"') == 2 * count
        assert html.count(RAW + "docs/") == 0, document.name


# How the project presents itself: its listing on the GitHub Marketplace, the README
# that becomes the page of the listing, and the description and the topics of the
# repository, which GitHub's search and the search engines read.

# The colors that the Marketplace has for the badge of an action.
MARKETPLACE_COLORS = {
    "white",
    "black",
    "gray-dark",
    "yellow",
    "blue",
    "green",
    "orange",
    "red",
    "purple",
}


def load_toml(path: str) -> dict:
    return tomllib.loads((ROOT / path).read_text("utf-8"))


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> dict:
    """The settings of the repository as the settings bot applies them, read by the
    bot's own code: those of repository.toml with this project's own on top."""
    monkeypatch.syspath_prepend(str(ROOT / ".github"))
    from blueprint.settings import Settings

    return Settings.load(ROOT / ".github" / "repository.toml").repository


def tagline(text: str) -> str:
    """The sentence in bold that a page opens with, below its heading."""
    match = re.search(r"^\*\*([^*\n]+)\*\*", text, re.MULTILINE)
    assert match, "no tagline"
    return match[1]


def listing() -> str:
    """The address of the action's listing on the GitHub Marketplace, which the name
    in action.yml gives: in lower case, with a hyphen for each space."""
    action = yaml.safe_load((ROOT / "action.yml").read_text("utf-8"))
    slug = re.sub(r"[^a-z0-9]+", "-", action["name"].lower()).strip("-")
    return f"https://github.com/marketplace/actions/{slug}"


def test_the_action_has_a_name_of_its_own_on_the_marketplace():
    action = yaml.safe_load((ROOT / "action.yml").read_text("utf-8"))
    # The Marketplace lists an action only under a name that no other action has, at
    # the address that the name gives. issue-assistant belongs to workflowkit's
    # "Issue Assistant"; this address was free on 2026-10-12, and the action is
    # listed there since.
    assert (
        listing() == "https://github.com/marketplace/actions/read-only-issue-assistant"
    )
    # The violet of the hero and of the social preview.
    assert action["branding"]["color"] in MARKETPLACE_COLORS
    assert action["branding"]["color"] == "purple"
    # The word that maintainers search for, within what the listing shows.
    assert "triage" in action["description"] and len(action["description"]) <= 125


def test_the_readme_says_what_why_and_how_before_the_animation():
    # The page of the listing on the Marketplace is the README, and the animation
    # fills the screen: what comes before it is what a visitor sees first.
    text = (ROOT / "README.md").read_text("utf-8")
    top = text[: text.index("<picture>")]
    assert top.startswith("# Issue assistant\n\n**")
    assert tagline(top).startswith("Safe AI issue triage")
    assert len(re.findall(r"^- \*\*", top, re.MULTILINE)) == 3
    (commands,) = re.findall(r"^```sh\n(.*?)^```$", top, re.MULTILINE | re.DOTALL)
    # The commands clone the latest release at its tag, whose commit and tag install
    # takes from the clone, so that nobody looks up a hash, and set up GitHub too.
    assert '--branch "$tag"' in commands and "--ref" not in commands
    # They clone into a new folder, and install only once that clone has succeeded: a
    # folder left from an earlier run would install its old templates under the new
    # tag, and without a tag the clone fails.
    assert 'dir="$(mktemp -d)"' in commands and "/tmp/" not in commands
    assert re.search(
        r'git clone [^\n]* "\$dir" &&\n\s+PYTHONPATH="\$dir" python3 -P -m issue_assistant '
        r"install --setup\n\Z",
        commands,
    )
    assert "/docs/getting-started.md#set-up-a-repository)" in top
    # They are the first step of the set-up, which has four.
    steps = page_part("getting-started.md", "quick-start")
    assert textwrap.indent(commands, "    ") in steps
    assert re.findall(r"^(\d+)\. \*\*", steps, re.MULTILINE) == ["1", "2", "3", "4"]
    for needed in ("Auto-close issues with merged linked pull requests", "Try it"):
        assert needed in steps


@pytest.mark.parametrize(
    ("page", "never", "costs", "engine"),
    [
        ("README.md", "What it never does", "What it costs", "For another AI"),
        ("docs/index.md", "What it never does", "What it costs", "For another AI"),
        ("README.de.md", "Was er nie tut", "Was er kostet", "Für eine andere KI"),
        ("docs/index.de.md", "Was er nie tut", "Was er kostet", "Für eine andere KI"),
    ],
)
def test_a_first_page_says_what_it_never_does_and_costs_before_the_set_up(
    page: str, never: str, costs: str, engine: str
):
    """What a maintainer who never heard of it asks before running a command, and how
    to start with the AI that they already pay for, or with a free one."""
    text = (ROOT / page).read_text("utf-8")
    if page.startswith("docs/"):
        # The home page includes the steps of the set-up.
        twin = "getting-started.de.md" if ".de." in page else "getting-started.md"
        text = re.sub(
            r'^--8<-- "docs/.*$',
            lambda _: page_part(twin, "quick-start"),
            text,
            flags=re.MULTILINE,
        )
    commands = text.index("install --setup\n")
    assert text.index(f"**{never}:**") < text.index(f"**{costs}:**") < commands
    (line,) = [line for line in text.splitlines() if engine in line]
    for key in assistant.ENGINES:
        assert (f"`--engine {key}`" in line or f"`{key}`" in line) == (
            key != assistant.DEFAULT_ENGINE
        ), key


def test_the_readme_the_set_up_and_the_home_page_lead_to_the_listing():
    address = listing()
    readme = (ROOT / "README.md").read_text("utf-8")
    top = readme[: readme.index("<picture>")]
    # A badge of the row at the top leads to the listing.
    badges = re.findall(r"^\[!\[([^\]]+)\]\([^)]+\)\]\(([^)]+)\)$", top, re.MULTILINE)
    assert ("GitHub Marketplace", address) in badges
    # The listing's *Use latest version* shows one step of the action, which needs a
    # command: a visitor from there learns to give it `command: check`, and that
    # install writes the workflows that run the assistant.
    (visitor,) = [line for line in top.splitlines() if f"]({address})?" in line]
    assert "`command: check`" in visitor and "`install` above writes" in visitor
    assert "/docs/getting-started.md#keep-it-checked)" in visitor
    for page in ("getting-started.md", "index.md", "roadmap.md"):
        assert f"]({address})" in (ROOT / "docs" / page).read_text("utf-8"), page
    # The set-up names the listing where it shows that step.
    page = (ROOT / "docs" / "getting-started.md").read_text("utf-8")
    checked = page.split("\n### Keep it checked\n", 1)[1].split("\n### ", 1)[0]
    assert "command: check" in checked and f"]({address})" in checked
    # The roadmap no longer waits for the listing.
    roadmap = (ROOT / "docs" / "roadmap.md").read_text("utf-8")
    assert "isn't listed" not in roadmap and "Marketplace, done" in roadmap


def test_the_website_and_the_repository_describe_the_project_alike(settings):
    readme = (ROOT / "README.md").read_text("utf-8")
    home = (ROOT / "docs" / "index.md").read_text("utf-8")
    assert tagline(home) == tagline(readme)
    website = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    description = settings["description"]
    assert website["site_description"] == description
    assert description.startswith(tagline(readme).rstrip("."))
    # GitHub takes a description of at most 350 characters.
    assert len(description) <= 350


def test_the_issue_chooser_leads_to_the_documentation_and_the_discussions(settings):
    chooser = yaml.safe_load(
        (ROOT / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text("utf-8")
    )
    # Without blank issues, a question that is neither a bug nor a feature request
    # needs a way out of the chooser: the discussions, as SUPPORT.md says.
    assert chooser["blank_issues_enabled"] is False
    links = {link["name"]: link["url"] for link in chooser["contact_links"]}
    website = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    assert links["Documentation"] == website["site_url"] == settings["homepage"]
    discussions = f"{website['repo_url']}/discussions"
    assert settings["has_discussions"] and links["Question or idea"] == discussions
    assert f"({discussions})" in (ROOT / "SUPPORT.md").read_text("utf-8")
    # The links of the blueprint's chooser come first, with its names, as in every
    # repository made from the blueprint; those of this project follow.
    assert list(links)[:3] == [
        "Documentation",
        "Security vulnerability",
        "Question or idea",
    ]


def test_the_repository_has_topics_that_github_takes(settings):
    topics = settings["topics"]
    # GitHub takes at most 20 topics, each of lowercase letters, digits and hyphens.
    assert len(topics) <= 20
    for topic in topics:
        assert re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", topic), topic
    # The project's file only adds topics. One that should go leaves the answers of
    # the blueprint, with copier update --data topics=..., so that repository.toml
    # follows them.
    extra = load_toml(".github/repository.project.toml")["repository"]["topics"]
    base = load_toml(".github/repository.toml")["repository"]["topics"]
    assert not set(extra) & set(base) and len(set(extra)) == len(extra)
    assert set(topics) == set(base) | set(extra)
    assert {"triage", "claude-code", "github-action", "prompt-injection"} <= set(topics)


# What the documentation says: every part of the README on the website, the same
# users everywhere, and claims that a reader can check.

# The repositories whose issues the assistant looks after, besides its own.
USERS = {
    "homedarts-for-autodarts",
    "player-switch-for-autodarts",
    "paperless-unified-search",
    "paperless-sync",
    "repo-pager",
    "promptline",
    "repo-blueprint",
    "dennis-otto.github.io",
}

# The old names of repositories that GitHub renamed, with their new ones: GitHub
# redirects the old links, but a reader who copies a name meets the old one.
RENAMED = {"ha-autodarts": "homedarts-for-autodarts"}


def page_part(page: str, name: str) -> str:
    """The part of a page of docs/ between the markers that another page includes."""
    text = (ROOT / "docs" / page).read_text("utf-8")
    match = re.search(
        rf"^<!-- --8<-- \[start:{name}\] -->\n(.*?)^<!-- --8<-- \[end:{name}\] -->$",
        text,
        re.MULTILINE | re.DOTALL,
    )
    assert match, f"{page} has no part {name}"
    return match[1]


def section(page: str, heading: str) -> str:
    """What a page of docs/ has below a heading of the second level."""
    text = (ROOT / "docs" / page).read_text("utf-8")
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def slugs(text: str) -> set[str]:
    """The anchors of a Markdown text: those of its headings, as GitHub and the
    website make them, and those that it sets itself, as above a German heading."""
    text = re.sub(r"^ *```.*?^ *```$", "", text, flags=re.MULTILINE | re.DOTALL)
    return {
        re.sub(r"[^\w\- ]", "", heading.replace("`", "").strip().lower()).replace(
            " ", "-"
        )
        for heading in re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE)
    } | set(re.findall(r'<a (?:id|name)="([^"]+)"></a>', text))


def users(text: str, start: str) -> set[str]:
    """The repositories that the line starting with start links."""
    (line,) = [line for line in text.splitlines() if line.startswith(start)]
    return set(re.findall(r"\(https://github\.com/Dennis-Otto/([\w.-]+)\)", line))


def test_a_page_includes_only_a_part_of_another_page():
    # The details are on the pages, in Markdown that reads the same on GitHub: the
    # README keeps a line and a link for each, and includes nothing, and no page
    # includes it. What a page includes from another page, GitHub doesn't show there,
    # so that stays rare.
    assert "--8<--" not in (ROOT / "README.md").read_text("utf-8")
    parts: list[tuple[str, str]] = []
    included: list[tuple[str, str, str]] = []
    for path in sorted((ROOT / "docs").rglob("*.md")):
        page = path.relative_to(ROOT / "docs").as_posix()
        text = path.read_text("utf-8")
        starts = re.findall(r"^<!-- --8<-- \[start:([a-z-]+)\] -->$", text, re.M)
        ends = re.findall(r"^<!-- --8<-- \[end:([a-z-]+)\] -->$", text, re.M)
        assert sorted(starts) == sorted(ends) and len(set(starts)) == len(starts), page
        parts += [(page, name) for name in starts]
        included += [
            (page, source, name)
            for source, name in re.findall(
                r'^--8<-- "docs/([\w/.-]+\.md):([a-z-]+)"$', text, re.M
            )
        ]
        assert not re.search(r'^--8<-- "README', text, re.M), page
    assert sorted(included) == [
        ("index.de.md", "getting-started.de.md", "quick-start"),
        ("index.md", "getting-started.md", "quick-start"),
    ]
    assert sorted(set(parts)) == sorted(
        {(source, name) for _, source, name in included}
    )


BLOB = "https://github.com/Dennis-Otto/issue-assistant/blob/main/"
# The anchors of the README before its details moved to the pages of docs/, and the
# page of docs/ that has each now; the link to its page is one tap from the anchor.
FORMER_README = {
    "how-it-works": "README.md",
    "the-life-of-an-issue": "features/life-of-an-issue.md",
    "priorities-owners-and-issue-types": "features/priorities.md",
    "waiting-periods-exemptions-and-old-threads": "features/waiting-periods.md",
    "a-duplicate": "features/duplicates.md",
    "related-repositories": "features/related-repositories.md",
    "questions-in-discussions": "features/discussions.md",
    "slash-commands": "features/slash-commands.md",
    "from-the-fix-to-the-release": "features/fix-to-release.md",
    "what-the-ai-reads": "features/what-the-ai-reads.md",
    "languages": "features/languages.md",
    "limits-of-the-ai-runs": "features/limits.md",
    "what-one-run-may-cost": "features/cost.md",
    "what-the-sweep-tells-the-maintainers": "features/digest.md",
    "when-github-fails": "features/github-failures.md",
    "security": "README.md",
    "requirements": "getting-started.md",
    "set-up-a-repository": "getting-started.md",
    "what-install-writes": "getting-started.md",
    "keep-it-checked": "getting-started.md",
    "without---setup": "getting-started.md",
    "settings": "configuration.md",
    "githublabelstoml": "configuration.md",
    "githubissue-assistantconfigtoml": "configuration.md",
    "findings": "configuration.md",
    "engines": "engines.md",
    "change-the-engine": "engines.md",
    "add-an-engine": "engines.md",
    "commands": "reference.md",
    "try-a-prompt-locally": "reference.md",
    "measure-the-accuracy": "accuracy.md",
    "faq": "faq.md",
    "what-does-it-cost": "faq.md",
    "can-i-change-the-model": "faq.md",
    "can-i-change-when-issues-are-reminded-closed-or-locked": "faq.md",
    "which-languages-does-it-answer-in": "faq.md",
    "can-the-maintainers-read-an-issue-in-a-language-they-dont-know": "faq.md",
    "does-the-assistant-learn-from-its-mistakes": "faq.md",
    "how-do-i-know-whether-the-assistant-does-well": "faq.md",
    "which-data-leaves-github": "faq.md",
    "does-it-work-in-private-repositories": "faq.md",
    "does-it-answer-questions-in-discussions": "faq.md",
    "why-didnt-my-own-issue-get-an-analysis": "faq.md",
    "what-happens-to-spam": "faq.md",
    "what-if-an-issue-shows-a-secret-or-personal-data": "faq.md",
    "what-if-an-issue-reports-a-vulnerability": "faq.md",
    "how-do-i-turn-it-off": "faq.md",
    "what-if-the-firewall-runner-is-gone": "faq.md",
    "why-must-the-workflows-equal-the-templates": "faq.md",
    "does-it-need-claude": "faq.md",
    "troubleshooting": "troubleshooting.md",
    "compared-with-other-tools": "README.md",
    "development": "README.md",
    "license": "README.md",
}
# The largest README, which the GitHub app and a phone show as one long page.
README_BYTES = 25_000


def test_the_readme_and_the_set_up_offer_the_same_badge_that_leads_to_the_website():
    badge = (
        "[![issues: triaged by issue assistant](https://img.shields.io/badge/"
        "issues-triaged%20by%20issue%20assistant-blue)]"
        "(https://dennis-otto.github.io/issue-assistant/)"
    )
    readme = (ROOT / "README.md").read_text("utf-8")
    # In the README as a picture and as the snippet to copy; the website takes the
    # badges out of its pages, so its page has the snippet alone.
    assert section_of_readme(readme, "Show that you use it").count(badge) == 2
    page = (ROOT / "docs" / "getting-started.md").read_text("utf-8")
    assert page.split("\n## Show that you use it\n", 1)[1].count(badge) == 1


def test_the_readme_is_short_and_leads_to_every_feature():
    # The German README is read on a phone just as much.
    for name in ("README.md", "README.de.md"):
        assert len((ROOT / name).read_bytes()) <= README_BYTES, name
    readme = (ROOT / "README.md").read_text("utf-8")
    features = section_of_readme(readme, "What it does")
    for page in hooks.FEATURES:
        (line,) = [line for line in features.splitlines() if f"/docs/{page})" in line]
        words = re.sub(r"<a name=[^>]*></a>|\(https?://[^)]*\)", "", line)
        assert len(words) <= 150, f"the line of {page} is {len(words)} long"
    # A line for each topic of the documentation, and five points of the security.
    for page in ("getting-started", "configuration", "reference", "faq"):
        assert f"{BLOB}docs/{page}.md" in readme
    security = section_of_readme(readme, "Security")
    assert len(re.findall(r"^- \*\*", security, re.MULTILINE)) == 5
    assert f"{BLOB}docs/security.md" in security


def section_of_readme(readme: str, heading: str) -> str:
    return readme.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


@pytest.mark.parametrize("name", ["README.md", "README.de.md"])
def test_the_anchors_that_the_readme_links_exist(name):
    # The link check asks only for the file, and the build of the website doesn't read
    # the README.
    readme = (ROOT / name).read_text("utf-8")
    links = re.findall(rf"\({re.escape(BLOB)}(docs/[^#)]+\.md)#([^)]+)\)", readme)
    assert links
    for path, anchor in links:
        assert anchor in slugs((ROOT / path).read_text("utf-8")), (path, anchor)


def test_the_readme_shows_the_comparison_of_its_page():
    readme = (ROOT / "README.md").read_text("utf-8")
    page = (ROOT / "docs" / "comparison.md").read_text("utf-8")
    start = page.index("Other tools cover parts of this.")
    lines = page[start:].split("\n\n", 2)
    for line in [lines[0], *lines[1].splitlines()]:
        assert line in readme, line


def test_every_former_anchor_of_the_readme_leads_to_its_content():
    readme = (ROOT / "README.md").read_text("utf-8")
    for anchor, page in FORMER_README.items():
        if page == "README.md":
            assert anchor in slugs(readme), anchor
            continue
        # GitHub keeps the name of an empty link as the anchor of a heading.
        (line,) = [
            line for line in readme.splitlines() if f'<a name="{anchor}"></a>' in line
        ]
        assert f"{BLOB}docs/{page}" in line, anchor
        text = (ROOT / "docs" / page).read_text("utf-8")
        assert hooks.FORMER_HEADINGS.get(anchor, anchor) in slugs(text), anchor


def test_every_former_anchor_of_how_it_works_is_forwarded_to_its_content():
    for anchor, page in FORMER_README.items():
        if page.startswith("features/"):
            assert page in hooks.FORMER_PAGES["how-it-works.md"], anchor
            assert page in hooks.FORMER_PAGES["guide.md"], anchor


def test_every_feature_has_a_page_that_opens_with_its_picture():
    folder = ROOT / "docs" / "features"
    overview = (folder / "README.md").read_text("utf-8")
    pages = {path.name for path in folder.glob("*.md")} - {"README.md"}
    assert {page.removeprefix("features/") for page in hooks.FEATURES} == pages
    for page in hooks.FEATURES:
        name = page.removeprefix("features/")
        assert f"]({name})" in overview, page
        assert page in menu().values(), page
        _, markdown = page_meta(ROOT / "docs" / page)
        assert "--8<--" not in markdown, page
        title, back, *summary = markdown[: markdown.index("<picture>")].split("\n\n")[
            :-1
        ]
        assert title.strip().startswith("# ") and back == "[← All features](README.md)"
        assert 1 <= len(summary) <= 2, page


# A list of tests on a page, each with a word or two about it at most, up to the file
# that holds them: "`test_a`, `test_b` and `test_c`, which pins x, in `tests/test_d.py`".
NAMED_TESTS = re.compile(
    r"((?:`test_\w+`(?:[^`;|\n]{0,80}))+?)\bin `tests/(test_\w+\.py)`"
)


def misplaced_tests(markdown: str) -> list[str]:
    """The tests that a text says are in a file that doesn't have them."""
    return [
        f"{name} in {file}"
        for tests, file in NAMED_TESTS.findall(markdown)
        for name in re.findall(r"`(test_\w+)`", tests)
        if f"\ndef {name}(" not in (ROOT / "tests" / file).read_text("utf-8")
    ]


def test_each_test_that_a_page_names_is_in_the_file_it_says():
    """The threats name the tests that hold each defense: a maintainer who follows one
    finds it, also after a test moved or got another name."""
    pages = [*(ROOT / "docs").rglob("*.md"), ROOT / "CONTRIBUTING.md"]
    text = {page: page.read_text("utf-8") for page in pages}
    assert {
        page.name: found for page in pages if (found := misplaced_tests(text[page]))
    } == {}
    named = [len(NAMED_TESTS.findall(markdown)) for markdown in text.values()]
    assert sum(named) > 20, "the pages of the threats name their tests"
    wrong = "`test_gone` and `test_each_letter`, which moved, in `tests/test_docs.py`"
    assert misplaced_tests(wrong) == [
        "test_gone in test_docs.py",
        "test_each_letter in test_docs.py",
    ]


# About 40 characters of text fit a line on a phone, of 24 pixels. A picture takes
# about 500 pixels at the width of a phone. So a page that passes these numbers is about
# 12,000 pixels tall at most, as measured with a browser at 390 pixels.
LINE = 40
LINE_HEIGHT = 24
PICTURE_HEIGHT = 500
PHONE_PAGE = 11_000


def phone_height(markdown: str) -> int:
    """About how tall a page is on a phone, without what folds."""
    pictures = len(re.findall(r"<picture>", markdown))
    text = re.sub(r"<picture>.*?</picture>", "", markdown, flags=re.DOTALL)
    text = re.sub(r"<details.*?</details>", "", text, flags=re.DOTALL)
    # The anchor of a heading of a German page, which shows nothing.
    text = re.sub(r'^<a id="[^"]*"></a>$', "", text, flags=re.MULTILINE)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    lines = sum(1 + len(line) // LINE for line in text.splitlines() if line.strip())
    return lines * LINE_HEIGHT + pictures * PICTURE_HEIGHT


def test_no_page_of_the_website_is_too_tall_for_a_phone():
    # What the hook makes, every comment and the changelog, folds there instead.
    made = {"comments.md", "changelog.md"}
    for path in (ROOT / "docs").rglob("*.md"):
        page = path.relative_to(ROOT / "docs").as_posix()
        if page not in made and not page.startswith("decisions/"):
            height = phone_height(path.read_text("utf-8"))
            assert height <= PHONE_PAGE, f"{page} is about {height} pixels tall"
    # The page that was once 50,000 pixels tall would fail.
    assert phone_height("Text of a line.\n\n" * 700) > PHONE_PAGE
    assert phone_height("<details>" + "Text.\n" * 700 + "</details>") == 0


def test_no_page_nests_a_list_that_the_website_shows_flat():
    """MkDocs nests a list from four columns on, while markdownlint and GitHub take two:
    below two, the website shows the points of a part beside the part, and a block of
    code or a table falls out of its point. So the pages nest none."""
    for path in (ROOT / "docs").rglob("*.md"):
        text = re.sub(r"\A---\n.*?\n---\n", "", path.read_text("utf-8"), flags=re.S)
        text = re.sub(r"^```.*?^```$", "", text, flags=re.M | re.S)
        nested = re.findall(r"^ {2,3}(?:[-*+] |\d+\. |```|\|).*$", text, re.MULTILINE)
        assert not nested, (path.name, nested[0])


def menu() -> dict[str, str]:
    """The pages of the menu of the website, by their title, also those in sections."""

    def walk(items: list[dict[str, object]]) -> dict[str, str]:
        found: dict[str, str] = {}
        for item in items:
            for title, target in item.items():
                if isinstance(target, list):
                    found |= walk(target)
                else:
                    found[title] = str(target)
        return found

    return walk(yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))["nav"])


def test_the_menu_leads_to_the_questions_and_the_comparison():
    pages = menu()
    assert pages["FAQ"] == "faq.md" and pages["Compare"] == "comparison.md"
    assert pages["Troubleshooting"] == "troubleshooting.md"
    assert all((ROOT / "docs" / page).is_file() for page in pages.values())
    faq = (ROOT / "docs" / "faq.md").read_text("utf-8")
    assert "\n# FAQ\n" in faq and "\n## What does it cost?\n" in faq
    troubles = (ROOT / "docs" / "troubleshooting.md").read_text("utf-8")
    assert "\n# Troubleshooting\n" in troubles


def test_the_guide_has_a_page_for_each_topic():
    # A visitor lands on what they look for, and the menu beside a page shows the
    # other pages of the guide, not one page of 12,000 pixels.
    nav = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))["nav"]
    (guide,) = [item["Guide"] for item in nav if "Guide" in item]
    assert [next(iter(item.values())) for item in guide] == [
        "guide.md",
        "how-it-works.md",
        "configuration.md",
        "every-key.md",
        "reference.md",
        "engines.md",
        "comments.md",
    ]
    assert menu()["Get started"] == "getting-started.md"
    topics = {
        "getting-started.md": ["Requirements", "Set up a repository"],
        "how-it-works.md": ["How it works", "Security"],
        "configuration.md": ["Settings", "Findings"],
        "reference.md": ["Commands", "Inputs and outputs of the action"],
    }
    for page, names in topics.items():
        text = (ROOT / "docs" / page).read_text("utf-8")
        assert all(f"\n## {name}\n" in text for name in names), page
    # The overview of the guide includes nothing and leads to each of its pages.
    overview = (ROOT / "docs" / "guide.md").read_text("utf-8")
    assert "--8<--" not in overview
    for page in guide[1:]:
        assert f"]({next(iter(page.values()))})" in overview
    # Every page is in the menu, but the records of the decisions, which their
    # list links.
    pages = set(menu().values())
    for path in (ROOT / "docs").rglob("*.md"):
        page = path.relative_to(ROOT / "docs").as_posix()
        # A German page, such as faq.de.md, takes the place of its English twin.
        twin = page.removesuffix(".de.md") + ".md" if page.endswith(".de.md") else page
        assert twin in pages or re.fullmatch(r"decisions/\d{4}-[a-z0-9-]+\.md", page)


def test_every_page_names_the_same_users():
    readme = (ROOT / "README.md").read_text("utf-8")
    home = (ROOT / "docs" / "index.md").read_text("utf-8")
    roadmap = (ROOT / "docs" / "roadmap.md").read_text("utf-8")
    assert users(readme, "**Used by**") == USERS
    assert users(home, "**Used by**") == USERS
    assert users(roadmap, "- **The repositories that use it.**") == USERS
    # The German README and home page name the same.
    for german in (ROOT / "README.de.md", ROOT / "docs" / "index.de.md"):
        assert users(german.read_text("utf-8"), "**Im Einsatz bei**") == USERS


# The real analyses that the README and the home page show, each at the anchor of its
# comment: a bug traced into the code, a feature request and an answer in the
# reporter's language with a summary for the maintainer.
LIVE = [
    "https://github.com/Dennis-Otto/homedarts-for-autodarts/issues/521"
    "#issuecomment-6547309975",
    "https://github.com/Dennis-Otto/paperless-sync/issues/84#issuecomment-6125470710",
    "https://github.com/Dennis-Otto/paperless-sync/issues/345#issuecomment-6582461804",
]


def live_examples(text: str, label: str) -> list[str]:
    """The links of the sentence that starts with **<label>:**, in their order."""
    (sentence,) = re.findall(rf"\*\*{label}:\*\* [^\n]*?\.(?= |$)", text, re.M)
    return re.findall(r"\]\((https://[^)]+)\)", sentence)


@pytest.mark.parametrize(
    ("readme", "home", "label"),
    [
        ("README.md", "index.md", "See it live"),
        ("README.de.md", "index.de.md", "Live ansehen"),
    ],
)
def test_every_page_shows_the_same_live_examples(readme: str, home: str, label: str):
    readme_text = (ROOT / readme).read_text("utf-8")
    home_text = (ROOT / "docs" / home).read_text("utf-8")
    assert live_examples(readme_text, label) == LIVE
    assert live_examples(home_text, label) == LIVE
    # The button of the home page leads to the bug, the example that shows the most.
    assert f"[{label}]({LIVE[0]}){{ .md-button }}" in home_text


def test_no_page_links_a_repository_by_its_old_name():
    for document in DOCUMENTS:
        text = document.read_text("utf-8")
        for old, new in RENAMED.items():
            # Stop at the end of the name: catches `#readme`, `.git` and autolinks too.
            link = rf"github\.com/Dennis-Otto/{re.escape(old)}(?![\w-])"
            assert not re.search(link, text), (document.name, new)


def test_the_roadmap_lists_no_shipped_engine_as_an_idea():
    roadmap = (ROOT / "docs" / "roadmap.md").read_text("utf-8")
    # An engine that the action ships is no idea any more.
    ideas = re.search(r"^## Ideas\n(.*?)^## ", roadmap, re.MULTILINE | re.DOTALL)
    assert ideas, "the roadmap has no ideas"
    for engine in assistant.ENGINES.values():
        assert engine.name not in ideas[1], engine.name


def test_the_requirements_say_that_the_firewall_runner_is_a_preview():
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "reusable-issue-assistant.yml").read_text(
            "utf-8"
        )
    )
    # The firewall runner, unless the repository names another in its variable.
    jobs = workflow["jobs"]
    runner = jobs["analyze"]["runs-on"]
    variable = re.fullmatch(
        r"\$\{\{ vars\.(\w+) \}\}", jobs["analyze-in-reserve"]["runs-on"]
    )
    assert variable, "the job analyze-in-reserve names no variable"
    requirements = section("getting-started.md", "Requirements")
    assert f"`{runner}`" in requirements
    assert f"`{variable[1]}`" in requirements
    assert "technical preview" in requirements and "Linux only" in requirements
    assert (
        "(https://github.com/github-early-access/actions-native-egress-firewall)"
        in requirements
    )


def test_every_test_that_the_documentation_names_exists():
    # The security design pins each countermeasure to its tests; a renamed test
    # would leave the claim without its evidence.
    tests = "\n".join(
        path.read_text("utf-8") for path in (ROOT / "tests").glob("test_*.py")
    )
    defined = set(re.findall(r"^def (test_\w+)", tests, re.MULTILINE))
    texts = [
        document.read_text("utf-8")
        for document in (*DOCUMENTS, ROOT / "CONTRIBUTING.md")
    ]
    named = {name for text in texts for name in re.findall(r"`(test_\w+)`", text)}
    # The answers of the blueprint, such as `test_workflows`, are no tests.
    answers = (ROOT / ".copier-answers.yml").read_text("utf-8")
    named -= set(re.findall(r"^(test_\w+):", answers, re.MULTILINE))
    assert (
        "test_the_prompt_keeps_the_text_of_issues_apart_from_its_instructions" in named
    )
    assert not named - defined, sorted(named - defined)
    files = {
        path
        for text in texts
        for path in re.findall(r"`((?:tests|fuzz)/[\w/.]+\.py)`", text)
    }
    assert files and all((ROOT / path).is_file() for path in files), files


def test_the_comparison_is_dated_and_every_cell_has_a_source():
    page = (ROOT / "docs" / "comparison.md").read_text("utf-8")
    days = re.findall(r"Checked on (\d{4}-\d{2}-\d{2})", page)
    # A person east of the runner may write the day that begins there first.
    latest = date.today() + timedelta(days=1)
    assert days and all(date.fromisoformat(day) <= latest for day in days)
    rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in page.splitlines()
        if line.startswith("| ") and not line.startswith("| ---")
    ]
    columns, *body = rows
    assert columns[1] == "Issue assistant" and len(body) >= 10
    for row in body:
        assert len(row) == len(columns), row[0]
        # The column of the issue assistant is what this documentation describes;
        # every other cell names the source that it was checked against.
        for column, cell in zip(columns[2:], row[2:], strict=True):
            assert re.search(r"\[\^[\w-]+\]", cell), (row[0], column)
    referenced = set(re.findall(r"\[\^([\w-]+)\](?!:)", page))
    sources = dict(re.findall(r"^\[\^([\w-]+)\]: (.+)$", page, re.MULTILINE))
    assert referenced == set(sources)
    assert all("](https://" in source for source in sources.values())


# The diagrams: Mermaid in docs/diagrams/, which scripts/diagrams.sh draws as the
# pictures that the Markdown shows, for the GitHub app too, and which the website
# draws live; a ```mermaid block that the diagram bot hasn't drawn yet counts as well.
# A page of the website shows a diagram of another page by including the part of that
# page around it, so that each diagram is written once; the README shows a few of them
# as their pages do.

FIGURES = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", *DOCUMENTS[1:]]
SOURCES = ROOT / "docs" / "diagrams"


def diagrams(text: str) -> list[tuple[int, str]]:
    """The Mermaid blocks of a Markdown text: the line where each starts, and its
    source."""
    return [
        (text.count("\n", 0, match.start()) + 1, match[1])
        for match in re.finditer(
            r"^```mermaid\n(.*?)^```$", text, re.MULTILINE | re.DOTALL
        )
    ]


def drawn(text: str) -> list[tuple[str, str]]:
    """The pictures of diagrams in a Markdown text, as scripts/diagrams.sh writes
    them: the name of the source of each, and the whole <picture>."""
    return [
        (found[1], match[0])
        for match in hooks.PICTURE.finditer(text)
        if (
            found := re.search(
                r'\bsrc="(?:[^"]*/)?images/diagrams/([\w.-]+)\.svg"', match["image"]
            )
        )
    ]


def every_diagram() -> list[tuple[str, str]]:
    """Every diagram of the documentation, by its source in docs/diagrams/ or the
    file and line of its block, with its Mermaid."""
    sources = [
        (path.relative_to(ROOT).as_posix(), path.read_text("utf-8"))
        for path in sorted(SOURCES.glob("*.mmd"))
    ]
    return sources + [
        (f"{document.relative_to(ROOT).as_posix()}:{line}", source)
        for document in FIGURES
        for line, source in diagrams(document.read_text("utf-8"))
    ]


def statements(source: str) -> list[str]:
    """The lines of a diagram that say something: no front matter, no comment."""
    source = re.sub(r"\A---\n.*?\n---\n", "", source, flags=re.DOTALL)
    lines = [line.strip() for line in source.splitlines()]
    return [line for line in lines if line and not line.startswith("%%")]


def test_the_diagrams_are_found_where_they_are():
    text = (
        "Before\n\n```mermaid\n---\nconfig:\n  look: classic\n---\nflowchart TB\n"
        "  %% a comment\n  a --> b\n```\n\n```python\nprint()\n```\n"
    )
    ((line, source),) = diagrams(text)
    assert line == 3
    assert statements(source) == ["flowchart TB", "a --> b"]
    assert len(every_diagram()) >= 20
    picture = PICTURE.format(
        dark="docs/images/diagrams/a-b.dark.svg", light="docs/images/diagrams/a-b.svg"
    )
    screenshot = PICTURE.format(dark="images/a-dark.png", light="images/a-light.png")
    assert drawn(f"{picture}\n\n{screenshot}\n") == [("a-b", picture)]


def test_every_diagram_says_what_it_shows():
    # A screen reader reads the title and the description of a diagram, whose words
    # it can't follow along the arrows, and the description says what the arrows say.
    titles = []
    for place, source in every_diagram():
        lines = statements(source)
        title = [
            line[len("accTitle: ") :] for line in lines if line.startswith("accTitle: ")
        ]
        described = [
            line[len("accDescr: ") :] for line in lines if line.startswith("accDescr: ")
        ]
        assert len(title) == 1 and len(described) == 1, (
            f"{place}: add a line accTitle: and a line accDescr: below its first line"
        )
        assert len(described[0]) > 2 * len(title[0]), f"{place}: describe it in full"
        titles.append(title[0])
    assert len(set(titles)) == len(titles), "two diagrams have the same title"


def test_every_diagram_runs_from_top_to_bottom():
    # From left to right, a diagram grows wider than the page and shrinks to fit it,
    # to text of 9 pixels; from top to bottom it keeps its size and grows longer,
    # which the page scrolls, on a phone too.
    for place, source in every_diagram():
        kind, *lines = statements(source)
        assert kind in {"flowchart TB", "sequenceDiagram"}, (
            f"{place}: draw {kind} as flowchart TB"
        )
        sideways = [line for line in lines if re.fullmatch(r"direction \w+", line)]
        assert set(sideways) <= {"direction TB"}, f"{place}: {sideways}"


def test_every_box_of_a_diagram_has_a_border_that_stands_out():
    # The borders of the blueprint's diagrams: 2 pixels keep a tinted box apart from
    # the page, light and dark.
    for place, source in every_diagram():
        for line in statements(source):
            if line.startswith("classDef "):
                assert re.search(r"[ ,]stroke-width:2px(,|$)", line), (
                    f"{place}: end {line!r} with ,stroke-width:2px"
                )


def test_each_diagram_is_written_once():
    # A copy drifts away from its original. Only two diagrams are on two pages, since
    # GitHub doesn't resolve a snippet, and those copies stay alike.
    shown = every_diagram()
    sources = [source.strip() for _, source in shown]
    copies = [
        place
        for (place, _), source in zip(shown, sources, strict=True)
        if sources.count(source) > 1
    ]
    assert not copies, f"the same diagram is at {copies}"
    pictures = [
        (document.relative_to(ROOT).as_posix(), name)
        for document in FIGURES[1:]
        for name, _ in drawn(document.read_text("utf-8"))
    ]
    names = [name for _, name in pictures]
    copies = sorted(place for place in pictures if names.count(place[1]) > 1)
    workflows = "the-four-workflows-of-a-repository-and-what-starts-them"
    trust = "the-trust-boundaries-of-the-issue-assistant"
    assert copies == [
        ("docs/architecture.md", workflows),
        ("docs/how-it-works.md", workflows),
        ("docs/how-it-works.md", trust),
        ("docs/security.md", trust),
    ], f"{copies} show the same diagram"

    def from_the_root(picture: str) -> str:
        return re.sub(r'="(?:\.\./)*(?:docs/)?images/', '="docs/images/', picture)

    on_pages = {
        name: from_the_root(picture)
        for document in FIGURES[1:]
        for name, picture in drawn(document.read_text("utf-8"))
    }
    readme = (ROOT / "README.md").read_text("utf-8")
    assert not diagrams(readme)
    for name, picture in drawn(readme):
        assert on_pages.get(name) == picture, f"the README differs from a page: {name}"
    for document in FIGURES[1:]:
        for name, picture in drawn(document.read_text("utf-8")):
            assert on_pages[name] == from_the_root(picture), (
                f"{document} differs: {name}"
            )


# The pages of the website that the code makes or completes: every comment of the
# assistant, the inputs and outputs of the action, and every key of the settings.


def fake_html(text: str) -> str:
    """The Markdown of a comment, marked, for the tests that run without MkDocs."""
    return f"<converted>{text}</converted>"


def page_meta(path: Path) -> tuple[dict, str]:
    """The front matter of a page and its Markdown."""
    text = path.read_text("utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return {}, text
    return yaml.safe_load(match[1]), text[match.end() :]


def all_texts(language: str) -> str:
    """Every comment of the page in one language, and the table of how they begin."""
    shown = hooks.examples()
    return "\n".join(
        [example.texts[language] for example in shown] + hooks.thanks_rows(assistant)
    )


def test_every_text_of_the_assistant_is_on_the_comments_page():
    # Each text of TEXT, with its values filled in, is part of a comment of the page,
    # so that a new text that no example shows fails here.
    for language in hooks.LANGUAGES:
        shown = all_texts(language)
        for key, template in assistant.TEXT[language].items():
            for fragment in re.split(r"\{[a-z_]+\}", template):
                assert fragment.strip() in shown, (language, key, fragment)


@pytest.mark.mutation_unsafe
def test_the_comments_page_shows_every_kind_of_comment(monkeypatch):
    # Each function that writes a comment makes one example, in both languages.
    writers = [
        name
        for name, function in inspect.getmembers(assistant, inspect.isfunction)
        if name.startswith("render_")
        and name != "render_marker"
        and "render_marker(" in inspect.getsource(function)
    ]
    called: set[str] = set()
    for name in writers:
        original = getattr(assistant, name)

        def record(*args, _name=name, _original=original, **kwargs):
            called.add(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(assistant, name, record)
    hooks.examples()
    assert called == set(writers) and len(writers) == 15


def test_the_comments_page_examples_carry_their_marker_and_language():
    # The checks of the texts run against the mutants too: they read no source.
    shown = hooks.examples()
    assert [example.kind for example in shown] == list(hooks.KINDS)
    for example in shown:
        for language in hooks.LANGUAGES:
            text = example.texts[language]
            kind = {
                "duplicate": "analysis",
                "elsewhere": "analysis",
                "named-duplicate": "duplicate",
                "secret": "analysis",
                "personal": "analysis",
                "security": "analysis",
                "implemented": "fixed",
                "released-muted": "released",
                "released-feature": "released",
                "released-feature-muted": "released",
                "reopened-release": "reopened",
                "discussion-bug": "discussion-answer",
                "discussion-feature": "discussion-answer",
                "maintainers": "analysis",
            }.get(example.kind, example.kind)
            assert text.startswith(f"<!-- issue-assistant:{kind}"), example.kind
            # The tabs of the summary for the maintainers show their language, that
            # of the rest the reporter's.
            if example.kind == "maintainers":
                assert f"lang=pt maint={language} " in text.splitlines()[0]
            elif "lang=" in text.splitlines()[0]:
                assert f"lang={language}" in text.splitlines()[0]
                assert "maint=" not in text.splitlines()[0]
    german = {example.kind: example.texts["de"] for example in shown}
    assert "Danke für deine Meldung" in german["analysis"]
    assert "Zeile 52" in german["analysis"] and "line 52" not in german["analysis"]
    assert "2. November 2026" in german["reminder"]
    # The AI never repeats a secret, and a possible vulnerability gets no analysis.
    english = {example.kind: example.texts["en"] for example in shown}
    assert "[!WARNING]" in english["secret"] and "[!NOTE]" in english["personal"]
    assert (
        "### Summary" not in english["security"] and "[!CAUTION]" in english["security"]
    )
    # A bug in Discussions links the bug report form, a feature request the forms.
    issues = f"https://github.com/{hooks.DEMO}/issues/new"
    assert f"({issues}?template=bug_report.yml)" in english["discussion-bug"]
    assert f"({issues}/choose)" in english["discussion-feature"]
    assert "mark it as the answer" in english["discussion-answer"]


def test_the_comments_page_shows_the_first_comments_in_more_languages():
    """The first analysis and the reminder also come in the languages of
    MORE_LANGUAGES, each with its catalog's words and days; the other comments in
    English and German only."""
    shown = {example.kind: example.texts for example in hooks.examples()}
    for kind, texts in shown.items():
        more = set(hooks.MORE_LANGUAGES) if kind in {"analysis", "reminder"} else set()
        assert set(texts) == set(hooks.LANGUAGES) | more, kind
    for language in hooks.MORE_LANGUAGES:
        texts = assistant.TEXT[language]
        assert shown["analysis"][language].startswith(
            f"<!-- issue-assistant:analysis lang={language} "
        )
        assert f"### {texts['summary']}\n" in shown["analysis"][language]
        assert hooks.WORDS[language]["summary"] in shown["analysis"][language]
        closes = assistant.format_date(datetime(2026, 11, 2), language)
        assert closes in shown["reminder"][language]
    assert "2026年11月2日" in shown["reminder"]["zh"]
    assert "2026年11月2日" in shown["reminder"]["ja"]
    assert "2 ноября 2026 г." in shown["reminder"]["ru"]
    # The page shows a tab for each, named in its own language.
    markdown = hooks.comments_part(hooks.examples(), [])
    assert '=== "中文"\n\n        ia-comment-analysis-zh\n' in markdown
    assert '=== "Русский"\n\n        ia-comment-reminder-ru\n' in markdown
    assert "ia-comment-fixed-zh" not in markdown
    # And the HTML of the page gets each of them for its placeholder.
    page = (ROOT / "docs" / "comments.md").read_text("utf-8")
    hooks.with_gallery(page, fake_html)
    for language in hooks.MORE_LANGUAGES:
        for kind in ("analysis", "reminder"):
            key = hooks.placeholder(kind, language)
            assert hooks.with_comments(f"<p>{key}</p>") == hooks.GALLERY[key]


# The number of catalogs, as the page of the languages writes it.
NUMBERS = {7: "seven", 14: "fourteen", 15: "fifteen", 16: "sixteen"}


def test_the_languages_page_lists_every_catalog_with_its_address_and_its_day():
    page = (ROOT / "docs" / "features" / "languages.md").read_text("utf-8")
    rows = re.findall(
        r"^\| `([a-z]{2}(?:-[A-Z][a-z]+)?)` \| ([^|]+) \| ([^|]+) \| ([^|]+) \|$",
        page,
        re.M,
    )
    assert [code for code, *_ in rows] == list(assistant.LANGUAGES)
    for code, name, address, day in rows:
        locale = assistant.LOCALES[code]
        assert name.startswith(locale.name), code
        assert address == (locale.address or "you"), code
        assert day == assistant.format_date(datetime(2026, 11, 2), code), code
    assert f"which has {NUMBERS[len(rows)]}:" in page


def test_the_hook_loads_the_assistant_of_the_commit_it_builds(monkeypatch):
    # MkDocs runs the hook without the import of the tests: it loads
    # the package itself, under the name that its modules and dataclasses look up.
    monkeypatch.delitem(sys.modules, "issue_assistant")
    loaded = hooks.assistant()
    assert loaded is not assistant and sys.modules["issue_assistant"] is loaded
    assert Path(loaded.__file__) == hooks.ROOT / "issue_assistant" / "__init__.py"
    assert loaded.TEXT == assistant.TEXT
    # And loads it once.
    assert hooks.assistant() is loaded


def test_a_reference_that_the_demo_project_lacks_fails_the_build(monkeypatch):
    monkeypatch.setattr(assistant, "reference_link", lambda *_: "")
    with pytest.raises(ValueError, match="the demo project has nothing for"):
        hooks.examples()


def test_the_comments_page_takes_its_timing_rules_from_the_assistant(monkeypatch):
    when = {example.kind: example.when for example in hooks.examples()}
    assert when["reminder"].startswith("15 days after a question")
    assert when["closed-unanswered"].startswith("30 days after the question")
    assert "closes 3 days later" in when["duplicate"]
    assert when["closed-duplicate"].startswith("3 days after the notice")
    assert "at most twice," in when["follow-up"]
    assert "within 30 days of the release" in when["reopened-release"]
    assert "here to 90 days" in when["locked"]
    # Other rules change the page, with no text of its own to keep current.
    for follow_ups, words in ((1, "once"), (3, "3 times")):
        lifecycle = assistant.Lifecycle(
            remind_after_days=10,
            close_after_days=20,
            duplicate_grace_days=5,
            reopen_after_release_days=60,
            max_follow_ups=follow_ups,
        )
        rules = hooks.timings(assistant, lifecycle)
        assert rules["follow_ups"] == words
    when = {kind: text.format(**rules) for kind, (_, text) in hooks.KINDS.items()}
    assert when["reminder"].startswith("10 days after a question")
    assert when["closed-unanswered"].startswith("20 days after the question")
    assert "closes 5 days later" in when["duplicate"]
    assert when["closed-duplicate"].startswith("5 days after the notice")
    assert "at most 3 times," in when["follow-up"]
    assert "within 60 days of the release" in when["reopened-release"]
    assert "at least the 60 days after a release" in when["locked"]


def test_a_comment_looks_as_github_shows_it():
    text = (
        "<!-- issue-assistant:analysis lang=en questions=1 engine=claude -->\n\n"
        "Thanks for the report, @alex_demo!\n\n"
        "> [!WARNING]\n> Remove the token.\n\n"
        "### Related\n\n- #17: The same, see `#3` and `@not-a-mention`.\n"
        "- [`chart.py`, line 52](https://github.com/demo-org/plant-monitor/blob/x/"
        "chart.py#L52): returns early.\n\n"
        "#5 is a reference.\n\n# A heading\n"
    )
    seen: list[str] = []
    html = hooks.comment_html(text, lambda markdown: seen.append(markdown) or "")
    assert html.startswith('<div class="ia-comment">')
    (markdown,) = seen
    assert "issue-assistant:analysis" not in markdown
    # GitHub's alert as the admonition of the theme with the same look.
    assert '!!! warning "Warning"\n    Remove the token.\n' in markdown
    # A # without a blank after it starts no heading on GitHub, and one with does.
    assert "\n- \\#17: " in markdown and "\n\\#5 is a reference" in markdown
    assert "\n### Related\n" in markdown and markdown.endswith("\n# A heading\n")
    converted = hooks.comment_html(
        text,
        lambda markdown: (
            '<p>Thanks, @alex_demo! <a href="https://github.com/demo-org/plant-monitor/'
            'blob/x/chart.py#L52"><code>chart.py</code>, line 52</a> and #17, '
            "<code>#3 @not-a-mention</code>, a@b.example, "
            '<a href="https://example.com/#9">#9</a>.</p>'
        ),
    )
    assert '<span class="ia-mention">@alex_demo</span>' in converted
    assert '<span class="ia-link"><code>chart.py</code>, line 52</span>' in converted
    assert '<span class="ia-link">#17</span>' in converted
    assert "<code>#3 @not-a-mention</code>" in converted
    assert "a@b.example" in converted and 'href="https://example.com/#9"' in converted
    # The picture of the app opens no lightbox, which would be a link without text.
    assert f'class="ia-comment__avatar {hooks.NO_LIGHTBOX}"' in converted
    assert 'alt=""' in converted


def test_every_alert_of_github_becomes_an_admonition():
    for kind, admonition in hooks.ALERTS.items():
        text = f"Before.\n\n> [!{kind}]\n> One line.\n> Another line.\n\nAfter.\n"
        assert hooks.admonitions(text) == (
            f'Before.\n\n!!! {admonition} "{kind.title()}"\n    One line.\n'
            "    Another line.\n\nAfter.\n"
        )
    # An alert at the end of the text, without a line break after it.
    assert hooks.admonitions("> [!NOTE]\n> Last.") == '!!! note "Note"\n    Last.\n'
    # One that GitHub may add later looks like a note.
    assert hooks.admonitions("> [!LATER]\n> Text.\n").startswith('!!! note "Later"')


def test_the_comments_take_the_place_that_the_page_keeps_for_them():
    page = (ROOT / "docs" / "comments.md").read_text("utf-8")
    hooks.GALLERY.clear()
    markdown = hooks.with_gallery(page, fake_html)
    # On GitHub, the page says where the comments are; on the website, they are there.
    assert "The comments themselves are on the" in page
    assert "The comments themselves are on the" not in markdown
    assert markdown.startswith(page[: page.index("<!-- comments of")])
    for kind in hooks.KINDS:
        assert f"\n## {hooks.KINDS[kind][0]}\n" in markdown
        for language, name in hooks.LANGUAGES.items():
            key = hooks.placeholder(kind, language)
            assert f'    === "{name}"\n\n        {key}\n' in markdown
            assert hooks.GALLERY[key].startswith('<div class="ia-comment">')
    # The first comment shows, and the others fold, so that the page stays short.
    assert markdown.count('???+ note "The comment"') == 1
    assert markdown.count('??? note "The comment"') == len(hooks.examples()) - 1
    assert "| `bug` | Thanks for the report, @alex_demo! |" in markdown
    assert markdown.rstrip().endswith(
        "| any other kind | Thanks for opening this issue, @alex_demo! | "
        "Danke für dein Issue, @alex_demo! |"
    )
    # The HTML of the page gets the HTML of each comment for its placeholder.
    key = hooks.placeholder("fixed", "de")
    assert hooks.with_comments(f"<h2>Fixed</h2>\n<p>{key}</p>") == (
        f"<h2>Fixed</h2>\n{hooks.GALLERY[key]}"
    )
    assert "Behoben durch" in hooks.GALLERY[key]
    # A page without the place stays as it is.
    assert hooks.with_gallery("# Other\n", fake_html) == "# Other\n"
    assert hooks.with_comments("<p>ia-comment</p>") == "<p>ia-comment</p>"


def test_the_german_page_explains_the_comments_in_german():
    """Each heading and explanation of KINDS has its German one, with the same rules,
    labels and commands, and the anchor of the English heading above it."""
    assert list(hooks.KINDS_IN_GERMAN) == list(hooks.KINDS)
    for kind, (title, when) in hooks.KINDS.items():
        german_title, german = hooks.KINDS_IN_GERMAN[kind]
        assert german_title != title and german != when, kind
        for part in (r"\{\w+\}", r"`[^`]+`", "[👍👎]"):
            assert sorted(set(re.findall(part, german))) == sorted(
                set(re.findall(part, when))
            ), (kind, part)
    page = (ROOT / "docs" / "comments.de.md").read_text("utf-8")
    markdown = hooks.with_gallery(page, fake_html)
    assert "Die Kommentare selbst stehen auf der Seite" not in markdown
    for kind, (title, _) in hooks.KINDS.items():
        anchor = hooks_slug(title)
        german = hooks.KINDS_IN_GERMAN[kind][0]
        assert f'\n<a id="{anchor}"></a>\n\n## {german}\n' in markdown, kind
    assert '<a id="how-an-analysis-begins"></a>\n\n## Wie eine Analyse beginnt' in (
        markdown
    )
    assert "Das tut sie höchstens zweimal und nie" in markdown
    # The German tab comes first, and no English word of the page is left.
    first = markdown.index('    === "Deutsch"')
    assert first < markdown.index('    === "English"')
    assert "The comment" not in markdown and "| Kind |" not in markdown
    assert (
        "| jede andere Art | Thanks for opening this issue, @alex_demo! | " in markdown
    )
    # The English page has no anchors of its own, and its own language first.
    english = (ROOT / "docs" / "comments.md").read_text("utf-8")
    shown = hooks.with_gallery(english, fake_html)
    assert "<a id=" not in shown
    assert shown.index('    === "English"') < shown.index('    === "Deutsch"')
    # Any other number of follow-ups.
    lifecycle = assistant.Lifecycle(max_follow_ups=3)
    assert hooks.timings(assistant, lifecycle, "de")["follow_ups"] == "3-mal"


def test_the_markdown_of_a_comment_becomes_the_html_that_github_shows():
    # With Python-Markdown and the extensions of the website, as MkDocs builds it.
    (analysis,) = [
        example for example in hooks.examples() if example.kind == "analysis"
    ]
    html = hooks.comment_html(analysis.texts["en"], hooks.markdown_html)
    assert "<h3>Summary</h3>" in html and "<h1>" not in html
    assert '<li><span class="ia-link">#17</span>: The same symptom' in html
    assert "<sub>🤖 Automated first analysis by Claude" in html


def test_the_examples_link_no_repository_and_name_no_account_of_the_demo():
    """The demo project and its related firmware exist nowhere, so no link of the page
    leads to them, which would answer 404; and its people have names that GitHub
    can't register, with an underscore, so that the page names no one's account."""
    login = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9]){0,38}")
    for name in (hooks.REPORTER, hooks.MAINTAINER):
        assert not login.fullmatch(name), name
    for example in hooks.examples():
        for text in example.texts.values():
            html = hooks.comment_html(text, hooks.markdown_html)
            assert 'href="https://github.com/demo-org/' not in html, example.kind
            names = re.findall(r'<span class="ia-mention">@([^<]*)</span>', html)
            assert set(names) <= {hooks.REPORTER, hooks.MAINTAINER}, example.kind
    (elsewhere,) = [
        example for example in hooks.examples() if example.kind == "elsewhere"
    ]
    html = hooks.comment_html(elsewhere.texts["en"], hooks.markdown_html)
    assert f'<span class="ia-link">{hooks.FIRMWARE}#31</span>' in html


def test_every_command_is_in_the_reference():
    rows = re.findall(r"^\| `([a-z-]+)` \|", section("reference.md", "Commands"), re.M)
    assert sorted(rows) == sorted(assistant.SCRIPT_COMMANDS)


def test_every_input_and_output_of_the_action_is_in_the_reference():
    action = yaml.safe_load((ROOT / "action.yml").read_text("utf-8"))
    page = (ROOT / "docs" / "reference.md").read_text("utf-8")
    markdown = hooks.action_tables(page, action)
    assert "<!-- action.yml" not in markdown
    # The table of the commands comes before them on the page.
    tables = markdown[markdown.index("## Inputs and outputs of the action") :]
    rows = re.findall(r"^\| `([\w-]+)` \|(.*)\|$", tables, re.MULTILINE)
    named = [name for name, _ in rows]
    assert named == [*action["inputs"], *action["outputs"]]
    # The inputs come first; the outputs have names of inputs, such as issue, too.
    cells = dict(rows[: len(action["inputs"])])
    assert cells["command"].split("|")[0].strip() == "yes"
    assert cells["dry-run"].split("|")[1].strip() == "`false`"
    assert cells["issue"].split("|")[1].strip() == "none"
    assert "`${{ github.token }}`" in cells["github-token"]
    # The bars of a description would split its cell.
    assert hooks.cell("a | b\n c") == "a \\| b c"
    # Only a page that asks for the tables reads action.yml.
    assert hooks.action_tables_of("# Other\n") == "# Other\n"
    assert hooks.action_tables_of(page) == markdown


def reference_table(heading: str) -> dict[str, dict[str, str]]:
    """The rows of the table under a heading of Every key, by their key."""
    part = section("every-key.md", heading)
    lines = [line for line in part.splitlines() if line.startswith("| ")]
    columns = [cell.strip() for cell in lines[0].strip("|").split("|")]
    rows = {}
    for line in lines[2:]:
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        row = dict(zip(columns, cells, strict=True))
        rows[row["Key"].strip("`")] = row
    return rows


def default(cell: str) -> object:
    """The value of a default written as TOML, such as `["Other"]`."""
    (literal,) = re.findall(r"^`([^`]*)`$", cell)
    return tomllib.loads(f"value = {literal}")["value"]


def test_the_reference_of_the_labels_and_the_findings_has_every_key():
    for heading, kind in (
        ("labels.toml", assistant.Label),
        ("findings.toml", assistant.Acceptance),
    ):
        rows = reference_table(heading)
        fields = {field.name: field for field in dataclasses.fields(kind)}
        assert list(rows) == list(fields), heading
        for key, row in rows.items():
            if fields[key].default is dataclasses.MISSING:
                assert row["Default"] == "required", key
            else:
                expected = fields[key].default
                assert default(row["Default"]) == (
                    list(expected) if isinstance(expected, tuple) else expected
                ), key
    groups = reference_table("labels.toml")["group"]
    assert all(f"`{group}`" in groups["What it does"] for group in assistant.GROUPS)
    reasons = reference_table("findings.toml")["reason"]["What `check` makes sure of"]
    assert all(f"`{reason}`" in reasons for reason in assistant.DISMISS_REASONS)
    page = (ROOT / "docs" / "every-key.md").read_text("utf-8")
    assert all(f"`{label}`" in page for label in assistant.LIFECYCLE)


# The keys of config.toml, as the reference names them, and what they set.
SETTINGS = {
    "[engine] name": ("engine", "other"),
    "[engine] model": ("model", "sonnet"),
    "[engine] light_model": ("light_model", "haiku"),
    "[engine] effort": ("effort", "low"),
    "[engine] max_turns": ("max_turns", 25),
    "[engine] max_budget_usd": ("max_budget_usd", 0.5),
    "[engine] max_per_day": ("max_per_day", 5),
    "[engine] max_per_author_per_day": ("max_per_author_per_day", 1),
    "[engine] release_replies": ("release_replies", 0),
    "[engine] backlog_per_run": ("backlog_per_run", 50),
    "[context] max_issues": ("max_issues", 300),
    "[context] max_discussions": ("max_discussions", 0),
    "[context] max_analyzed": ("max_analyzed", 0),
    "[context] reading": ("reading", "rendered"),
    "[attachments] images": ("read_images", False),
    "[related] repositories": ("related_repositories", ["owner/server"]),
    "[discussions] answer_categories": ("answer_categories", ["Q&A"]),
    "[maintainers] language": ("maintainer_language", "de"),
    "[links] hosts": ("hosts", ["docs.example.com"]),
    "[forms] area_field": ("area_field", "Component"),
    "[forms] unmapped_options": ("unmapped_options", ["None"]),
    "[forms] opt_out_field": ("opt_out_field", "No AI"),
    "[transparency] files": ("notices", ["README.md"]),
    "[transparency] credit": ("credit", False),
    "[releases] close_with_release": ("releases", False),
    "[releases] sweep_after_release_workflow": ("sweep_after_release_workflow", False),
    "[releases] comment_on_own_issues": ("lifecycle.comment_on_own_issues", False),
    "[findings] pull_requests": ("findings_pull_requests", False),
    "[failures] workflow": ("failure_workflow", "bot-health.yml"),
    "[lifecycle] remind_after_days": ("lifecycle.remind_after_days", 20),
    "[lifecycle] close_after_days": ("lifecycle.close_after_days", 45),
    "[lifecycle] duplicate_grace_days": ("lifecycle.duplicate_grace_days", 7),
    "[lifecycle] reopen_after_release_days": (
        "lifecycle.reopen_after_release_days",
        60,
    ),
    "[lifecycle] max_follow_ups": ("lifecycle.max_follow_ups", 1),
    "[lifecycle] exempt_labels": ("lifecycle.exempt_labels", ["keep"]),
    "[lifecycle] exempt_assignees": ("lifecycle.exempt_assignees", True),
    "[lifecycle] exempt_upvotes": ("lifecycle.exempt_upvotes", 10),
    "[lifecycle] lock_closed_after_days": ("lifecycle.lock_closed_after_days", 365),
    "[digest] issue": ("digest_issue", True),
    "[digest] title": ("digest_title", "Status of the issues"),
}


def plain(value: object) -> object:
    """A value of the settings as TOML writes it."""
    if isinstance(value, frozenset):
        return sorted(value)
    return list(value) if isinstance(value, tuple) else value


def test_the_reference_of_config_toml_has_every_key_with_its_default(root: Path):
    rows = reference_table("config.toml")
    assert list(rows) == list(SETTINGS)
    settings = root / ".github" / "issue-assistant" / "config.toml"
    settings.unlink()
    defaults = assistant.load_config(root, "owner/name")
    for key, row in rows.items():
        assert default(row["Default"]) == plain(attrgetter(SETTINGS[key][0])(defaults))
    # Each key changes what the assistant reads.
    sections: dict[str, dict[str, object]] = {}
    for key, (_, value) in SETTINGS.items():
        section, name = re.fullmatch(r"\[(\w+)\] (\w+)", key).groups()  # type: ignore[union-attr]
        sections.setdefault(section, {})[name] = value

    def toml(value: object) -> str:
        if isinstance(value, bool):
            return str(value).lower()
        if isinstance(value, int | float):
            return str(value)
        if isinstance(value, list):
            return "[" + ", ".join(f'"{item}"' for item in value) + "]"
        return f'"{value}"'

    settings.write_text(
        "".join(
            f"[{section}]\n"
            + "".join(f"{name} = {toml(value)}\n" for name, value in values.items())
            for section, values in sections.items()
        ),
        "utf-8",
    )
    loaded = assistant.load_config(root, "owner/name")
    for key, (attribute, value) in SETTINGS.items():
        assert plain(attrgetter(attribute)(loaded)) == value, key
    # And the assistant knows no key that the reference leaves out.
    assert {
        f"[{section}] {name}": (key.attribute, key.kind)
        for section, keys in assistant.CONFIG_KEYS.items()
        for name, key in keys.items()
    } == {
        key: (attribute, list if isinstance(value, list) else type(value))
        for key, (attribute, value) in SETTINGS.items()
    }


def test_the_reference_of_config_project_toml_has_every_key_that_it_allows():
    rows = reference_table("config.project.toml")
    assert list(rows) == [
        f"[{section}] {name}"
        for section, names in assistant.PROJECT_KEYS.items()
        for name in names
    ]
    for key, row in rows.items():
        # Each adds to the list of config.toml with the same type.
        assert row["Type"] == reference_table("config.toml")[key]["Type"]
        assert default(row["Default"]) == []


def test_the_documentation_names_the_engines_and_their_models_of_the_assistant():
    # An engine or its default model changes in ENGINES alone; the keys and the answer
    # of the FAQ must follow, or name what the assistant no longer runs.
    rows = reference_table("config.toml")
    page = (ROOT / "docs" / "faq.md").read_text("utf-8")
    engines = assistant.ENGINES
    known = rows["[engine] name"]["What `check` makes sure of"]
    assert re.findall(r"`([^`]+)`", known.split(":", 1)[1]) == sorted(engines)
    for engine in engines.values():
        default = f"`{engine.model}` for {engine.name}"
        assert default in rows["[engine] model"]["What it does"], engine
        assert default in page, engine
        disclosed = rows["[transparency] files"]["What `check` makes sure of"]
        assert f"{engine.name} and {engine.vendor}" in disclosed, engine
    model = engines[assistant.DEFAULT_ENGINE].model
    starter = (ROOT / "docs" / "configuration.md").read_text("utf-8")
    assert f'# model = "{model}"' in starter


def test_the_starters_have_only_keys_of_the_reference():
    starter = tomllib.loads(
        (ROOT / "templates/.github/issue-assistant/config.toml").read_text("utf-8")
    )
    documented = set(SETTINGS)
    for section, values in starter.items():
        for name in values:
            assert f"[{section}] {name}" in documented
    labels = reference_table("labels.toml")
    for label in tomllib.loads(
        (ROOT / "templates/.github/labels.toml").read_text("utf-8")
    )["label"]:
        assert set(label) <= set(labels)
    accepted = reference_table("findings.toml")
    for item in tomllib.loads(
        (ROOT / "templates/.github/findings.toml").read_text("utf-8")
    ).get("accept", []):
        assert set(item) <= set(accepted)


# How the website presents itself: a description of its own for each page, the title
# of the home page and its preview card, and the colours of the brand.


def heading(anchor: str, *children: SimpleNamespace) -> SimpleNamespace:
    """A heading of the table of contents of a page, as MkDocs makes it."""
    return SimpleNamespace(id=anchor, children=list(children))


def page_of(source: str, toc: list[SimpleNamespace]) -> SimpleNamespace:
    url = source.removesuffix(".md") + ".html"
    return SimpleNamespace(
        is_homepage=False,
        meta={},
        file=SimpleNamespace(src_uri=source, url=url),
        toc=toc,
    )


def test_an_anchor_of_a_former_page_leads_to_the_page_that_has_it(monkeypatch):
    # The guide and How it works were one page each: a link to guide.html#settings
    # leads to the settings on the page Configuration now, and one to
    # how-it-works.html#slash-commands to the page of the slash commands.
    monkeypatch.setattr(hooks, "ANCHORS", {})
    for source, toc in {
        "configuration.md": [heading("settings", heading("engine")), heading("guide")],
        # Earlier in the former guide, so its anchor wins.
        "how-it-works.md": [heading("how-it-works"), heading("engine")],
        "features/slash-commands.md": [heading("slash-commands")],
        "features/duplicates.md": [heading("duplicates")],
        # Never part of a former page.
        "roadmap.md": [heading("threats")],
    }.items():
        hooks.on_page_content("", page_of(source, toc), {"docs_dir": "docs"}, None)
    assert set(hooks.ANCHORS) == {
        "configuration.md",
        "how-it-works.md",
        "features/slash-commands.md",
        "features/duplicates.md",
    }

    def forwarded(page: SimpleNamespace) -> dict[str, str]:
        output = hooks.on_post_page("<body><p>A page</p></body>", page, None)
        data = re.search(r"<script>\(function\(\)\{var targets=(\{[^}]*\}),", output)
        assert data and output.endswith("</script></body>")
        assert "location.replace(targets[anchor]+location.hash)" in output
        return json.loads(data[1])

    # The anchors of the page itself stay where they are, and a heading that got
    # another name with its page keeps its former anchor.
    assert forwarded(page_of("guide.md", [heading("guide")])) == {
        "a-duplicate": "features/duplicates.html",
        "duplicates": "features/duplicates.html",
        "engine": "how-it-works.html",
        "how-it-works": "how-it-works.html",
        "settings": "configuration.html",
        "slash-commands": "features/slash-commands.html",
    }
    assert forwarded(page_of("how-it-works.md", [heading("how-it-works")])) == {
        "a-duplicate": "features/duplicates.html",
        "duplicates": "features/duplicates.html",
        "slash-commands": "features/slash-commands.html",
    }
    # The paths are relative to the page.
    assert '"settings":"../configuration.html"' in hooks.forwarding(
        "guide.md", "a/guide.html", []
    )
    # Other pages get no script, and nor does a page without anchors to forward.
    roadmap = page_of("roadmap.md", [heading("roadmap")])
    assert hooks.on_post_page("<body></body>", roadmap, None) == "<body></body>"
    hooks.ANCHORS.clear()
    guide = page_of("guide.md", [heading("guide")])
    assert hooks.on_post_page("<body></body>", guide, None) == "<body></body>"


def test_the_former_pages_are_on_the_pages_that_forward_their_anchors():
    # Each part of a former page is on a page of the menu, and so is the former page.
    pages = set(menu().values())
    for source, parts in hooks.FORMER_PAGES.items():
        assert {source, *parts} <= pages, source
    assert menu()["Overview"] == "guide.md"


def test_the_changelog_folds_its_older_releases():
    releases = [
        f'<h2 id="{number}.0.0">{number}.0.0</h2><p>A change</p>' for number in range(6)
    ]
    html = hooks.folded_releases("<h1>Changelog</h1>" + "".join(releases))
    shown, folded = html.split("<details><summary>Older releases</summary>")
    assert shown.count("<h2") == hooks.OPEN_RELEASES
    assert folded.count("<h2") == len(releases) - hooks.OPEN_RELEASES
    assert folded.endswith("</details>")
    # With few releases nothing folds, and the hook folds only the changelog.
    few = "".join(releases[: hooks.OPEN_RELEASES])
    assert hooks.folded_releases(few) == few
    faq = page_of("faq.md", [heading("faq")])
    assert hooks.on_page_content(
        "".join(releases), faq, {"docs_dir": "docs"}, None
    ) == "".join(releases)
    changelog = page_of("changelog.md", [heading("changelog")])
    assert "<details>" in hooks.on_page_content(
        "".join(releases), changelog, {"docs_dir": "docs"}, None
    )


def test_every_page_has_a_description_of_its_own():
    descriptions: dict[str, str] = {}
    for path in sorted((ROOT / "docs").rglob("*.md")):
        meta, markdown = page_meta(path)
        hooks.described(markdown, meta)
        page = path.relative_to(ROOT / "docs").as_posix()
        assert meta.get("description"), f"{page} has no description"
        descriptions[page] = meta["description"]
    site = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))["site_description"]
    for page, description in descriptions.items():
        # What search engines show of it, without the description of the website.
        assert 50 <= len(description) <= hooks.DESCRIPTION, (page, description)
        assert description != site
    repeated = {
        d for d in descriptions.values() if list(descriptions.values()).count(d) > 1
    }
    assert not repeated, repeated
    # A record of a decision is described by its context.
    assert descriptions["decisions/0002-the-ai-only-reads.md"].startswith(
        "Issues come from anyone"
    )


def test_every_page_has_a_title_that_names_it_alone():
    # The tab of the browser and the card of a shared link take the title of the
    # front matter, else the one of the menu, where "Overview" names no page.
    vague = {"Home", "Index", "Introduction", "Overview"}
    for title, page in menu().items():
        meta, _ = page_meta(ROOT / "docs" / page)
        assert meta.get("title", title) not in vague, (page, title)
    assert page_meta(ROOT / "docs" / "guide.md")[0]["title"] == "Guide"


def test_a_description_comes_from_the_first_paragraph_of_prose():
    markdown = (
        "# Title\n\n[← README](https://example.com) · [Other](other.md)\n\n"
        '- Status: accepted\n\n1. A list.\n\n| A | table |\n\n--8<-- "README.md:x"\n\n'
        "The **first** paragraph, with [a link](a.md) and `code`.\nIts second line. "
        "Another sentence that makes it long enough to need cutting somewhere along "
        "the way, since descriptions are short. And one more.\n\nThe second paragraph."
    )
    assert hooks.lead(markdown) == (
        "The first paragraph, with a link and code. Its second line. Another sentence "
        "that makes it long enough to need cutting somewhere along the way, since "
        "descriptions are short. And one more."
    )
    # Whole sentences, as many as fit, when they say enough.
    sentence = "A sentence of forty characters, or so. "
    assert len(sentence) == 39
    assert hooks.shortened("Short. And short.") == "Short. And short."
    assert hooks.shortened(sentence * 5) == (sentence * 4).strip()
    # Too little before the next sentence, or one sentence that is too long: the
    # words up to the limit.
    for text in ("Too little. " + "word, " * 40, "word, " * 40):
        cut = hooks.shortened(text)
        assert len(cut) <= hooks.DESCRIPTION and cut.endswith("word…"), cut
        assert len(cut) > hooks.DESCRIPTION - 10
    # A first word that is longer than the limit, such as an address, and words
    # that all lead to the next one: the characters up to the limit.
    address = "https://example.com/" + "a" * 200 + " and more."
    assert hooks.shortened(address) == address[: hooks.DESCRIPTION - 1] + "…"
    leading = "And the " * 30
    assert hooks.shortened(leading) == leading[: hooks.DESCRIPTION - 1].rstrip() + "…"
    # Never after a word that leads to the next one.
    assert hooks.shortened("Brief. " + "much more and " * 20) == (
        "Brief. " + "much more and " * 10 + "much more…"
    )
    assert hooks.lead("# Only a heading\n") == ""
    meta: dict[str, str] = {}
    hooks.described("# Only a heading\n", meta)
    assert meta == {}
    meta = {"description": "Its own."}
    hooks.described(markdown, meta)
    assert meta == {"description": "Its own."}


def test_the_hook_describes_each_page_and_fills_in_what_it_asks_for():
    page = SimpleNamespace(meta={})
    markdown = (
        "# Reference\n\nThe commands and the action.\n\n<!-- action.yml: outputs -->\n"
    )
    result = hooks.on_page_markdown(markdown, page, None, None)
    assert page.meta == {"description": "The commands and the action."}
    assert "| `task` | The task for the engine, which the rules" in result


def test_the_home_page_has_a_title_with_its_words_and_a_card_with_its_name():
    meta, _ = page_meta(ROOT / "docs" / "index.md")
    website = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    name = website["site_name"]
    assert meta["title"].startswith(f"{name}: ") and "triage" in meta["title"]
    assert meta["social"]["cards_layout_options"]["title"] == name
    assert "triage" in meta["description"] and len(meta["description"]) <= 160
    # The theme adds the name of the website to the title, which names it already.
    output = f"<head><title>{meta['title']} - {name}</title></head><header></header>"
    home = SimpleNamespace(
        is_homepage=True, meta=meta, file=SimpleNamespace(src_uri="index.md")
    )
    assert hooks.on_post_page(output, home, website).startswith(
        f"<head><title>{meta['title']}</title></head><header></header>"
    )
    other = SimpleNamespace(
        is_homepage=False, meta={"title": "Other"}, file=SimpleNamespace(src_uri="o.md")
    )
    assert "<title>Other - Issue assistant</title>" in hooks.on_post_page(
        "<title>Other - Issue assistant</title>", other, website
    )
    # The buttons lead to the set-up, to a real analysis and to the latest release.
    text = (ROOT / "docs" / "index.md").read_text("utf-8")
    buttons = re.findall(r"^\[([^\]]+)\]\(([^)]+)\)\{ \.md-button", text, re.MULTILINE)
    assert [label for label, _ in buttons] == [
        "Get started",
        "See it live",
        "Latest release",
    ]
    assert buttons[0][1] == "getting-started.md"
    assert buttons[1][1] in (ROOT / "README.md").read_text("utf-8")


def colours(css: str, selector: str) -> dict[str, str]:
    """The custom properties that a rule of the stylesheet sets."""
    block = css.split(selector + " {", 1)[1].split("}", 1)[0]
    return dict(re.findall(r"(--[\w-]+): (#[0-9a-f]{6,8});", block))


def luminance(colour: str) -> float:
    channels = [int(colour[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(foreground: str, background: str) -> float:
    """The contrast of two colours as WCAG defines it, with the alpha of the
    foreground, such as that of the paler text of the tabs, mixed in."""
    if len(foreground) == 9:
        alpha = int(foreground[7:], 16) / 255
        mixed = [
            round(
                int(foreground[i : i + 2], 16) * alpha
                + int(background[i : i + 2], 16) * (1 - alpha)
            )
            for i in (1, 3, 5)
        ]
        foreground = "#" + "".join(f"{value:02x}" for value in mixed)
    lighter, darker = sorted(
        (luminance(foreground), luminance(background)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


# The background of the dark theme of Material, as the browser shows it, and that of
# a code block in each theme.
SLATE = "#1e2129"
CODE = "#f5f5f5"
SLATE_CODE = "#272a35"
# The colour of the text of the light theme.
TEXT = "#212121"


def test_the_colours_of_the_brand_are_readable():
    css = (ROOT / "docs" / "stylesheets" / "brand.css").read_text("utf-8")
    light = colours(css, ":root > *")
    dark = colours(
        css, '[data-md-color-scheme="slate"][data-md-color-primary="custom"]'
    )
    accent = colours(
        css, '[data-md-color-scheme="slate"][data-md-color-accent="custom"]'
    )
    primary = light["--md-primary-fg-color"]
    # The header, its tabs and the filled buttons: white, and paler white, on violet.
    assert contrast(light["--md-primary-bg-color"], primary) >= 7
    assert contrast(light["--md-primary-bg-color--light"], primary) >= 4.5
    # Links, the violet itself, on white; under the pointer, the accent.
    assert contrast(primary, "#ffffff") >= 7
    assert contrast(light["--md-accent-fg-color"], "#ffffff") >= 4.5
    assert contrast(light["--md-accent-bg-color"], light["--md-accent-fg-color"]) >= 4.5
    # Links and buttons without a fill on the dark theme, and under the pointer.
    assert contrast(dark["--md-typeset-a-color"], SLATE) >= 4.5
    assert contrast(accent["--md-accent-fg-color"], SLATE) >= 4.5
    assert (
        contrast(accent["--md-accent-bg-color"], accent["--md-accent-fg-color"]) >= 4.5
    )
    assert ".md-button:not(.md-button--primary, :hover, :focus)" in css
    # Links in the text are underlined, since their colour alone sets them apart
    # from the text around them by less than the 3:1 of WCAG.
    assert contrast(primary, TEXT) < 3
    assert re.search(r"\) a:not\([^)]*\) \{\n  text-decoration: underline;", css)
    # The greys of code in the light theme and its violet in the dark one.
    code = colours(css, '[data-md-color-scheme="default"]')
    assert len(code) == 5
    assert all(contrast(colour, CODE) >= 4.5 for colour in code.values())
    dark_code = colours(css, '[data-md-color-scheme="slate"]')
    assert len(dark_code) == 2
    assert all(contrast(colour, SLATE_CODE) >= 4.5 for colour in dark_code.values())
    # The cards of shared links have the violet, with white text.
    website = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    card = website["plugins"]["social"]["cards_layout_options"]
    assert card["background_color"] == primary
    assert contrast(card["color"], card["background_color"]) >= 7


def test_the_website_wears_the_brand():
    website = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    theme = website["theme"]
    assert theme["logo"] == theme["favicon"] == "assets/logo.svg"
    logo = (ROOT / "docs" / theme["logo"]).read_text("utf-8")
    # The speech bubble of the social preview.
    bubble = re.search(r'<path d="(M18 14h60[^"]+)"', logo)
    assert bubble and bubble[1] in (ROOT / ".github" / "social-preview.html").read_text(
        "utf-8"
    )
    # The palette is that of the blueprint, with the colours of the brand.
    blueprint = (ROOT / ".github" / "mkdocs-blueprint.yml").read_text("utf-8")
    # Read as text: the file has tags of Python that a safe loader refuses.
    block = re.search(r"^  palette:\n((?:    .+\n)+)", blueprint, re.MULTILINE)
    assert block
    inherited = yaml.safe_load(textwrap.dedent(block[1]))
    assert [
        {
            key: value
            for key, value in scheme.items()
            if key not in {"primary", "accent"}
        }
        for scheme in theme["palette"]
    ] == inherited
    assert all(
        scheme["primary"] == scheme["accent"] == "custom" for scheme in theme["palette"]
    )
    assert website["extra_css"][0] == "stylesheets/brand.css"
    assert all((ROOT / "docs" / sheet).is_file() for sheet in website["extra_css"])


def test_the_social_preview_names_the_project_as_the_readme_does():
    name = (ROOT / "README.md").read_text("utf-8").split("\n", 1)[0].removeprefix("# ")
    website = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    assert name == website["site_name"] == "Issue assistant"
    preview = (ROOT / ".github" / "social-preview.html").read_text("utf-8")
    assert f"<title>{name}: social preview</title>" in preview
    assert f"<h1>{name}</h1>" in preview


@pytest.mark.parametrize("page", ["getting-started.md", "getting-started.de.md"])
def test_the_environment_by_hand_lets_the_default_branch_use_it(page):
    # As install --setup does, whatever the branch is called, such as master or
    # develop: with main written in, the runs of another one may not use it.
    text = (ROOT / "docs" / page).read_text("utf-8")
    (policy,) = re.findall(r"^gh api .*/deployment-branch-policies .*$", text, re.M)
    assert policy.endswith(" -f name=BRANCH -f type=branch")
    explained = re.search(
        r"^`install` .*; `BRANCH` (is the default branch|ist der Standard-Branch):$",
        text,
        re.M,
    )
    assert explained and explained.end() < text.index(policy)


def test_the_hidden_copy_of_a_picture_has_no_link():
    # The hook puts a copy of a picture on the page for each theme, and the theme
    # hides the other one; the link of the lightbox around it goes with it, so that
    # a keyboard never stops on a link with nothing to see or read.
    html = hooks.localized(
        f'<picture><source media="{hooks.DARK}" srcset="d.webp"><img src="l.webp" '
        'alt="A" width="1" height="1"></picture>',
        "page.html",
        ROOT / "docs",
    )
    assert 'src="l.webp#only-light"' in html and 'src="d.webp#only-dark"' in html
    css = (ROOT / "docs" / "stylesheets" / "pictures.css").read_text("utf-8")
    for scheme, hidden in (("default", "dark"), ("slate", "light")):
        assert (
            f'[data-md-color-scheme="{scheme}"] .md-typeset '
            f'.glightbox:has(> img[src$="#only-{hidden}"])'
        ) in css
    assert "display: none;" in css
    website = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    assert "stylesheets/pictures.css" in website["extra_css"]


def test_the_page_of_the_engines_says_which_limits_each_stops_at():
    # The column "Stops at" of its table of engines, from ENGINES.
    page = (ROOT / "docs" / "engines.md").read_text("utf-8")
    rows = {
        cells[1].strip("` "): cells[-2].strip()
        for line in page.splitlines()
        if line.startswith("| `")
        and (cells := line.split("|"))[1].strip("` ") in assistant.ENGINES
    }
    assert set(rows) == set(assistant.ENGINES)
    for key, engine in assistant.ENGINES.items():
        named = " and ".join(f"`{stop}`" for stop in engine.stops_at)
        assert rows[key] == (named or "the time of the job"), key


# The jobs of the reusable workflows, as the Actions tab shows them.
WORKFLOWS_OF_JOBS = {
    "Issue assistant": "reusable-issue-assistant.yml",
    "Discussion assistant": "reusable-discussion-assistant.yml",
    "Issue lifecycle": "reusable-issue-lifecycle.yml",
    "Labels": "reusable-labels.yml",
    "Findings": "reusable-findings.yml",
}


def shown_jobs() -> set[tuple[str, str, str]]:
    """The workflow, the id and the name that GitHub shows of each job of the
    reusable workflows that a repository calls."""
    return {
        (workflow, job, settings["name"])
        for workflow, file in WORKFLOWS_OF_JOBS.items()
        for job, settings in yaml.safe_load(
            (ROOT / ".github" / "workflows" / file).read_text("utf-8")
        )["jobs"].items()
    }


def test_the_troubleshooting_maps_the_id_of_each_job_to_the_name_that_github_shows():
    # A renamed job of a reusable workflow fails here until its row follows.
    table = section("troubleshooting.md", "The jobs of a run")
    rows = re.findall(r"^\| ([^|`*]+?) \| `([a-z-]+)` \| \*([^*]+)\* \|", table, re.M)
    assert set(rows) == shown_jobs()
    assert len(rows) == len(shown_jobs())


def test_every_page_names_a_job_beside_its_id_as_github_shows_it():
    names: dict[str, set[str]] = {}
    for _, job, name in shown_jobs():
        names.setdefault(job, set()).add(name)
    named = 0
    for path in DOCUMENTS:
        text = path.read_text("utf-8")
        for name, job in re.findall(r"\*([^*\n]+)\* \(`([a-z-]+)`\)", text):
            if job in names:
                named += 1
                assert name in names[job], (path.name, name, job)
    assert named
    # Where a newcomer looks for the job of a dry run first: its last step and the
    # check that it works.
    shown = "the job *Check and post the analysis* (`apply`)"
    assert shown in section("getting-started.md", "Set up a repository")
    assert shown in section("getting-started.md", "Check that it works")


def test_the_troubleshooting_quotes_the_warnings_of_a_run_that_the_vendor_refused():
    """The start of each warning, up to its first comma or colon, stands among the
    symptoms, so that a search for it finds what to do."""
    symptoms = " ".join(
        line.split(" | ")[0]
        for line in section("troubleshooting.md", "Symptoms").splitlines()
    )
    for text in assistant.REFUSAL_WARNINGS.values():
        start = re.split(r"[,:]| \{", text)[0]
        assert f"*{start}" in symptoms, start


def test_the_troubleshooting_quotes_the_warnings_of_a_run_that_stopped_at_a_limit(
    tmp_path, capsys
):
    run = assistant.Run(model="claude-opus-5-5", turns=40, budget="1", effort="")
    warnings = []
    for subtype in ("error_max_turns", "error_max_budget_usd"):
        execution = tmp_path / f"{subtype}.json"
        execution.write_text(
            json.dumps([{"type": "result", "subtype": subtype, "is_error": True}]),
            "utf-8",
        )
        assistant.report_usage(str(execution), run, "triage")
        warnings.append(capsys.readouterr().out.removeprefix("::warning::"))
    gemini = assistant.ENGINES["gemini"]
    assert gemini.cli and gemini.cli.at_turns is not None
    stopped = subprocess.CompletedProcess([], gemini.cli.at_turns, "", "")
    with pytest.raises(assistant.AssistantError) as refused:
        assistant.cli_answer(gemini, gemini.cli, stopped)
    warnings.append(str(refused.value))
    (row,) = [
        line
        for line in section("troubleshooting.md", "Symptoms").splitlines()
        if "max_budget_usd" in line.split(" | ")[0]
    ]
    quoted = re.findall(r"\*([^*]+)\*", row.split(" | ")[0])
    patterns = [
        re.compile(".+?".join(map(re.escape, quote.split("…")))) for quote in quoted
    ]
    # Each quote is in a warning, and each warning has its quote.
    assert all(any(p.search(w) for w in warnings) for p in patterns), quoted
    assert all(any(p.search(w) for p in patterns) for w in warnings), warnings


@pytest.mark.parametrize(
    "words",
    [
        "*The vendor refused the engine's secret*",
        "*The account of the engine's secret reached its usage limit or its rate limit*",
        "*The vendor doesn't know the model*",
        "`invalid_api_key`",
        "`rate_limit_exceeded`",
        "`model_not_found`",
        "*The engine stopped at max_budget_usd*",
    ],
)
def test_each_way_an_engine_gives_no_answer_has_a_row_that_leads_to_a_run_by_hand(
    words,
):
    (row,) = [
        line
        for line in section("troubleshooting.md", "Symptoms").splitlines()
        if words in line.split(" | ")[0]
    ]
    assert "(features/runs-by-hand.md)" in row and "task `triage`" in row, words


# The German pages: what a newcomer reads first, beside its English twin.
GERMAN_PAGES = ("index", "getting-started", "faq", "comments")
GERMAN = ["README.de.md", *(f"docs/{page}.de.md" for page in GERMAN_PAGES)]


def twin(german: str) -> str:
    """The English page of a German one, such as docs/faq.md for docs/faq.de.md, and
    an English page itself."""
    return re.sub(r"\.de\.md$", ".md", german)


def numbers(prose: str) -> list[str]:
    """The numbers that a page names, such as its periods, limits and prices, however
    its language writes them: 2026-12-22 as 22.12.2026, $0.20 as 0,20 $ and 100K as
    100.000."""
    prose = re.sub(r"(\d{4})-(\d\d)-(\d\d)", r"\3.\2.\1", prose)
    prose = re.sub(r"(?<=\d)K\b", "000", prose)
    found = re.findall(r"\d(?:[\d.,\u00a0\u202f]*\d)?", prose)
    return sorted({re.sub(r"\D", "", number) for number in found})


def outline(text: str) -> dict[str, list[str]]:
    """What a German page keeps of its English twin: the levels of its headings, its
    pictures, with a German diagram for each English one, its blocks of code, the
    parts it includes and the pages it links, from the German page where there is
    one, and in its sentences the names in code and the numbers."""
    pictures = re.findall(r'(?:src|srcset)="([^"]+)"', text)
    prose = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    prose = re.sub(r"^ *```.*?^ *```$", "", prose, flags=re.M | re.S)
    links = re.findall(r"\]\(([^)\s]+)", prose)
    website = "https://dennis-otto.github.io/issue-assistant/"
    return {
        "headings": re.findall(r"^(#{1,6}) ", text, re.MULTILINE),
        "pictures": [re.sub(r"\.de((?:\.dark)?\.svg)$", r"\1", p) for p in pictures],
        "code": re.findall(r"^ *```\w*\n(.*?)^ *```$", text, re.M | re.S),
        "includes": [
            twin(source)
            for source in re.findall(r'^--8<-- "([^":]+)', text, re.MULTILINE)
        ],
        "links": sorted(
            {
                re.sub(r"\.de\.md(?=#|$)", ".md", link).replace(
                    f"{website}de/", website
                )
                for link in links
            }
        ),
        "names": sorted(set(re.findall(r"`([^`\n]+)`", prose))),
        "numbers": numbers(
            re.sub(r"\]\([^)]*\)|<[^>]*>|`[^`\n]+`|^--8<--.*$", "", prose, flags=re.M)
        ),
    }


@pytest.mark.parametrize("german", GERMAN)
def test_each_german_page_follows_its_english_twin(german: str):
    text = (ROOT / german).read_text("utf-8")
    english = (ROOT / twin(german)).read_text("utf-8")
    assert outline(text) == outline(english)
    # Each diagram is the German one, from its source of its own.
    for picture in re.findall(r'(?:src|srcset)="([^"]*/diagrams/[^"]+)"', text):
        name = re.sub(r"\.de(?:\.dark)?\.svg$", "", posixpath.basename(picture))
        assert picture.endswith((".de.svg", ".de.dark.svg")), (german, picture)
        assert (ROOT / "docs" / "diagrams" / f"{name}.de.mmd").is_file(), name
    # It includes the German part of a page that has one.
    for source in re.findall(r'^--8<-- "([^"]+):', text, re.MULTILINE):
        assert source.endswith(".de.md"), (german, source)
    if german.startswith("docs/"):
        # A link of an English page to a heading leads to the German one too.
        ids = re.findall(r'^<a id="([^"]+)"></a>\n\n#', text, re.MULTILINE)
        assert ids == [
            hooks_slug(heading)
            for heading in re.findall(r"^#{1,6} (.+)$", english, re.MULTILINE)
        ]


def test_a_german_page_that_leaves_something_out_is_found():
    """What an English page says anew, a key, a period or a link, its twin says too."""
    english = "Since 2026-12-22, `check` needs [30 days](faq.md#x) for $1,000.50.\n"
    german = (
        "Seit dem 22.12.2026 braucht `check` [30 Tage](faq.de.md#x) für 1.000,50 $.\n"
    )
    assert outline(german) == outline(english)
    for old, new in (
        ("`check`", "check"),
        ("30 Tage", "15 Tage"),
        ("1.000,50", "1.000"),
        ("[30 Tage](faq.de.md#x)", "30 Tage"),
        ("faq.de.md#x", "faq.de.md#y"),
    ):
        assert outline(german.replace(old, new)) != outline(english), old


def hooks_slug(heading: str) -> str:
    """The anchor that the website gives an English heading."""
    (slug,) = slugs(f"# {heading}")
    return slug


def test_the_readmes_lead_to_each_other_and_the_website_has_both_languages():
    english = (ROOT / "README.md").read_text("utf-8")
    german = (ROOT / "README.de.md").read_text("utf-8")
    assert f"]({BLOB}README.de.md)" in english.split("\n- **", 1)[0]
    assert f"]({BLOB}README.md)" in german.split("\n- **", 1)[0]
    site = yaml.safe_load((ROOT / "mkdocs.yml").read_text("utf-8"))
    languages = site["plugins"]["i18n"]["languages"]
    assert [language["locale"] for language in languages] == ["en", "de"]
    assert all(language["build"] for language in languages)
    # Every German page of the website is one of those a newcomer reads first.
    pages = sorted(path.name for path in (ROOT / "docs").rglob("*.de.md"))
    assert pages == sorted(f"{page}.de.md" for page in GERMAN_PAGES)
