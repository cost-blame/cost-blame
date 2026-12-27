#!/usr/bin/env python3
"""cost-blame: git blame, but for what each line costs to run.

  git cost-blame app.py                  the most expensive lines
  git cost-blame --commits 5 app.py      heatmap across the last 5 commits
  git cost-blame compare app.py          compare your edit with the last commit
  git cost-blame uvicorn app:app         a server: use it, then press Ctrl-C
  git cost-blame read cpu.pprof          a CPU profile taken from a live service
  git cost-blame machine                 choose the machine for dollar estimates
  git cost-blame setup                   add it to your coding agents

Runs your program for real. Also: app.ts, app.js, go run ., go test, cargo run, swift run, app.kt,
java -jar app.jar.

Options go before the program:
  --machine m7i.large              dollars on that machine, just this once
  --mem                            memory instead of CPU time (Python only, slower)
  --while "COMMAND"                for a server: run COMMAND while it runs, then stop it
  --json                           the result as JSON, for scripts and agents

Guide and issues: https://github.com/cost-blame/cost-blame
"""
import argparse
import base64
import bisect
import contextlib
import ctypes
import difflib
import functools
import gc
import gzip
import hashlib
import json
import math
import os
import platform
import re
import resource
import runpy
import shlex
import shutil
import signal
import socket
import stat
import statistics
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unicodedata
import tracemalloc
import urllib.parse
import warnings
import zipfile
from collections import defaultdict

VERSION = "0.4.0"
MCP_SERVER_INFO = {"name": "cost-blame", "version": VERSION}
GITHUB_REPO = "cost-blame/cost-blame"
SAMPLE_SECONDS = 0.005
# How macOS is asked about a TCP socket, and what it answers for one that is listening.
MAC_TCP_CONNECTION_INFO = 0x106
TCP_LISTEN_STATE = 1
LINE_TIMING_NANOSECONDS = 500_000
MOST_LINES_TIMED = 2000
LONG_LINE_NANOSECONDS = 100_000
MEMORY_CHECK_SECONDS = 0.01
MEMORY_GROWTH_BEFORE_FREEZE = 1.05
MEMORY_STACK_DEPTH = 25
# Python's memory tracer finds the line number of every caller at every allocation, by reading the
# caller's code from the top. This file is long, so it must not be one of the callers: that made
# it 5 times slower.
MEMORY_LAUNCHER = (
    "import sys; path = sys.argv.pop(1); sys.path[0] = path.rpartition('/')[0]\n"
    "from importlib import machinery, util\n"
    "loader = machinery.SourceFileLoader('cost_blame', path); sys.dont_write_bytecode = True\n"
    "module = util.module_from_spec(util.spec_from_loader('cost_blame', loader))\n"
    "loader.exec_module(module); sys.dont_write_bytecode = False\n"
    "with module.measured_run(sys.argv[2:]) as run: run()")
MISSED_PEAK_SHARE = 0.8
OLDEST_PYTHON_FOR_MEMRAY = (3, 11)  # with 3.9, it loses the line number of some allocations
WAIT_SAMPLE_SECONDS = 0.01
MOSTLY_WAITING = 0.2  # using less of the CPU than this share of the time
WAITING_WORTH_REPORTING = 0.1  # seconds
FILES_ON_PAGE = 8  # more would make the page slow to open
VERSIONS_KEPT = 100
COMMITS_BY_DEFAULT = 3
COMMITS_SETTING = "cost-blame.commits"
MACHINE_SETTING = "cost-blame.machine"
NO_MACHINE = "none"  # the choice to see CPU time only
RUNS_SETTING = "cost-blame.runs"
ELECTRICITY_SETTING = "cost-blame.electricity"
RUNS_PRICED_BY_DEFAULT = 1_000_000
# Shown when this computer has no price of its own.
STAND_INS = {"AWS": "m7i.large", "Azure": "d2s_v5", "Google Cloud": "n2-standard-2"}
COMMITS_WORDS = ("--commits", "-commits", "commits")
RESULT_FILE = "result.json"
LINES_AFTER_RUN = 10
LINES_AFTER_COMPARE = 5
MOST_LINES_REPORTED = 50
SECONDS_TO_STOP = 3
SECONDS_TO_CLEAN_UP = 20
SECONDS_BETWEEN_REPORTS = 3
FEWEST_RUNS_TO_COMPARE = 5  # with 3, two equal programs look different 1 time in 10
SMALLEST_REAL_CHANGE = 0.03
RUNS_TO_CHECK_A_RISE = 4
RAMPS = {  # low to high, the same in the terminal and on the page
    "cpu": [  # blue to orange
        "#0d1b3e", "#12285a", "#173a7a", "#1f4f9b", "#2d68b8",
        "#5580b8", "#8590a5", "#a99483", "#c69660", "#da943f",
        "#ea8f27", "#f78a15", "#ff8a00"],
    "mem": [  # purple to yellow
        "#2d0f45", "#43146a", "#5c1a85", "#781f93", "#932a93",
        "#ad3a8a", "#c44d7c", "#d8636b", "#e77c58", "#f29845",
        "#f9b536", "#fbd12c", "#fde725"],
    "dollars": [  # green to red
        "#0b3320", "#0f4a2a", "#146234", "#1c7c3e", "#3a9445",
        "#6aa744", "#a0b43f", "#cfb93a", "#e6a336", "#ee8433",
        "#f0642f", "#ee452c", "#f0282d"],
}
MOST_LINES_SHOWN_WHOLE = 40  # in the terminal; longer files show only their big nodes
MOST_BIG_NODES = 15
# Close to those, from the 256 colors that every terminal has. No two in a row of 13 are alike.
CHEAPER_STEP = 4  # the step of a ramp that marks a cost that went down
RAMPS_256 = {
    "cpu": [17, 18, 19, 25, 32, 67, 103, 138, 137, 173, 172, 209, 208],
    "mem": [53, 54, 55, 91, 127, 133, 168, 167, 173, 209, 215, 221, 226],
    "dollars": [22, 28, 34, 70, 106, 148, 142, 178, 214, 208, 202, 160, 196],
}
THREAD_SAMPLE_SECONDS = 0.001  # short, or a quick request is over before it is seen
THREAD_SWITCH_SECONDS = 0.0001  # how long a thread keeps its turn while being measured
CELL_WIDTH = 10
NARROWEST_CODE = 20
SHORT_GO_RUN = 0.5  # seconds: fewer than 50 samples
SHORT_RUN = 0.3
SKIPPED_FOLDERS = {"site-packages", "dist-packages", ".venv", "venv", "node_modules", "vendor", ".git"}

