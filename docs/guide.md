# Guide to cost-blame

The [README](../README.md) shows how to start. Everything else is here.

- [Options](#options)
- [Servers](#servers)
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
git cost-blame --mem app.py                             # memory at the peak (Python)
git cost-blame --machine m7i.large app.py               # dollars; also works with --commits
git cost-blame --commits --file shop/orders.py app.py   # follow one file: only commits that changed it
```

One setting saves typing: `git config --global cost-blame.commits 10`.

Options go before your program. Anything after it is passed on. No good program to run? Write a
small benchmark. While it is not in git yet, `--commits` runs today's copy of it on every commit.

## What does a line cost in dollars?

The first time you run it, and in `git cost-blame setup` and the installer, cost-blame asks which machine your
code runs on. Your answer is used everywhere: in the terminal, the heatmap, `compare`, JSON and the
tools agents use. It is saved for all your projects, as `cost-blame.machine` in your git settings.

```sh
git cost-blame machine              # see it, and choose again
git cost-blame machine m7i.large    # choose without being asked; `none` shows CPU time only
git config cost-blame.machine aws-lambda   # something else for one project
```

A pull request check has no such settings, so give the Action `machine: m7i.large`.
Add `runs-a-month: 5000000` (how often your program runs) and it says what a change costs a month.

cost-blame recognizes the computer it runs on, and you can pick another in the dropdown or with
`--machine`. It knows about 1,300, with official prices:

| | Price used |
|---|---|
| **AWS, Azure, Google Cloud** | The provider's own price list: Linux, paid by the hour, eastern US (Google: Iowa) |
| **Lambda, Fargate, Cloud Run, Cloudflare Workers, Vercel** | The provider's price for CPU time |
| **Macs** | Electricity, from the power use Apple measured |
| **PCs** | Electricity, from the chip's base power according to Intel or AMD |

```sh
git cost-blame --machine m7i.large app.py           # on AWS
git cost-blame --dollars app.py                     # on this computer
git cost-blame machines                             # everything it has a price for
git cost-blame machine aws-lambda                   # always use this one
```

The sum is simple: **CPU time × price of one CPU × number of runs** (a million; the web page lets
you change it). It is an estimate. It treats every machine as if it were as fast as the one that
measured, and leaves out memory, traffic and idle time. Have a discount? On the web page, type in
your own price, or your monthly bill to split that over the lines.

Prices are stored in cost-blame, with the date they were read, so it does not go online for them.

## Test commands

`git cost-blame pytest`, `python -m unittest` and `npm test` work as typed. For `npm test`, cost-blame runs
the script from `package.json` if it is one command (`node --test`, Jest, Vitest or Mocha), in one process,
so that everything is measured. A script with several steps is not guessed at: give it the step to measure.

## Servers

Start your server the way you usually do, use it, and press Ctrl-C:

```sh
git cost-blame uvicorn shop:app
```

To get the same work every time, give it the command that sends it:

```sh
git cost-blame --while "curl -s localhost:8000/report" uvicorn shop:app
git cost-blame --while "python load.py" python manage.py runserver
git cost-blame compare --while "k6 run load.js" npm start
```

The pull request check takes it in `run`: `run: --while "python load.py" uvicorn shop:app`.

cost-blame starts the server, waits until it accepts connections, runs your command, and stops the server.
What the command itself uses is not counted. It runs with your project's `.venv`, if there is one. `compare` and `--commits` take `--while` too. A server's output
is not compared, so check that it still answers correctly. One request is often too short to measure: send
enough for a second of work. The dollar figures are then for running the whole command a million times.

It works with what you type during development: `uvicorn`, `flask run`, `fastapi`, `manage.py runserver`,
`npm start`, `npm run dev`, `node`, `go run` and `cargo run`. Auto-reload is switched off while measuring,
because it runs your code in a second process. Gunicorn and other servers with worker processes cannot be
measured: start the app with one process instead.

**Which request is slow.** For Python, a server's report also lists which of your functions the work was
for, as a share of the time: `top()  @app.get("/top")  69%`. It is the outermost function of yours that the
framework called, so with middleware of your own, that is what is named. Time on none of your lines lists
the libraries seen there.

**Start-up is counted apart.** For Python and Node, what a server spends before it listens, such as on
imports, is listed on its own and left out of the lines, the total and the dollars.

## Profiles from a live service

Already have a CPU profile from production in the pprof format, such as one from Go's `pprof`? Show it on
your lines. Nothing is run:

```sh
git cost-blame read cpu.pprof
```

Run it inside the repo the service was built from, with that version checked out, as line numbers must
match. Files are matched by the end of their path. Only CPU time is shown, not dollars.

## Waiting

A run also lists where the program waited: on a network, a database, a file or a sleep. It is shown apart
from CPU time and never turned into dollars. It covers the main thread, and a busy computer can make waits
look longer. It works for Python, Go, Java and Kotlin, and for Rust and Swift on macOS, not yet for
JavaScript. A server waiting for its next request is left out; outside Python, a server's waiting is not
listed at all.

## Is it safe?

**It really runs your program**: `--commits` once per commit, plus up to 8 times to check the biggest
rise, and `compare` 10 times. Anything it sends, deletes or charges happens each time. Both show you
the command and ask first.

- Each commit runs in a temporary copy that is removed afterwards. Your files, branch and
  uncommitted work are not touched.
- Nothing leaves your computer. No account, no telemetry. It goes online once: the first `--mem` run
  downloads memray (2 to 12 MB) from PyPI into `~/.local/share/cost-blame`, and checks that it is the exact
  file cost-blame was tested with. On an Azure or Google Cloud machine it asks
  that machine for its own size, at an address that only exists inside it.
- Measurements live in `.git/cost-blame`, so they cannot be committed by accident.

Only use `--commits` on repos you trust: it runs their old code, just like `git bisect run`.

## How accurate is it?

Many profilers blame the wrong line. Python, for example, often reports the end of a loop instead
of the slow line inside it, and Node's standard profile can give a library's line number as yours.
cost-blame works around both.

To check, programs time their own lines, and we compare. The worst miss of any line in the main thread, in
five runs:

| | macOS | Linux |
|---|---|---|
| **Rust** | 1.2 points | 1.4 points |
| **TypeScript, JavaScript** | 1.8 points | 2.0 points |
| **Python** | 4.1 points | 2.0 points |
| **Go** | 6.9 points | 1.9 points |

So a line that really takes 30% of the time shows as 28% to 32% in most of them. Go loses some
samples on macOS. Tight Python loops of very cheap lines are harder: there we have seen misses of
7 points on Python 3.13 and 17 on 3.9. Python lines in other threads can miss by about 25 points when one
library call runs for a long time. Run it yourself: `python3 accuracy/check.py`.
`python3 accuracy/totals.py` checks that totals match what each program really used.

For memory, cost-blame shows what a line still held at the peak, not everything it ever asked for.

Time that cannot be tied to a line is never spread over the others. It is shown as "Elsewhere".

It measures CPU time, so waiting for a network, a database or a timer does not count. Each commit
is measured once, so small differences in the heatmap are noise, and a busy computer adds more. Close
other programs first. Before `--commits` names one as the biggest rise, it runs that commit and the
one before it up to four more times each. For small differences, use `compare`.

## How it works

| | |
|---|---|
| **Python** | Checks which line is running 200 times a second, then times the lines around it for a moment to see which one is slow |
| **TypeScript, JavaScript** | Reads the detailed log of V8, the engine inside Node, including functions it merged together |
| **Python memory** | Uses [memray](https://github.com/bloomberg/memray), which cost-blame sets up by itself the first time. Before Python 3.11, or offline, a slower tracer that comes with Python |
| **Go** | Uses Go's own profiler, which it switches on without changing your files |
| **Rust** | Builds with `--release`, then samples every thread that used the CPU, 1000 times a second |
| **Swift** | Builds for release, then samples as for Rust |
| **Java, Kotlin** | Uses Flight Recorder, the profiler that comes with the JDK |

Lines are matched between commits by comparing the text, and `git blame` says who wrote them.

## A commit was skipped. Why?

The reason is printed next to it. The usual ones:

- It needs files that git does not track, such as `.env`, local data or a build in `dist/`.
- It needs other package versions than the ones installed now.
- It would have loaded today's code: a Python project installed with `pip install -e`, or an npm
  workspace.

## What does it not do yet?

- Windows and GPUs.
- A server or app in Docker or on another computer. Start it directly on this one.
- Swift's optimizer can merge a very simple loop so that its time has no line. It then shows as "Elsewhere".
- Java and Kotlin totals are estimates, rougher than the others. Recording makes Java use more CPU; that
  extra is measured on an empty program and taken out, but it varies. For a run of a second or two, the total
  and dollars can be off by half. Longer runs are closer. Use `compare` to judge a change.
- Kotlin takes a `.kt` file, or a jar you built: `git cost-blame java -jar app.jar`. Java needs a JDK, 17
  or later. Gradle and Maven commands are not run for you. A built jar cannot be used with `--commits` or
  `compare`. The accuracy check above does not cover Swift, Kotlin or Java yet.
- Programs that yours starts, such as worker processes. In Python they are not counted. In the other
  languages they count toward the total, but not on a line.
- In web servers and clients, much of the time is Node's own work between your lines, and shows as
  "Elsewhere". In our got benchmark that was 75%.
- TypeScript runs directly on Node 22.18 or later, or with `node --import=tsx/esm`. Compiled TypeScript needs source maps. `.tsx` needs
  a build.
- Go takes 100 samples a second, so give it a second or more of work. Nothing is measured if the
  program ends with `log.Fatal` or a panic, or makes a CPU profile itself. A Go server that handles Ctrl-C
  itself is measured if it then ends by returning from `main` or calling `os.Exit` in it.
- Rust programs linked statically cannot be measured. Very short threads are partly "Elsewhere".
  On Linux, a read with a timeout can now and then fail with "Interrupted" while it is measured.
  `git cost-blame` keeps its build in `.git/cost-blame/cargo-target`, which you can delete at any time.
- In Node, a function too large for V8 to optimize can be billed to the line that calls it.
- In Python, lines that run in other threads are less exact than in the main one: a single long call, such as
  turning a large object into JSON, can be billed to a line after it. Totals are not affected.
- A single slow Python operation that runs only once, such as adding two huge lists, can be billed
  to a line just after it.
- Real cloud bills. Dollars are an estimate from CPU time. For electricity, only about 20 common
  Macs and PC chips are known; others start on a cloud machine until you pick one.

## Scripts and other tools

`--json` works with all three commands. Standard output is then one JSON object and nothing else.
What your program prints goes to standard error.

```sh
git cost-blame --json app.py | jq '.lines[0]'
git cost-blame compare --json --yes app.py | jq .verdict
```

- **Measuring** gives `unit` (`seconds` or `bytes`), `total`, `elsewhere`, and `lines`, costliest first,
  each with `path`, `line`, `cost`, `share`, `code`, `commit` and `author`. The last two are `null` for a
  line that is not committed.
  `page` is a heatmap of this run, in the git folder, under `cost-blame/run.html`.
  Python runs that waited also give `waiting`, with `total` seconds and `lines`.
- **`compare`** gives `verdict` (`cheaper`, `more expensive` or `no clear difference`), `change` (-0.8 is
  80% less), `same_output` (`null` if it differs from run to run), `before` and `now`.
- **`--commits`** gives `commits`, `biggest_rise` (`null` if there is none) and `page`, the heatmap.

The exit code is 0 if it worked, also when the verdict is `more expensive`. `git cost-blame app.py` ends with your
program's own exit code. `compare` and `--commits` ask before they run anything. Where nobody can answer, they
stop and tell you to add `--yes`. Colors follow `NO_COLOR`.

`git cost-blame mcp` is the MCP server that `git cost-blame setup` connects. It talks over standard input and output.

## Update or remove it

Run the install command again to update. The apps update their plugins themselves, or with their own plugin
command. To remove cost-blame:

```sh
rm -r ~/.local/bin/git-cost-blame ~/.local/share/cost-blame
```

The second folder is only there if you measured memory. Remove plugins in the app, or with the command for it:

```sh
claude plugin uninstall cost-blame@cost-blame
codex plugin remove cost-blame@cost-blame
copilot plugin uninstall cost-blame@cost-blame
gemini extensions uninstall cost-blame
```

In VS Code, run **MCP: List Servers**, pick cost-blame and remove it. In Cursor, delete `cost-blame` from
`~/.cursor/mcp.json`. Your chosen machine is in git's settings
(`git config --global --unset cost-blame.machine`), and measurements are in `.git/cost-blame` in each repo.
