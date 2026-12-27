"""--commits and compare."""
import glob
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

from tests.helpers import TOOL, RepoTest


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
