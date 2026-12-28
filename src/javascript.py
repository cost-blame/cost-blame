# ---- JavaScript and TypeScript ----
#
# Reads the log of V8, the engine inside Node. The simpler `node --cpu-prof` mixes up files:
# when V8 merges a library function into yours, it reports the library's line numbers as yours.

# How much CPU time each thread used. Without it, waiting looks the same as working.
NODE_HOOK = """\
const fs = require("node:fs"), path = require("node:path");
const { threadId } = require("node:worker_threads");
const net = require("node:net"), vm = require("node:vm");
const listen = net.Server.prototype.listen;
let isListening = false;
function noteStartupIsOver() {
  if (isListening) return;
  isListening = true;
  // Compiling a function puts its name in V8's log, with the time.
  vm.runInThisContext("(function costBlameListening() {})()");
  const usage = process.cpuUsage();
  const file = path.join(__dirname, `ready-${process.pid}.txt`);
  try { fs.writeFileSync(file, String(usage.user + usage.system)); } catch {}
}
net.Server.prototype.listen = function (...options) {
  this.once("listening", noteStartupIsOver);
  return listen.apply(this, options);
};
process.on("exit", () => {
  if (!process.threadCpuUsage) return;
  const usage = process.threadCpuUsage();
  const file = path.join(__dirname, `cpu-${process.pid}-${threadId}.json`);
  try { fs.writeFileSync(file, String(usage.user + usage.system)); } catch {}
});
"""
# While a program is inside the system, V8's samples do not say whether it works or waits. The
# function it called does. Each system names the ones that are easier to list.
MAC_CALLS_THAT_WAIT = (
    "__psynch_cvwait", "__psynch_mutexwait", "__ulock_wait", "__ulock_wait2", "kevent", "kevent64",
    "poll", "__select", "__wait4", "__semwait_signal", "mach_msg2_trap", "mach_msg_trap",
    "semaphore_wait_trap", "semaphore_timedwait_trap")
LINUX_CALLS_THAT_WORK = (
    "read", "pread64", "readv", "write", "pwrite64", "writev", "open64", "openat", "openat64",
    "close", "statx", "fstat", "fstat64", "stat64", "lstat64", "access", "lseek64", "readlink",
    "getdents64", "mmap64", "munmap", "madvise", "mprotect", "unlink", "rename", "mkdir", "rmdir",
    "ftruncate64", "copy_file_range", "sendfile64")
LINUX_CALL_INSTRUCTIONS = (b"\x0f\x05", b"\x01\x00\x00\xd4")  # x86-64 and ARM
RUNNING, IN_SYSTEM, WAITING, UNCLEAR = "running", "in system", "waiting", "unclear"


class SystemLibrary:
    """Tells what a thread was doing when a sample landed in the library that calls the system."""

    def __init__(self, path, start, end):
        self.start = start
        self.end = end
        self.code = b""
        library = ctypes.CDLL(None)
        names = MAC_CALLS_THAT_WAIT if sys.platform == "darwin" else LINUX_CALLS_THAT_WORK
        self.calls = [ctypes.cast(getattr(library, name), ctypes.c_void_p).value
                      for name in names if hasattr(library, name)]
        if sys.platform != "darwin":
            # macOS puts the library at one address in all programs. Linux does not.
            own_start = None
            with open("/proc/self/maps") as maps:
                for line in maps:
                    fields = line.split()
                    if fields[-1] == path:
                        own_start = int(fields[0].split("-")[0], 16) - int(fields[2], 16)
                        break
            self.calls = [call - own_start + start for call in self.calls if own_start is not None]
            with open(path, "rb") as source:
                self.code = source.read()

    def activity_at(self, address):
        if sys.platform == "darwin":
            is_waiting = any(call <= address < call + 64 for call in self.calls)
            return WAITING if is_waiting else IN_SYSTEM
        offset = address - self.start
        if not self.code[max(0, offset - 4):offset].endswith(LINUX_CALL_INSTRUCTIONS):
            return RUNNING  # an ordinary function, such as memcpy
        is_working = any(call <= address < call + 256 for call in self.calls)
        # Newer Linux libraries make many calls from one shared place, so this is common there.
        return IN_SYSTEM if is_working else UNCLEAR


V8_WRITING_LOG = 9  # what V8 says it is doing while it writes the log cost-blame asked for
V8_POSITION = re.compile(r"C(\d+)O(\d+)(?:I(\d+))?")
V8_INLINED_CALL = re.compile(r"F(-?\d+)O(-?\d+)(?:I(\d+))?")
V8_ESCAPE = re.compile(r"\\x([0-9A-Fa-f]{2})|\\u([0-9A-Fa-f]{4})|\\(.)")


def without_watching(arguments):
    """`node --watch app.js` runs app.js in a second process, which is not measured."""
    kept = []
    for position, argument in enumerate(arguments):
        if argument.endswith(JAVASCRIPT_ENDINGS) and not argument.startswith("-"):
            return kept + arguments[position:]  # the rest belongs to the program
        if argument != "--watch" and not argument.startswith(("--watch-path", "--watch-preserve")):
            kept.append(argument)
    return kept


def measure_node(target, arguments, reader, folder):
    if target != "node":
        arguments = [target, *arguments]
    else:
        arguments = without_watching(arguments)
    hook_path = os.path.join(folder, "hook.cjs")
    with open(hook_path, "w") as hook:
        hook.write(NODE_HOOK)
    node = find_program("node", "cost-blame needs it to run JavaScript.")
    compiler_flags = []
    for flag in ("--no-maglev", "--no-sparkplug"):  # older versions do not know both
        if subprocess.run([node, flag, "--version"], capture_output=True).returncode == 0:
            compiler_flags.append(flag)
    command = [
        node,
        "--prof", "--log-source-code", "--prof-sampling-interval=1000",
        # V8 does not say which lines the code of these two quick compilers came from.
        *compiler_flags,
        f"--logfile={os.path.join(folder, 'v8.log')}", "--require", hook_path, *arguments]
    exit_code, reader.total = run_program(command)

    logs_by_process = defaultdict(list)
    for name in sorted(os.listdir(folder)):
        match = re.fullmatch(r"isolate-?0x[0-9a-fA-F]+-(\d+)-v8\.log", name)
        if match:
            log = V8Log()
            log.read(os.path.join(folder, name))
            logs_by_process[match[1]].append(log)
    if not logs_by_process and exit_code == 0:
        fail("Node did not write a profile. This needs Node 18 or later.")
    for process_id, logs in logs_by_process.items():
        cpu_seconds = 0.0
        threads_known = 0
        for name in os.listdir(folder):
            if name.startswith(f"cpu-{process_id}-"):
                with open(os.path.join(folder, name)) as source:
                    cpu_seconds += int(source.read()) / 1e6
                threads_known += 1
        if threads_known < len(logs):
            cpu_seconds = None  # a thread was stopped before it could say how much it used
        ready_path = os.path.join(folder, f"ready-{process_id}.txt")
        if os.path.isfile(ready_path):
            with open(ready_path) as source:
                reader.startup = [int(source.read()) / 1e6, defaultdict(float)]
        charge_v8_logs(logs, cpu_seconds, reader)
    billed = sum(reader.cost_by_line.values())
    if billed > reader.total:
        # Those threads also waited for the CPU. The system knows what the program used.
        for line in reader.cost_by_line:
            reader.cost_by_line[line] *= reader.total / billed
        if reader.startup is not None:
            for line in reader.startup[1]:
                reader.startup[1][line] *= reader.total / billed
    return exit_code


def charge_v8_logs(logs, cpu_seconds, reader):
    """V8 samples by the clock, so this works out how much of that was CPU time."""
    running = [tick for log in logs for tick in log.ticks if tick["activity"] == RUNNING]
    in_system = [tick for log in logs for tick in log.ticks
                 if tick["activity"] == IN_SYSTEM and tick["calls"]]
    unclear = [tick for log in logs for tick in log.ticks
               if tick["activity"] == UNCLEAR and tick["calls"]]
    for log in logs:
        reader.source_files.update(log.files)
    # On a busy computer a sample can arrive late, after the thread waited for a CPU. So that this
    # wait does not look like work, no running sample counts for much more than a usual one.
    usual = statistics.median(tick["elapsed"] for tick in running) if running else 0
    running_seconds = sum(tick["elapsed"] for tick in running) / 1e6
    worked_seconds = sum(min(tick["elapsed"], 3 * usual) for tick in running) / 1e6
    in_system_seconds = sum(tick["elapsed"] for tick in in_system) / 1e6
    if cpu_seconds is not None and unclear:
        unclear_seconds = sum(tick["elapsed"] for tick in unclear) / 1e6
        # Where the program's CPU time covers at least half of it, it was mostly working and not
        # waiting: a busy computer makes the same work take longer. It is then scaled to that CPU time.
        if in_system_seconds + unclear_seconds <= 2 * (cpu_seconds - worked_seconds):
            in_system += unclear
            in_system_seconds += unclear_seconds
    running_share = 1.0
    system_share = 0.0  # older Node cannot tell waiting from working, so leave it out
    if cpu_seconds is not None:
        if in_system and cpu_seconds > worked_seconds:
            system_share = min(1.0, (cpu_seconds - worked_seconds) / in_system_seconds)
        left_for_running = cpu_seconds - system_share * in_system_seconds
        if running_seconds > left_for_running:
            # Other programs had the CPU for part of the time.
            running_share = left_for_running / running_seconds
    listening_at = [log.listening_at for log in logs if log.listening_at is not None]
    for tick in running:
        seconds = tick["elapsed"] / 1e6 * running_share
        if tick["state"] == V8_WRITING_LOG:
            reader.total = max(0.0, reader.total - seconds)
            if reader.startup is not None and is_before_listening(tick, listening_at):
                reader.startup[0] = max(0.0, reader.startup[0] - seconds)
        else:
            charge_tick(reader, tick, seconds, listening_at)
    for tick in in_system:
        charge_tick(reader, tick, tick["elapsed"] / 1e6 * system_share, listening_at)


def is_before_listening(tick, listening_at):
    return bool(listening_at) and tick["time"] < min(listening_at)


def charge_tick(reader, tick, seconds, listening_at):
    reader.charge(tick["calls"], seconds)
    if reader.startup is not None and is_before_listening(tick, listening_at):
        startup_only = ProfileReader(reader.paths)
        startup_only.charge(tick["calls"], seconds)
        for line, cost in startup_only.cost_by_line.items():
            reader.startup[1][line] += cost


def unescape_v8(text):
    def replace(match):
        code = match[1] or match[2]
        if code:
            return chr(int(code, 16))
        return "\n" if match[3] == "n" else match[3]
    return V8_ESCAPE.sub(replace, text) if "\\" in text else text


class V8Log:
    """Turns the addresses in a V8 log into lines of source code."""

    def __init__(self):
        self.ticks = []
        self.listening_at = None  # microseconds, when a server began to listen
        self.files = set()
        self.scripts = {}
        self.script_of_function = {}
        self.system_libraries = []
        # Compiled code by start address, kept sorted. V8 reuses and moves addresses, so each
        # sample is looked up in the state the log had at that moment.
        self.starts = []
        self.compiled = []

    def read(self, path):
        with open(path, encoding="utf-8", errors="replace", newline="\n") as source:
            for line in source:
                fields = line.rstrip("\n").split(",")
                try:
                    self._read_event(fields)
                except (IndexError, ValueError):
                    continue  # a line cut off when the program was stopped

    def _read_event(self, fields):
        event = fields[0]
        if event == "tick":
            self._read_tick(fields)
        elif event == "code-creation":
            function = fields[7] if len(fields) > 8 else None
            if "costBlameListening" in fields[6] and self.listening_at is None:
                self.listening_at = int(fields[3])
            is_bytecode = fields[-1] == "~"
            self._add_code(int(fields[4], 16), int(fields[5]), function, is_bytecode)
        elif event == "code-source-info":
            code = self._find_code(int(fields[1], 16))
            if code is not None:
                code["script"] = int(fields[2])
                code["positions"] = [
                    (int(offset), int(position), int(inlined) if inlined else None)
                    for offset, position, inlined in V8_POSITION.findall(fields[5])]
                code["inlined_calls"] = [
                    (int(function), int(position), int(parent) if parent else None)
                    for function, position, parent in V8_INLINED_CALL.findall(fields[6])]
                code["inlined_functions"] = re.findall(r"S(0x[0-9a-fA-F]+)", fields[7])
                self.script_of_function[code["function"]] = code["script"]
        elif event == "script-source":
            name = unescape_v8(fields[2]).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
            script = V8Script(name, unescape_v8(fields[3]))
            self.scripts[int(fields[1])] = script
            if script.filename is not None:
                self.files.add(script.filename)
        elif event == "code-move":
            code = self._remove_code(int(fields[1], 16))
            if code is not None:
                size = code["end"] - code["start"]
                start = int(fields[2], 16)
                self._remove_overlaps(start, start + size)
                code["start"], code["end"] = start, start + size
                self._insert_code(code)
        elif event == "sfi-move":
            if fields[1] in self.script_of_function:
                self.script_of_function[fields[2]] = self.script_of_function[fields[1]]
        elif event == "shared-library":
            path = unescape_v8(fields[1])
            if re.search(r"/libsystem_kernel\.dylib$|/libc[.-][^/]*$", path):
                self.system_libraries.append(
                    SystemLibrary(path, int(fields[2], 16), int(fields[3], 16)))

    def _add_code(self, start, size, function, is_bytecode):
        end = start + max(size, 1)
        self._remove_overlaps(start, end)
        self._insert_code({
            "start": start, "end": end, "function": function, "script": None,
            "is_bytecode": is_bytecode,
            "positions": [], "inlined_calls": [], "inlined_functions": []})

    def _insert_code(self, code):
        index = bisect.bisect_left(self.starts, code["start"])
        self.starts.insert(index, code["start"])
        self.compiled.insert(index, code)

    def _remove_overlaps(self, start, end):
        first = bisect.bisect_left(self.starts, start)
        if first > 0 and self.compiled[first - 1]["end"] > start:
            first -= 1
        last = bisect.bisect_left(self.starts, end)
        del self.starts[first:last]
        del self.compiled[first:last]

    def _remove_code(self, start):
        index = bisect.bisect_left(self.starts, start)
        if index == len(self.starts) or self.starts[index] != start:
            return None
        del self.starts[index]
        return self.compiled.pop(index)

    def _find_code(self, address):
        index = bisect.bisect_right(self.starts, address) - 1
        if index >= 0 and address < self.compiled[index]["end"]:
            return self.compiled[index]
        return None

    def _read_tick(self, fields):
        address = int(fields[1], 16)
        calls = self._lines_at(address, is_innermost=True)
        caller = address
        for text in fields[6:]:
            if text.startswith("o"):
                continue  # "overflow": the stack was too deep to record all of it
            is_relative = text[0] in "+-"
            caller = caller + int(text, 16) if is_relative else int(text, 16)
            calls += self._lines_at(caller, is_innermost=False)
        state = int(fields[5])
        activity = RUNNING
        for library in self.system_libraries:
            if library.start <= address < library.end and state != V8_WRITING_LOG:
                activity = library.activity_at(address)
        # A sample that is due during a system call arrives when the call ends, so the time
        # since the previous sample belongs to that call.
        time = int(fields[2])
        elapsed = time - self.ticks[-1]["time"] if self.ticks else 0
        self.ticks.append({
            "time": time, "state": state, "calls": calls, "elapsed": max(elapsed, 1),
            "activity": activity})

    def _lines_at(self, address, is_innermost):
        """[(filename, line)] at an address. More than one if functions were merged into it."""
        code = self._find_code(address)
        if code is None or code["script"] is None:
            return []
        # Compiled callers are recorded by where they continue, which is just after the call.
        # Callers that V8 still interprets are recorded by the call itself.
        is_exact = is_innermost or code["is_bytecode"]
        offset = address - code["start"] - (0 if is_exact else 1)
        found = None
        for entry in code["positions"]:
            if entry[0] > offset:
                break
            found = entry
        if found is None:
            call = self._line_in(code["script"], None)
            return [call] if call is not None else []
        _offset, position, inlined = found
        calls = []
        while inlined is not None and inlined < len(code["inlined_calls"]):
            function, call_position, parent = code["inlined_calls"][inlined]
            script = None
            if 0 <= function < len(code["inlined_functions"]):
                script = self.script_of_function.get(code["inlined_functions"][function])
            calls.append(self._line_in(script, position))
            if parent is not None and parent >= inlined:
                break
            position, inlined = call_position, parent
        calls.append(self._line_in(code["script"], position))
        return [call for call in calls if call is not None]

    def _line_in(self, script_number, position):
        script = self.scripts.get(script_number)
        if script is None or script.filename is None:
            return None
        if position is None:
            return (script.filename, None)
        return script.locate(position)


class V8Script:
    def __init__(self, name, source):
        self.filename = None
        if name.startswith("file://"):
            name = re.split("[?#]", name)[0]
            self.filename = urllib.parse.unquote(name[len("file://"):])
        elif name.startswith("/"):
            self.filename = name
        self.line_starts = [0] + [match.end() for match in re.finditer("\n", source)]
        self.source_map = read_source_map(self.filename, source) if self.filename else None

    def locate(self, position):
        line = bisect.bisect_right(self.line_starts, position) - 1
        if self.source_map is not None:
            column = position - self.line_starts[line]
            original = self.source_map.locate(line, column)
            if original is not None:
                return original
        return (self.filename, line + 1)


def read_source_map(filename, source):
    """For JavaScript made from TypeScript: says which original line each part came from."""
    marks = re.findall(r"^//[#@] sourceMappingURL=(\S+)\s*$", source[-5_000_000:], re.MULTILINE)
    if not marks:
        return None
    try:
        if marks[-1].startswith("data:"):
            header, _comma, body = marks[-1].partition(",")
            is_base64 = header.endswith(";base64")
            text = base64.b64decode(body) if is_base64 else urllib.parse.unquote(body)
            folder = os.path.dirname(filename)
        else:
            map_path = os.path.join(os.path.dirname(filename), urllib.parse.unquote(marks[-1]))
            with open(map_path, encoding="utf-8") as map_file:
                text = map_file.read()
            folder = os.path.dirname(map_path)
        return SourceMap(json.loads(text), folder)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


class SourceMap:
    DIGITS = {character: value for value, character in enumerate(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")}

    def __init__(self, data, folder):
        self.files = []
        for name in data["sources"]:
            source_root = data.get("sourceRoot") or ""
            if source_root and not source_root.endswith("/"):
                source_root += "/"
            name = source_root + (name or "")
            if name.startswith("file://"):
                name = name[len("file://"):]
            self.files.append(os.path.normpath(os.path.join(folder, urllib.parse.unquote(name))))
        self.lines = []  # for each generated line: [(column, file, original line)]
        file_index = original_line = 0
        for group in data["mappings"].split(";"):
            column = 0
            segments = []
            for text in filter(None, group.split(",")):
                numbers = self._decode(text)
                column += numbers[0]
                if len(numbers) >= 4:
                    file_index += numbers[1]
                    original_line += numbers[2]
                    segments.append((column, file_index, original_line))
            self.lines.append(sorted(segments))

    def _decode(self, text):
        numbers = []
        value = shift = 0
        for character in text:
            digit = self.DIGITS[character]
            value += (digit & 31) << shift
            shift += 5
            if digit < 32:
                numbers.append(-(value >> 1) if value & 1 else value >> 1)
                value = shift = 0
        return numbers

    def locate(self, line, column):
        if line >= len(self.lines) or not self.lines[line]:
            return None
        segments = self.lines[line]
        index = bisect.bisect_right([segment[0] for segment in segments], column) - 1
        _column, file_index, original_line = segments[max(index, 0)]
        filename = self.files[file_index]
        return (filename, original_line + 1) if os.path.isfile(filename) else None


