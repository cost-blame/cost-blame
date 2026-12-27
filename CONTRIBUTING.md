# Contributing

Thanks for helping. People install one file, `git-cost-blame`, and it needs nothing but Python. That file is
built from the small files in `src/`: change those, then run `python3 tools/build.py`.

```sh
./demo.sh                 # see it work
./demo-languages.sh       # the same for TypeScript, Go and Rust
python3 tools/build.py    # after changing anything in src/
python3 -m unittest -v    # tests for a language are skipped if it is not installed
```

## Where things are

| In `src/` | What it does |
|---|---|
| `run.py`, `commands.py` | One measured run, and understanding what was typed (`pytest`, `npm test`) |
| `python_cpu.py`, `python_threads.py`, `python_waiting.py`, `python_memory.py` | Measuring Python |
| `servers.py` | Ctrl-C and `--while`, for programs that keep running |
| `javascript.py`, `go.py`, `rust.py`, `swift.py`, `jvm.py`, `other_languages.py` | Measuring the other languages |
| `profiles.py` | `read`: profiles from other tools |
| `report.py`, `machines.py`, `prices.py` | Results, and turning time into dollars |
| `heatmap.py`, `page/`, `terminal.py` | The heatmap, as a web page and in the terminal |
| `commits.py`, `compare.py` | Past commits, and before against after |
| `mcp.py`, `setup_agents.py` | Coding agents |

The parts are joined in the order listed in `tools/build.py`. They share one set of names, as they end up in
one file. `tests/` is split the same way, and `tools/` and `prices/` hold the scripts for maintainers.

## Rules the code follows

1. **Never show a cost that was not measured.** Label estimates as estimates. If time cannot be
   placed on a line, leave it out of the lines and keep it in the total.
2. **Never write into the user's files.** The one exception is the HTML they asked for.
   Measurements go in `.git/cost-blame`.
3. **No dependencies.** One installed file that people can read, copy and trust.
4. **Explicit code.** Descriptive names, steps in between, plain if/else.

## Changing how something is measured

Run `python3 accuracy/check.py` before and after, on a quiet computer, and put both in the pull
request. If your change is about a case it does not cover, add that case. Most of the hard bugs so far were a profiler naming the wrong line.

## Adding a language

A language needs one function that runs the program and calls `reader.charge(calls, seconds)`
for each sample, where `calls` is the stack as `[(filename, line)]`, innermost first. Look at
`measure_go`: it is the shortest. `--commits`, the heatmap and dollars then work by themselves.

Good candidates: Ruby, Java and Kotlin, C and C++ (the Rust sampler should mostly work), PHP.

Please be kind: see the [code of conduct](CODE_OF_CONDUCT.md).
