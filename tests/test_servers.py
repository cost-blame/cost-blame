"""Programs that keep running, and programs with several threads."""
import json
import os
import signal
import socket
import subprocess
import sys
import time
from unittest import mock

from tests.helpers import TOOL, RepoTest, load_tool

SERVER = """import socket, sys
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        total = 0
        for n in range(1_000_000):
            total += n * n
        self.send_response(200)
        self.end_headers()

    def log_message(self, *arguments):
        pass


# Python's web server looks up this computer's name as it starts. On GitHub's Macs that takes half a minute.
socket.getfqdn = lambda name="": name
kind = ThreadingHTTPServer if "threads" in sys.argv else HTTPServer
kind(("127.0.0.1", PORT), Handler).serve_forever()
"""


def bytes_of_number(number):
    """A number as the pprof format writes it."""
    encoded = bytearray()
    while number > 127:
        encoded.append(number & 127 | 128)
        number >>= 7
    return bytes(encoded + bytearray([number]))


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


class ServersTest(RepoTest):
    def setUp(self):
        super().setUp()
        self.port = free_port()
        self.write("server.py", SERVER.replace("PORT", str(self.port)))
        fetch = f"urllib.request.urlopen('http://127.0.0.1:{self.port}/').read()"
        self.load = (f'"{sys.executable}" -c "import urllib.request; '
                     f'[{fetch} for _ in range(8)]"')

    def handler_share(self):
        """How much of the measured time is on the three lines that do the work."""
        profile = self.profile("cpu")
        lines = profile["files"]["server.py"]["lines"]
        work = sum(lines.get(number, 0) for number in ("7", "8", "9"))
        return work / profile["total"]

    def test_while_runs_the_work_and_stops_the_server(self):
        finished = self.burn("--while", self.load, "server.py")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        self.assertGreater(self.handler_share(), 0.6, finished.stderr)

    def test_work_done_in_other_threads_is_billed_to_its_lines(self):
        finished = self.burn("--while", self.load, "server.py", "threads")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        self.assertGreater(self.handler_share(), 0.6, finished.stderr)

    def test_a_server_says_which_function_the_work_was_for(self):
        finished = self.burn("--while", self.load, "server.py", "threads")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        self.assertIn("Which of your functions the work was for:", finished.stderr)
        self.assertRegex(finished.stderr, r"server\.py:\d+  do_GET\(\)  def do_GET\(self\):")

    def test_time_on_no_line_is_put_down_to_a_library(self):
        tool = load_tool()
        self.assertEqual(tool.library_of("/x/lib/python3.13/site-packages/starlette/routing.py"), "starlette")
        self.assertEqual(tool.library_of("/x/lib/python3.13/json/encoder.py"), "json")
        self.assertEqual(tool.library_of("/x/lib/python3.13/threading.py"), "threading")
        self.assertIsNone(tool.library_of("/home/ana/shop/app.py"))

    def test_looking_for_a_listening_socket_leaves_no_file_open(self):
        tool = load_tool()
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        open_before = len(os.listdir("/dev/fd"))
        with mock.patch("socket.socket", side_effect=OSError("cannot be inspected")):
            self.assertFalse(tool.is_listening_socket(ours.fileno()))
        self.assertEqual(len(os.listdir("/dev/fd")), open_before)

    def test_a_stopped_server_still_reports(self):
        for stop, exit_code in ((signal.SIGINT, 130), (signal.SIGTERM, 143)):
            server = subprocess.Popen(
                [sys.executable, TOOL, "server.py"], cwd=self.folder.name,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                # Tests run in the background have Ctrl-C switched off, which the server would copy.
                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
            self.addCleanup(server.kill)
            subprocess.run(self.load_once_it_listens(), shell=True, check=True)
            server.send_signal(stop)
            _printed, report = server.communicate(timeout=60)
            self.assertEqual(server.returncode, exit_code, report)
            self.assertIn("server.py:9", report)
            self.assertNotIn("Traceback", report)

    def test_start_up_is_not_counted_as_the_cost_of_the_work(self):
        slow_start = "setup = sum(n * n for n in range(3_000_000))\n"
        with open(os.path.join(self.folder.name, "server.py")) as source:
            code = source.read()
        self.write("server.py", code.replace("kind = ThreadingHTTPServer", slow_start + "kind = ThreadingHTTPServer"))
        result = json.loads(self.burn("--json", "--while", self.load, "server.py").stdout)
        startup_lines = [line["code"] for line in result["startup"]["lines"]]
        self.assertIn(slow_start.strip(), startup_lines)
        self.assertNotIn(slow_start.strip(), [line["code"] for line in result["lines"]])
        self.assertGreater(result["total"], result["startup"]["total"])

    def test_a_profile_from_a_service_is_shown_on_the_lines(self):
        def field(number, value):
            if isinstance(value, int):
                return bytes_of_number(number << 3) + bytes_of_number(value)
            return bytes_of_number(number << 3 | 2) + bytes_of_number(len(value)) + value

        strings = ["", "cpu", "nanoseconds", "/app/server.py"]
        profile = field(1, field(1, 1) + field(2, 2))
        profile += field(5, field(1, 1) + field(4, 3))
        profile += field(4, field(1, 1) + field(4, field(1, 1) + field(2, 9)))
        profile += field(2, field(1, 1) + field(2, 250_000_000))
        profile += b"".join(field(6, text.encode()) for text in strings)
        path = os.path.join(self.folder.name, ".git", "cpu.pprof")
        with open(path, "wb") as output:
            output.write(profile)
        result = json.loads(self.burn("read", "--json", path).stdout)
        self.assertEqual([(line["path"], line["line"]) for line in result["lines"]],
                         [("server.py", 9)])
        self.assertAlmostEqual(result["total"], 0.25)

    def load_once_it_listens(self):
        for _attempt in range(200):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        return self.load

    def test_while_says_when_the_work_fails(self):
        finished = self.burn("--while", "false", "server.py")
        self.assertEqual(finished.returncode, 1)
        self.assertIn("the --while command failed", finished.stderr)

    def test_while_refuses_a_port_that_is_taken(self):
        with socket.socket() as other_program:
            other_program.bind(("127.0.0.1", self.port))
            other_program.listen()
            finished = self.burn("--while", self.load, "server.py")
        self.assertEqual(finished.returncode, 1)
        self.assertIn("already listening", finished.stderr)

    def test_while_with_compare(self):
        with open(os.path.join(self.folder.name, "server.py")) as source:
            slower = source.read()
        self.write("server.py", slower.replace("1_000_000", "200_000"), commit=False)
        finished = self.burn("compare", "--yes", "--while", self.load, "server.py")
        self.assertIn("CHEAPER", finished.stdout, finished.stderr)
        self.assertIn("output is not compared", finished.stdout)

    def test_waits_for_a_slow_start_when_the_work_hides_the_port(self):
        self.write("slow.py", "import time\ntime.sleep(2)\nimport server\n")
        self.write("load.py", (
            "import urllib.request\n"
            f"urllib.request.urlopen('http://127.0.0.1:{self.port}/').read()\n"))
        finished = self.burn("--while", f'"{sys.executable}" load.py', "slow.py")
        self.assertEqual(finished.returncode, 0, finished.stderr)

    def test_typed_server_commands_run_in_the_measured_process(self):
        # A stand-in with the name of the real one, which the tests do not need installed.
        self.write("uvicorn.py", "import sys\nprint('started with', sys.argv[1:])\n")
        finished = self.burn("uvicorn", "shop:app", "--reload")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        self.assertIn("started with ['shop:app']", finished.stdout)
        self.assertIn("auto-reload is off", finished.stderr)

    def test_says_why_worker_servers_cannot_be_measured(self):
        finished = self.burn("gunicorn", "shop:app")
        self.assertEqual(finished.returncode, 1)
        self.assertIn("worker processes", finished.stderr)

    def test_watching_is_left_out_of_node_commands(self):
        burn = load_tool()
        kept = burn.without_watching(["--watch", "--watch-path=src", "app.js", "--watch"])
        self.assertEqual(kept, ["app.js", "--watch"])

    def test_the_work_uses_the_projects_own_python(self):
        os.makedirs(os.path.join(self.folder.name, ".venv", "bin"))
        os.symlink(sys.executable, os.path.join(self.folder.name, ".venv", "bin", "python"))
        finished = self.burn("--while", "command -v python", "server.py")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        self.assertIn(".venv/bin/python", finished.stderr)
