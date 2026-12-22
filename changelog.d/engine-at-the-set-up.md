### Features

- **The AI of your choice from the first command:** `install --setup --engine gemini`, `codex` or `copilot` sets a new repository up for that AI: its settings, the hosts of its firewall policy, its secret and the notice to reporters. Before, a set-up began with Claude, and another AI took changes in four places. Gemini starts for free.

### Bug fixes

- **The notice to reporters follows a change of the AI:** when `[engine] name` changed and `install` ran again, `SUPPORT.md` got a second notice below the first, which still named the AI of before. `install` now writes the new name into the notice, and tells you when a notice in your own words needs it.
- **Files with Windows line endings stay as they are:** `install` changed the end of every line of a `.gitignore` or a `SUPPORT.md` that it added to, so the diff showed the whole file.

### Changes

- **The README and the home page say first what counts:** what the assistant never does, what it costs and how to start, each in a few lines, in English and in German. The comparison with other tools was checked again.
