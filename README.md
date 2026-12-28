<!-- mcp-name: io.github.cost-blame/cost-blame -->
<p align="center">
  <img src="docs/banner.svg" alt="cost-blame: git blame, but for what each line costs to run" width="720">
</p>

<p align="center">
  <a href="https://github.com/cost-blame/cost-blame/actions/workflows/test.yml"><img src="https://github.com/cost-blame/cost-blame/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/works_with-Python_·_TypeScript_·_JavaScript_·_Go_·_Rust_·_Swift_·_Kotlin_·_Java-21918c" alt="Works with Python, TypeScript, JavaScript, Go, Rust, Swift, Kotlin and Java">
  <img src="https://img.shields.io/badge/dependencies-0-35b779" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-443983" alt="MIT license"></a>
</p>

**Which commit made this slow, and which line?** cost-blame runs your program at each of its last
commits, measures every line, and shows you.

<p align="center"><img src="docs/full-file.png" alt="Heatmap of one file across four commits, in dollars" width="820"></p>

★ marks the most expensive line in each commit.

## Install

Pick **one** of the two ways. Every block holds only what you copy.

### Way 1: let your coding agent do it

**1.** Copy this into Claude, Codex, Cursor or any other agent:

```text
Set up cost-blame, which measures what each line of code costs to run (https://github.com/cost-blame/cost-blame):

curl -fsSL https://cost-blame.github.io/install.sh | sh
~/.local/bin/git-cost-blame setup --yes

Ask me whether I want memory measured too (Python only), and which machine my code runs on, and save my answer with: ~/.local/bin/git-cost-blame machine NAME

Then use ~/.local/bin/git-cost-blame to find the most expensive line in this project. Pick a command that is safe to run a few times, and tell me which one. Show me the heatmap, what you find and how you would fix it, before you change anything. How to use it: https://cost-blame.github.io/cost-blame/for-agents.md
```

**2.** Answer when it asks which machine your code runs on.

### Way 2: do it yourself

You need macOS or Linux, git, and Python 3.9 or later (also if your project is in another language).

**1.** Install:

```sh
curl -fsSL https://cost-blame.github.io/install.sh | sh
```

**2.** Open a new terminal, and go to your project's folder.

**3.** See which lines cost the most. Put your own file in place of `app.py`:

```sh
git cost-blame app.py
```

**4.** See which of the last 5 commits made it slow:

```sh
git cost-blame --commits 5 app.py
```

**5.** After you edit the file, check that it really got cheaper:

```sh
git cost-blame compare app.py
```

The first time, cost-blame asks which machine your code runs on. Every result then shows what it costs
there. Change it with `git cost-blame machine`, or choose `none` to see CPU time only.

Rather use a Python installer in step 1? `uv tool install cost-blame` or `pipx install cost-blame`.

```console
$ git cost-blame shop.py
cost-blame: 383 ms of CPU time
  289 ms  76%  469dac4 Chloe  shop.py:20  body = json.dumps(order, indent=2)
   56 ms  15%  469dac4 Chloe  shop.py:21  signatures.append(hashlib.sha256(body.encode()).hexdigest())
   20 ms   5%  56bfb46 Ana    shop.py:6   return [{"id": n, "user": n % 4000, "total": n % 97} for n in range(150000)]
```

Each run also saves a heatmap page and prints where it is. It lists the most expensive lines of your whole
project, and **Save picture** makes an image of the worst one to share.

**Your tests are a fine place to start:** `git cost-blame pytest` or `git cost-blame npm test`.

`--commits` draws the heatmap in your terminal, and as a web page with every line and dollars.

![The heatmap in the terminal: lines go down, commits go across](docs/terminal.png)

<a id="agents"></a>
## Give it to your coding agent

Your agent measures first, and proves the result. If you used Way 1 above, this is already done.

**1.** Install cost-blame (step 1 of Way 2 above).

**2.** Add it to your agents. This finds Claude, Codex, GitHub Copilot, Gemini, VS Code and Cursor on your computer,
and shows what it will do before it does it:

```sh
git cost-blame setup
```

**3.** Start a new chat in your agent, and ask:

```text
report.py feels slow. Make it cheaper to run without changing what it prints.
```

<p align="center"><img src="docs/plugin.png" alt="A Claude Code session: cost-blame finds the line that takes 81% of the time, Claude fixes it, and cost-blame confirms 83% less CPU time" width="820"></p>

If the runs overlap, it says `NO CLEAR DIFFERENCE`, and if the output changed, it warns. It runs your
program for real, so agents should ask you first.

<details>
<summary><b>Without the terminal tool, or one app at a time</b></summary>

The plugins have everything in them, so these work without installing cost-blame first.

#### Claude (desktop app and terminal)

**1.** Run:

```sh
claude plugin install cost-blame --marketplace cost-blame/cost-blame
```

#### Codex (desktop app and terminal)

**1.** Run:

```sh
codex plugin marketplace add cost-blame/cost-blame
```

**2.** Run:

```sh
codex plugin add cost-blame@cost-blame
```

#### GitHub Copilot

**1.** Run:

```sh
copilot plugin marketplace add cost-blame/cost-blame
```

**2.** Run:

```sh
copilot plugin install cost-blame@cost-blame
```

#### Gemini

**1.** Run:

```sh
gemini extensions install https://github.com/cost-blame/cost-blame
```

#### Any other app with MCP, such as the Chat tab of Claude Desktop

**1.** Install cost-blame (step 1 of Way 2 above).

**2.** Add this to the app's MCP settings:

```json
{ "mcpServers": { "cost-blame": { "command": "git-cost-blame", "args": ["mcp"] } } }
```

If you have [uv](https://docs.astral.sh/uv/), you can skip step 1: use `"command": "uvx", "args": ["cost-blame", "mcp"]`.

**3.** Only if the app cannot find it: run this, and put what it prints in place of `git-cost-blame` above.

```sh
which git-cost-blame
```

**Any agent that can use a terminal** can run `git cost-blame` itself, with `--json` if it likes. To make it a habit,
add this to your project's `AGENTS.md`:

```md
Before you make code faster, measure it with `git cost-blame <program>`. Afterwards, and before you say it is
faster, check with `git cost-blame compare --yes <program>`.
```
</details>

## Check every pull request

This tells you when a change makes your program more expensive, and marks the line. It compares both versions
on the same machine, taking turns, and says nothing if it could be noise.

```yaml
# .github/workflows/cost.yml
on: pull_request
permissions: { contents: read, pull-requests: write }   # write: to comment the result
jobs:
  cost:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: cost-blame/cost-blame@v0.4.1
        with:
          run: python bench.py   # what to measure
          # runs-a-month: 5000000   # with machine: what the change costs a month
          # fail: true           # block the pull request, instead of only warning
```

## Use the command you already use

| | |
|---|---|
| **Python** | `git cost-blame --commits app.py` |
| **TypeScript, JavaScript** | `git cost-blame --commits app.ts` or `node --your-flags app.js` |
| **Go** | `git cost-blame --commits go run ./cmd/shop` |
| **Tests** | `git cost-blame pytest` or `git cost-blame npm test` |
| **Go benchmarks** | `git cost-blame --commits go test -bench=. -benchtime=1000x ./shop` |
| **Rust** | `git cost-blame --commits cargo run --bin shop` |
| **Swift** | `git cost-blame --commits swift run` or `app.swift` |
| **Kotlin, Java** | `git cost-blame app.kt`, `java Main.java` or `java -jar app.jar` |
| **A profile from production** | `git cost-blame read cpu.pprof` |

![The same heatmap for TypeScript, Go and Rust](docs/languages.png)

`git cost-blame` and `git cost-blame compare` take the same commands. Python programs use your project's own
`.venv`.

Time spent inside a library counts toward **your line that called it**. Time spent waiting on a network,
a database or a sleep is listed too, apart from CPU time (not yet for JavaScript).

## Good to know

- **Measured, not guessed.** Worst miss: 1 to 7 points, by language, in a program's main thread. [Accuracy](docs/guide.md#how-accurate-is-it).
- **It really runs your program**, more than once. Use it on code you trust, and not on anything that sends,
  deletes or charges. Old commits run in a temporary copy, so your files are not touched.
- **Nothing leaves your computer.** No account, no telemetry. [What goes online, and when](docs/guide.md#is-it-safe).
- **CPU, memory or dollars.** `--mem` shows memory (Python). Dollars are for the machine you chose, from official
  prices for about 1,300 machines. [How that is worked out](docs/guide.md#what-does-a-line-cost-in-dollars).
- **Servers:** stop with Ctrl-C, or give it the requests: `git cost-blame --while "curl -s localhost:8000" uvicorn app:app`.
  For Python, the report also says which of your functions, such as which route, the work was for.
- **Not yet:** Windows, GPUs, and apps in Docker. [All limits](docs/guide.md#what-does-it-not-do-yet).

The [guide](docs/guide.md) has every option, how it works, and how to update or remove it.

## Contributing

Want another language? One function is enough. See [CONTRIBUTING.md](CONTRIBUTING.md). If it ever blames the
wrong line, [please tell us](https://github.com/cost-blame/cost-blame/issues/new/choose): please.

If cost-blame found you a slow line, a [star](https://github.com/cost-blame/cost-blame) helps others find it.

[MIT](LICENSE)
