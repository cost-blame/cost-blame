# git burn

A git subcommand that shows what each line of code costs to run, as a heatmap
across commits. One Python file (`git-burn`), standard library only.

- Test: `python3 -m unittest -v`. Demo: `./demo.sh`.
- After changing how anything is measured: `python3 accuracy/check.py`, on a quiet computer.
- Keep the code explicit: descriptive names, intermediate variables, plain if/else.
- Change the version in `git-burn`, `pyproject.toml`, both `plugin.json` files and `CHANGELOG.md`
  together. People only get a plugin update when its version changes.
- The repo itself is the plugin, for Claude (`.claude-plugin`) and Codex (`.codex-plugin`). Codex
  counts paths from the plugin's folder and does not fill in variables.
- Prices sit in `git-burn` between two marker lines. Do not edit them there: run `python3
  prices/update.py` before a release, and look at what it says has changed.
- Never ask users to install or configure something that git burn can do itself.
- memray's version and fingerprints: `python3 tools/update_memray.py`, then test on 3.11 and later.
- `git burn mcp` may only write protocol messages to standard output.
- Never show a cost the tool did not measure. Label estimates as estimates.
- Never write into the user's working tree except the HTML they asked for.
  Measurements belong in the git directory, under `burn/`.
- After changing the page, check it at 390 px and about 1000 px wide.
- The website is `docs/index.html`. After changing the heatmap page, copy `sample-heatmap.html` to
  `docs/heatmap.html`.
- `HANDOFF.md` is a private working note. Do not commit it.
