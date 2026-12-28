# Changelog

## 0.4.1 (2026-12-27)

- Fixed: on a busy Linux computer, the time a Node program spent reading files could be left out.

## 0.4.0 (2026-12-27)

- Swift, Kotlin and Java.
- Python servers: the report says which of your functions the work was for, such as each route's.
- Python: time on none of your lines says which libraries were seen there.
- Long lines are shown in full on the heatmap page.
- Waiting time for Go, Java and Kotlin, and for Rust and Swift on macOS, as for Python.
- Servers: what starting one costs is shown apart from what its work costs (Python and Node).
- `git cost-blame read cpu.pprof` shows a CPU profile from a live service on your lines, and agents have it too.
- The pull request check writes a small heatmap on the pull request when the cost changed.
- Servers: stop one with Ctrl-C and get what was measured, or let `--while "COMMAND"` start it, send it
  work and stop it. It works with `compare` and `--commits`, and agents have it too.
- `uvicorn`, `flask run`, `fastapi`, `npm run dev` and `manage.py runserver` work as typed, with
  auto-reload off while measuring.
- Python work done in other threads is billed to its own lines.
- Fixed: a Flask app with debug mode set in `.flaskenv` was not measured.
- Fixed: lines of HTML templates got wrong line numbers.

## 0.2.1 (2026-12-27)

- Cost per line for Python, JavaScript, TypeScript, Go and Rust.
- `git cost-blame app.py`: the most expensive lines, with their commit and author.
- `git cost-blame --commits 5`: measures past commits (3 if you give no number) and draws a heatmap of lines and commits.
- It runs a commit again before naming it as the biggest rise.
- The heatmap shows in the terminal, and as a web page.
- CPU, memory and dollars keep their own colors everywhere, including for what went up or down and in `compare`.
- The heatmap page lists the most expensive lines of the whole project, and shows any of those files.
- **Save picture** on the page makes an image of the most expensive line.
- `git cost-blame pytest` and `npm test` work as typed.
- Python runs list the lines that waited, apart from CPU time.
- The pull request check can say what a change costs a month (`runs-a-month`).
- Every run saves a heatmap page and says where it is, and agents are told to show it.
- Agents ask whether you want memory as well as CPU time, and one heatmap holds both.
- `git cost-blame compare`: says whether an edit really made the program cheaper.
- Plugins for Claude, Codex and GitHub Copilot, and a Gemini extension, with a skill that measures first and proves the result.
- It asks once which machine your code runs on, and uses it for every dollar figure.
- `git cost-blame setup`: adds it to Claude, Codex, GitHub Copilot, Gemini, VS Code and Cursor.
- A GitHub Action that says on a pull request whether the program got more expensive, and on which line.
- `--json`: the result for scripts.
- `git cost-blame mcp`: lets coding agents measure, compare and search the history.
- Memory per line, measured by memray, which cost-blame sets up by itself.
- CPU, memory (Python) and dollar views, each with its own colors.
- Dollars on about 1,300 machines from official prices: AWS, Azure, Google Cloud, serverless, Macs and
  PCs. The computer it runs on is recognized; `--machine`, a dropdown or `cost-blame.machine` picks another.
