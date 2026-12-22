### Bug fixes

- **One form of address and one word for an issue in every comment:** two notes about the box that keeps the AI out addressed Turkish reporters as *sen* while every other comment says *siz*, and called an issue by another word than the rest in Spanish, French, Italian, Russian and Ukrainian.
- **The issue and pull request numbers in Korean comments are links:** GitHub links no `#12` that a letter follows, as in `#12의`, so a Korean reporter whose issue is a duplicate found no way to the original. Each now stands apart.
- **The Turkish notice of a duplicate** says that the issue closes after 3 days, no longer that it closes within them.
- **Labels sync on any default branch:** in a repository whose default branch isn't `main`, such as one with `master`, a change of `labels.toml` or `findings.toml` started nothing. `install` now writes the name of the default branch into `labels.yml` and `findings.yml`, also with `[findings] pull_requests = false`. A set-up from before still passes `check`, which warns of it: run `install` again to change it. Nothing changes for a repository on `main`.
- **`This no longer fixes #12` leaves the issue open:** *no longer*, *neither* and *nor* before a closing keyword now say, as *not* and *doesn't* do, that a pull request doesn't fix the issue, so the next release no longer closes it.

### Changes

- **The comments read as if written in their language:** a review of every catalog replaced stiff, ambiguous and word for word translations in thirteen languages, such as an analysis that "errs", and took the words of GitHub's own pages, such as *debate* in Spanish and *레이블* in Korean. No text of the English comments changed.
- **The German page *Was Meldende sehen*** of the website explains each comment in German, no longer in English.
