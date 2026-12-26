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

```sh
curl -fsSL https://raw.githubusercontent.com/hemenduroy/git-burn/main/install.sh | sh
```

Or with a Python tool manager: `pipx install git+https://github.com/hemenduroy/git-burn`, or
`uv tool install git+https://github.com/hemenduroy/git-burn`.

It is one file, with nothing else to set up. It needs git and Python 3.9 or later, on macOS or Linux, also
if your project is in another language. Then, in any repo:

```sh
git burn app.py                 # which lines cost the most, and who wrote them?
git burn --commits 5 app.py     # which of the last 5 commits made it slow?
git burn compare app.py         # did my edit really help?
```

```console
$ git burn shop.py
git burn: 383 ms of CPU time
  289 ms  76%  469dac4 Chloe  shop.py:20  body = json.dumps(order, indent=2)
   56 ms  15%  469dac4 Chloe  shop.py:21  signatures.append(hashlib.sha256(body.encode()).hexdigest())
   20 ms   5%  56bfb46 Ana    shop.py:6   return [{"id": n, "user": n % 4000, "total": n % 97} for n in range(150000)]
```

`--commits` draws the heatmap right in your terminal. Long files show only their big nodes there.
It also writes a web page with every line, dollars and the replay above. Leave out the number for
the last 3 commits.

![The heatmap in the terminal: lines go down, commits go across](docs/terminal.png)

## Give it to your coding agent

Agents like to say "this should be faster now". With git burn they can measure it first, and prove
it after. The plugin has everything in it, so you do not need to install git burn first.

**Claude** (the Code tab of the desktop app, and Claude Code in a terminal):

```sh
claude plugin install git-burn --marketplace hemenduroy/git-burn
```

**Codex** (desktop app and terminal):

```sh
codex plugin marketplace add hemenduroy/git-burn
codex plugin add git-burn@git-burn
```

Start a new chat afterwards, so that the app loads it.

<p align="center"><img src="docs/plugin.png" alt="A Claude Code session: git burn finds the line that takes 81% of the time, Claude fixes it, and git burn confirms 83% less CPU time" width="820"></p>

The same task in OpenAI's desktop app:

<p align="center"><img src="docs/plugin-codex.png" alt="Codex in OpenAI's desktop app uses git burn to make report.py use 81% less CPU time, with exactly the same output" width="820"></p>

<details>
<summary>Cursor, VS Code, the Chat tab of Claude Desktop, and others</summary>

These use the MCP server directly. Install git burn as above, then add this to the app's MCP
settings. VS Code calls the outer key `servers`. If the app cannot find `git-burn`, give the full
path, which `which git-burn` prints.

```json
{ "mcpServers": { "git-burn": { "command": "git-burn", "args": ["mcp"] } } }
```
</details>

Then ask: *"report.py feels slow. Make it cheaper to run without changing what it prints."*
This is what Claude Code did with a small test program:

1. **measure**: one line took 80% of the time. It scanned a whole list once for every row.
2. It sorted the lists once and used a binary search instead.
3. **compare**: ran the old and the new version 10 times each, taking turns.

```
CHEAPER: 81% less, 358 ms -> 67 ms of CPU time. True in every one of the runs.
Both print exactly the same.
```

If the runs overlap, it says `NO CLEAR DIFFERENCE`, and if the output changed, it warns. The third
tool, **commits**, finds the commit that made something slow. All three run your program for real,
so agents should ask you first.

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

## What you get

- **A heatmap of lines and commits.** See when a line became expensive, and who changed it.
- **Compare.** Know whether an edit helped, or whether it was noise.
- **Replay.** Watch the heat move through your history.
- **Dollars.** Pick a machine and see what each line costs there. See [below](#what-does-a-line-cost-in-dollars).
- **Focus.** Hide everything but the big ones.
- **Memory.** `--mem` shows what each line was holding at the peak (Python only).

<p align="center"><img src="docs/full-file.png" alt="Heatmap of one file across four commits, in dollars" width="820"></p>

## What does a line cost in dollars?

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
git config --global burn.machine aws-lambda   # always use this one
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
| **Python** | 3.8 points | 2.0 points |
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

## More options

```sh
git burn --mem app.py                             # memory at the peak (Python)
git burn --machine m7i.large app.py               # dollars; also works with --commits
git burn --commits --file shop/orders.py app.py   # follow one file: only commits that changed it
```

Two settings save typing: `git config --global burn.commits 10` and `burn.machine m7i.large`.

Options go before your program. Anything after it is passed on. No good program to run? Write a
small benchmark. While it is not in git yet, `--commits` runs today's copy of it on every commit.

<details>
<summary><b>A commit was skipped. Why?</b></summary>

The reason is printed next to it. The usual ones:

- It needs files that git does not track, such as `.env`, local data or a build in `dist/`.
- It needs other package versions than the ones installed now.
- It would have loaded today's code: a Python project installed with `pip install -e`, or an npm
  workspace.
</details>

<details>
<summary><b>What does it not do yet?</b></summary>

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
</details>

## Contributing

Want another language? One function is enough. See [CONTRIBUTING.md](CONTRIBUTING.md). If it ever blames the
wrong line, [please tell us](https://github.com/hemenduroy/git-burn/issues/new/choose): that is the bug
we care about most.

```sh
./demo.sh                  # a small invented repo, measured for real
./demo-languages.sh        # the TypeScript, Go and Rust examples above
python3 -m unittest -v
```

[MIT](LICENSE)
