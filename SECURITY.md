# Security

git burn runs your own program, on your own machine. It sends nothing anywhere.

Two things to know:

- `git burn backfill` runs code from **old commits** of the repo you are in. Only use it on repos
  you trust, as you would with `git bisect run`.
- The heatmap is a single HTML file that contains the source code of the measured file. Share it
  only with people who may see that code.

To report a vulnerability, use **Security → Report a vulnerability** on GitHub, not a public issue.
