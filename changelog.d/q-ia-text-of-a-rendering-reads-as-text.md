### Bug fixes

- On the experimental reading `rendered`, the AI reads as text what the page shows as text: brackets, backticks, `<`, `~` and backslashes in a paragraph, in the text of a link or in the description of a picture no longer read as a link, a picture, code, a tag, a comment or a strikethrough that the page doesn't have, and a footnote reference no longer joins the text beside it. Every link and picture of the page stays as it was, and an address with a blank or a parenthesis now ends where the page's ends. Nothing changes on `cleaned`, the default.
