"""Run with: python3 -m unittest -v"""
import glob
import importlib.machinery
import importlib.util
import json
import os
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from collections import defaultdict
from unittest import mock

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "git-cost-blame")


def load_tool():
    loader = importlib.machinery.SourceFileLoader("cost_blame", TOOL)
    burn = importlib.util.module_from_spec(importlib.util.spec_from_loader("cost_blame", loader))
    loader.exec_module(burn)
    return burn


class RepoTest(unittest.TestCase):
    """Gives each test its own empty repo."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        # So that no test reads or changes the settings of whoever runs it.
        settings = tempfile.NamedTemporaryFile(delete=False)
        settings.close()
        self.addCleanup(os.unlink, settings.name)
        own_settings = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": settings.name})
        own_settings.start()
        self.addCleanup(own_settings.stop)
        self.shell("git", "init", "-q")

    def shell(self, *command):
        return subprocess.run(command, cwd=self.folder.name, capture_output=True, text=True)

    def burn(self, *arguments):
        return self.shell(sys.executable, TOOL, *arguments)

    def write(self, name, text, commit=True):
        with open(os.path.join(self.folder.name, name), "w") as output:
            output.write(text)
        if commit:
            self.shell("git", "add", name)
            self.shell("git", "-c", "user.name=Ana", "-c", "user.email=a@example.com",
                       "commit", "-qm", "add")

    def profile(self, kind):
        with open(os.path.join(self.folder.name, ".git", "cost-blame", kind + ".json")) as source:
            return json.load(source)

    def map_data(self, name):
        with open(os.path.join(self.folder.name, name + ".cost.html")) as source:
            page = source.read()
        self.assertEqual(page.count("</script>"), 1)
        return json.loads(page.split("const DATA = ")[1].split(";\nconst RAMP")[0])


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
        self.assertIn("missed a short spike to 40", result.stderr)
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
        self.assertAlmostEqual(self.profile("mem")["total"] / 1024 / 1024, 40, delta=1)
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
        self.assertAlmostEqual(self.profile("mem")["total"] / 1024 / 1024, 40, delta=1)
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


class CommitsTest(RepoTest):
    LOOP = "for n in range(500_000): n * n\n"

    def commits(self, *arguments):
        return self.burn("--commits", *arguments)

    def assert_cleaned_up(self, before):
        self.assertEqual(self.state(), before)
        worktrees = self.shell("git", "worktree", "list", "--porcelain").stdout
        self.assertEqual(worktrees.count("worktree "), 1, worktrees)
        self.assertEqual(os.listdir(self.temporary), [])

    def state(self):
        """Everything --commits must not change: files, branch and staged edits."""
        contents = {}
        for name in os.listdir(self.folder.name):
            if name != ".git" and not name.endswith(".cost.html"):
                with open(os.path.join(self.folder.name, name)) as source:
                    contents[name] = source.read()
        head = self.shell("git", "rev-parse", "--symbolic-full-name", "HEAD").stdout
        staged = self.shell("git", "diff", "--cached").stdout
        return contents, head, staged

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temporary = folder.name

    def shell(self, *command):
        environment = {**os.environ, "TMPDIR": getattr(self, "temporary", tempfile.gettempdir())}
        return subprocess.run(command, cwd=self.folder.name, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, env=environment)

    def test_measures_each_commit_and_leaves_the_checkout_alone(self):
        self.write("work.py", self.LOOP)
        self.write("work.py", "import sys\n" + self.LOOP)
        self.write("work.py", "import sys\n" + self.LOOP + "print(sys.argv[1])\n")
        self.write("staged.txt", "staged", commit=False)
        self.shell("git", "add", "staged.txt")
        self.write("work.py", "unfinished edit", commit=False)
        before = self.state()
        result = self.commits("3", "--yes", "--machine", "aws-lambda", "work.py", "hello")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("uncommitted edits are not included", result.stdout)
        self.assertIn("work.py.cost.html", result.stdout)
        data = self.map_data("work.py")
        commits = self.shell("git", "log", "--reverse", "--format=%h", "--abbrev=7").stdout.split()
        self.assertEqual([version["label"] for version in data["versions"]], commits)
        self.assertEqual([row["code"] for row in data["rows"]],
                         ["import sys", self.LOOP.strip(), "print(sys.argv[1])"])
        self.assertTrue(all(cost > 0 for cost in data["rows"][1]["cpu"]))
        self.assertEqual(data["machine"]["key"], "aws-lambda")
        self.assert_cleaned_up(before)

    def test_skips_commits_that_fail_or_lack_the_script(self):
        self.write("readme.txt", "no script yet")
        self.write("work.py", self.LOOP)
        self.write("work.py", self.LOOP + "raise ValueError('broken here')\n")
        self.write("work.py", self.LOOP + "print('fixed')\n")
        before = self.state()
        result = self.commits("10", "--yes", "work.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("skipped: work.py is not in this commit", result.stdout)
        self.assertIn("skipped: ValueError: broken here", result.stdout)
        self.assertIn("such as .env", result.stdout)
        self.assertEqual(len(self.map_data("work.py")["versions"]), 2)
        self.assert_cleaned_up(before)

    def test_nothing_measurable(self):
        self.write("work.py", "open('local-data.txt')\n")
        self.write("local-data.txt", "not in git", commit=False)
        before = self.state()
        result = self.commits("1", "--yes", "work.py")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FileNotFoundError", result.stdout)
        self.assertIn("no commit could be measured", result.stderr)
        self.assert_cleaned_up(before)

    def test_stopping_early_cleans_up(self):
        heartbeat = os.path.join(self.temporary, "heartbeat")
        # Its child must be stopped too.
        self.write("work.py", (
            "import subprocess\n"
            f"subprocess.run(['sh', '-c', 'while :; do echo >> {heartbeat}; sleep 0.1; done'])\n"))
        before = self.state()
        for stop_signal in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(stop_signal):
                process = subprocess.Popen(
                    [sys.executable, TOOL, "--commits", "1", "--yes", "work.py"],
                    cwd=self.folder.name, env={**os.environ, "TMPDIR": self.temporary},
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True,
                    # Background jobs ignore Ctrl-C. Undo that if the tests run in one.
                    preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
                self.addCleanup(process.wait)
                self.addCleanup(process.kill)
                deadline = time.time() + 20
                while not os.path.exists(heartbeat) and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(os.path.exists(heartbeat))
                if stop_signal == signal.SIGINT:
                    os.killpg(process.pid, stop_signal)  # what Ctrl-C does
                else:
                    process.send_signal(stop_signal)
                self.assertEqual(process.wait(timeout=20), 128 + stop_signal)
                os.remove(heartbeat)
                time.sleep(0.4)
                self.assertFalse(os.path.exists(heartbeat), "the program is still running")
                self.assert_cleaned_up(before)

    def test_refuses_to_run_without_a_yes(self):
        self.write("work.py", "open('ran.txt', 'w')\n")
        result = self.commits("1", "work.py")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--yes", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.folder.name, ".git", "cost-blame")))

    def test_refuses_code_from_the_current_checkout(self):
        # What `pip install -e` does: imports always find today's files.
        self.write("helper.py", self.LOOP)
        self.write("work.py", f"import sys\nsys.path.insert(0, {self.folder.name!r})\nimport helper\n")
        result = self.commits("1", "--yes", "work.py")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("loaded helper.py from your current checkout", result.stdout)

    def test_draws_the_most_expensive_file_even_before_it_existed(self):
        self.write("work.py", "print('start')\n")
        self.write("helper.py", self.LOOP)
        self.write("work.py", "import helper\n")
        result = self.commits("3", "--yes", "work.py")
        self.assertIn("Drawing helper.py, the most expensive file", result.stdout, result.stderr)
        costs = self.map_data("helper.py")["rows"][0]["cpu"]
        self.assertEqual(costs[:2], [None, 0])
        self.assertGreater(costs[2], 0)
        self.assertEqual(self.commits("1", "--yes", "--file", "work.py", "work.py").returncode, 0)
        self.assertEqual(self.map_data("work.py")["rows"][0]["code"], "import helper")

    def test_keeps_todays_script_and_follows_one_file(self):
        self.write("my lib.py", "def work():\n    for n in range(900_000): n * n\n")
        self.write("other.txt", "unrelated")
        self.write("my lib.py", "def work():\n    for n in range(300_000): n * n\n")
        self.write("other.txt", "unrelated again")
        self.write("bench.py", (
            "import runpy\n"
            "for n in range(300_000): n * n\n"
            "runpy.run_path('my lib.py')['work']()\n"), commit=False)
        before = self.state()
        result = self.commits("5", "--yes", "--file", "my lib.py", "bench.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = self.map_data("my lib.py")
        self.assertEqual(len(data["versions"]), 2)
        costs = [row["cpu"] for row in data["rows"] if "range" in row["code"]]
        self.assertGreater(costs[0][0], costs[1][1])
        with open(os.path.join(self.folder.name, ".git", "cost-blame", "history.json")) as source:
            for entry in json.load(source):
                self.assertNotIn("bench.py", entry["files"])
        self.assert_cleaned_up(before)
        self.shell("git", "add", "bench.py")
        self.shell("git", "-c", "user.name=Ana", "-c", "user.email=a@example.com",
                   "commit", "-qm", "bench")
        self.assertIn("add --keep-script", self.commits("5", "--yes", "bench.py").stdout)
        result = self.commits("5", "--yes", "--keep-script", "bench.py")
        self.assertNotIn("skipped", result.stdout)

    def test_memory_module_and_hooks(self):
        hook = os.path.join(self.folder.name, ".git", "hooks", "post-checkout")
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        with open(hook, "w") as output:
            output.write(f"#!/bin/sh\ntouch '{self.temporary}/hook-ran'\n")
        os.chmod(hook, 0o755)
        self.write("work.py", "kept = bytearray(20 * 1024 * 1024)\n" + self.LOOP)
        before = self.state()
        result = self.commits("1", "--mem", "--yes", "-m", "work")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rows = self.map_data("work.py")["rows"]
        self.assertAlmostEqual(rows[0]["mem"][0] / 1024 / 1024, 20, delta=0.5)
        self.assertGreater(rows[1]["cpu"][0], 0)
        self.assert_cleaned_up(before)

    def test_works_from_a_subfolder(self):
        os.mkdir(os.path.join(self.folder.name, "app"))
        self.write("app/data.txt", "data")
        self.write("app/work.py", "open('data.txt')\n" + self.LOOP)
        result = subprocess.run([sys.executable, TOOL, "--commits", "1", "--yes", "work.py"],
                                cwd=os.path.join(self.folder.name, "app"),
                                capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def needs(program):
    return unittest.skipUnless(shutil.which(program), f"{program} is not installed")


class OtherLanguagesTest(RepoTest):
    """Each program has a slow line inside a library or loop, next to cheap ones."""

    def write(self, name, text):
        os.makedirs(os.path.dirname(os.path.join(self.folder.name, name)), exist_ok=True)
        super().write(name, text, commit=False)

    def commit(self, message):
        self.shell("git", "add", ".")
        self.shell("git", "-c", "user.name=Ana", "-c", "user.email=a@example.com",
                   "commit", "-qm", message)

    def lines_of(self, path):
        return self.profile("cpu")["files"][path]["lines"]

    def share(self, path, line_number):
        lines = self.lines_of(path)
        return lines.get(str(line_number), 0) / sum(lines.values())

    SHOP_JS = (
        "const { spin } = require('slowlib');\n"
        "const order = { id: 1 };\n"
        "let sum = 0;\n"
        "for (let i = 0; i < 60_000; i++) {\n"
        "  sum += JSON.stringify(order).length;\n"
        "  sum += spin(600);\n"
        "}\n")
    SLOWLIB = (
        "\n\nexports.spin = function spin(n) {\n"
        "  let x = 0;\n"
        "  for (let i = 0; i < n; i++) x += Math.sqrt(i ^ x);\n"
        "  return x;\n"
        "};\n")

    def write_shop_js(self):
        os.makedirs(os.path.join(self.folder.name, "node_modules", "slowlib"))
        self.write("node_modules/slowlib/index.js", self.SLOWLIB)
        self.write("package.json", "{}")
        self.write(".gitignore", "node_modules/\n")
        self.write("shop.js", self.SHOP_JS)

    @needs("node")
    def test_node_bills_a_library_to_the_line_that_called_it(self):
        self.write_shop_js()
        result = self.burn("run", "shop.js")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.profile("cpu")["files"]), ["shop.js"])
        self.assertGreater(self.share("shop.js", 6), 0.75, self.lines_of("shop.js"))

    @needs("node")
    def test_node_does_not_count_waiting(self):
        self.write("wait.js", (
            "let sum = 0;\n"
            "for (let i = 0; i < 3e8; i++) sum += i % 7;\n"
            "Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 700);\n"
            "require('node:child_process').execFileSync('sleep', ['0.7']);\n"
            "process.exit(3);\n"))
        result = self.burn("run", "node", "wait.js")
        self.assertEqual(result.returncode, 3, result.stderr)
        # Starting `sleep` costs real CPU time. Were waiting counted, line 2 would be under 0.35.
        self.assertGreater(self.share("wait.js", 2), 0.7, self.lines_of("wait.js"))

    @needs("node")
    def test_node_names_the_first_line_of_a_long_call(self):
        self.write("folder 😀/long.js", (
            "const text = 'a'.repeat(3e6) + 'b';\n"
            "let found = 0;\n"
            "for (let i = 0; i < 400; i++) {\n"
            "  found += text.lastIndexOf(\n"
            "    'b',\n"
            "    Number('2999999'));\n"
            "}\n"))
        result = self.burn("run", "node", "folder 😀/long.js")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(self.share("folder 😀/long.js", 4), 0.8,
                           self.lines_of("folder 😀/long.js"))

    @needs("node")
    def test_node_places_nearly_all_of_the_time(self):
        self.write("util.mjs", (
            "export function heavy(size) {\n"
            "  let sum = 0;\n"
            "  for (let i = 0; i < size; i++) {\n"
            "    sum += Math.sqrt(i) % 3;\n"
            "  }\n"
            "  return sum;\n"
            "}\n"))
        self.write("app.mjs", (
            "import { heavy } from './util.mjs';\n"
            "let sum = 0;\n"
            "for (let i = 0; i < 6000; i++) sum += heavy(20_000);\n"))
        self.write("first.mjs", "")
        result = self.burn("run", "node", "--import", "./first.mjs", "app.mjs")
        self.assertEqual(result.returncode, 0, result.stderr)
        measured = self.profile("cpu")
        placed = sum(sum(file["lines"].values()) for file in measured["files"].values())
        self.assertGreater(placed, 0.75 * measured["total"], measured)
        self.assertGreater(self.share("util.mjs", 4), 0.6, self.lines_of("util.mjs"))

    def test_node_late_samples_do_not_take_time_from_reading_files(self):
        def tick(activity, milliseconds, line):
            return {"activity": activity, "elapsed": milliseconds * 1000, "state": 0, "calls": [line]}
        # On a busy computer two samples arrived 100 ms late, because the program waited for a CPU.
        log = mock.Mock(files=set(), ticks=(
            [tick("running", 1, "loop")] * 98 + [tick("running", 100, "loop")] * 2 +
            [tick("in system", 300, "read")]))
        charged = defaultdict(float)
        reader = mock.Mock(total=0.4, source_files=set())
        reader.charge = lambda calls, seconds: charged.__setitem__(calls[0], charged[calls[0]] + seconds)
        load_tool().charge_v8_logs([log], 0.4, reader)
        self.assertAlmostEqual(charged["read"], 0.296, places=3)
        self.assertAlmostEqual(charged["loop"], 0.104, places=3)

    @needs("node")
    def test_node_bills_reading_files(self):
        self.write("read.js", (
            "const fs = require('fs'), path = require('os').tmpdir() + '/cost-blame-test-' + process.pid;\n"
            "fs.writeFileSync(path, Buffer.alloc(2e7));\n"
            "for (let i = 0; i < 100; i++) fs.readFileSync(path);\n"
            "fs.unlinkSync(path);\n"))
        result = self.burn("run", "node", "read.js")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(self.lines_of("read.js")["3"], 0.5 * self.profile("cpu")["total"])

    @needs("node")
    def test_node_follows_source_maps_to_typescript(self):
        self.write("shop.ts", "// one\n// two\nlet sum: number = 0;\n\n"
                              "for (let i = 0; i < 3e8; i++) sum += i % 7;\n")
        self.write("shop.js", '"use strict";\nlet sum = 0;\n'
                              "for (let i = 0; i < 3e8; i++) sum += i % 7;\n"
                              "//# sourceMappingURL=shop.js.map\n")
        self.write("shop.js.map", json.dumps(
            {"version": 3, "sources": ["shop.ts"], "names": [], "mappings": ";AAEA;AAEA"}))
        result = self.burn("run", "node", "shop.js")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(self.share("shop.ts", 5), 0.95)

    @needs("node")
    def test_commits_with_node_leaves_installed_packages_alone(self):
        self.write_shop_js()
        self.commit("Slow")
        self.write("shop.js", self.SHOP_JS.replace("spin(600)", "spin(6)"))
        self.commit("Fast")
        self.write("shop.js", "require('fs').rmSync('node_modules', { recursive: true });\n"
                              + self.SHOP_JS)
        self.commit("Deletes its packages")
        result = self.burn("--commits", "3", "--yes", "node", "shop.js")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skipped: Error: Cannot find module 'slowlib'", result.stdout)
        with open(os.path.join(self.folder.name, "node_modules/slowlib/index.js")) as source:
            self.assertEqual(source.read(), self.SLOWLIB)
        versions = self.map_data("shop.js")["versions"]
        self.assertEqual([version["subject"] for version in versions], ["Slow", "Fast"])
        self.assertGreater(versions[0]["total"]["cpu"], 2 * versions[1]["total"]["cpu"])

    SHOP_GO = (
        "package main // shop\n"
        "\n"
        "import (\n"
        '\t"os"\n'
        '\t"sort"\n'
        ")\n"
        "\n"
        "const text = `\n"
        "func main() { os.Exit(9) }\n"
        "`\n"
        "\n"
        "func main() {\n"
        "\ttotal := 0\n"
        "\tfor i := 0; i < 400; i++ {\n"
        "\t\tlist := make([]int, 20000)\n"
        "\t\tfor j := range list { list[j] = (j * 7919) % 20011 }\n"
        "\t\tsort.Ints(list)\n"
        "\t\ttotal += list[0] + len(text)\n"
        "\t}\n"
        "\tos.Exit(len(os.Args) - 1)\n"
        "}\n")

    @needs("go")
    def test_go(self):
        self.write("go.mod", "module example.com/shop\n\ngo 1.21\n")
        self.write("main.go", self.SHOP_GO)
        self.commit("Sort")
        self.write("main.go", self.SHOP_GO.replace("\t\tsort.Ints(list)\n", "\t\tsort.Ints(list[:9])\n"))
        self.commit("Sort less")
        result = self.burn("run", "go", "run", ".", "one", "two")
        self.assertEqual(result.returncode, 2, result.stderr)
        result = self.burn("--commits", "2", "--yes", "go", "run", ".")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.shell("git", "status", "--porcelain").stdout,
                         "?? main.go.cost.html\n")
        slowest = max(self.map_data("main.go")["rows"], key=lambda row: row["cpu"][0] or 0)
        self.assertIn("sort.Ints(list)", slowest["code"])

    @needs("go")
    def test_go_counts_work_before_main_and_ignores_trimpath(self):
        self.write("go.mod", "module shop\n\ngo 1.21\n")
        self.write("main.go", (
            "package main\n\nimport \"os\"\n\nvar early = spin(600_000_000)\n\n"
            "func spin(size int) int {\n\tsum := 0\n\tfor n := 0; n < size; n++ {\n"
            "\t\tsum += n % 7\n\t}\n\treturn sum\n}\n\n"
            "func main() {\n\tif early+spin(300_000_000) == 0 {\n\t\tos.Exit(1)\n\t}\n}\n"))
        result = self.burn("run", "go", "run", "-trimpath", ".")
        self.assertEqual(result.returncode, 0, result.stderr)
        placed = sum(self.lines_of("main.go").values())
        self.assertGreater(placed, 0)
        self.assertGreater(self.profile("cpu")["total"], 1.8 * placed)
        self.assertIn("not on a line of your files", result.stderr)

    @needs("go")
    def test_go_benchmarks_need_a_fixed_amount_of_work(self):
        self.write("go.mod", "module example.com/shop\n\ngo 1.21\n")
        self.write("shop_test.go", (
            "package shop\n\n"
            'import (\n\t"sort"\n\t"testing"\n)\n\n'
            "func BenchmarkSort(b *testing.B) {\n"
            "\tfor i := 0; i < b.N; i++ {\n"
            "\t\tlist := make([]int, 20000)\n"
            "\t\tfor j := range list { list[j] = (j * 7919) % 20011 }\n"
            "\t\tsort.Ints(list)\n"
            "\t}\n"
            "}\n"))
        result = self.burn("run", "go", "test", "-bench=.")
        self.assertIn("-benchtime=", result.stderr)
        self.assertNotEqual(result.returncode, 0)
        result = self.burn("run", "go", "test", "-bench=.", "-benchtime=300x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(self.share("shop_test.go", 12), 0.7)

    @needs("cargo")
    def test_rust(self):
        os.makedirs(os.path.join(self.folder.name, "src"))
        self.write("Cargo.toml", '[package]\nname = "shop"\nversion = "0.1.0"\nedition = "2021"\n'
                                 "[profile.release]\nstrip = true\n")
        self.write("src/main.rs", (
            "fn work() -> u64 {\n"
            "    let mut total = 0;\n"
            "    for i in 0..600u64 {\n"
            "        let mut list: Vec<u64> = (0..20_000).map(|n| (n * 7919 + i) % 20_011).collect();\n"
            "        list.sort();\n"
            "        total += list[0];\n"
            "    }\n"
            "    total\n"
            "}\n"
            "fn main() {\n"
            "    let other = std::thread::spawn(work);\n"
            "    std::thread::sleep(std::time::Duration::from_millis(700));\n"
            "    let total = work() + other.join().unwrap();\n"
            "    std::process::exit((total > 0) as i32 + 4);\n"
            "}\n"))
        result = self.burn("run", "cargo", "run")
        self.assertIn(result.returncode, (4, 5), result.stderr)
        self.assertGreater(self.share("src/main.rs", 5), 0.6, self.lines_of("src/main.rs"))
        self.assertLess(self.lines_of("src/main.rs").get("12", 0), 0.02)
        self.assertEqual(self.shell("git", "status", "--porcelain").stdout,
                         "?? Cargo.toml\n?? src/\n")


class SafetyTest(RepoTest):
    """--commits must run the commit's code, and must not change anything of the user's."""

    COMMAND = ["--commits", "2", "--yes"]

    def commit(self, message):
        self.shell("git", "add", ".")
        self.shell("git", "-c", "user.name=Ana", "-c", "user.email=a@example.com",
                   "commit", "-qm", message)

    def write(self, name, text):
        os.makedirs(os.path.dirname(os.path.join(self.folder.name, name)), exist_ok=True)
        super().write(name, text, commit=False)

    def read(self, name):
        with open(os.path.join(self.folder.name, name)) as source:
            return source.read()

    def seen(self):
        """What the programs reported, through a file outside the repo."""
        with open(self.report) as source:
            return source.read().split()

    def without_checks(self, seen, count):
        """--commits runs two neighbours again, swapping turns, if one looked more expensive."""
        first, checks = seen[:count], seen[count:]
        if checks:
            turns = [[old, new, new, old] * 2 for old, new in zip(first, first[1:])]
            self.assertIn(checks, [turn[:len(checks)] for turn in turns])
        return first

    def setUp(self):
        super().setUp()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        self.outside = outside.name
        self.report = os.path.join(self.outside, "report.txt")

    def test_staged_changes_survive_git_variables(self):
        self.write("app.py", "for n in range(300_000): n * n\n")
        self.commit("One")
        self.write("app.py", "for n in range(400_000): n * n\n")
        self.commit("Two")
        self.write("new.py", "1\n")
        self.shell("git", "add", "new.py")
        index = os.path.join(self.folder.name, ".git", "index")
        result = subprocess.run(
            [sys.executable, TOOL, *self.COMMAND, "app.py"], cwd=self.folder.name,
            capture_output=True, text=True, env={**os.environ, "GIT_INDEX_FILE": index})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("A  new.py", self.shell("git", "status", "--porcelain").stdout)

    def test_keep_script_does_not_write_through_a_link(self):
        precious = os.path.join(self.outside, "precious.py")
        with open(precious, "w") as output:
            output.write("PRECIOUS = 1\n")
        os.symlink(precious, os.path.join(self.folder.name, "bench.py"))
        self.write("app.py", "for n in range(300_000): n * n\n")
        self.commit("One")
        os.remove(os.path.join(self.folder.name, "bench.py"))
        self.write("bench.py", "import app\n")
        self.commit("Two")
        result = self.burn(*self.COMMAND, "--keep-script", "bench.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(precious) as source:
            self.assertEqual(source.read(), "PRECIOUS = 1\n")

    def test_an_earlier_result_is_not_shown_as_new(self):
        self.write("app.py", (
            "import os, sys\n"
            "for n in range(500_000): n * n\n"
            "if len(sys.argv) > 1: os._exit(0)\n"))
        self.commit("One")
        self.assertEqual(self.burn("--commits", "1", "--yes", "app.py").returncode, 0)
        result = self.burn("--commits", "1", "--yes", "app.py", "quit")
        self.assertIn("it ended before it could be measured", result.stdout)
        self.assertNotEqual(result.returncode, 0)

    def test_the_current_folder_variable_points_at_the_copy(self):
        self.write("app.py", (
            "import os\n"
            "for n in range(300_000): n * n\n"
            "open(os.path.join(os.environ['PWD'], 'written.txt'), 'w')\n"))
        self.commit("One")
        result = self.burn("--commits", "1", "--yes", "app.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.folder.name, "written.txt")))

    def test_vendored_code_of_today_is_refused(self):
        self.write("vendor/shop.py", "1\n")
        self.write("app.py", "import shop\nfor n in range(300_000): n * n\n")
        self.commit("One")
        result = subprocess.run(
            [sys.executable, TOOL, "--commits", "1", "--yes", "app.py"], cwd=self.folder.name,
            capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": os.path.join(self.folder.name, "vendor")})
        self.assertIn("from your current checkout", result.stdout)

    @needs("node")
    def test_node_workspaces_and_packages(self):
        self.write("package.json", '{"workspaces": ["packages/*"]}')
        self.write(".gitignore", "node_modules\n")
        self.write("packages/lib/package.json", '{"name": "lib"}')
        self.write("node_modules/dep/index.js", "exports.n = 1;\n")
        os.symlink("../packages/lib", os.path.join(self.folder.name, "node_modules", "lib"))
        self.write("app.js", (
            "const fs = require('fs'), dep = require('dep'), lib = require('lib');\n"
            f"fs.appendFileSync({json.dumps(self.report)}, lib.name + ' ');\n"
            "for (let i = 0; i < 3e7; i++) dep.n += i % 3;\n"
            "fs.writeFileSync('node_modules/dep/index.js', 'broken');\n"
            "fs.writeFileSync('node_modules/lib/index.js', 'broken');\n"))
        self.write("packages/lib/index.js", "exports.name = 'old';\n")
        self.commit("One")
        self.write("packages/lib/index.js", "exports.name = 'new';\n")
        self.commit("Two")
        result = self.burn(*self.COMMAND, "app.js")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.without_checks(self.seen(), 2), ["old", "new"])
        self.assertEqual(self.read("packages/lib/index.js"), "exports.name = 'new';\n")
        self.assertEqual(self.read("node_modules/dep/index.js"), "exports.n = 1;\n")

    @needs("cargo")
    def test_rust_always_runs_the_right_version(self):
        def program(name):
            return (
                "use std::io::Write;\n"
                "fn main() {\n"
                "    let mut file = std::fs::OpenOptions::new().append(true).create(true)\n"
                f"        .open({json.dumps(self.report)}).unwrap();\n"
                f'    write!(file, "{name} ").unwrap();\n'
                "    let mut n = 1u64;\n"
                "    for i in 0..90_000_000u64 { n = std::hint::black_box(n ^ i); }\n"
                "}\n")
        self.write("Cargo.toml", '[package]\nname = "shop"\nversion = "0.1.0"\nedition = "2021"\n')
        for name in ("one", "two", "one-again"):
            self.write("src/main.rs", program(name))
            self.commit(name)
        self.write("src/main.rs", program("edited"))
        manifest = os.path.join(self.folder.name, "Cargo.toml")
        result = self.burn("--commits", "3", "--yes", "cargo", "run", "--manifest-path", manifest)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.burn("run", "cargo", "run")
        self.assertEqual(result.returncode, 0, result.stderr)
        seen = self.seen()
        self.assertEqual(self.without_checks(seen[:-1], 3), ["one", "two", "one-again"])
        self.assertEqual(seen[-1], "edited")
        self.assertIn("src/main.rs", self.profile("cpu")["files"])
        self.assertFalse(os.path.exists(os.path.join(self.folder.name, "Cargo.lock")))


SLOW_SHOP = (
    "seen = []\n"
    "for n in range(60_000):\n"
    "    if n % 3000 not in seen:\n"
    "        seen.append(n % 3000)\n"
    "print(len(seen))\n")
FAST_SHOP = SLOW_SHOP.replace("[]", "set()").replace("append", "add")


class CompareTest(RepoTest):
    def compare(self, *arguments):
        return self.burn("compare", "--yes", "--runs=5", *arguments)

    def test_a_real_improvement(self):
        self.write("shop.py", SLOW_SHOP)
        self.write("shop.py", FAST_SHOP, commit=False)
        result = self.compare("python", "shop.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CHEAPER", result.stdout)
        self.assertIn("exactly the same", result.stdout)
        self.assertIn("shop.py:3", result.stdout)
        worktrees = self.shell("git", "worktree", "list").stdout.strip().split("\n")
        self.assertEqual(len(worktrees), 1)
        result = self.compare("--with", "HEAD", "nothing.py")
        self.assertIn("no such script", result.stderr)

    def test_a_change_that_does_nothing_and_one_that_is_wrong(self):
        self.write("shop.py", SLOW_SHOP)
        self.write("shop.py", SLOW_SHOP + "# a comment\n", commit=False)
        self.assertIn("NO CLEAR DIFFERENCE", self.compare("shop.py").stdout)
        self.write("shop.py", FAST_SHOP.replace("3000", "2000"), commit=False)
        self.assertIn("WARNING: they print different things", self.compare("shop.py").stdout)

    def test_a_new_benchmark_runs_on_the_old_code(self):
        self.write("shop.py", SLOW_SHOP)
        self.write("shop.py", FAST_SHOP, commit=False)
        self.write("bench.py", "import shop\n", commit=False)
        result = self.compare("bench.py")
        self.assertIn("CHEAPER", result.stdout, result.stderr)
        self.assertIn("both used today's copy", result.stdout)

    def test_nothing_to_compare(self):
        self.write("shop.py", SLOW_SHOP)
        self.assertIn("the same as in HEAD", self.compare("shop.py").stderr)
        self.write("shop.py", FAST_SHOP, commit=False)
        self.assertIn("no such commit", self.compare("--with=--output=x", "shop.py").stderr)

    def test_uses_the_projects_own_python(self):
        environment = os.path.join(self.folder.name, ".venv")
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", environment], check=True)
        packages = glob.glob(os.path.join(environment, "lib", "python*", "site-packages"))[0]
        with open(os.path.join(packages, "only_here.py"), "w") as output:
            output.write("n = 300_000\n")
        self.write("app.py", "import only_here\nfor n in range(only_here.n): n * n\n")
        for command in (["app.py"], ["python", "app.py"]):
            result = self.burn("run", *command)
            self.assertEqual(result.returncode, 0, result.stderr)
        result = self.burn("--commits", "1", "--yes", "python3", "app.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ScriptsAndAgentsTest(RepoTest):
    """What other programs build on: JSON, the pull-request check and the setup of coding agents."""

    def test_json_has_nothing_else_on_standard_output(self):
        self.write("shop.py", "print('noise')\n" + SLOW_SHOP)
        result = self.burn("--json", "shop.py")
        measured = json.loads(result.stdout)
        self.assertIn("noise", result.stderr)
        self.assertEqual(measured["unit"], "seconds")
        costliest = measured["lines"][0]
        self.assertEqual((costliest["path"], costliest["author"]), ("shop.py", "Ana"))
        self.assertGreater(costliest["share"], 0.5)
        self.write("shop.py", "print('noise')\n" + FAST_SHOP)
        compared = json.loads(self.burn(
            "compare", "--json", "--yes", "--with", "HEAD~1", "shop.py").stdout)
        self.assertEqual((compared["verdict"], compared["same_output"]), ("cheaper", True))
        self.assertLess(compared["change"], -0.3)
        past = json.loads(self.burn("--commits", "2", "--json", "--yes", "shop.py").stdout)
        self.assertEqual(len(past["commits"]), 2)
        self.assertTrue(os.path.isfile(past["page"]))

    def test_json_when_the_program_fails(self):
        self.write("bad.py", "raise SystemExit(3)\n")
        self.assertEqual(self.burn("--json", "bad.py").returncode, 3)
        result = self.burn("--json", "nothing.py")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("no such script", result.stderr)

    def check_pull_request(self, **settings):
        summary = os.path.join(self.folder.name, ".git", "summary.md")
        checker = os.path.join(os.path.dirname(TOOL), "tools", "check_pull_request.py")
        result = subprocess.run(
            [sys.executable, checker], cwd=self.folder.name, capture_output=True, text=True,
            env={**os.environ, "GITHUB_STEP_SUMMARY": summary, "COST_BLAME_RUN": "python shop.py",
                 **settings})
        with open(summary, encoding="utf-8") as source:
            return result, source.read()

    def test_the_pull_request_check(self):
        self.write("shop.py", FAST_SHOP)
        self.write("shop.py", SLOW_SHOP)
        result, summary = self.check_pull_request()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"::warning file=shop.py,line=\d+,title=")
        self.assertIn("More expensive to run", summary)
        result, _ = self.check_pull_request(COST_BLAME_FAIL="true")
        self.assertEqual(result.returncode, 1)
        self.write("shop.py", FAST_SHOP)
        result, summary = self.check_pull_request(COST_BLAME_FAIL="true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Cheaper to run", summary)

    def test_setup_adds_it_to_the_agents_that_are_there(self):
        home = os.path.join(self.folder.name, "home")
        programs = os.path.join(home, "programs")
        os.makedirs(programs)
        os.makedirs(os.path.join(home, ".cursor"))
        log = os.path.join(home, "log.txt")
        for name, exit_code in (("claude", 0), ("gemini", 1)):
            with open(os.path.join(programs, name), "w") as output:
                output.write(f'#!/bin/sh\necho "{name} $*" >> "{log}"\nexit {exit_code}\n')
            os.chmod(output.name, 0o755)
        settings_path = os.path.join(home, ".cursor", "mcp.json")
        with open(settings_path, "w") as output:
            output.write('{"mcpServers": {"other": {"command": "x"}}, "kept": 1}')
        os.chmod(settings_path, 0o600)
        environment = {**os.environ, "HOME": home, "PATH": programs + ":/usr/bin:/bin"}

        def setup(*arguments):
            return subprocess.run([sys.executable, TOOL, "setup", *arguments], env=environment,
                                  cwd=self.folder.name, capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL)
        asked = setup()
        self.assertIn("add --yes", asked.stderr)
        self.assertFalse(os.path.exists(log))  # nothing happens before a yes
        result = setup("--yes")
        self.assertIn("Claude: ready", result.stdout)
        self.assertIn("Gemini: did not work", result.stdout)
        self.assertIn("Cursor: ready", result.stdout)
        self.assertNotIn("Codex", result.stdout)
        self.assertEqual(result.returncode, 1)
        with open(log) as source:
            self.assertIn("claude plugin install cost-blame@cost-blame", source.read())
        with open(settings_path) as source:
            settings = json.load(source)
        self.assertEqual((settings["kept"], sorted(settings["mcpServers"])), (1, ["cost-blame", "other"]))
        self.assertEqual(os.stat(settings_path).st_mode & 0o777, 0o600)
        with open(settings_path, "w") as output:
            output.write("{ not JSON")
        self.assertIn("was not changed", setup("--yes").stdout)
        with open(settings_path) as source:
            self.assertEqual(source.read(), "{ not JSON")

    def test_every_file_has_the_same_version(self):
        version = load_tool().VERSION
        folder = os.path.dirname(TOOL)
        for name in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "server.json",
                     "gemini-extension.json"):
            with open(os.path.join(folder, name)) as source:
                found = json.load(source)
            self.assertEqual(found["version"], version, name)
            for package in found.get("packages", []):
                self.assertEqual(package["version"], version, name)
        for name, text in (("pyproject.toml", f'version = "{version}"'), ("CHANGELOG.md", f"## {version}")):
            with open(os.path.join(folder, name), encoding="utf-8") as source:
                self.assertIn(text, source.read(), name)


class MachineChoiceTest(RepoTest):
    """The machine is asked for once, and then used for every dollar figure."""

    def chosen(self):
        return self.shell("git", "config", "--get", "cost-blame.machine").stdout.strip()

    def answer_at_a_terminal(self, answers, *arguments):
        """Runs cost-blame as somebody at a keyboard would, and returns what it showed."""
        import pty
        main, other = pty.openpty()
        process = subprocess.Popen([sys.executable, TOOL, *arguments], cwd=self.folder.name,
                                   stdin=other, stdout=other, stderr=other, close_fds=True)
        os.close(other)
        os.write(main, answers.encode())
        shown = b""
        while True:
            try:
                part = os.read(main, 4096)
            except OSError:
                part = b""
            if not part:
                break
            shown += part
        process.wait(timeout=30)
        os.close(main)
        return shown.decode("utf-8", "replace")

    def test_asks_once_and_then_uses_it_everywhere(self):
        self.write("shop.py", SLOW_SHOP)
        self.assertNotIn("$", self.burn("shop.py").stderr)  # nobody to ask, nothing chosen
        self.assertEqual(self.chosen(), "")
        shown = self.answer_at_a_terminal("m7i.lage\nm7i.large\n", "shop.py")
        self.assertIn("Which machine does your code run on?", shown)
        self.assertIn("Did you mean m7i.large", shown)
        self.assertRegex(shown, r"cost-blame: \$[\d.,]+, from")
        self.assertEqual(self.chosen(), "m7i.large")
        self.assertNotIn("Which machine", self.answer_at_a_terminal("", "shop.py"))
        self.assertIn("m7i.large", self.burn("shop.py").stderr)
        self.assertIn("dollars", json.loads(self.burn("--json", "shop.py").stdout))
        self.write("shop.py", FAST_SHOP, commit=False)
        compared = self.burn("compare", "--yes", "shop.py")
        self.assertIn("In dollars: $", compared.stdout, compared.stderr)
        self.burn("--commits", "1", "--yes", "shop.py")
        self.assertTrue(self.map_data("shop.py")["dollarsAsked"])

    def test_enter_keeps_this_computer_and_none_means_no_dollars(self):
        self.write("shop.py", SLOW_SHOP)
        self.answer_at_a_terminal("\n", "machine")
        self.assertEqual(self.chosen(), load_tool().default_machine()[0])
        self.assertEqual(self.burn("machine", "none").returncode, 0)
        self.assertNotIn("$", self.burn("shop.py").stderr)
        self.assertNotIn("Which machine", self.answer_at_a_terminal("", "shop.py"))
        self.assertIn("there is no price", self.burn("machine", "abacus").stderr)
        self.assertEqual(self.chosen(), "none")


class McpTest(RepoTest):
    MODERN = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
              "io.modelcontextprotocol/clientCapabilities": {}}

    def setUp(self):
        super().setUp()
        self.server = subprocess.Popen(
            [sys.executable, TOOL, "mcp"], cwd=self.folder.name, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop)

    def stop(self):
        self.server.stdin.close()  # how a client says goodbye
        self.assertEqual(self.server.wait(timeout=30), 0)
        self.assertEqual(self.server.stdout.read(), "")
        self.server.stdout.close()
        self.server.stderr.close()

    def send(self, message):
        self.server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.server.stdin.flush()

    def receive(self):
        message = json.loads(self.server.stdout.readline())
        self.assertEqual(message["jsonrpc"], "2.0")
        return message

    def ask(self, method, parameters=None, request_id=1):
        self.send({"id": request_id, "method": method, "params": parameters or {}})
        answer = self.receive()
        self.assertEqual(answer["id"], request_id)
        return answer

    def call(self, tool, **arguments):
        return self.ask("tools/call", {"name": tool, "arguments": arguments})["result"]

    def test_asks_which_machine_and_remembers_the_answer(self):
        self.write("shop.py", SLOW_SHOP)
        first = self.call("measure", command=["shop.py"], directory=self.folder.name)
        self.assertIn("call set_machine", first["content"][0]["text"])
        self.assertTrue(self.call("set_machine", machine="abacus")["isError"])
        self.assertFalse(self.call("set_machine", machine="aws-lambda")["isError"])
        then = self.call("measure", command=["shop.py"], directory=self.folder.name)["content"][0]["text"]
        self.assertIn("$", then)
        self.assertIn("AWS Lambda", then)
        self.assertNotIn("set_machine", then)

    def test_older_clients_start_with_initialize(self):
        for requested, expected in (("2025-06-18", "2025-06-18"), ("1999-01-01", "2025-11-25")):
            answer = self.ask("initialize", {
                "protocolVersion": requested, "capabilities": {}, "clientInfo": {}})["result"]
            self.assertEqual(answer["protocolVersion"], expected)
            self.assertIn("compare", answer["instructions"])
        self.send({"method": "notifications/initialized"})
        self.assertEqual(self.ask("ping")["result"], {})
        tools = self.ask("tools/list")["result"]["tools"]
        self.assertEqual([tool["name"] for tool in tools], ["set_machine", "measure", "compare", "commits"])

    def test_newer_clients_name_the_version_every_time(self):
        found = self.ask("server/discover", {"_meta": self.MODERN})["result"]
        self.assertIn("2026-07-28", found["supportedVersions"])
        for method in ("server/discover", "tools/list"):
            result = self.ask(method, {"_meta": self.MODERN})["result"]
            self.assertEqual(result["resultType"], "complete")
            self.assertEqual(result["cacheScope"], "public")
            self.assertGreater(result["ttlMs"], 0)
        wrong = {**self.MODERN, "io.modelcontextprotocol/protocolVersion": "1900-01-01"}
        error = self.ask("tools/list", {"_meta": wrong})["error"]
        self.assertEqual((error["code"], error["data"]["requested"]), (-32022, "1900-01-01"))

    def test_bad_requests_get_an_error_and_the_server_goes_on(self):
        self.server.stdin.write("not json\n[]\n")
        self.assertEqual(self.ask_codes(2), [-32700, -32600])
        cases = [("nothing", {}, -32601),
                 ("tools/call", {"name": "nothing"}, -32602),
                 ("tools/call", {"name": "measure"}, -32602),
                 ("tools/call", {"name": "measure", "arguments": {"command": "app.py"}}, -32602),
                 ("tools/call", {"name": "measure", "arguments": {"command": []}}, -32602),
                 ("tools/call", {"name": "compare", "arguments": {
                     "command": ["app.py"], "runs": 1}}, -32602)]
        for method, parameters, code in cases:
            self.assertEqual(self.ask(method, parameters)["error"]["code"], code, parameters)
        result = self.call("measure", command=["missing.py"])
        self.assertTrue(result["isError"])
        self.assertIn("no such script", result["content"][0]["text"])
        result = self.call("measure", command=["npm", "start"])
        self.assertIn("cannot measure `npm`", result["content"][0]["text"])

    def ask_codes(self, count):
        self.server.stdin.flush()
        return [self.receive()["error"]["code"] for _ in range(count)]

    def test_an_agent_finds_the_line_fixes_it_and_checks(self):
        self.write("shop.py", FAST_SHOP)
        self.write("shop.py", SLOW_SHOP)
        result = self.call("measure", command=["python", "shop.py"])
        self.assertFalse(result["isError"], result)
        first_line = result["content"][0]["text"].split("\n")[1]
        self.assertIn("shop.py:3", first_line)
        result = self.call("commits", command=["shop.py"], commits=2)
        self.assertIn("mostly shop.py:3", result["content"][0]["text"])
        self.write("shop.py", FAST_SHOP, commit=False)
        result = self.call("compare", command=["shop.py"], runs=5)
        self.assertIn("CHEAPER", result["content"][0]["text"])
        status = self.shell("git", "status", "--porcelain").stdout
        self.assertEqual(status, " M shop.py\n")

    def test_each_plugin_starts_the_server_and_finds_the_project(self):
        self.write("app.py", "for n in range(900_000): n * n\n")
        root = os.path.dirname(TOOL)
        with open(os.path.join(root, ".claude-plugin", "plugin.json")) as source:
            claude = json.load(source)["mcpServers"]["cost-blame"]
        with open(os.path.join(root, ".codex-plugin", "mcp.json")) as source:
            codex = json.load(source)["mcpServers"]["cost-blame"]
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "measure", "arguments": {"command": ["app.py"]}}}

        def ask(server, folder, extra):
            words = [word.replace("${CLAUDE_PLUGIN_ROOT}", root) for word in server["args"]]
            with subprocess.Popen(
                    [server["command"], *words], cwd=folder, stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, text=True,
                    env={**os.environ, **server.get("env", {}), **extra}) as process:
                process.stdin.write(json.dumps(call) + "\n")
                process.stdin.flush()
                answer = json.loads(process.stdout.readline())
                process.stdin.close()
            return answer["result"]["content"][0]["text"]
        with tempfile.TemporaryDirectory() as elsewhere:
            answer = ask(claude, elsewhere, {"CLAUDE_PROJECT_DIR": self.folder.name})
            self.assertIn("app.py:1", answer)
        codex_folder = os.path.join(root, codex["cwd"])  # Codex counts from the plugin's folder
        self.assertIn("Pass directory", ask(codex, codex_folder, {}))
        call["params"]["arguments"]["directory"] = self.folder.name
        self.assertIn("app.py:1", ask(codex, codex_folder, {}))

    def test_progress_timeout_and_cancelling_stop_the_program(self):
        heartbeat = os.path.join(self.folder.name, "heartbeat")
        self.write("app.py", (
            "import time\n"
            "while True:\n"
            f"    open({heartbeat!r}, 'a').write('.')\n"
            "    time.sleep(0.05)\n"))
        result = self.call("measure", command=["app.py"], timeout_seconds=1)
        self.assertIn("Stopped after 1 seconds", result["content"][0]["text"])
        self.assert_stopped(heartbeat)
        self.send({"id": 7, "method": "tools/call", "params": {
            "name": "commits", "arguments": {"command": ["app.py"]},
            "_meta": {"progressToken": "p"}}})
        progress = self.receive()
        self.assertEqual(progress["method"], "notifications/progress")
        self.assertEqual(progress["params"]["progressToken"], "p")
        self.assertTrue(os.path.exists(heartbeat))
        self.send({"method": "notifications/cancelled", "params": {"requestId": 7}})
        self.assertEqual(self.ask("ping", request_id=8)["result"], {})
        # The next call waits for the cancelled one to clean up, and nothing answers that one.
        self.call("measure", command=["missing.py"])
        self.assert_stopped(heartbeat)
        worktrees = self.shell("git", "worktree", "list").stdout.strip().split("\n")
        self.assertEqual(len(worktrees), 1)

    def assert_stopped(self, heartbeat):
        os.remove(heartbeat)
        time.sleep(0.4)
        self.assertFalse(os.path.exists(heartbeat), "the program is still running")


if __name__ == "__main__":
    unittest.main()
