# Guide to git burn

The [README](../README.md) shows how to start. Everything else is here.

- [Options](#options)
- [Dollars](#what-does-a-line-cost-in-dollars)
- [Is it safe?](#is-it-safe)
- [How accurate is it?](#how-accurate-is-it)
- [How it works](#how-it-works)
- [A commit was skipped](#a-commit-was-skipped-why)
- [What it does not do yet](#what-does-it-not-do-yet)
- [Scripts and other tools](#scripts-and-other-tools)
- [Update or remove it](#update-or-remove-it)

## Options

```sh
git burn --mem app.py                             # memory at the peak (Python)
git burn --machine m7i.large app.py               # dollars; also works with --commits
git burn --commits --file shop/orders.py app.py   # follow one file: only commits that changed it
```

One setting saves typing: `git config --global burn.commits 10`.

Options go before your program. Anything after it is passed on. No good program to run? Write a
small benchmark. While it is not in git yet, `--commits` runs today's copy of it on every commit.

## What does a line cost in dollars?

The first time you run it, and in `git burn setup` and the installer, git burn asks which machine your
code runs on. Your answer is used everywhere: in the terminal, the heatmap, `compare`, JSON and the
tools agents use. It is saved for all your projects, as `burn.machine` in your git settings.

```sh
git burn machine              # see it, and choose again
git burn machine m7i.large    # choose without being asked; `none` shows CPU time only
git config burn.machine aws-lambda   # something else for one project
```

A pull request check has no such settings, so give the Action `machine: m7i.large`.

git burn recognizes the computer it runs on, and you can pick another in the dropdown or with
`--machine`. It knows about 1,300, with official prices:

| | Price used |
|---|---|
| **AWS, Azure, Google Cloud** | The provider's own price list: Linux, paid by the hour, eastern US (Google: Iowa) |
| **Lambda, Fargate, Cloud Run, Cloudflare Workers, Vercel** | The provider's price for CPU time |
| **Macs** | Electricity, from the power use Apple measured |
| **PCs** | Electricity, from the chip's base power according to Intel or AMD |

```sh
git burn --machine m7i.large app.py           # on AWS
git burn --dollars app.py                     # on this computer
git burn machines                             # everything it has a price for
git burn machine aws-lambda                   # always use this one
```

The sum is simple: **CPU time × price of one CPU × number of runs** (a million; the web page lets
you change it). It is an estimate. It treats every machine as if it were as fast as the one that
measured, and leaves out memory, traffic and idle time. Have a discount? On the web page, type in
your own price, or your monthly bill to split that over the lines.

Prices are stored in git burn, with the date they were read, so it does not go online for them.

## Is it safe?

**It really runs your program**: `--commits` once per commit, plus up to 8 times to check the biggest
rise, and `compare` 10 times. Anything it sends, deletes or charges happens each time. Both show you
the command and ask first.

- Each commit runs in a temporary copy that is removed afterwards. Your files, branch and
  uncommitted work are not touched.
- Nothing leaves your computer. No account, no telemetry. It goes online once: the first `--mem` run
  downloads memray (2 to 12 MB) from PyPI into `~/.local/share/git-burn`, and checks that it is the exact
  file git burn was tested with. On an Azure or Google Cloud machine it asks
  that machine for its own size, at an address that only exists inside it.
- Measurements live in `.git/burn`, so they cannot be committed by accident.

Only use `--commits` on repos you trust: it runs their old code, just like `git bisect run`.

## How accurate is it?

Many profilers blame the wrong line. Python, for example, often reports the end of a loop instead
of the slow line inside it, and Node's standard profile can give a library's line number as yours.
git burn works around both.

To check, programs time their own lines, and we compare. The worst miss of any line, in five runs:

| | macOS | Linux |
|---|---|---|
| **Rust** | 1.2 points | 1.4 points |
| **TypeScript, JavaScript** | 1.8 points | 2.0 points |
| **Python** | 4.1 points | 2.0 points |
| **Go** | 6.9 points | 1.9 points |

So a line that really takes 30% of the time shows as 28% to 32% in most of them. Go loses some
samples on macOS. Tight Python loops of very cheap lines are harder: there we have seen misses of
7 points on Python 3.13 and 17 on 3.9. Run it yourself: `python3 accuracy/check.py`.

We also tried [Scalene](https://github.com/plasma-umass/scalene) 2.4, a good open-source profiler, on
our Python test programs. Its worst line was off by 9 to 29 points, and git burn's by 2 to 8, in less
time. These are our own programs, so see for yourself on yours. For memory, Scalene adds up all that a line
ever asked for, while git burn shows what was still held at the peak.

Time that cannot be tied to a line is never spread over the others. It is shown as "Elsewhere".

It measures CPU time, so waiting for a network, a database or a timer does not count. Each commit
is measured once, so small differences in the heatmap are noise, and a busy computer adds more. Close
other programs first. Before `--commits` names one as the biggest rise, it runs that commit and the
one before it up to four more times each. For small differences, use `compare`.

We also ran it on real projects: [Black](https://github.com/psf/black) (10 commits),
[ripgrep](https://github.com/BurntSushi/ripgrep) (4), [got](https://github.com/sindresorhus/got) and
[fzf](https://github.com/junegunn/fzf) (5 each). Every commit could be measured.

## How it works

No AI and no guessing: it uses real timers.

| | |
|---|---|
| **Python** | Checks which line is running 200 times a second, then times the lines around it for a moment to see which one is slow |
| **TypeScript, JavaScript** | Reads the detailed log of V8, the engine inside Node, including functions it merged together |
| **Python memory** | Uses [memray](https://github.com/bloomberg/memray), which git burn sets up by itself the first time. Before Python 3.11, or offline, a slower tracer that comes with Python |
| **Go** | Uses Go's own profiler, which it switches on without changing your files |
| **Rust** | Builds with `--release`, then samples every thread that used the CPU, 1000 times a second |

Lines are matched between commits by comparing the text, and `git blame` says who wrote them.

## A commit was skipped. Why?

The reason is printed next to it. The usual ones:

- It needs files that git does not track, such as `.env`, local data or a build in `dist/`.
- It needs other package versions than the ones installed now.
- It would have loaded today's code: a Python project installed with `pip install -e`, or an npm
  workspace.

## What does it not do yet?

- Windows, GPUs, and programs that never end, such as servers. Call the code from a benchmark.
- Programs that yours starts. They count toward the total, but not on a line. Neither do Python's
  other threads: their time goes to the line the main thread was on.
- In web servers and clients, much of the time is Node's own work between your lines, and shows as
  "Elsewhere". In our got benchmark that was 75%.
- TypeScript runs directly on Node 22.18 or later, or with `node --import=tsx/esm`. Compiled TypeScript needs source maps. `.tsx` needs
  a build.
- Go takes 100 samples a second, so give it a second or more of work. Nothing is measured if the
  program ends with `log.Fatal`, a panic or Ctrl-C, or makes a CPU profile itself.
- Rust programs linked statically cannot be measured. Very short threads are partly "Elsewhere".
  On Linux, a read with a timeout can now and then fail with "Interrupted" while it is measured.
  `git burn` keeps its build in `.git/burn/cargo-target`, which you can delete at any time.
- In Node, a function too large for V8 to optimize can be billed to the line that calls it.
- A single slow Python operation that runs only once, such as adding two huge lists, can be billed
  to a line just after it.
- Real cloud bills. Dollars are an estimate from CPU time. For electricity, only about 20 common
  Macs and PC chips are known; others start on a cloud machine until you pick one.

## Scripts and other tools

`--json` works with all three commands. Standard output is then one JSON object and nothing else.
What your program prints goes to standard error.

```sh
git burn --json app.py | jq '.lines[0]'
git burn compare --json --yes app.py | jq .verdict
```

- **Measuring** gives `unit` (`seconds` or `bytes`), `total`, `elsewhere`, and `lines`, costliest first,
  each with `path`, `line`, `cost`, `share`, `code`, `commit` and `author`. The last two are `null` for a
  line that is not committed.
- **`compare`** gives `verdict` (`cheaper`, `more expensive` or `no clear difference`), `change` (-0.8 is
  80% less), `same_output` (`null` if it differs from run to run), `before` and `now`.
- **`--commits`** gives `commits`, `biggest_rise` (`null` if there is none) and `page`, the heatmap.

The exit code is 0 if it worked, also when the verdict is `more expensive`. `git burn app.py` ends with your
program's own exit code. `compare` and `--commits` ask before they run anything. Where nobody can answer, they
stop and tell you to add `--yes`. Colors follow `NO_COLOR`.

`git burn mcp` is the MCP server that `git burn setup` connects. It talks over standard input and output.

## Update or remove it

Run the install command again to update. The apps update their plugins themselves, or with their own plugin
command. To remove git burn:

```sh
rm -r ~/.local/bin/git-burn ~/.local/share/git-burn
```

The second folder is only there if you measured memory. Remove plugins in the app, or with the command for it:

```sh
claude plugin uninstall git-burn@git-burn
codex plugin remove git-burn@git-burn
copilot plugin uninstall git-burn@git-burn
gemini extensions uninstall git-burn
```

In VS Code, run **MCP: List Servers**, pick git-burn and remove it. In Cursor, delete `git-burn` from
`~/.cursor/mcp.json`. Your chosen machine is in git's settings
(`git config --global --unset burn.machine`), and measurements are in `.git/burn` in each repo.
