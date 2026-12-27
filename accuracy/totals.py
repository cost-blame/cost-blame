"""Checks that the total cost-blame reports is what the program really used.

    python3 accuracy/totals.py [python] [threads] [server] [javascript] [go] [rust] [swift] [java] [kotlin]

check.py compares each line's share of the time, which stays right even if every number is too high.
This one runs each program on its own, asks the system how much CPU time it used, and compares that
with cost-blame's total. Run it on a quiet computer.
"""
import json
import os
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "git-cost-blame")
RUNS = 3
# Outside these the total is wrong enough to mislead someone.
LOWEST_RATIO = 0.8
HIGHEST_RATIO = 1.25

PYTHON_WORK = """
def work():
    for _ in range(100):
        total = 0
        for n in range(200_000):
            total += n % 7
"""

# Times itself inside the requests, as starting a server is not counted.
SERVER = """import http.server, threading, time
spent = []

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        started = time.thread_time()
        total = 0
        for n in range(400_000):
            total += n % 7
        spent.append(time.thread_time() - started)
        open("spent.txt", "w").write(str(sum(spent)))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *arguments):
        pass

http.server.ThreadingHTTPServer(("127.0.0.1", 8791), Handler).serve_forever()
"""

LOAD = """import time, urllib.request
for attempt in range(100):
    try:
        urllib.request.urlopen("http://127.0.0.1:8791").read()
        break
    except OSError:
        time.sleep(0.1)
for request in range(49):
    urllib.request.urlopen("http://127.0.0.1:8791").read()
"""

JAVASCRIPT = """let total = 0;
for (let round = 0; round < 600; round++) {
  for (let n = 0; n < 2_000_000; n++) total += n % 7;
}
console.log(total);
"""

GO = """package main

import "fmt"

func main() {
	total := 0
	for round := 0; round < 600; round++ {
		for n := 0; n < 2_000_000; n++ {
			total += n % (7 + round%2)
		}
	}
	fmt.Println(total)
}
"""

RUST = """use std::hint::black_box;

fn main() {
    let mut total: u64 = 0;
    for round in 0..600u64 {
        for n in 0..2_000_000u64 {
            total += black_box(n) % (7 + round % 2);
        }
    }
    println!("{total}");
}
"""

SWIFT = """var total = 0
for round in 0..<600 {
    for n in 0..<2_000_000 {
        total &+= n % (7 + round % 2)
    }
}
print(total)
"""

JAVA = """public class Main {
    public static void main(String[] arguments) {
        long total = 0;
        for (int round = 0; round < 600; round++) {
            for (int n = 0; n < 2_000_000; n++) {
                total += n % (7 + round % 2);
            }
        }
        System.out.println(total);
    }
}
"""

KOTLIN = """fun main() {
    var total = 0L
    for (round in 0 until 600) {
        for (n in 0 until 2_000_000) {
            total += n % (7 + round % 2)
        }
    }
    println(total)
}
"""

# For each: the files, what to build first, how to run it on its own, and what cost-blame is given.
PROGRAMS = {
    "python": ({"app.py": PYTHON_WORK + "\nwork()\n"},
               None, [sys.executable, "app.py"], ["app.py"]),
    "threads": ({"app.py": "import threading\n" + PYTHON_WORK +
                           "\nthread = threading.Thread(target=work)\nthread.start()\nthread.join()\n"},
                None, [sys.executable, "app.py"], ["app.py"]),
    "server": ({"server.py": SERVER, "load.py": LOAD},
               None, None, ["--while", f"{sys.executable} load.py", "server.py"]),
    "javascript": ({"app.js": JAVASCRIPT}, None, ["node", "app.js"], ["node", "app.js"]),
    "go": ({"main.go": GO, "go.mod": "module totals\n\ngo 1.21\n"},
           ["go", "build", "-o", "built", "."], ["./built"], ["go", "run", "."]),
    "rust": ({"src/main.rs": RUST, "Cargo.toml": '[package]\nname = "totals"\nversion = "0.1.0"\nedition = "2021"\n'},
             ["cargo", "build", "--release", "-q"], ["target/release/totals"], ["cargo", "run"]),
    "swift": ({"app.swift": SWIFT}, ["swiftc", "-O", "app.swift", "-o", "built"], ["./built"], ["app.swift"]),
    # Java compiles a source file as it starts, which is part of what running it uses.
    "java": ({"Main.java": JAVA}, None, ["java", "Main.java"], ["java", "Main.java"]),
    "kotlin": ({"app.kt": KOTLIN}, ["kotlinc", "app.kt", "-include-runtime", "-d", "built.jar"],
               ["java", "-jar", "built.jar"], ["app.kt"]),
}


def cpu_seconds_of(command, folder):
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    subprocess.run(command, cwd=folder, check=True, capture_output=True)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)


def check(name):
    """Prints how the total compares. Returns False only if it is wrong."""
    files, build, plain, measured = PROGRAMS[name]
    needed = [command[0] for command in (build, plain) if command and not command[0].startswith(("./", "target/"))]
    missing = [program for program in needed if not shutil.which(program)]
    if missing:
        print(f"{name:11} skipped, {missing[0]} is not installed.")
        return True
    with tempfile.TemporaryDirectory() as folder:
        for path, text in files.items():
            full_path = os.path.join(folder, path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w") as target:
                target.write(text)
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        subprocess.run(["git", "config", "cost-blame.machine", "none"], cwd=folder, check=True)
        if build:
            subprocess.run(build, cwd=folder, check=True, capture_output=True)
        ratios, real_times, totals = [], [], []
        for _ in range(RUNS):
            real = cpu_seconds_of(plain, folder) if plain else None
            finished = subprocess.run([sys.executable, TOOL, "run", *measured], cwd=folder,
                                      capture_output=True, text=True)
            if finished.returncode != 0:
                print(f"{name:11} FAILED to run:\n{finished.stderr}")
                return False
            with open(os.path.join(folder, ".git", "cost-blame", "cpu.json")) as source:
                total = json.load(source)["total"]
            if real is None:  # a server, which timed itself while measured
                with open(os.path.join(folder, "spent.txt")) as source:
                    real = float(source.read())
            ratios.append(total / real)
            real_times.append(real)
            totals.append(total)
    ratio = statistics.median(ratios)
    is_right = LOWEST_RATIO <= ratio <= HIGHEST_RATIO
    verdict = "right" if is_right else "WRONG"
    print(f"{name:11} {verdict}: used {statistics.median(real_times):.2f} s, "
          f"reported {statistics.median(totals):.2f} s ({ratio:.2f} times)")
    return is_right


results = [check(name) for name in sys.argv[1:] or PROGRAMS]
sys.exit(0 if all(results) else 1)
