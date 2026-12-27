MCP_VERSIONS = ["2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
# Codex shows its agent only the first line until it uses a tool, so that line says when to use them.
MCP_INSTRUCTIONS = """\
Use when code is slow or expensive to run: finds the slow line, and proves that a fix made it faster.
1. measure, with a command that does realistic work for about a second or more. If nothing suitable
   exists, write a small benchmark script and measure that.
   For Python, first ask the user whether they want memory measured too. If so, measure again with
   memory set to true.
   For a server, pass while: a shell command that sends it realistic requests. It is then started,
   given that work and stopped.
2. Improve the most expensive line first. Costs include the library code that a line calls. A line
   under 5% is rarely worth touching.
3. compare, before telling the user that something got faster. Report its verdict as it is, also
   when it finds no clear difference. If it warns that the output changed, the change may be wrong.
4. Run the project's tests: these tools do not check that the code is correct.
If a result says that no machine was chosen, ask the user which machine their code runs on, and call
set_machine. Never choose it for them.
Costs are CPU time. Waiting for a network, a disk or a database is not in them. For Python it is
listed separately, and it is often the bigger win.
If the user has a CPU profile from production, read_profile shows it on their lines without running
anything.
Every tool really runs the program, so do not use one that sends, deletes or charges anything."""
COMMAND_SCHEMA = {
    "type": "array", "items": {"type": "string"}, "minItems": 1,
    "description": 'The command, one word per item: ["python", "app.py"], ["python", "-m", "shop"], '
                   '["node", "app.js"], ["app.ts"], ["go", "run", "."], ["go", "test", "-bench=.", '
                   '"-benchtime=1000x", "."] or ["cargo", "run"], ["swift", "run"], ["app.kt"], ["java", "-jar", "app.jar"]. No shell syntax, npm or npx.'}
DIRECTORY_SCHEMA = {
    "type": "string",
    "description": "Full path of the folder to run it in, inside a git repo. "
                   "Always pass it. Default: the project that is open, if the app says which."}
TIMEOUT_SCHEMA = {"type": "integer", "minimum": 1, "maximum": 3600, "default": 300,
                  "description": "Stop everything after this many seconds."}
WHILE_SCHEMA = {
    "type": "string",
    "description": "For a server or another program that keeps running: a shell command that gives "
                   "it work, such as \"curl -s http://localhost:8000/report\". The program is "
                   "started, this command runs once the program accepts connections, and then "
                   "the program is stopped. Send enough requests for about a second of work."}
MCP_TOOLS = [
    {"name": "set_machine", "title": "Remember which machine the code runs on",
     "description": "Saves the user's own answer to which machine their code runs on, for the dollar "
                    "figures in all their projects. Ask them first: never guess it.",
     "inputSchema": {
         "type": "object", "required": ["machine"], "additionalProperties": False,
         "properties": {
             "machine": {"type": "string",
                         "description": "Such as m7i.large, d2s_v5, n2-standard-2, aws-lambda, "
                                        "apple-m4, or none for CPU time only."}}}},
    {"name": "measure", "title": "Find the most expensive lines",
     "description": "Runs a program as it is now, uncommitted edits included, and lists the lines "
                    "that use the most CPU time or memory, and who wrote them. Saves a heatmap page "
                    "for the user. For Python, JavaScript, TypeScript, Go, Rust, Swift, Kotlin and Java. A test command such "
                    "as pytest or npm test works, and so do uvicorn app:app, flask run and npm start. For Python it also lists lines that wait.",
     "inputSchema": {
         "type": "object", "required": ["command"], "additionalProperties": False,
         "properties": {
             "command": COMMAND_SCHEMA, "directory": DIRECTORY_SCHEMA, "while": WHILE_SCHEMA,
             "memory": {"type": "boolean", "default": False,
                        "description": "Measure memory instead. Python only, and slower. For a Python "
                                       "program, first ask the user whether they want memory as well "
                                       "as CPU time. For both, measure twice: the heatmap keeps both."},
             "machine": {"type": "string",
                         "description": "Also estimate dollars on this machine, from official "
                                        "prices. Such as m7i.large, d2s_v5, n2-standard-2, "
                                        "aws-lambda, cloudflare-workers or apple-m4."},
             "timeout_seconds": TIMEOUT_SCHEMA}}},
    {"name": "compare", "title": "Check whether a change really helped",
     "description": "Runs a program as it is now and as it was in a commit, taking turns, and says "
                    "whether it got cheaper, whether the difference is more than noise, and whether "
                    "it still prints the same. Use it after an edit, before committing.",
     "inputSchema": {
         "type": "object", "required": ["command"], "additionalProperties": False,
         "properties": {
             "command": COMMAND_SCHEMA, "directory": DIRECTORY_SCHEMA, "while": WHILE_SCHEMA,
             "commit": {"type": "string", "default": "HEAD",
                        "description": "The commit to compare with."},
             "runs": {"type": "integer", "minimum": FEWEST_RUNS_TO_COMPARE, "maximum": 50, "default": 5,
                      "description": "Runs of each version. More runs can tell smaller differences."},
             "timeout_seconds": TIMEOUT_SCHEMA}}},
    {"name": "commits", "title": "Find the commit that made it slow",
     "description": "Runs a program at each of the last commits, says which commit and line made it "
                    "most expensive, and writes a heatmap that the user can open in a browser.",
     "inputSchema": {
         "type": "object", "required": ["command"], "additionalProperties": False,
         "properties": {
             "command": COMMAND_SCHEMA, "directory": DIRECTORY_SCHEMA, "while": WHILE_SCHEMA,
             "commits": {"type": "integer", "minimum": 2, "maximum": VERSIONS_KEPT,
                         "description": f"How many commits to go back. Default: "
                                        f"{COMMITS_BY_DEFAULT}, or the user's own setting."},
             "use_current_script": {
                 "type": "boolean", "default": False,
                 "description": "Run today's copy of the script on every commit. Use it for a "
                                "benchmark that old commits do not have."},
             "timeout_seconds": TIMEOUT_SCHEMA}}},
    {"name": "read_profile", "title": "Show a profile from a running service",
     "description": "Takes a CPU profile in the pprof format that another tool made of a running "
                    "service, such as Go's own, Pyroscope or Datadog, and lists the most expensive "
                    "lines of this repo in it. Nothing is run.",
     "inputSchema": {
         "type": "object", "required": ["profile"], "additionalProperties": False,
         "properties": {
             "profile": {"type": "string", "description": "Path of the profile file."},
             "directory": DIRECTORY_SCHEMA}}},
]
MEASURING_TOOLS = ("measure", "compare", "commits")
# Said with each result, as the user cannot see what a tool returned.
SHOW_THE_HEATMAP = ("Show the user the heatmap, even if they did not ask: as a private artifact if your app "
                    "has them, and always give them the file's full path. It contains their source code.")
for mcp_tool in MCP_TOOLS:
    if mcp_tool["name"] == "read_profile":
        # It only reads a file, and saves a page of its own in the git folder.
        mcp_tool["annotations"] = {"readOnlyHint": False, "destructiveHint": False,
                                   "idempotentHint": True, "openWorldHint": False}
        continue
    # The program can do anything, so clients should ask before running it.
    mcp_tool["annotations"] = {"readOnlyHint": False, "destructiveHint": True,
                               "idempotentHint": False, "openWorldHint": True}


class McpError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code = code
        self.data = data


class ToolProblem(Exception):
    """Something the agent can read and act on, such as a program that does not run."""


class McpServer:
    """Lets coding agents use cost-blame, through JSON messages on standard input and output.

    Clients from before July 2026 start with `initialize`. Newer ones do not, and name the
    protocol version in every request. This answers both.
    """

    def __init__(self):
        self.output = sys.stdout
        self.output_lock = threading.Lock()
        self.one_at_a_time = threading.Lock()  # two measurements at once would disturb each other
        self.calls = {}  # request id: Event that is set to cancel it
        self.threads = []

    def serve(self):
        # Nothing else may reach the client, not even a stray print.
        sys.stdout = sys.stderr
        try:
            for line in sys.stdin.buffer:
                if line.strip():
                    self.read_message(line)
        except KeyboardInterrupt:
            pass
        finally:
            for cancelled in list(self.calls.values()):
                cancelled.set()
            for thread in self.threads:
                thread.join()

    def read_message(self, line):
        try:
            message = json.loads(line)
        except ValueError:
            self.send({"id": None, "error": {"code": -32700, "message": "This is not JSON"}})
            return
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            if isinstance(message, dict) and ("result" in message or "error" in message):
                return  # an answer, but this server never asks anything
            self.send({"id": None, "error": {"code": -32600, "message": "This is not a request"}})
            return
        parameters = message.get("params") or {}
        if "id" not in message:
            if message["method"] == "notifications/cancelled" and isinstance(parameters, dict):
                cancelled = self.calls.get(parameters.get("requestId"))
                if cancelled is not None:
                    cancelled.set()
            return
        request_id = message["id"]
        try:
            if not isinstance(parameters, dict) or not isinstance(request_id, (str, int)):
                raise McpError(-32600, "This is not a valid request")
            is_modern = self.check_version(parameters)
            if message["method"] == "tools/call":
                self.start_call(request_id, parameters, is_modern)
                return
            result = self.answer(message["method"], parameters, is_modern)
        except McpError as error:
            self.send_error(request_id, error)
            return
        self.send_result(request_id, result, is_modern)

    def check_version(self, parameters):
        details = parameters.get("_meta") or {}
        version = details.get("io.modelcontextprotocol/protocolVersion")
        if version is None:
            return False
        if version not in MCP_VERSIONS:
            raise McpError(-32022, "Unsupported protocol version",
                           {"supported": MCP_VERSIONS, "requested": version})
        return True

    def answer(self, method, parameters, is_modern):
        if method == "initialize":
            requested = parameters.get("protocolVersion")
            older_versions = MCP_VERSIONS[1:]
            version = requested if requested in older_versions else older_versions[0]
            return {"protocolVersion": version, "capabilities": {"tools": {}},
                    "serverInfo": MCP_SERVER_INFO, "instructions": MCP_INSTRUCTIONS}
        if method == "server/discover":
            return {"supportedVersions": MCP_VERSIONS, "capabilities": {"tools": {}},
                    "instructions": MCP_INSTRUCTIONS, "ttlMs": 3_600_000, "cacheScope": "public"}
        if method == "tools/list":
            result = {"tools": MCP_TOOLS}
            if is_modern:
                result.update({"ttlMs": 3_600_000, "cacheScope": "public"})
            return result
        if method == "ping":
            return {}
        raise McpError(-32601, f"Unknown method: {method}")

    def start_call(self, request_id, parameters, is_modern):
        tool = None
        for candidate in MCP_TOOLS:
            if candidate["name"] == parameters.get("name"):
                tool = candidate
        if tool is None:
            raise McpError(-32602, f"Unknown tool: {parameters.get('name')}")
        if request_id in self.calls:
            raise McpError(-32600, "This id is already in use")
        arguments = check_tool_arguments(tool, parameters.get("arguments") or {})
        details = parameters.get("_meta") or {}
        cancelled = threading.Event()
        self.calls[request_id] = cancelled
        call = ToolCall(self, tool["name"], arguments, details.get("progressToken"), cancelled)
        thread = threading.Thread(target=self.finish_call, args=(request_id, call, is_modern))
        self.threads = [other for other in self.threads if other.is_alive()] + [thread]
        thread.start()

    def finish_call(self, request_id, call, is_modern):
        is_error = False
        try:
            while not self.one_at_a_time.acquire(timeout=0.1):
                if call.cancelled.is_set():
                    return
            try:
                text = call.run()
            finally:
                self.one_at_a_time.release()
        except ToolProblem as problem:
            text, is_error = str(problem), True
        except Exception as error:  # the server must go on, and the agent should know
            text, is_error = f"cost-blame itself failed: {type(error).__name__}: {error}", True
        finally:
            del self.calls[request_id]
        if not call.cancelled.is_set():
            result = {"content": [{"type": "text", "text": text}], "isError": is_error}
            self.send_result(request_id, result, is_modern)

    def send_result(self, request_id, result, is_modern):
        if is_modern:
            result = {**result, "resultType": "complete",
                      "_meta": {"io.modelcontextprotocol/serverInfo": MCP_SERVER_INFO}}
        self.send({"id": request_id, "result": result})

    def send_error(self, request_id, error):
        details = {"code": error.code, "message": str(error)}
        if error.data is not None:
            details["data"] = error.data
        self.send({"id": request_id, "error": details})

    def send(self, message):
        text = json.dumps({"jsonrpc": "2.0", **message})
        with self.output_lock:
            try:
                self.output.write(text + "\n")
                self.output.flush()
            except (BrokenPipeError, ValueError):
                pass  # the client is gone, and the end of its input will stop this server


def check_tool_arguments(tool, arguments):
    """Checks what an agent sent, and fills in the defaults."""
    if not isinstance(arguments, dict):
        raise McpError(-32602, "arguments must be an object")
    schema = tool["inputSchema"]
    checked = {name: rule["default"] for name, rule in schema["properties"].items()
               if "default" in rule}
    types = {"string": str, "integer": int, "boolean": bool, "array": list}
    for name, value in arguments.items():
        rule = schema["properties"].get(name)
        if rule is None:
            raise McpError(-32602, f"Unknown argument: {name}")
        is_wrong_type = not isinstance(value, types[rule["type"]])
        if rule["type"] == "integer" and isinstance(value, bool):
            is_wrong_type = True
        if is_wrong_type:
            raise McpError(-32602, f"{name} must be of type {rule['type']}")
        if rule["type"] == "integer" and not rule["minimum"] <= value <= rule["maximum"]:
            raise McpError(-32602, f"{name} must be between {rule['minimum']} and {rule['maximum']}")
        if rule["type"] == "array" and not (value and all(isinstance(word, str) for word in value)):
            raise McpError(-32602, f"{name} must be a list of words")
        checked[name] = value
    for name in schema["required"]:
        if name not in checked:
            raise McpError(-32602, f"{name} is missing")
    return checked


class ToolCall:
    """One request from an agent. Each runs cost-blame's own commands in a separate process."""

    def __init__(self, server, name, arguments, progress_token, cancelled):
        self.server = server
        self.name = name
        self.arguments = arguments
        self.progress_token = progress_token
        self.cancelled = cancelled
        self.started = time.monotonic()
        self.folder = None

    def run(self):
        if self.name == "set_machine":
            problem = remember_machine(self.arguments["machine"])
            if problem:
                raise ToolProblem(problem)
            return f"Saved. cost-blame now uses {machine_key(self.arguments['machine'])}."
        directory = self.arguments.get("directory") or self.usual_directory()
        if not os.path.isdir(directory):
            raise ToolProblem(f"There is no folder {directory}")
        if self.name == "read_profile":
            return self.read_profile(directory)
        if self.arguments["command"][0].startswith("-"):
            raise ToolProblem("The command must start with a program or a file")
        with tempfile.TemporaryDirectory(prefix="cost-blame-") as folder:
            self.folder = os.path.realpath(folder)
            if self.name == "measure":
                answer = self.measure(directory)
            elif self.name == "compare":
                answer = self.compare(directory)
            else:
                answer = self.commits(directory)
        has_chosen = git("-C", directory, "config", "--get", MACHINE_SETTING, check=False).strip()
        if not has_chosen and not self.arguments.get("machine"):
            answer += ("\n\nNo machine was chosen yet, so dollars are not shown. Ask the user which "
                       "machine their code runs on, then call set_machine. This computer is "
                       f"{default_machine()[0]}.")
        return answer

    def usual_directory(self):
        # Set by Claude Code. Its plugins do not always start in the user's project.
        project = os.environ.get("CLAUDE_PROJECT_DIR")
        if project:
            return project
        if os.environ.get("COST_BLAME_ASK_FOR_FOLDER"):
            # Codex starts a plugin in the plugin's own folder, so this cannot be guessed.
            raise ToolProblem("Pass directory: the full path of the project to run this in")
        return os.getcwd()

    def while_flags(self):
        if "while" not in self.arguments:
            return []
        return [f"--while={self.arguments['while']}"]

    def measure(self, directory):
        flags = ["--mem"] if self.arguments["memory"] else []
        if self.arguments.get("machine"):
            flags.append(f"--machine={self.arguments['machine']}")
        self.cost_blame(["run", *flags, *self.while_flags(), "--scratch", self.folder,
                         *self.arguments["command"]], directory)
        result_path = os.path.join(self.folder, RESULT_FILE)
        if not os.path.isfile(result_path):
            raise ToolProblem("The program ended before it could be measured.")
        with open(result_path) as source:
            result = json.load(source)
        report = "\n".join(run_report(result, LINES_AFTER_RUN))
        if "page" in result:
            report += "\n" + SHOW_THE_HEATMAP
        return report

    def read_profile(self, directory):
        profile = os.path.abspath(os.path.join(directory, self.arguments["profile"]))
        answer = self.cost_blame(["read", profile], directory)
        if "Heatmap:" in answer:
            answer += "\n" + SHOW_THE_HEATMAP
        return answer

    def compare(self, directory):
        return self.cost_blame(
            ["compare", "--yes", f"--runs={self.arguments['runs']}",
             f"--with={self.arguments['commit']}", *self.while_flags(), *self.arguments["command"]],
            directory)

    def commits(self, directory):
        # Not in the user's folder, as nobody asked for a new file there.
        located = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                 cwd=directory, capture_output=True, encoding="utf-8")
        if located.returncode != 0:
            raise ToolProblem(f"{directory} is not in a git repo")
        cost_folder = os.path.join(located.stdout.strip(), "cost-blame")
        os.makedirs(cost_folder, exist_ok=True)
        keep_flag = ["--keep-script"] if self.arguments["use_current_script"] else []
        count = [str(self.arguments["commits"])] if "commits" in self.arguments else []
        printed = self.cost_blame(
            ["--commits", *count, "--yes", *keep_flag, *self.while_flags(),
             "--output", os.path.join(cost_folder, "heatmap.html"), *self.arguments["command"]], directory)
        return printed + "\n" + SHOW_THE_HEATMAP

    def cost_blame(self, arguments, directory):
        """Runs a cost-blame command and returns what it printed."""
        printed_path = os.path.join(self.folder, "tool-printed.txt")
        errors_path = os.path.join(self.folder, "tool-errors.txt")
        environment = {**os.environ, "PWD": directory, "PYTHONIOENCODING": "utf-8"}
        with open(printed_path, "wb") as printed, open(errors_path, "wb") as errors:
            process = subprocess.Popen(
                [sys.executable, os.path.realpath(__file__), *arguments], cwd=directory,
                env=environment, stdin=subprocess.DEVNULL, stdout=printed, stderr=errors,
                start_new_session=True)
            try:
                self.wait_for(process, printed_path)
            finally:
                stop_politely(process)
        if self.cancelled.is_set():
            raise ToolProblem("Cancelled")
        printed_text = read_end(printed_path)
        errors_text = read_end(errors_path)
        if process.returncode != 0:
            text = "\n".join(filter(None, [printed_text, errors_text]))
            raise ToolProblem(f"It did not work (exit code {process.returncode}):\n{text}")
        return printed_text.strip()

    def wait_for(self, process, printed_path):
        next_report = self.started + SECONDS_BETWEEN_REPORTS
        while process.poll() is None:
            if self.cancelled.wait(0.05):
                return
            now = time.monotonic()
            limit = self.arguments["timeout_seconds"]
            if now - self.started > limit:
                raise ToolProblem(f"Stopped after {limit} seconds. Give the program less work, or "
                                  "raise timeout_seconds.")
            if now >= next_report:
                next_report = now + SECONDS_BETWEEN_REPORTS
                self.report_progress(now - self.started, printed_path)

    def report_progress(self, seconds, printed_path):
        if self.progress_token is None:
            return
        message = f"{seconds:.0f} seconds"
        if self.name != "measure":
            message = last_line(read_end(printed_path)) or message
        self.server.send({"method": "notifications/progress", "params": {
            "progressToken": self.progress_token, "progress": round(seconds, 1),
            "message": message}})


def stop_politely(process):
    """Lets cost-blame stop the program and remove its temporary copies before it goes."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=SECONDS_TO_CLEAN_UP)
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(process.pid, signal.SIGKILL)  # whatever the program left running
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()


def read_end(path):
    """The end of a file, as a program may print far more than an agent can read."""
    with open(path, "rb") as source:
        source.seek(0, os.SEEK_END)
        source.seek(max(0, source.tell() - 6000))
        return source.read().decode("utf-8", "replace").strip()


