"""Scripts, setup and the server for coding agents."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.helpers import TOOL, RepoTest, load_tool
from tests.test_commits import SLOW_SHOP, FAST_SHOP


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

    def test_the_pull_request_comment(self):
        requests, comments = [], []

        class GitHub(BaseHTTPRequestHandler):
            def answer(self):
                length = int(self.headers.get("Content-Length") or 0)
                sent = json.loads(self.rfile.read(length)) if length else None
                requests.append(self.command)
                if self.command == "POST":
                    comments.append({"id": 1, "body": sent["body"], "user": {"type": "Bot"}})
                if self.command == "PATCH":
                    comments[0]["body"] = sent["body"]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(comments).encode())

            do_GET = do_POST = do_PATCH = answer

            def log_message(self, *arguments):
                pass

        api = HTTPServer(("127.0.0.1", 0), GitHub)
        self.addCleanup(api.server_close)
        self.addCleanup(api.shutdown)
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.write("shop.py", FAST_SHOP)
        self.write("shop.py", SLOW_SHOP)
        event = os.path.join(self.folder.name, ".git", "event.json")
        with open(event, "w") as output:
            json.dump({"pull_request": {"number": 7}}, output)
        settings = {"COST_BLAME_COMMENT": "true", "COST_BLAME_TOKEN": "test",
                    "GITHUB_EVENT_PATH": event, "GITHUB_REPOSITORY": "ana/shop",
                    "GITHUB_API_URL": f"http://127.0.0.1:{api.server_port}"}
        self.check_pull_request(**settings)
        self.assertEqual(requests, ["GET", "POST"])
        self.assertIn("🟧", comments[0]["body"])
        self.check_pull_request(**settings)
        self.assertEqual(requests[2:], ["GET", "PATCH"])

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
        self.assertEqual([tool["name"] for tool in tools], ["set_machine", "measure", "compare", "commits", "read_profile"])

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
        self.assertIn("no script called start", result["content"][0]["text"])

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
