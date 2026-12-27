"""That nothing of the user's gets changed, run or lost."""
import json
import os
import subprocess
import sys
import tempfile

from tests.helpers import TOOL, RepoTest
from tests.test_languages import needs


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
