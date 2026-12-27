---
name: make-code-faster
description: Make a program use less CPU time or memory by measuring each line first and proving the result. Use when the user says something is slow or expensive to run, asks which line or commit made it slow, or asks whether an edit made it faster.
---

# Make code faster and cheaper to run

If a result says that no machine was chosen, ask the user which machine their code runs on, and save
their answer with `set_machine` (or `git cost-blame machine NAME`). Never choose it for them.

Use the cost-blame tools. Do not guess which line is slow, and do not say that something got faster
without `compare`.

No cost-blame tools here? Use the terminal: `git cost-blame PROGRAM` measures, `git cost-blame compare --yes PROGRAM`
compares, and `git cost-blame --commits 5 --yes PROGRAM` searches the history. If that is missing too, ask the
user to install it from https://github.com/cost-blame/cost-blame.

1. Find a command that does realistic work for about a second or more, such as
   `["python", "report.py"]`, `["pytest"]`, `["npm", "test"]`, `["go", "test", "-bench=.", "-benchtime=1000x", "."]` or
   `["cargo", "run"]`. If there is none, write a small benchmark script. The tools run the program
   for real and more than once, so never use a command that sends, deletes or charges anything.
   For a Python program, first ask the user whether they want memory measured as well as CPU time.
   It takes a second run. If they want both, call `measure` again with `memory` set to true: the
   heatmap then shows both.
   For a server, or anything else that keeps running, pass the command that starts it, and pass
   `while`: a shell command that sends it realistic requests, such as
   `for i in $(seq 100); do curl -sf http://localhost:8000/report > /dev/null; done`. It is started,
   given that work and stopped. In a terminal: `git cost-blame --while "COMMAND" server.py`.
2. Call `measure` with that command, and with `directory` set to the full path of the project. If the
   user asks when it became slow, call `commits` instead.
   Each result of `measure` and `commits` ends with the path of a heatmap page. Show it to the user
   without being asked: as a private artifact if your app has them, and always give the full path.
3. Read the most expensive line and what it calls. Fix that one first. Leave lines under 5% alone.
4. Call `compare` with the same command, before you commit. It runs the last commit and your edited
   files in turns.
   - CHEAPER: keep the edit.
   - NO CLEAR DIFFERENCE: say so. Undo the edit unless it is better for another reason.
   - A warning that the output changed: the edit may be wrong. Find out before going on.
5. Run the project's tests.
6. Tell the user which line it was, what you changed, the numbers from `compare`, and where the heatmap is.

For a Python server, a result also says which functions the work was for. Start with the top one.

Costs are CPU time. A result also lists the lines that waited for a network, a disk or a database. Tell
the user about them: that is often the bigger win. Never add the two together. For JavaScript they are not
listed: if the total is much shorter than the program takes, it is waiting.

If the user has a CPU profile from production in the pprof format, call `read_profile` with it.
