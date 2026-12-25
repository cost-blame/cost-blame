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

Lines of code go down, commits go by, and the ★ marks the most expensive line. Above, one
commit added a slow search. Two commits later, a tiny fix removed it.

## Try it in a minute

```sh
curl -fsSL https://raw.githubusercontent.com/hemenduroy/git-burn/main/git-burn -o git-burn
chmod +x git-burn && sudo mv git-burn /usr/local/bin/
```

It is a single file you can read first. It needs Python 3.9 or later and git, on macOS or Linux.
Then, in any repo:

```sh
git burn backfill 10 app.py
```

That measures the last 10 commits and writes the heatmap, as one HTML file that works offline.

## Use the command you already use

| | |
|---|---|
| **Python** | `git burn backfill 10 app.py` |
| **TypeScript, JavaScript** | `git burn backfill 10 app.ts` or `node --your-flags app.js` |
| **Go** | `git burn backfill 10 go run ./cmd/shop` |
| **Go benchmarks** | `git burn backfill 10 go test -bench=. -benchtime=1000x ./shop` |
| **Rust** | `git burn backfill 10 cargo run --bin shop` |

![The same heatmap for TypeScript, Go and Rust](docs/languages.png)

Look at the Rust one. The needless copy costs 410 ms, and the lone `}` below it costs another
228 ms, because that is where Rust frees it again. A list of slow functions does not show you that.

Nothing to add to your code. Time spent inside a library counts toward **your line that called it**,
because that is the line you can change.

## What you get

- **A heatmap of lines and commits.** See when a line became expensive, and who changed it.
- **Replay.** Watch the heat move through your history.
- **Dollars.** Type in your monthly bill to see an estimate of what each line costs you.
- **Focus.** Hide everything but the big ones.
- **Memory.** `--mem` shows what each line was holding at the peak (Python only).

<p align="center"><img src="docs/full-file.png" alt="Heatmap of one file across four commits, in dollars" width="820"></p>

Prefer the terminal? Measure what you have right now, including uncommitted edits:

```console
$ git burn run app.py
$ git burn app.py --hot
     656 ms  66%  47f9a2a Ben            12          if order["total"] > 60 and order["user"] not in vips:
     295 ms  29%  469dac4 Chloe          20          body = json.dumps(order, indent=2)

$ git burn top
Ben                     656 ms  66%  ████████████████████
Chloe                   295 ms  29%  █████████
```

## Is it safe?

**Backfill really runs your program**, once per commit, so anything it sends, deletes or charges
happens each time. It shows you the command and asks first.

- Each commit runs in a temporary copy that is removed afterwards. Your files, branch and
  uncommitted work are not touched.
- Nothing leaves your computer. No account, no telemetry, no AI.
- Measurements live in `.git/burn`, so they cannot be committed by accident.

Only use it on repos you trust: it runs their old code, just like `git bisect run`.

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

Time that cannot be tied to a line is never spread over the others. It is shown as "Elsewhere".

It measures CPU time, so waiting for a network, a database or a timer does not count. Each commit
is measured once, so small differences are noise.

## How it works

No AI and no guessing: it uses real timers.

| | |
|---|---|
| **Python** | Checks which line is running 200 times a second, then times the lines around it for a moment to see which one is slow |
| **TypeScript, JavaScript** | Reads the detailed log of V8, the engine inside Node, including functions it merged together |
| **Go** | Uses Go's own profiler, which it switches on without changing your files |
| **Rust** | Builds with `--release`, then samples every thread that used the CPU, 1000 times a second |

Lines are matched between commits by comparing the text, and `git blame` says who wrote them.

## More options

```sh
git burn backfill 10 --file shop/orders.py app.py   # follow one file: only commits that changed it
git burn backfill 10 --keep-script bench.py         # run today's bench.py on every commit
git burn backfill 10 --bill 400 app.py              # start with a $400 monthly bill filled in
git burn backfill 10 --mem app.py                   # memory too, much slower (Python)
git burn map app.py                                 # heatmap of what was measured before
```

Options go before your program. Anything after it is passed on. No good program to run? Write a
small benchmark and use `--keep-script`; it does not need to be committed.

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
- TypeScript runs directly on Node 22.18 or later. Compiled TypeScript needs source maps. `.tsx` needs
  a build.
- Go takes 100 samples a second, so give it a second or more of work. Nothing is measured if the
  program ends with `log.Fatal`, a panic or Ctrl-C, or makes a CPU profile itself.
- Rust programs linked statically cannot be measured. Very short threads are partly "Elsewhere".
  On Linux, a read with a timeout can now and then fail with "Interrupted" while it is measured.
  `git burn run` keeps its build in `.git/burn/cargo-target`, which you can delete at any time.
- In Node, a function too large for V8 to optimize can be billed to the line that calls it.
- A single slow Python operation that runs only once, such as adding two huge lists, can be billed
  to a line just after it.
- Real cloud bills. Dollars are your bill, split by CPU time.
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
