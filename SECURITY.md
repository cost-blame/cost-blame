# Security

git burn runs your own program, on your own machine. It sends nothing anywhere.

Three things to know:

- `git burn --commits` runs code from **old commits** of the repo you are in. Only use it on repos
  you trust, as you would with `git bisect run`.
- `git burn mcp` lets a coding agent run programs in your repos. Every tool is marked as one that can
  change things, so that the agent's app can ask you first. It only talks to the app that started it.
- The heatmap is a single HTML file that contains the source code of the measured file. Share it
  only with people who may see that code.

To report a vulnerability, use **Security → Report a vulnerability** on GitHub, not a public issue.
