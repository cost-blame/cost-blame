"""Test commands, several files and waiting."""
import argparse
import json
import re
from unittest import mock

from tests.helpers import RepoTest, load_tool
from tests.test_languages import needs


class ProjectTest(RepoTest):
    """Measuring whole projects: test commands, several files, and waiting."""

    def page_data(self, result):
        with open(result.stderr.split("Heatmap: ")[1].splitlines()[0], encoding="utf-8") as source:
            return json.loads(re.search(r"^const DATA = (.*);$", source.read(), re.M).group(1))

    def test_an_empty_module_does_not_stop_the_report(self):
        # Python 3.11 and later give line 0 for the module itself.
        self.write("empty.py", "")
        self.write("app.py", "import importlib, empty\n"
                             "for _ in range(3000): importlib.reload(empty)\n")
        result = self.burn("app.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_the_page_holds_every_costly_file(self):
        self.write("helper.py", "def work():\n    return sum(n * n for n in range(2_000_000))\n")
        self.write("app.py", "import helper\nhelper.work()\n"
                             "total = sum(n for n in range(4_000_000))\n")
        data = self.page_data(self.burn("app.py"))
        files = [data, *data["otherFiles"]]
        self.assertEqual(sorted(file["path"] for file in files), ["app.py", "helper.py"])

    def test_waiting_is_listed_apart_from_cpu_time(self):
        self.write("app.py", "import time\ntime.sleep(0.5)\n"
                             "total = sum(n for n in range(1_000_000))\n")
        result = self.burn("--json", "app.py")
        answer = json.loads(result.stdout)
        slept = answer["waiting"]["lines"][0]
        self.assertEqual((slept["path"], slept["line"]), ("app.py", 2))
        self.assertAlmostEqual(slept["seconds"], 0.5, delta=0.15)
        self.assertLess(answer["total"], 0.4)

    def test_a_busy_program_has_no_waiting(self):
        self.write("app.py", "total = sum(n * n for n in range(6_000_000))\n")
        self.assertNotIn("waiting", self.burn("app.py").stderr)

    @needs("node")
    def test_npm_test_measures_what_the_tests_run(self):
        self.write("package.json", '{"scripts": {"test": "node --test"}}')
        self.write("lib.js", "function slow() { let t = 0; for (let i = 0; i < 3e8; i++) t += i % 7; "
                             "return t; }\nmodule.exports = slow;\n")
        self.write("lib.test.js", 'require("node:test")("slow", () => require("./lib.js")());\n')
        answer = json.loads(self.burn("--json", "npm", "test").stdout)
        self.assertEqual((answer["lines"][0]["path"], answer["lines"][0]["line"]), ("lib.js", 1))

    def test_npm_scripts_with_several_steps_are_explained(self):
        self.write("package.json", '{"scripts": {"test": "npm run build && node --test"}}')
        result = self.burn("npm", "test")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("npm run build && node --test", result.stderr)

    def test_pytest_can_be_typed_on_its_own(self):
        burn = load_tool()
        options = argparse.Namespace(module=False, target="pytest", target_arguments=[])
        with mock.patch("os.path.exists", return_value=False):
            burn.use_typed_command(options)
        self.assertTrue(options.module)
