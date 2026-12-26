# Security

cost-blame runs your own program, on your own machine. It sends nothing anywhere.
The first `--mem` run downloads [memray](https://pypi.org/project/memray/) from PyPI. Version and
fingerprint are fixed in cost-blame, and any other file is refused.
On an Azure or Google Cloud machine, it asks the machine's own metadata address (169.254.169.254) which
size it is, to pick a price.

`git cost-blame setup` changes the settings of your coding agents, after it shows you what it will do.

Three things to know:

- `git cost-blame --commits` runs code from **old commits** of the repo you are in. Only use it on repos
  you trust, as you would with `git bisect run`.
- `git cost-blame mcp` lets a coding agent run programs in your repos. Every tool is marked as one that can
  change things, so that the agent's app can ask you first. It only talks to the app that started it.
- The heatmap is a single HTML file that contains the source code of the measured file. Share it
  only with people who may see that code.

To report a vulnerability, use **Security → Report a vulnerability** on GitHub, not a public issue.
