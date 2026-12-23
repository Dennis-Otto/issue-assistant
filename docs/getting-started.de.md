---
description: Was ein Repository für den Issue-Assistenten braucht, wie du seine Workflows und Einstellungen installierst und prüfst, dass er läuft.
---

<a id="get-started"></a>

# Loslegen

Was ein Repository für den Issue-Assistenten braucht, wie du ihn dort einrichtest und wie du ihn arbeiten siehst, bevor die erste Meldung kommt.

<a id="requirements"></a>

## Voraussetzungen

- **Ein Repository auf GitHub.com mit eingeschalteten Issues,** öffentlich oder privat. Issue-Formulare sind freiwillig; hat das Repository welche, wählen ihre Antworten Labels.
- **Von GitHub gehostete Runner.** Die KI läuft auf `ubuntu-24.04-firewall`, dessen [native Egress-Firewall](https://github.com/github-early-access/actions-native-egress-firewall) sie nur die Hosts aus `.github/egress-firewall.yaml` erreichen lässt; die anderen Jobs laufen auf `ubuntu-24.04`. Der Firewall-Runner ist eine **technische Vorschau**, nur für Linux und laut GitHub etwa 15 bis 20 % langsamer. Sollte er wegfallen, [nennt die Repository-Variable](faq.md#what-if-the-firewall-runner-is-gone) `ISSUE_ASSISTANT_AI_RUNNER` einen anderen.
- **Eine Engine und ihr Secret.** Für Claude, die Standard-Engine: das Token eines Claude-Abos aus `claude setup-token` oder ein API-Schlüssel. Für Codex, Gemini oder Copilot: das Secret, das [Engines](engines.md) nennt. Gemini ist im Rahmen der Tageslimits seiner kostenlosen API-Stufe gratis. Ohne Secret pausiert alles mit KI, während die Labels der Formulare, die Erinnerungen und das Schließen mit dem Release weiterlaufen.
- **Dependabot oder Renovate,** deren Pull Requests jedes neue Release bringen: [Updates einschalten](#turn-on-updates).
- **Für die Einrichtung:** Python 3.12 oder neuer mit PyYAML (`pip install pyyaml`) oder `yq`, git und die GitHub CLI, angemeldet mit `gh auth login`, auf deinem Rechner, und das Recht, Umgebungen und Secrets zu verwalten.

<a id="set-up-a-repository"></a>

## Ein Repository einrichten

Eine Einrichtung hat drei Teile: was `install` schreibt, was du bearbeitest und was du auf GitHub einstellst:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/what-install-writes-what-you-edit-and-what-you-set-on-github.de.dark.svg">
  <img src="images/diagrams/what-install-writes-what-you-edit-and-what-you-set-on-github.de.svg" alt="Was install schreibt, was du bearbeitest und was du auf GitHub einstellst: install aus einem Release, im Wurzelordner des Repositorys gestartet, schreibt die vier Workflows, den Workflow der Discussions, wo answer_categories in config.toml eine Kategorie nennt, die Firewall-Richtlinie .github/egress-firewall.yaml und einen Eintrag in .gitignore; ergänzt, wo sie fehlen, den Hinweis an Meldende in SUPPORT.md und die Warteschlange von issue-assistant.yml in den Einstellungen von actionlint; und schreibt Vorlagen von project.md, config.toml, labels.toml, findings.toml, zwei Issue-Formularen und ihrer Auswahl, wenn sie fehlen. Mit --setup legt es außerdem die Umgebung issue-assistant auf GitHub an, beschränkt auf den Standard-Branch, und fragt nach dem Secret der Engine. Dann beschreibst du das Projekt in project.md, passt die Vorlagen an, schaltest das automatische Schließen von Issues durch gemergte Pull Requests ab und schaltest ein, was die Links der Auswahl brauchen: Discussions und private Meldungen von Sicherheitslücken. Dann besteht check, und ein Lauf von Hand zeigt die erste Analyse als Probelauf.">
</picture>

<!-- --8<-- [start:quick-start] -->

1. **Installiere das neueste Release** im Wurzelordner deines Repositorys, mit Python 3.12 oder neuer, PyYAML (`pip install pyyaml`) oder [`yq`](https://github.com/mikefarah/yq) zum Lesen von YAML, git und der [GitHub CLI](https://cli.github.com):

    ```sh
    tag="$(gh release view --repo Dennis-Otto/issue-assistant --json tagName --jq .tagName)"
    dir="$(mktemp -d)"
    git clone --quiet --depth 1 --branch "$tag" https://github.com/Dennis-Otto/issue-assistant "$dir" &&
      PYTHONPATH="$dir" python3 -P -m issue_assistant install --setup
    ```

    `install` pinnt die Workflows auf Commit und Tag des Checkouts und schreibt die Einstellungen und Vorlagen, die dem Repository fehlen. Jeder Schritt prüft erst, ein zweiter Lauf ändert nur die Workflows.

    `--setup` legt die Umgebung `issue-assistant` an, die nur der Standard-Branch nutzen darf, und fragt nach dem Secret der Engine. Für Claude ist das `CLAUDE_CODE_OAUTH_TOKEN`, das Token eines Abos aus `claude setup-token`; ein API-Schlüssel kommt stattdessen in `ANTHROPIC_API_KEY` derselben Umgebung. Danach bietet es an einzuschalten, worauf die Einrichtung verlinkt, Discussions und private Meldungen von Schwachstellen, und ändert ohne dein *y* nichts daran.

    **Für eine andere KI** hänge `--engine gemini`, `--engine codex` oder `--engine copilot` an. Die Einstellungen, die Hosts der Firewall-Richtlinie, das Secret und der Hinweis an Meldende sind dann von Anfang an die dieser Engine; [Die Engine wechseln](engines.md#change-the-engine) zeigt es für später.

2. **Beschreibe das Projekt** in `.github/issue-assistant/project.md`, das die KI vor jeder Aufgabe liest: was es tut, wo Code, Dokumentation, Fehlerbehebung und Changelog liegen und welche Versionen und Logs ein Fehlerbericht braucht. Sag dort auch, wie Meldende angesprochen werden, wenn anders als in den [Katalogen der Sprachen](features/languages.md), etwa mit *Sie*.

    Passe dann die Vorlagen an das Projekt, seine Labels und seine Issue-Formulare an, bis die Prüfung besteht:

    ```sh
    PYTHONPATH="$dir" python3 -P -m issue_assistant check
    ```

3. **Lass das Release behobene Issues schließen:** Entferne unter *Settings → General → Issues* den Haken bei **Auto-close issues with merged linked pull requests**, der keine API hat. Ein Repository ohne Releases setzt `close_with_release = false` in `config.toml`, eines, dessen Release den [Sweep selbst startet](features/fix-to-release.md#how-a-release-starts-the-sweep), `sweep_after_release_workflow = false`.

    **Schalte ein, worauf die Auswahl verlinkt,** falls du es in Schritt 1 nicht bestätigt hast und wenn `install` `.github/ISSUE_TEMPLATE/config.yml` geschrieben hat, da beide Links sonst ins Leere führen: *Settings → General → Features → Discussions* und *Settings → Advanced Security → Private vulnerability reporting*. Private Meldungen gibt es nur für öffentliche Repositorys, ein privates streicht ihn.

    **[Schalte Updates ein](getting-started.md#turn-on-updates)** durch Dependabot oder Renovate, falls noch keins von beiden das Repository betreut.

4. **Probiere es aus:** Committe die Einrichtung, pushe sie auf den Standard-Branch und gib unter *Actions → Issue assistant → Run workflow* die Nummer eines Issues ein. Ein Lauf von Hand startet als Probelauf, der nichts schreibt; die Zusammenfassung des Jobs *Check and post the analysis* (`apply`) zeigt die Labels und den Kommentar, die er posten würde:

    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Dennis-Otto/issue-assistant/main/docs/images/dry-run-dark.webp">
      <img src="https://raw.githubusercontent.com/Dennis-Otto/issue-assistant/main/docs/images/dry-run-light.webp" alt="Ein Lauf des Workflows Issue assistant von Hand in einem Demo-Projekt: die Zusammenfassung des Jobs event und die Zusammenfassung des Jobs apply mit den Labels, die er setzen würde, und dem Kommentar, den er posten würde, als Probelauf">
    </picture>

<!-- --8<-- [end:quick-start] -->

Unter Windows führst du die Befehle in Git Bash aus; Pythons Starter `py` tritt an die Stelle von `python3`, das dort meist den Microsoft Store öffnet.

<a id="what-install-writes"></a>

### Was install schreibt

<details markdown="1">
<summary>Jede Datei, wann `install` sie schreibt und was du mit ihr tust</summary>

| Datei | Wann | Was du tust |
| --- | --- | --- |
| `.github/workflows/issue-assistant.yml`, `issue-lifecycle.yml`, `labels.yml`, `findings.yml` | immer, mit dem Pin des Releases | nichts: die Prüfung hält sie gleich den Vorlagen, mit deinem Standard-Branch; `findings.yml` nimmt nur dessen Scans mit [`[findings] pull_requests = false`](configuration.md#findings), wenn ein anderer Workflow die Befunde von Pull Requests verwirft |
| `.github/workflows/discussion-assistant.yml` | mit dem Pin des Releases, wenn `[discussions] answer_categories` in `config.toml` eine Kategorie nennt, wie die Vorlage, oder wenn er schon da ist | nichts: die Prüfung stellt sicher, dass er seiner Vorlage gleicht, und verlangt ihn, solange eine Kategorie genannt ist |
| `.github/egress-firewall.yaml` | wenn sie fehlt | die Hosts ergänzen, die die Engine über die der Vorlage hinaus braucht, falls es welche gibt |
| `.github/issue-assistant/project.md` | wenn sie fehlt | das Projekt beschreiben, wie Schritt 2 sagt |
| `.github/labels.toml` | wenn sie fehlt | die Labels festlegen: die sieben des Lebenszyklus sind Pflicht; Arten, Bereiche, Themen und, falls ergänzt, Prioritäten sind das, woraus die KI wählt |
| `.github/issue-assistant/config.toml` | wenn sie fehlt | die Engine wählen, die Hosts, zu denen Links führen dürfen, das Feld der Issue-Formulare, das einen Bereich wählt, die Kategorien der Discussions, die eine erste Antwort bekommen, und die Dateien, die Meldenden sagen, welche KI ihr Issue liest |
| `.github/findings.toml` | wenn sie fehlt | Befunde des Code-Scannings akzeptieren, die sich nicht beheben lassen oder nicht behoben werden sollen, jeden mit seinem Grund |
| `.github/ISSUE_TEMPLATE/bug_report.yml`, `feature_request.yml` | zusammen mit der Vorlage `labels.toml`, wenn das Repository keine Issue-Formulare oder -Vorlagen hat | die Antworten des Felds *Area* anpassen, deren `form_options` in `labels.toml` ein Bereichslabel wählen; ihr Kästchen *Automated analysis* lässt Meldende [Nein zur KI sagen](features/opt-out.md) |
| `.github/ISSUE_TEMPLATE/config.yml` | mit diesen Formularen, wenn sie fehlt | einschalten, was ihre Links in den Einstellungen des Repositorys brauchen: Discussions, für die erste Kategorie von `[discussions] answer_categories`, und private Meldungen von Sicherheitslücken, die GitHub nur für öffentliche Repositorys anbietet; einen unerwünschten oder unmöglichen Link entfernen |
| `SUPPORT.md` oder die Dateien von `[transparency]` | wenn sie die Engine nicht nennen; in einem vorhandenen Hinweis die Tage von `[lifecycle]` in jeder Zeile, die noch wie die der Vorlage lautet | der Abschnitt *What happens with your issue*, den die Fußzeile jeder Analyse und Nachfrage verlinkt, sagt Meldenden, welche KI ihr Issue liest, auf Deutsch für eine Datei wie `SUPPORT.de.md` |
| `.github/actionlint.yaml` | wenn sie existiert | nichts: sie ignoriert die `queue` von `issue-assistant.yml`, die actionlint 1.7.12 noch nicht kennt |
| `.gitignore` | wenn der Eintrag fehlt | nichts: `/.issue-assistant/` hält den Kontext der KI aus Commits heraus |

</details>

Die Auswahl zeigt GitHub unter *New issue*. Sie schaltet leere Issues ab, damit jedes Issue mit einem Formular beginnt, und ihre Links bringen den Rest an seinen Ort: die erste Kategorie von `answer_categories`, sofern genannt, private Meldungen von Sicherheitslücken und die erste Datei von `[transparency]`. Besitzer und Namen in den Links nimmt `install` aus `GH_REPO`, `GITHUB_REPOSITORY` oder dem Remote `origin`; ohne sie schreibt es `OWNER/NAME`, und die Prüfung bittet dich, das zu ersetzen, was ein neuer Lauf von `install` tut, sobald das Remote das Repository nennt.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/where-the-chooser-of-new-issues-leads.de.dark.svg">
  <img src="images/diagrams/where-the-chooser-of-new-issues-leads.de.svg" alt="Wohin die Auswahl neuer Issues führt: Unter New issue zeigt GitHub die Auswahl, die install für ein Repository ohne Formulare schreibt, mit abgeschalteten leeren Issues. Ein Fehlerbericht und ein Funktionswunsch öffnen je ein Formular, dessen Antworten die Labels vor der ersten Analyse wählen. Eine Frage geht in die Discussions, eine Sicherheitslücke in eine private Meldung, und der Link zum Support sagt, was mit einem Issue geschieht">
</picture>

GitHub ignoriert die Groß- und Kleinschreibung von Labels, also benennt der Workflow Labels ein Label in anderer Schreibung um, etwa `Bug` für `bug`, statt ein zweites anzulegen. Eine YAML-Datei, die `install` nicht ändern kann, ohne den Rest zu ändern, etwa eine Liste in geschweiften Klammern, lässt es, wie sie ist, und nennt, was zu ergänzen ist.

<a id="keep-it-checked"></a>

### Dauerhaft prüfen

Nimm die Prüfung in die CI des Repositorys auf, damit eine Änderung an Labels, Formularen oder Einstellungen den Assistenten nicht unbemerkt lahmlegen kann:

```yaml
- uses: actions/checkout@<commit-hash> # vX
  with:
    persist-credentials: false
- name: Check the issue assistant's set-up
  uses: Dennis-Otto/issue-assistant@<commit-hash> # vX.Y.Z
  # Optional: check the runner that the variable names for the AI, too.
  env:
    ISSUE_ASSISTANT_AI_RUNNER: ${{ vars.ISSUE_ASSISTANT_AI_RUNNER }}
  with:
    command: check
```

Der [Eintrag im GitHub Marketplace](https://github.com/marketplace/actions/read-only-issue-assistant) bietet unter *Use latest version* einen nackten Schritt der Action an, mit jeder Eingabe und einem leeren `command`; für sich allein gib ihm `command: check`, wie oben. Die vier Workflows des Assistenten kommen von `install` in Schritt 1 von [Ein Repository einrichten](#set-up-a-repository) und rufen die anderen Befehle selbst auf.

Die Prüfung läuft unter Linux, macOS oder Windows, mit Python 3.12 oder neuer, und liest YAML mit PyYAML oder `yq`. Als Job ist die Action auf `ubuntu-24.04`, `ubuntu-26.04` und `ubuntu-24.04-arm` getestet; ein älteres Python bricht mit einem Fehler ab, der Version und Abhilfe nennt. Weicht ein Workflow von seiner Vorlage ab, nennt sie die Befehle, die die Vorlagen ihres Releases neu schreiben.

<a id="without---setup"></a>

### Ohne `--setup`

`install` allein schreibt nur Dateien. Lege Umgebung und Secret unter *Settings → Environments* an oder mit der GitHub CLI; `BRANCH` ist der Standard-Branch:

```sh
gh api -X PUT repos/OWNER/REPO/environments/issue-assistant -F "deployment_branch_policy[protected_branches]=false" -F "deployment_branch_policy[custom_branch_policies]=true"
gh api -X POST repos/OWNER/REPO/environments/issue-assistant/deployment-branch-policies -f name=BRANCH -f type=branch
gh secret set CLAUDE_CODE_OAUTH_TOKEN --env issue-assistant --repo OWNER/REPO
```

`install` läuft aus dem git-Checkout eines Releases und pinnt Commit und Tag. Ein Checkout eines anderen Commits braucht `--ref` mit diesem Commit und eine `--version`, die keinen anderen nennt; ein Ordner ohne git, etwa ein entpacktes Paket eines Releases, braucht beides.

Ohne das Secret laufen Labels, Erinnerungen, Schließen und Wiederöffnen weiter. Die Repository-Variable `ISSUE_ASSISTANT_AI` auf `off` schaltet die KI ab.

<a id="turn-on-updates"></a>

### Updates einschalten

Updates kommen als Pull Requests von Dependabot oder Renovate, die den Commit-Hash des Issue-Assistenten in den Workflows verschieben, und das ist das ganze Update: Die Jobs sind die des Releases, auf das die Workflows gepinnt sind. Nur ein Release, das eine Vorlage ändert, braucht die Befehle aus Schritt 1 noch einmal, und seine Release Notes sagen das.

Dependabot verschiebt sie erst, wenn `.github/dependabot.yml` das Ökosystem `github-actions` nennt:

```yaml
version: 2
updates:
  - package-ecosystem: "github-actions"
    directory: "/"
    schedule:
      interval: "weekly"
    cooldown:
      default-days: 7
```

Der Cooldown wartet eine Woche auf neue Releases, wie zizmor verlangt; Sicherheitsupdates kommen sofort. Renovate verschiebt sie mit seinen Standards, sobald eine Konfiguration wie `renovate.json` oder der Schlüssel `renovate` in `package.json` da ist. Ohne beides bleibt das Repository beim Release seiner Einrichtung, ohne Fix, die [Sicherheitsrichtlinie](https://github.com/Dennis-Otto/issue-assistant/blob/main/SECURITY.md) unterstützt aber nur das neueste. Darum nennt `install` den Schritt, und `check` warnt nur: Renovate kann auch anderswo laufen, etwa per Preset der Organisation.

<a id="check-that-it-works"></a>

## Prüfen, dass er läuft

1. **Die Prüfung besteht** auf deinem Rechner und in der CI, wie oben unter *Dauerhaft prüfen*. Sie nennt jedes Problem der Labels, Issue-Formulare, Workflows, Firewall-Richtlinie und Einstellungen, jeden unbekannten Schlüssel und eine `project.md` mit der ersten Zeile der Vorlage oder unter 80 Zeichen. Die [Fehlerbehebung](troubleshooting.md) hat die Abhilfe für jedes.
2. **GitHub ist bereit**: `check --github` [nennt, was dort fehlt](#see-what-is-missing-on-github), sobald die Einrichtung gepusht ist.
3. **Die Labels existieren**, sobald die Einrichtung im Standard-Branch gemergt ist: Der Workflow Labels legt die aus `.github/labels.toml` an, und *Issues → Labels* listet sie.
4. **Ein Probelauf zeigt den Kommentar**: Die Zusammenfassung des Jobs *Check and post the analysis* (`apply`) zeigt die Labels und den Kommentar, die er posten würde, und schreibt nichts.
5. **Ein neues Issue bekommt seine Analyse** innerhalb weniger Minuten. Öffne es mit einem Konto, das kein Maintainer ist: Issues des Besitzers, von Mitgliedern und Collaborators bekommen die Labels ihres Formulars, aber keine Analyse.

Kommt kein Kommentar, hat die [Fehlerbehebung](troubleshooting.md) die üblichen Ursachen, jede mit Abhilfe. [Was Meldende sehen](comments.md) zeigt jeden Kommentar, den der Assistent postet.

<a id="see-what-is-missing-on-github"></a>

### Sehen, was auf GitHub fehlt

`check` liest die Dateien des Checkouts. Was die KI am Start hindert, liegt genauso oft auf GitHub. Frag also auch dort nach, mit deiner Anmeldung der GitHub CLI, gleich nach der Einrichtung oder wann immer kein Kommentar kommt:

```sh
PYTHONPATH="$dir" python3 -P -m issue_assistant check --github
```

```text
- fix: The secret of Claude is missing, so the AI doesn't start: gh secret set CLAUDE_CODE_OAUTH_TOKEN --env issue-assistant --repo OWNER/REPO, or ANTHROPIC_API_KEY instead
- ready: The policy of GitHub Actions lets the workflows run.
- ready: The environment issue-assistant is for the branch main alone.
```

Es liest nur, nie den Wert eines Secrets, und nennt zu jeder Lücke den Befehl oder die Seite, die sie schließt: abgeschaltete Issues oder Discussions, eine Richtlinie von GitHub Actions, die die Workflows ablehnt, einen Workflow, der noch nicht im Standard-Branch liegt, den GitHub abgeschaltet hat oder dessen letzter Lauf fehlschlug, die Umgebung mit ihrem Branch, ihren Reviewern und dem Secret der Engine, die Variablen, die die KI anhalten, fehlende Labels und die private Meldung von Sicherheitslücken, wo die Auswahl sie verlinkt. Es endet mit 1, wenn etwas den Assistenten von seiner Arbeit abhält. Für Secrets, Variablen und Richtlinie brauchst du die Rolle `admin`; was deine Anmeldung nicht lesen darf, nennt es als nicht geprüft.

<a id="start-with-a-backlog"></a>

## Mit einem Rückstand beginnen

Schon offene Issues bekommen ihre erste Analyse durch die Aufgabe [backlog](features/runs-by-hand.md#the-backlog).

<details markdown="1">
<summary>Drei Schritte, für Maintainer</summary>

1. **Sieh nach, was er tun würde.** Wähle unter *Actions → Issue assistant → Run workflow* die Aufgabe `backlog` und gib `0` als Issue ein, oder führe `gh workflow run issue-assistant.yml -f mode=backlog -f issue=0` aus. Als Probelauf wählt er die ältesten offenen Issues ohne erste Analyse, bis zu `backlog_per_run` aus `config.toml`, standardmäßig 20; er lässt für jedes die KI laufen, setze den Wert für einen ersten Blick also niedrig. Die Zusammenfassung des Jobs *Check and post the analysis* (`apply`) jedes Issues zeigt seine Labels, ein mögliches Duplikat und die fehlenden Angaben als Tabelle.
2. **Setze die Labels.** Starte ihn noch einmal ab derselben Nummer, mit *dry_run* aus. Er setzt die Labels jeder Analyse und postet keinen Kommentar auf die alten Issues, es sei denn, du setzt den Haken bei *comment*.
3. **Mach weiter.** Die Zusammenfassung des Jobs `assistant` nennt das letzte Issue, das er gewählt hat: Gib diese Nummer als Issue des nächsten Laufs ein, bis er sagt, dass der Rückstand erledigt ist.

Jedes Issue kostet eine erste Analyse, die auf kein Tageslimit zählt.

</details>

<a id="show-that-you-use-it"></a>

## Zeig, dass du ihn nutzt

Die Fußzeile jedes Kommentars der KI verlinkt den Issue-Assistenten bereits, es sei denn, `[transparency] credit = false` in `.github/issue-assistant/config.toml` lässt das weg. Ein Badge in deiner README zeigt es vor dem ersten Issue und hilft anderen, das Werkzeug zu finden:

```markdown
[![issues: triaged by issue assistant](https://img.shields.io/badge/issues-triaged%20by%20issue%20assistant-blue)](https://dennis-otto.github.io/issue-assistant/)
```

<a id="remove-the-assistant"></a>

## Den Assistenten entfernen

<details markdown="1">
<summary>Fünf Schritte, für Maintainer</summary>

`ISSUE_ASSISTANT_AI` auf `off` zu setzen, schaltet nur die KI ab, wie [die FAQ](faq.md#how-do-i-turn-it-off) sagt. Um den Assistenten aus einem Repository zu entfernen, mach rückgängig, was die Einrichtung getan hat, in dieser Reihenfolge:

1. **Lösche die Workflows und die Dateien, die `install` geschrieben hat,** in einem Pull Request: die fünf Workflows in `.github/workflows/`, `issue-assistant.yml`, `issue-lifecycle.yml`, `labels.yml`, `findings.yml` und `discussion-assistant.yml`, der ebenfalls mit der Engine Discussions beantwortet; die Einstellungen in `.github/issue-assistant/`, `.github/labels.toml`, `.github/findings.toml` und die Firewall-Richtlinie `.github/egress-firewall.yaml`; und den Schritt der Prüfung, den [Dauerhaft prüfen](#keep-it-checked) der CI hinzugefügt hat und der ohne sie scheitern würde. `discussion-assistant.yml`, `.github/findings.toml` und die Firewall-Richtlinie gibt es nur, wo die Einrichtung sie geschrieben hat, deshalb überspringt der Befehl, was fehlt. Sobald er gemergt ist, läuft nichts mehr vom Assistenten.

    ```sh
    git rm -r --ignore-unmatch .github/workflows/issue-assistant.yml .github/workflows/issue-lifecycle.yml \
      .github/workflows/labels.yml .github/workflows/findings.yml \
      .github/workflows/discussion-assistant.yml .github/issue-assistant \
      .github/labels.toml .github/findings.toml .github/egress-firewall.yaml
    ```

2. **Lösche die Umgebung `issue-assistant`,** mit dem Secret der Engine darin, und die Repository-Variablen `ISSUE_ASSISTANT_AI` und `ISSUE_ASSISTANT_AI_RUNNER`, wo du sie gesetzt hast, unter *Settings → Environments* und *Settings → Secrets and variables → Actions* oder mit der GitHub CLI:

    ```sh
    gh api -X DELETE repos/OWNER/REPO/environments/issue-assistant
    gh variable delete ISSUE_ASSISTANT_AI
    gh variable delete ISSUE_ASSISTANT_AI_RUNNER
    ```

3. **Kümmere dich um die Issues, die der Assistent betreut hat.** Schließe das Issue des [Digests](features/digest.md#the-digest-as-an-issue), wenn der Sweep eines geführt hat. Nichts erinnert mehr die Meldenden der offenen Issues mit dem Label `needs-info`, und nichts schließt mehr die mit `fixed-in-next-release` mit dem Release: `gh issue list --label needs-info` und `gh issue list --label fixed-in-next-release` listen sie, damit du sie beantwortest, schließt oder neu labelst. Die Labels selbst bleiben, weil der Labels-Workflow nie eines löscht; lösche die, die du nicht mehr willst, unter *Issues → Labels*.
4. **Lass gemergte Pull Requests ihre Issues wieder schließen:** Setze unter *Settings → General → Issues* wieder den Haken bei **Auto-close issues with merged linked pull requests**, den Schritt 3 von [der Einrichtung](#set-up-a-repository) entfernt hat.
5. **Hör auf, Meldenden von der KI zu erzählen:** Entferne den Abschnitt *What happens with your issue* aus `SUPPORT.md` oder aus den Dateien von `[transparency]` und das Feld *Automated analysis* aus den Issue-Formularen, das nichts mehr liest. Der Eintrag `/.issue-assistant/` in `.gitignore` kann auch weg. Das sind Dateien, sie können also in den Pull Request von Schritt 1.

</details>
