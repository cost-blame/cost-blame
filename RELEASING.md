# Releasing

## Once, before the first release

1. Make the repo public. Installing, the plugins and the Action all need that.
2. On GitHub, under **Settings**:
   - Pages: deploy from the branch `main`, folder `/docs`.
   - General: upload `docs/social.png` as the social preview.
   - Security: turn on private vulnerability reporting. `SECURITY.md` sends people there.
   - Environments: make one called `pypi`, and require your approval.
   - Releases: turn on immutable releases, so that nobody can replace a published file.
3. On [PyPI](https://pypi.org/manage/account/publishing/), add a pending publisher: project `cost-blame`,
   owner `cost-blame`, repo `cost-blame`, workflow `release.yml`, environment `pypi`. No password is stored anywhere.

## Every time

1. `python3 prices/update.py`, and look at what it says has changed.
2. `python3 accuracy/check.py`, on a quiet computer.
3. Change the version everywhere (a test checks this), and date it in `CHANGELOG.md`.
4. When the tests are green: `git tag v0.1.1 && git push origin v0.1.1`

The workflow tests again, makes the GitHub release that the installer downloads, publishes to PyPI, and
lists the MCP server in the official registry.

## After the first release

- README: `uv tool install cost-blame` and `pipx install cost-blame` now work. Use a version for the
  Action (`@v0.1.1`), and offer `uvx cost-blame mcp`.
- Add the topic `gemini-cli-extension`, which lists it in Gemini's gallery.
- Submit the plugin to the directories of [Claude](https://code.claude.com/docs/en/plugins),
  [OpenAI](https://developers.openai.com/plugins/deploy/submission) and [Cursor](https://cursor.com/marketplace).
- Homebrew only accepts tools that are already known: its own guide asks for 225 stars if the maker submits it.
