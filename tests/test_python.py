"""Measuring Python: CPU time and memory."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest import mock

from tests.helpers import TOOL, RepoTest, load_tool


class GitBurnTest(RepoTest):
    def test_cpu_matches_the_clock_for_python_and_c_code(self):
        self.write("work.py", (
            "import hashlib, json, time\n"
            "data = b'x' * 60_000_000\n"
            "a = time.process_time()\n"
            "for _ in range(12): hashlib.sha256(data).digest()\n"
            "b = time.process_time()\n"
            "for n in range(12_000_000): n * n\n"
            "c = time.process_time()\n"
            "json.dump([b - a, c - b], open('truth.json', 'w'))\n"))
        self.assertEqual(self.burn("run", "work.py").returncode, 0)
        with open(os.path.join(self.folder.name, "truth.json")) as source:
            hashing, looping = json.load(source)
        lines = self.profile("cpu")["files"]["work.py"]["lines"]
        self.assertAlmostEqual(lines["4"] / hashing, 1, delta=0.1)
        # The script's own clock includes the overhead of cost-blame, which the result leaves out.
        self.assertAlmostEqual(lines["6"] / looping, 0.95, delta=0.12)

    def test_blames_the_slow_line_and_not_the_end_of_the_loop(self):
        self.write("work.py", (
            "import json, hashlib\n"
            "numbers = list(range(3000))\n"
            "order = {'id': 1, 'total': 3}\n"
            "for n in range(15_000):\n"
            "    found = 2999 in numbers\n"
            "    n = n + 1\n"
            "    size = len(numbers)\n"
            "for n in range(60_000):\n"
            "    body = json.dumps(order, indent=2)\n"
            "    n = hashlib.sha256(body.encode()).hexdigest()\n"))
        self.burn("run", "work.py")
        lines = self.profile("cpu")["files"]["work.py"]["lines"]
        first_loop = [lines.get(number, 0) for number in "4567"]
        self.assertGreater(lines["5"] / sum(first_loop), 0.9, lines)
        self.assertGreater(lines["9"], 2 * lines["10"], lines)

    def test_functions_called_in_a_loop(self):
        self.write("work.py", (
            "numbers = list(range(1000))\n"
            "def work(n):\n"
            "    found = 999 in numbers\n"
            "    return n + 1\n"
            "for n in range(40_000):\n"
            "    work(n)\n"))
        self.burn("run", "work.py")
        lines = self.profile("cpu")["files"]["work.py"]["lines"]
        self.assertGreater(lines["3"] / sum(lines.values()), 0.85, lines)

    def test_waiting_and_other_tracers(self):
        self.write("work.py", (
            "import sys, time\n"
            "for n in range(40):\n"
            "    sum(range(300_000))\n"
            "    time.sleep(0.005)\n"
            "def tracer(*_): return tracer\n"
            "sys.settrace(tracer)\n"
            "for n in range(200_000): n * n\n"
            "assert sys.gettrace() is tracer\n"))
        result = self.burn("run", "work.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.profile("cpu")["files"]["work.py"]["lines"]
        self.assertGreater(lines["3"], 10 * lines.get("4", 0), lines)  # line 4 only waits

    def test_dollars_on_a_machine(self):
        self.write("work.py", "for n in range(5_000_000): n * n\n")

        def dollars(*options):
            result = self.burn(*options, "work.py")
            self.assertEqual(result.returncode, 0, result.stderr)
            shown = re.search(r"cost-blame: \$([\d.,]+), from", result.stderr)[1]
            return float(shown.replace(",", "")), self.profile("cpu")["total"], result.stderr
        # m7i.large has 2 CPUs, so one CPU for an hour is half of its price.
        machines = self.burn("machines", "m7i.large").stdout
        half, whole = map(float, re.search(r"m7i\.large +([\d.]+) +([\d.]+)", machines).groups())
        self.assertAlmostEqual(half * 2, whole, places=3)
        shown, seconds, text = dollars("--machine", "m7i.large")
        self.assertAlmostEqual(shown / (seconds / 3600 * half * 1e6), 1, delta=0.02)
        self.assertIn("1,000,000 runs on m7i.large", text)

        self.shell("git", "config", "cost-blame.machine", "Standard_D2s_v5")
        self.shell("git", "config", "cost-blame.runs", "1e9")
        self.assertIn("1,000,000,000 runs on D2s_v5", dollars("--dollars")[2])
        self.assertIn("on AWS Lambda", dollars("--machine", "aws-lambda")[2])
        self.assertIn("d2as_v5", self.burn("machines", "das_v5").stdout)

        for options, problem in ((["--machine", "m7i.larg"], "Did you mean m7i.large"),
                                 (["--machine", "m7i.large", "--mem"], "do not work with --mem")):
            result = self.burn(*options, "work.py")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(problem, result.stderr)

    def test_each_kind_of_cost_has_its_own_colors(self):
        burn = load_tool()
        for ramps in (burn.RAMPS, burn.RAMPS_256):
            self.assertEqual(set(ramps), {"cpu", "mem", "dollars"})
            for ramp in ramps.values():
                self.assertEqual(len(ramp), 13)
                self.assertEqual(len(set(ramp)), 13)
            self.assertEqual(len({ramp[-1] for ramp in ramps.values()}), 3)
        with mock.patch.dict(os.environ, {"COLORTERM": ""}):
            painted = [burn.paint("x", 1, kind, True) for kind in burn.RAMPS]
        self.assertEqual([re.search(r"48;5;(\d+)", text)[1] for text in painted],
                         ["208", "226", "196"])

    def test_recognizes_the_computer(self):
        burn = load_tool()
        machines = burn.machines_by_key(burn.machine_groups(0.2))
        count = sum(len(sizes) for families in burn.machine_groups(0.2).values()
                    for sizes in families.values())
        self.assertEqual(len(machines), count)  # no two share a name
        for name, machine in machines.items():
            self.assertTrue(0.0001 < machine["hourly"] / machine["cpus"] < 0.5, name)
        for stand_in in burn.STAND_INS.values():
            self.assertIn(stand_in, machines)

        def recognize(files, answer=""):
            read = {"/sys/class/dmi/id/" + name: text for name, text in files.items()}
            with mock.patch.object(burn.sys, "platform", "linux"), \
                    mock.patch.object(burn, "read_first_line", lambda path: read.get(path, "")), \
                    mock.patch.object(burn, "ask_cloud", lambda path, header: answer), \
                    mock.patch("builtins.open", mock.mock_open(read_data=files.get("cpu", ""))):
                provider, name = burn.this_computer()
            return provider, burn.machine_key(name)
        self.assertEqual(recognize({"sys_vendor": "Amazon EC2", "product_name": "c7g.xlarge"}),
                         ("AWS", "c7g.xlarge"))
        self.assertEqual(recognize({"product_name": "Google Compute Engine"},
                                   "projects/1/machineTypes/n2-standard-8"),
                         ("Google Cloud", "n2-standard-8"))
        self.assertEqual(recognize({"chassis_asset_tag": "7783-7084-3265-9085-8269-3286-77"},
                                   "Standard_D4as_v5"), ("Azure", "d4as_v5"))
        self.assertEqual(recognize({"cpu": "model name\t: Intel(R) Core(TM) i5-14400\n"}),
                         ("PC", "core-i5-14400"))
        self.assertEqual(recognize({"cpu": "model name\t: AMD Ryzen 7 9700X 8-Core Processor\n"}),
                         ("PC", "ryzen-7-9700x"))
        self.assertNotIn(recognize({"cpu": "model name\t: Intel(R) Core(TM) i5-14400F\n"})[1],
                         machines)

    def test_shows_who_wrote_the_line(self):
        self.write("work.py", "for n in range(3_000_000): n * n\n")
        commit = self.shell("git", "rev-parse", "HEAD").stdout[:7]
        self.assertRegex(self.burn("work.py").stderr, commit + r" Ana +work\.py:1 +for n in")
        self.write("work.py", "a = 1\nfor n in range(3_000_000): n * n + a\n", commit=False)
        self.assertRegex(self.burn("work.py").stderr, r"------- uncommitted +work\.py:2 ")

    def test_script_arguments_exit_code_and_untracked_file(self):
        self.write("work.py", (
            "import sys\n"
            "for n in range(3_000_000): n * n\n"
            "sys.exit(int(sys.argv[2]))\n"), commit=False)
        result = self.burn("work.py", "--mem", "7")  # what comes after the program is for it
        self.assertEqual(result.returncode, 7)
        self.assertIn("untracked", result.stderr)
        self.assertIn("of CPU time", result.stderr)

    def test_script_that_uses_almost_no_cpu(self):
        self.write("work.py", "print('hi')\n")
        for options in ([], ["--dollars"], ["--mem"]):
            result = self.burn(*options, "work.py")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_map_lines_up_versions_and_keeps_removed_lines(self):
        self.write("work.py", "a = 1\nfor n in range(3_000_000): n * n\nb = 2\n")
        self.write("work.py", "new = 0\na = 1\nfor n in range(1_000_000): n + n  # </script>\nb = 2\n")
        result = self.burn("--commits", "2", "--yes", "work.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = self.map_data("work.py")
        self.assertEqual([row["number"] for row in data["rows"]], [1, 2, None, 3, 4])
        self.assertEqual(data["rows"][2]["code"], "for n in range(3_000_000): n * n")
        self.assertGreater(data["rows"][2]["cpu"][0], 0)
        self.assertIsNone(data["rows"][2]["cpu"][1])
        self.assertGreater(data["rows"][3]["cpu"][1], 0)

    def test_script_that_changes_folder(self):
        self.write("work.py", "import os\nos.chdir('/')\nfor n in range(1_000_000): n * n\n")
        result = self.burn("work.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("work.py:3", result.stderr)

    def test_page_break_characters_do_not_shift_lines(self):
        self.write("work.py", "a = 1\n\f\nfor n in range(1_000_000): n * n\n")
        self.assertIn("work.py:3", self.burn("work.py").stderr)
        self.burn("--commits", "1", "--yes", "work.py")
        costs = [row["cpu"][0] for row in self.map_data("work.py")["rows"]]
        self.assertEqual(len(costs), 3)
        self.assertGreater(costs[2], 0)

    def test_how_many_commits_to_measure(self):
        for number in range(5):
            self.write("app.py", f"for n in range(300_000): n + {number}\n")

        def measured(*arguments):
            result = self.burn("--commits", *arguments)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return int(re.search(r"Web page with (\d+) commit", result.stdout)[1])
        self.assertEqual(measured("--yes", "app.py", "7"), 3)
        self.assertEqual(measured("2", "--yes", "app.py"), 2)
        self.assertEqual(measured("--yes", "2", "app.py", "7"), 2)
        self.shell("git", "config", "cost-blame.commits", "4")
        self.assertEqual(measured("--yes", "app.py"), 4)
        self.assertEqual(measured("1", "--yes", "app.py"), 1)
        self.shell("git", "config", "cost-blame.commits", "lots")
        self.assertIn("cost-blame.commits is lots", self.burn("--commits", "--yes", "app.py").stderr)
        self.assertIn("between 1 and", self.burn("--commits", "0", "--yes", "app.py").stderr)
        self.assertIn("required", self.burn("--commits", "5").stderr)

    def test_a_plain_run_saves_a_heatmap_and_says_where(self):
        self.write("app.py", "total = sum(n * n for n in range(2_000_000))\n")
        result = self.burn("app.py")
        self.assertIn("Heatmap: ", result.stderr)
        page = result.stderr.split("Heatmap: ")[1].splitlines()[0]
        self.assertTrue(page.endswith(os.path.join(".git", "cost-blame", "run.html")), page)
        with open(page, encoding="utf-8") as source:
            self.assertIn("range(2_000_000)", source.read())
        self.assertFalse([name for name in os.listdir(self.folder.name) if name.endswith(".html")])

    def test_the_saved_heatmap_keeps_cpu_time_and_memory(self):
        self.write("app.py", "rows = [str(n) for n in range(300_000)]\n")
        self.burn("app.py")
        result = self.burn("--mem", "app.py")
        with open(result.stderr.split("Heatmap: ")[1].splitlines()[0], encoding="utf-8") as source:
            data = json.loads(re.search(r"^const DATA = (.*);$", source.read(), re.M).group(1))
        self.assertEqual(sorted(data["versions"][0]["total"]), ["cpu", "mem"])
        # After an edit, the old memory numbers no longer belong to these lines.
        self.write("app.py", "rows = [str(n) for n in range(200_000)]\n", commit=False)
        result = self.burn("app.py")
        with open(result.stderr.split("Heatmap: ")[1].splitlines()[0], encoding="utf-8") as source:
            data = json.loads(re.search(r"^const DATA = (.*);$", source.read(), re.M).group(1))
        self.assertEqual(list(data["versions"][0]["total"]), ["cpu"])

    def test_the_heatmap_in_the_terminal(self):
        slow = "for n in range(900_000): n * n\n"
        self.write("app.py", "a = 1\n" + slow)
        self.write("app.py", "a = 1\nprint('" + "日本語" * 40 + "', end='')\n" + slow)
        result = self.burn("app.py", "-commits", "2", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.split("\n")
        start = lines.index(next(line for line in lines if line.startswith("app.py  ")))
        rows = lines[start:start + 7]
        self.assertRegex(rows[2], r"^    1 a = 1 +– +– $")
        self.assertRegex(rows[3], r"^    2 print.*… +(–|[0-9.]+ ms) $")  # not in the first commit
        self.assertRegex(rows[4], r"^    3 for n in range.*★ \d+ ms +★ \d+ ms $")
        rows = [row for row in rows if "Not on a line" not in row]  # a sample while starting up
        self.assertRegex(rows[5], r"^      Whole run +\d+ ms +\d+ ms $")
        self.assertNotIn("\033", result.stdout)
        environment = {**os.environ, "FORCE_COLOR": "1", "COLUMNS": "50", "COLORTERM": ""}
        environment.pop("NO_COLOR", None)
        colored = subprocess.run([sys.executable, TOOL, "--commits", "2", "--yes", "app.py"], cwd=self.folder.name,
                                 env=environment, capture_output=True, text=True).stdout
        self.assertIn("48;5;208m", colored)  # orange, the highest heat for CPU
        narrow = re.sub(r"\033\[[\d;]*m", "", colored).split("\n")
        narrow = narrow[next(n for n, line in enumerate(narrow) if line.startswith("app.py  ")):]
        self.assertTrue(any("★" in line for line in narrow))
        for line in narrow[:6]:
            wide = sum(unicodedata.east_asian_width(character) == "W" for character in line)
            self.assertLessEqual(len(line) + wide, 50)

    def test_a_long_file_shows_its_big_nodes(self):
        filler = "".join(f"a{n} = {n}\n" for n in range(60))
        self.write("app.py", filler + "for n in range(900_000): n * n\n" + filler)
        result = self.burn("--commits", "--yes", "app.py")
        self.assertRegex(result.stdout, r"   61 for n in range.*★")
        # Usually 1. On a slow computer, a sample may also land on a line that ran only once.
        self.assertRegex(result.stdout, r"The [1-3] biggest of 121 lines\.")
        self.assertLess(result.stdout.count("\n"), 40)
        self.assertIn("put --commits first",
                      self.burn("app.py", "--commits", "5", "other.py").stderr)

    def test_a_rise_is_checked_before_it_is_announced(self):
        runs = os.path.join(self.folder.name, "runs")
        self.write("app.py", (
            "import os\n"
            f"open({runs!r}, 'a').write('.')\n"
            f"is_busy = os.path.getsize({runs!r}) == 2  # one slow run, as on a busy computer\n"
            "for n in range(4_000_000 if is_busy else 400_000):\n"
            "    n * n\n"))
        self.write("other.py", "# nothing to do with it\n")
        result = self.burn("--commits", "2", "--yes", "app.py")
        self.assertIn("No clear rise", result.stdout, result.stderr)
        self.assertNotIn("Biggest rise", result.stdout)
        self.assertIn(os.path.getsize(runs), range(4, 11))  # it stops once the two overlap
        with open(os.path.join(self.folder.name, ".git", "cost-blame", "history.json")) as source:
            totals = [entry["total"] for entry in json.load(source)]
        self.assertLess(max(totals), 3 * min(totals))  # the slow run is not in the heatmap
        self.write("app.py", "for n in range(400_000): n * n\n")
        self.write("app.py", "for n in range(400_000): n * n\nfor n in range(900_000): n + n\n")
        result = self.burn("--commits", "2", "--yes", "app.py")
        self.assertIn("mostly app.py:2", result.stdout, result.stderr)
        # The check runs older commits again, but the newest one is what `top` shows afterwards.
        self.write("app.py", "for n in range(400_000): n * n\nprint(1)\n")
        self.assertIn("mostly app.py:2", self.burn("--commits", "3", "--yes", "app.py").stdout)
        worktrees = self.shell("git", "worktree", "list").stdout.strip().split("\n")
        self.assertEqual(len(worktrees), 1)

    def test_versions_match(self):
        with open(os.path.join(os.path.dirname(TOOL), "pyproject.toml")) as source:
            version = re.search(r'^version = "(.*)"', source.read(), re.MULTILINE)[1]
        self.assertEqual(self.burn("--version").stdout, f"cost-blame {version}\n")
        for plugin in (".claude-plugin", ".codex-plugin"):
            with open(os.path.join(os.path.dirname(TOOL), plugin, "plugin.json")) as source:
                self.assertEqual(json.load(source)["version"], version)


class MemoryTest(RepoTest):
    """Without memray, as on a computer that cannot get it."""

    def setUp(self):
        super().setUp()
        self.home = os.devnull  # nothing can be stored there

    def shell(self, *command):
        environment = {**os.environ, "HOME": getattr(self, "home", os.environ["HOME"])}
        return subprocess.run(command, cwd=self.folder.name, capture_output=True, text=True,
                              env=environment)

    def check_short_spike(self, result):
        self.assertRegex(result.stderr, r"missed a short spike to 4[01]\.")  # 41 with that extra block
        self.assertEqual("the slow way" in result.stderr, sys.version_info >= (3, 11))

    def test_memory_finds_the_lines_holding_it(self):
        self.write("work.py", (
            "import time\n"
            "small = bytearray(20 * 1024 * 1024)\n"
            "large = bytearray(60 * 1024 * 1024)\n"
            "time.sleep(0.2)\n"))
        self.burn("run", "--mem", "work.py")
        lines = self.profile("mem")["files"]["work.py"]["lines"]
        self.assertAlmostEqual(lines["2"] / 1024 / 1024, 20, delta=0.5)
        self.assertAlmostEqual(lines["3"] / 1024 / 1024, 60, delta=0.5)

    def test_memory_that_is_freed_again_is_caught_or_reported(self):
        self.write("work.py", (
            "import time\n"
            "big = bytearray(40 * 1024 * 1024)\n"
            "time.sleep(0.2)\n"
            "del big\n"
            "time.sleep(0.2)\n"))
        self.burn("run", "--mem", "work.py")
        # Python may reserve one more 1 MB block for its own small objects while the program runs.
        self.assertAlmostEqual(self.profile("mem")["total"] / 1024 / 1024, 40, delta=2)
        self.write("work.py", "len(bytearray(40 * 1024 * 1024))\n")
        self.check_short_spike(self.burn("run", "--mem", "work.py"))

    def test_memory_leaves_the_program_alone(self):
        self.write("work.py", (
            "import os, signal, subprocess, sys, time\n"
            "kept = [bytearray(9_000_000) for n in range(6) if time.sleep(0.03) is None]\n"
            "child = subprocess.Popen(['sh', '-c', 'sleep 0.3; echo child ran'], stdout=-1)\n"
            "kept.append(bytearray(30_000_000)); time.sleep(0.1)  # a high point while it runs\n"
            "print(child.communicate()[0])\n"
            "try:\n"
            "    os.wait()\n"
            "except ChildProcessError:\n"
            "    print('no unknown children')\n"
            "sys.exit(3)\n"))
        result = self.burn("--mem", "work.py")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("child ran", result.stdout)
        self.assertIn("no unknown children", result.stdout)
        self.assertAlmostEqual(self.profile("mem")["files"]["work.py"]["lines"]["2"] / 1e6, 54, delta=1)


@unittest.skipUnless(sys.version_info >= (3, 11), "memray is only used from Python 3.11")
class MemrayTest(MemoryTest):
    def setUp(self):
        super().setUp()
        self.home = os.environ["HOME"]

    def check_short_spike(self, result):
        self.assertAlmostEqual(self.profile("mem")["total"] / 1024 / 1024, 40, delta=2)
        self.assertNotIn("the slow way", result.stderr)

    def test_sets_itself_up_once(self):
        self.write("work.py", "kept = bytearray(30_000_000)\n")
        with tempfile.TemporaryDirectory() as home:
            self.home = home
            first, second = self.burn("--mem", "work.py"), self.burn("--mem", "work.py")
            self.assertIn("setting up memory measuring", first.stderr)
            self.assertNotIn("setting up", second.stderr)
            for result in (first, second):
                self.assertIn("28.6 MB", result.stderr)
                self.assertNotIn("the slow way", result.stderr)
            folder = os.path.join(home, ".local", "share", "cost-blame")
            self.assertEqual(len(os.listdir(folder)), 1)

    def test_refuses_a_file_that_was_changed(self):
        burn = load_tool()

        def download(_address, path):
            with open(path, "wb") as output:
                output.write(b"something else")
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"HOME": home}), \
                mock.patch.object(burn, "download", download):
            with self.assertRaisesRegex(OSError, "not the file it should be"):
                burn.set_up_memray()
            self.assertEqual(os.listdir(os.path.dirname(burn.memray_folder())), [])

    def test_lines_inside_short_functions(self):
        self.write("work.py", (
            "a = [bytearray(9_000_000) for n in range(6)]\n"
            "b = (lambda: bytearray(30_000_000))()\n"
            "c = [\n"
            "    bytearray(5_000_000)\n"
            "    for n in range(2)]\n"))
        self.burn("--mem", "work.py")
        lines = self.profile("mem")["files"]["work.py"]["lines"]
        self.assertEqual([round(lines[number] / 1e6) for number in "124"], [54, 30, 10])

    def test_measuring_a_thread_does_not_slow_it_down(self):
        self.write("work.py", (
            "import threading, time\n"
            "def work():\n"
            "    started = time.thread_time()\n"
            "    for _ in range(40):\n"
            "        total = 0\n"
            "        for n in range(200_000):\n"
            "            total += n % 7\n"
            "    print('seconds', time.thread_time() - started)\n"
            "thread = threading.Thread(target=work)\n"
            "thread.start(); thread.join()\n"))
        result = self.burn("work.py")
        own_seconds = float(result.stdout.split("seconds")[1].split()[0])
        profile = self.profile("cpu")
        self.assertLess(profile["total"], own_seconds * 1.3, result.stderr)
        lines = profile["files"]["work.py"]["lines"]
        self.assertGreater(lines.get("6", 0) + lines.get("7", 0), own_seconds * 0.7, result.stderr)

    def test_the_program_gets_its_own_packages_and_threads_count(self):
        self.write("typing_extensions.py", "mine = True\n")
        self.write("work.py", (
            "import threading, typing_extensions\n"
            "print('mine', typing_extensions.mine)\n"
            "kept = []\n"
            "thread = threading.Thread(target=lambda: kept.append(bytearray(30_000_000)))\n"
            "thread.start(); thread.join()\n"))
        result = self.burn("--mem", "work.py")
        self.assertIn("mine True", result.stdout, result.stderr)
        self.assertAlmostEqual(self.profile("mem")["files"]["work.py"]["lines"]["4"] / 1e6, 30, delta=1)
        result = self.burn("--commits", "1", "--mem", "--yes", "work.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(self.map_data("work.py")["rows"][3]["mem"][0], 29e6)
