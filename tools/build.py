#!/usr/bin/env python3
"""Puts the files in src/ together into git-cost-blame, the one file that people install.

Run it after changing anything in src/. A test fails if git-cost-blame is out of date.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "git-cost-blame")
SOURCE = os.path.join(ROOT, "src")

# In the order they appear in the file. A part may use what earlier parts define at the top level.
PARTS = [
    "header.py",            # what it does, imports, settings
    "memray_pins.py",       # the memory profiler's version, written by tools/update_memray.py
    "prices.py",            # what machines cost, written by prices/update.py
    "common.py",            # git, files and the project's history
    "python_cpu.py", "python_threads.py",        # Python: CPU time per line
    "python_waiting.py",    # Python: time spent waiting
    "python_memory.py",     # Python: memory per line
    "run.py", "servers.py",               # one measured run
    "commands.py",          # what people type: python, pytest, npm test
    "other_languages.py",   # shared by the three below
    "javascript.py",        # JavaScript and TypeScript
    "go.py",
    "rust.py",
    "swift.py",
    "jvm.py",               # Kotlin and Java
    "report.py",            # saving and printing a result
    "profiles.py",          # read: profiles from other tools
    "machines.py",          # dollars
    "heatmap.py",           # the data behind the heatmap
    "terminal.py",          # the heatmap in the terminal
    "commits.py",           # --commits
    "compare.py",           # compare
    "setup_agents.py",      # setup
    "mcp.py",               # the server for coding agents
    "page/heatmap.html",    # the heatmap as a web page, with its .css and .js
    "main.py",
]
PAGE_PIECES = ("heatmap.css", "heatmap.js")


def read(name):
    with open(os.path.join(SOURCE, name), encoding="utf-8") as source:
        return source.read()


def built():
    """The whole tool, as text."""
    texts = []
    for name in PARTS:
        text = read(name)
        if name.endswith(".html"):
            for piece in PAGE_PIECES:
                text = text.replace(f"@@{piece}@@", read(f"page/{piece}"))
            text = f"MAP_PAGE = r'''{text}'''\n"
        texts.append(text)
    return "".join(texts)


def build():
    with open(TOOL, "w", encoding="utf-8") as output:
        output.write(built())


if __name__ == "__main__":
    build()
    print("Built git-cost-blame.")
