# Contributing

Thanks for helping. The whole tool is one file, `git-cost-blame`, and it needs nothing but Python.

```sh
./demo.sh                 # see it work
./demo-languages.sh       # the same for TypeScript, Go and Rust
python3 -m unittest -v    # tests for a language are skipped if it is not installed
```

## Rules the code follows

1. **Never show a cost that was not measured.** Label estimates as estimates. If time cannot be
   placed on a line, leave it out of the lines and keep it in the total.
2. **Never write into the user's files.** The one exception is the HTML they asked for.
   Measurements go in `.git/cost-blame`.
3. **No dependencies.** One file that people can read, copy and trust.
4. **Explicit code.** Descriptive names, steps in between, plain if/else.

## Changing how something is measured

Run `python3 accuracy/check.py` before and after, on a quiet computer, and put both in the pull
request. If your change is about a case it does not cover, add that case. Most of the hard bugs so far were a profiler naming the wrong line.

## Adding a language

A language needs one function that runs the program and calls `reader.charge(calls, seconds)`
for each sample, where `calls` is the stack as `[(filename, line)]`, innermost first. Look at
`measure_go`: it is the shortest. `--commits`, the heatmap, replay and dollars then work by themselves.

Good candidates: Ruby, Java and Kotlin, C and C++ (the Rust sampler should mostly work), PHP.

Please be kind: see the [code of conduct](CODE_OF_CONDUCT.md).
