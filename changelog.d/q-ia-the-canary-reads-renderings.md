### Features

- On the experimental reading `rendered`, a text of a fixture that `ISSUE_ASSISTANT_FIXTURE` names and that records no `body_html` is left out and counted in the notice of the renderings, as a text that GitHub answered null for, instead of being read from its cleaned source; without the issue's own, the AI skips the run. The issue of the project's Canary records GitHub's HTML of each of its texts, so the Canary reads on `rendered` what a run on a real issue reads, without a request of renderings. Nothing changes on `cleaned`, the default.
