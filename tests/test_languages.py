"""JavaScript, TypeScript, Go, Rust, Swift, Kotlin and Java."""
import json
import os
import shutil
import unittest
from collections import defaultdict
from unittest import mock

from tests.helpers import RepoTest, load_tool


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

    def waiting_line(self, *command):
        result = json.loads(self.burn("--json", *command).stdout)
        line = result["waiting"]["lines"][0]
        self.assertGreater(line["seconds"], 0.3)
        return line["path"], line["line"]

    @needs("go")
    def test_go_says_where_it_waits(self):
        self.write("go.mod", "module shop\n\ngo 1.21\n")
        self.write("main.go", 'package main\n\nimport "time"\n\nfunc main() {\n'
                              '\ttime.Sleep(600 * time.Millisecond)\n}\n')
        self.assertEqual(self.waiting_line("go", "run", "."), ("main.go", 6))

    @needs("swiftc")
    def test_swift(self):
        self.write("shop.swift", "import Foundation\n\nfunc slow() -> Int {\n    var total = 0\n"
                                 "    for n in 0..<200_000_000 {\n"
                                 "        total = (total &* 31 &+ n) % 1_000_003\n    }\n"
                                 "    return total\n}\n\nprint(slow())\n")
        finished = self.burn("shop.swift")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        self.assertGreater(self.share("shop.swift", 5) + self.share("shop.swift", 6), 0.9)
        self.assertNotIn("shop.dSYM", os.listdir(self.folder.name))

    @needs("kotlinc")
    def test_kotlin(self):
        self.write("shop/Orders.kt", "package shop\n\nfun main() {\n    var total = 0\n"
                                     "    for (n in 0 until 800_000_000) {\n"
                                     "        total = (total * 31 + n) % 1_000_003\n    }\n"
                                     "    Thread.sleep(600)\n    println(total)\n}\n")
        self.assertEqual(self.waiting_line("shop/Orders.kt"), ("shop/Orders.kt", 8))
        lines = self.lines_of("shop/Orders.kt")
        self.assertGreater(lines.get("5", 0) + lines.get("6", 0), 0.5)

    @unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "there is no JDK")
    def test_java(self):
        self.write("Main.java", "class Main {\n    public static void main(String[] args) "
                                "throws Exception {\n        long total = 0;\n"
                                "        for (long n = 0; n < 500_000_000L; n++) {\n"
                                "            total = (total * 31 + n) % 1_000_003;\n        }\n"
                                "        Thread.sleep(600);\n        System.out.println(total);\n"
                                "    }\n}\n")
        self.assertEqual(self.waiting_line("java", "Main.java"), ("Main.java", 7))
        lines = self.lines_of("Main.java")
        self.assertGreater(lines.get("4", 0) + lines.get("5", 0), 0.5)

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
        log = mock.Mock(files=set(), listening_at=None, ticks=(
            [tick("running", 1, "loop")] * 98 + [tick("running", 100, "loop")] * 2 +
            [tick("in system", 300, "read")]))
        charged = defaultdict(float)
        reader = mock.Mock(total=0.4, source_files=set(), startup=None)
        reader.charge = lambda calls, seconds: charged.__setitem__(calls[0], charged[calls[0]] + seconds)
        load_tool().charge_v8_logs([log], 0.4, reader)
        self.assertAlmostEqual(charged["read"], 0.296, places=3)
        self.assertAlmostEqual(charged["loop"], 0.104, places=3)

    def test_node_keeps_file_reading_when_the_computer_is_busy(self):
        # Linux often cannot say whether a sample landed in a read or in a wait. The CPU used can.
        def charged_for(unclear_milliseconds):
            def tick(activity, milliseconds, line):
                return {"activity": activity, "elapsed": milliseconds * 1000, "state": 0, "calls": [line]}
            log = mock.Mock(files=set(), listening_at=None, ticks=(
                [tick("running", 1, "loop")] * 100 + [tick("unclear", unclear_milliseconds, "call")]))
            charged = defaultdict(float)
            reader = mock.Mock(total=0.4, source_files=set(), startup=None)
            reader.charge = lambda calls, seconds: charged.__setitem__(calls[0], charged[calls[0]] + seconds)
            load_tool().charge_v8_logs([log], 0.4, reader)
            return charged["call"]
        # Reading that was slowed by other programs: 0.36 s on the clock, 0.3 s of CPU.
        self.assertAlmostEqual(charged_for(360), 0.3, places=3)
        # Mostly waiting: the CPU that is left over is far too little, so none of it is billed.
        self.assertEqual(charged_for(1000), 0)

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

    def test_go_wrapper_watches_for_ctrl_c_only_when_the_program_does_not(self):
        burn = load_tool()
        code = "package main\n\nfunc main() {\n}\n"
        watching, _has_main = burn.wrap_go_code(code, watch_signals=True)
        not_watching, _has_main = burn.wrap_go_code(code, watch_signals=False)
        self.assertIn("costBlameSignal.Notify", watching)
        self.assertNotIn("costBlameSignal", not_watching)
        self.assertNotIn("//watch", not_watching)

    @needs("go")
    def test_go_server_is_measured_when_it_is_stopped(self):
        self.write("go.mod", "module shop\n\ngo 1.21\n")
        self.write("main.go", (
            "package main\n\nimport \"time\"\n\nfunc main() {\n\tsum := 0\n"
            "\tfor n := 0; n < 600_000_000; n++ {\n\t\tsum += n % 7\n\t}\n"
            "\tprintln(sum)\n\ttime.Sleep(time.Hour)\n}\n"))
        result = self.burn("--while", "sleep 2", "go", "run", ".")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(sum(self.lines_of("main.go").values()), 0)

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
