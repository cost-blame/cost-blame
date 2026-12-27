# cost-blame

A git subcommand that shows what each line of code costs to run, as a heatmap
across commits. Installed as one Python file (`git-cost-blame`), standard library only.

- Edit `src/`, never `git-cost-blame`, then `python3 tools/build.py`. `CONTRIBUTING.md` says what is where.
- Test: `python3 -m unittest -v`. Demo: `./demo.sh`.
- After changing how anything is measured: `python3 accuracy/check.py` (the lines) and
  `python3 accuracy/totals.py` (the totals), on a quiet computer.
- Keep the code explicit: descriptive names, intermediate variables, plain if/else.
- A test checks that every file has the same version. People only get a plugin update when it changes.
  To release: `RELEASING.md`.
- The repo itself is the plugin: for Claude and Copilot (`.claude-plugin`), Codex (`.codex-plugin`) and
  Gemini (`gemini-extension.json`). Codex counts paths from the plugin's folder and does not fill in
  variables. There is no `plugin.json` in the main folder on purpose: Codex would use it instead, and
  that format cannot say that a measurement may take longer than a minute.
- The names in the `--json` output are a promise to other people's scripts. Add to them, do not rename.
- The README is for starting. Details go in `docs/guide.md`.
- After adding or changing a feature, bring the prompts for agents up to date: the README, the website
  (`docs/index.html`), `docs/for-agents.md`, `docs/llms.txt`, the skill, and the tool descriptions in `src/mcp.py`.
- Prices sit in `src/prices.py` between two marker lines. Do not edit them there: run `python3
  prices/update.py` before a release, and look at what it says has changed.
- Never ask users to install or configure something that cost-blame can do itself.
- memray's version and fingerprints: `python3 tools/update_memray.py`, then test on 3.11 and later.
- `git cost-blame mcp` may only write protocol messages to standard output.
- Never show a cost the tool did not measure. Label estimates as estimates.
- Never write into the user's working tree except the HTML they asked for.
  Measurements belong in the git directory, under `cost-blame/`.
- After changing the page, check it at 390 px and about 1000 px wide.
- The website is `docs/index.html`. After changing the heatmap page, copy `sample-heatmap.html` to
  `docs/heatmap.html`.
- `HANDOFF.md` is a private working note. Do not commit it.
