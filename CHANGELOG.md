# Changelog

## 0.1.0 (not released yet)

- Cost per line for Python, JavaScript, TypeScript, Go and Rust.
- `git burn app.py`: the most expensive lines, with their commit and author.
- `git burn --commits 5`: measures past commits (3 if you give no number) and draws a heatmap of lines and commits.
- It runs a commit again before naming it as the biggest rise.
- The heatmap shows in the terminal, and as a web page.
- `git burn compare`: says whether an edit really made the program cheaper.
- A plugin for Claude and Codex, with a skill that measures first and proves the result.
- `git burn mcp`: lets coding agents measure, compare and search the history.
- Replay: plays the heatmap from commit to commit.
- Memory per line, measured by memray if it is there. It is 2 to 5 times faster than without.
- CPU, memory (Python) and dollar views, each with its own colors.
- Dollars on about 1,300 machines from official prices: AWS, Azure, Google Cloud, serverless, Macs and
  PCs. The computer it runs on is recognized; `--machine`, a dropdown or `burn.machine` picks another.
