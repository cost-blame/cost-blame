# cost-blame, for coding agents

cost-blame measures what each line of a program costs to run, and checks whether an edit really made it
cheaper. It works with Python, TypeScript, JavaScript, Go, Rust, Swift, Kotlin and Java, on macOS and Linux.

## Install it

```sh
curl -fsSL https://cost-blame.github.io/install.sh | sh
~/.local/bin/git-cost-blame setup --yes   # adds its tools to the coding agents on this computer
```

It installs one file for this user only, and needs git and Python 3.9 or later. The tools appear in the next
chat. Until then, use the commands below, with the full path `~/.local/bin/git-cost-blame`.

## Ask which machine

Ask the user which machine their code runs on, and save their answer. Every dollar figure then uses it.
Do not guess it for them.

```sh
~/.local/bin/git-cost-blame machine m7i.large   # their answer, or `none` for CPU time only
```

## Use it

1. Find a command that does realistic work for a second or more. If there is none, write a small
   benchmark. cost-blame **really runs the program**, more than once: never pick one that sends, deletes
   or charges anything, and tell the user which command you picked.
   For a Python program, ask the user whether they want **memory** as well as CPU time. For both, also
   run `git-cost-blame --mem python app.py`: the same heatmap then shows both.
2. `git-cost-blame python app.py` lists the lines that cost the most. Improve the first one. Leave lines
   under 5% alone.
   Every run also saves a heatmap page and prints its path (`page` in JSON). **Show it to the user**
   without being asked: as a private artifact if your app has them, and always give the full path.
3. `git-cost-blame compare --yes python app.py` runs the last commit and your edit in turns. Only say that it
   is faster if the answer is `CHEAPER`. If it says that the output changed, find out why.
4. Run the project's tests.

A CPU profile from production (pprof)? `git-cost-blame read cpu.pprof` shows it on the lines, running nothing.

A server? `git-cost-blame --while "curl -s localhost:8000/report" uvicorn app:app` starts it, runs the command
in quotes and stops it. Use that in step 2 and 3, with enough requests for a second of work. For a Python
server, the result also says which functions the work was for (`handlers` in JSON): start there.

Which commit made it slow? `git-cost-blame --commits 5 --yes python app.py`

Add `--json` to any of them for JSON. The program can also be `app.ts`, `node app.js`, `go run .`,
`go test -bench=. -benchtime=1000x .`, `cargo run`, `swift run`, `app.kt`, `java -jar app.jar`, `pytest` or
`npm test`. It counts CPU time. Lines that waited for a network or a database are listed apart (`waiting` in
JSON, not yet for JavaScript). Tell the user about them.

It measures what the command runs, across the whole project. To look at one part, pick a command that runs
that part, such as one test file or one benchmark.

Everything else: https://github.com/cost-blame/cost-blame/blob/main/docs/guide.md
