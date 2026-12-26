<!-- mcp-name: io.github.hemenduroy/git-burn -->
<p align="center">
  <img src="docs/banner.svg" alt="git burn: git blame, but for what each line costs to run" width="720">
</p>

<p align="center">
  <a href="https://github.com/hemenduroy/git-burn/actions/workflows/test.yml"><img src="https://github.com/hemenduroy/git-burn/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/works_with-Python_·_TypeScript_·_JavaScript_·_Go_·_Rust-21918c" alt="Works with Python, TypeScript, JavaScript, Go and Rust">
  <img src="https://img.shields.io/badge/dependencies-0-35b779" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-443983" alt="MIT license"></a>
</p>

**Which commit made this slow, and which line?** git burn runs your program at each of its last
commits, measures every line, and shows you.

![Replay: the cost of each line changes from commit to commit](docs/replay.gif)

Lines of code go down, commits go by, and the ★ marks the most expensive line. CPU runs from blue to
orange, memory from purple to yellow, and dollars from green to red. Above, one
commit added a slow search. Two commits later, a tiny fix removed it.

## Install

**With your coding agent.** Paste this into Claude, Codex, Cursor or any other:

```text
Set up git burn, which measures what each line of code costs to run (https://github.com/hemenduroy/git-burn):

curl -fsSL https://raw.githubusercontent.com/hemenduroy/git-burn/main/install.sh | sh
~/.local/bin/git-burn setup --yes

Ask me which machine my code runs on, and save my answer with: ~/.local/bin/git-burn machine NAME

Then use ~/.local/bin/git-burn to find the most expensive line in this project. Pick a command that is safe to run a few times, and tell me which one. Show me what you find and how you would fix it, before you change anything. How to use it: https://hemenduroy.github.io/git-burn/for-agents.md
```

**Or yourself:**

```sh
curl -fsSL https://raw.githubusercontent.com/hemenduroy/git-burn/main/install.sh | sh
```

One file, on macOS or Linux. It needs git and Python 3.9 or later, also if your project is in another
language. Or use `uv tool install git+https://github.com/hemenduroy/git-burn`, or `pipx install` with the same address.

Then, in any repo:

```sh
git burn app.py                 # which lines cost the most, and who wrote them?
git burn --commits 5 app.py     # which of the last 5 commits made it slow?
git burn compare app.py         # did my edit really help?
```

The first time, git burn asks which machine your code runs on. Every result then shows what it costs
there. Change it with `git burn machine`, or choose `none` to see CPU time only.

```console
$ git burn shop.py
git burn: 383 ms of CPU time
  289 ms  76%  469dac4 Chloe  shop.py:20  body = json.dumps(order, indent=2)
   56 ms  15%  469dac4 Chloe  shop.py:21  signatures.append(hashlib.sha256(body.encode()).hexdigest())
   20 ms   5%  56bfb46 Ana    shop.py:6   return [{"id": n, "user": n % 4000, "total": n % 97} for n in range(150000)]
```

`--commits` draws the heatmap in your terminal, and as a web page with every line, dollars and the replay above.

![The heatmap in the terminal: lines go down, commits go across](docs/terminal.png)

<a id="agents"></a>
## Give it to your coding agent

Agents like to say "this should be faster now". With git burn they measure first, and prove it after.

```sh
git burn setup
```

This finds Claude, Codex, GitHub Copilot, Gemini, VS Code and Cursor on your computer, shows what it will do, and adds
git burn to them. Start a new chat and ask: *"report.py feels slow. Make it cheaper to run without changing
what it prints."*

<p align="center"><img src="docs/plugin.png" alt="A Claude Code session: git burn finds the line that takes 81% of the time, Claude fixes it, and git burn confirms 83% less CPU time" width="820"></p>

If the runs overlap, it says `NO CLEAR DIFFERENCE`, and if the output changed, it warns. It runs your
program for real, so agents should ask you first.

<details>
<summary><b>Without the terminal tool, or one app at a time</b></summary>

The plugins have everything in them, so these work without installing git burn first.

| | |
|---|---|
| **Claude** (desktop app and terminal) | `claude plugin install git-burn --marketplace hemenduroy/git-burn` |
| **Codex** (desktop app and terminal) | `codex plugin marketplace add hemenduroy/git-burn`<br>`codex plugin add git-burn@git-burn` |
| **GitHub Copilot** | `copilot plugin marketplace add hemenduroy/git-burn`<br>`copilot plugin install git-burn@git-burn` |
| **Gemini** | `gemini extensions install https://github.com/hemenduroy/git-burn` |

**Any other app with MCP**, such as the Chat tab of Claude Desktop: install git burn as above, and add this to the
app's MCP settings. If it cannot find `git-burn`, give the full path, which `which git-burn` prints.

```json
{ "mcpServers": { "git-burn": { "command": "git-burn", "args": ["mcp"] } } }
```

**Any agent that can use a terminal** can run `git burn` itself, with `--json` if it likes. To make it a habit,
add this to your project's `AGENTS.md`:

```md
Before you make code faster, measure it with `git burn <program>`. Afterwards, and before you say it is
faster, check with `git burn compare --yes <program>`.
```
</details>

## Check every pull request

This tells you when a change makes your program more expensive, and marks the line. It compares both versions
on the same machine, taking turns, and says nothing if it could be noise.

```yaml
# .github/workflows/cost.yml
on: pull_request
permissions: { contents: read }
jobs:
  cost:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: hemenduroy/git-burn@main
        with:
          run: python bench.py   # what to measure
          # fail: true           # block the pull request, instead of only warning
```

## Use the command you already use

| | |
|---|---|
| **Python** | `git burn --commits app.py` |
| **TypeScript, JavaScript** | `git burn --commits app.ts` or `node --your-flags app.js` |
| **Go** | `git burn --commits go run ./cmd/shop` |
| **Go benchmarks** | `git burn --commits go test -bench=. -benchtime=1000x ./shop` |
| **Rust** | `git burn --commits cargo run --bin shop` |

![The same heatmap for TypeScript, Go and Rust](docs/languages.png)

Look at the Rust one. The needless copy costs 410 ms, and the lone `}` below it costs another
228 ms, because that is where Rust frees it again. A list of slow functions does not show you that.

`git burn` and `git burn compare` take the same commands. Python programs use your project's own
`.venv`.

Nothing to add to your code. Time spent inside a library counts toward **your line that called it**,
because that is the line you can change.

## Good to know

- **It is measured, not guessed.** No AI. We check it against programs that time their own lines: the
  worst miss was 1 to 7 points, depending on the language. [See the numbers](docs/guide.md#how-accurate-is-it).
- **It really runs your program**, more than once. Use it on code you trust, and not on anything that sends,
  deletes or charges. Old commits run in a temporary copy, so your files are not touched.
- **Nothing leaves your computer.** No account, no telemetry. [What goes online, and when](docs/guide.md#is-it-safe).
- **CPU, memory or dollars.** `--mem` shows memory (Python). Dollars are for the machine you chose, from official
  prices for about 1,300 machines. [How that is worked out](docs/guide.md#what-does-a-line-cost-in-dollars).
- **Not yet:** Windows, GPUs, and programs that never end, such as servers. [All limits](docs/guide.md#what-does-it-not-do-yet).

<p align="center"><img src="docs/full-file.png" alt="Heatmap of one file across four commits, in dollars" width="820"></p>

The [guide](docs/guide.md) has every option, how it works, and how to update or remove it.

## Contributing

Want another language? One function is enough. See [CONTRIBUTING.md](CONTRIBUTING.md). If it ever blames the
wrong line, [please tell us](https://github.com/hemenduroy/git-burn/issues/new/choose): that is the bug
we care about most.

If git burn found you a slow line, a [star](https://github.com/hemenduroy/git-burn) helps others find it.

[MIT](LICENSE)
