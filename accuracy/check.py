"""Checks cost-blame against programs that time their own lines.

    python3 accuracy/check.py [python] [javascript] [go] [rust]

"Worst miss" is the largest difference, in percentage points, between a line's real share of the
time and the share cost-blame shows. Run it on a quiet computer.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "git-cost-blame")
RUNS = 5
PROGRAMS = {
    "python": (["bench.py"], ["bench.py"]),
    "javascript": (["bench.js"], ["node", "bench.js"]),
    "go": (["bench.go", "go.mod"], ["go", "run", "."]),
    "rust": (["src/main.rs", "Cargo.toml"], ["cargo", "run"]),
}


def check(language):
    files, command = PROGRAMS[language]
    if command[0] != "bench.py" and not shutil.which(command[0]):
        print(f"\n{language}: skipped, {command[0]} is not installed.")
        return
    with tempfile.TemporaryDirectory() as folder:
        for name in files:
            os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
            shutil.copy(os.path.join(HERE, name), os.path.join(folder, name))
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        truth_path = os.path.join(folder, "truth.json")
        worst_misses = []
        for _ in range(RUNS):
            subprocess.run([sys.executable, TOOL, "run", *command], cwd=folder, check=True,
                           capture_output=True, env={**os.environ, "TRUTH": truth_path})
            with open(truth_path) as source:
                truth = json.load(source)
            with open(os.path.join(folder, ".git", "cost-blame", "cpu.json")) as source:
                lines = json.load(source)["files"][files[0]]["lines"]
            shown = {line: lines.get(line, 0) * 1000 for line in truth}
            misses = {}
            for line in truth:
                real_share = truth[line] / sum(truth.values())
                shown_share = shown[line] / sum(shown.values())
                misses[line] = abs(real_share - shown_share) * 100
            worst_misses.append(max(misses.values()))
        print(f"\n{language}: worst miss {max(worst_misses):.1f} points in {RUNS} runs. The last run:")
        for line in truth:
            print(f"  line {line:>2}  real {truth[line]:6.0f} ms   shown {shown[line]:6.0f} ms")


for language in sys.argv[1:] or PROGRAMS:
    check(language)
