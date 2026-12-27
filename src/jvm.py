# ---- Kotlin and Java ----
#
# Run with the profiler that comes with Java, Flight Recorder. It names classes rather than files,
# so the repo's sources are read to learn which file holds which class.

SOURCE_ENDINGS = (".kt", ".java")
JVM_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)", re.MULTILINE)
JVM_TYPE = re.compile(r"\b(?:class|object|interface|record|enum)\s+([A-Z_]\w*)")
JVM_FILE_NAME = re.compile(r'@file\s*:\s*JvmName\(\s*"(\w+)"\s*\)')
# The ways a Java program waits, each recorded with the line it waited on.
JFR_WAITS = ("jdk.ThreadSleep", "jdk.SocketRead", "jdk.FileRead", "jdk.ThreadPark",
             "jdk.JavaMonitorWait")
# Kept light, as what recording uses is Java's own work and not the program's.
JFR_SAMPLING = ",".join(["settings=default", "jdk.ExecutionSample#period=10ms",
                         *(f"{event}#threshold=1ms" for event in JFR_WAITS)])
JFR_DURATION = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?")


class JvmSources:
    """Which file of the repo each class comes from."""

    def __init__(self, root):
        self.files_by_class = defaultdict(set)
        self.line_counts = {}
        listed = git("-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        for path in listed.split("\0"):
            full_path = os.path.join(root, path)
            if not path.endswith(SOURCE_ENDINGS) or not os.path.isfile(full_path):
                continue
            with open(full_path, encoding="utf-8", errors="replace") as source:
                code = source.read()
            self.line_counts[full_path] = len(split_lines(code))
            package = JVM_PACKAGE.search(code)
            prefix = package[1].replace(".", "/") + "/" if package else ""
            names = set(JVM_TYPE.findall(code))
            if path.endswith(".kt"):
                # Functions outside any class are put in a class named after the file.
                stem = os.path.basename(path)[:-len(".kt")]
                named = JVM_FILE_NAME.search(code)
                names.add(named[1] if named else stem[:1].upper() + stem[1:] + "Kt")
            for name in names:
                self.files_by_class[prefix + name].add(full_path)

    def frame(self, class_name, line_number):
        """(file, line) for one frame of a stack, or None if it is not the repo's."""
        files = self.files_by_class.get(class_name.split("$")[0])
        if not files or len(files) != 1:
            return None
        full_path = next(iter(files))
        # Kotlin numbers the lines of code it copied in from elsewhere past the end of the file.
        if not 0 < line_number <= self.line_counts[full_path]:
            return None
        return full_path, line_number


def measure_jvm(target, arguments, reader, folder):
    java = find_program("java", "cost-blame needs a JDK, version 17 or later, to measure it.")
    jfr = jfr_next_to(java)
    if target.endswith(".kt"):
        arguments = ["-jar", build_kotlin_file(target, reader, folder), *arguments]
    elif reader.checkout and not any(word.endswith(".java") for word in arguments):
        fail("a built .jar is the same for every commit. Give a .kt or .java file instead")
    recording = os.path.join(folder, "recording.jfr")
    command = [java, *recording_flags(recording), *arguments]
    exit_code, used = run_program(command)
    reader.total = max(0.0, used - recording_cost(java, folder))
    if not os.path.isfile(recording) or os.path.getsize(recording) == 0:
        if exit_code != 0:
            sys.exit(exit_code)
        fail("Java did not write a recording. This needs JDK 17 or later.")
    read_recording(jfr, recording, reader)
    return exit_code


def recording_flags(recording):
    return [f"-XX:StartFlightRecording=filename={recording},{JFR_SAMPLING}", "-Xlog:jfr*=off"]


def recording_cost(java, folder):
    """CPU seconds that recording adds to a run, found by running a program that does nothing."""
    with open(os.path.join(folder, "Nothing.java"), "w") as source:
        source.write("public class Nothing { public static void main(String[] arguments) {} }\n")
    javac = os.path.join(os.path.dirname(jfr_next_to(java)), "javac")
    subprocess.run([javac, "-d", folder, os.path.join(folder, "Nothing.java")], check=True,
                   stdout=sys.stderr)
    recording = os.path.join(folder, "nothing.jfr")
    costs = []
    for _ in range(5):
        _exit_code, recorded = run_program([java, *recording_flags(recording), "-cp", folder, "Nothing"])
        _exit_code, plain = run_program([java, "-cp", folder, "Nothing"])
        costs.append(recorded - plain)
    return max(0.0, statistics.median(costs))


def jfr_next_to(java):
    settings = subprocess.run([java, "-XshowSettings:properties", "-version"],
                              capture_output=True, encoding="utf-8", errors="replace")
    home = re.search(r"^\s*java\.home = (.+)$", settings.stderr, re.MULTILINE)
    jfr = os.path.join(home[1].strip(), "bin", "jfr") if home else ""
    if not os.path.isfile(jfr):
        fail("cost-blame needs a full JDK, which has the jfr program, not only a Java runtime.")
    return jfr


def build_kotlin_file(script, reader, folder):
    compiler = find_program("kotlinc", "Install it from kotlinlang.org, or with: brew install kotlin")
    if reader.checkout:
        refuse_files_from(reader.checkout, [os.path.realpath(script)])
    jar = os.path.join(folder, "program.jar")
    command = [compiler, os.path.abspath(script), "-include-runtime", "-d", jar]
    if subprocess.run(command, stdout=sys.stderr).returncode != 0:
        fail("kotlinc could not build it")
    return jar


def read_recording(jfr, recording, reader):
    wanted = ",".join(["jdk.ExecutionSample", *JFR_WAITS])
    printed = subprocess.run([jfr, "print", "--json", "--events", wanted, recording],
                             capture_output=True, encoding="utf-8", errors="replace")
    if printed.returncode != 0:
        fail(f"could not read Java's recording: {printed.stderr.strip()}")
    events = json.loads(printed.stdout)["recording"]["events"]
    sources = JvmSources(reader.paths.root)
    times_by_thread = defaultdict(list)
    samples = []
    for event in events:
        values = event["values"]
        calls = []
        for frame in (values.get("stackTrace") or {}).get("frames", []):
            found = sources.frame(frame["method"]["type"]["name"], frame.get("lineNumber", 0))
            if found:
                calls.append(found)
        if event["type"] != "jdk.ExecutionSample":
            # Other threads wait whenever there is nothing for them to do.
            if (values.get("eventThread") or {}).get("javaName") == "main":
                reader.wait(calls, duration_seconds(values.get("duration", "")))
            continue
        thread = (values.get("sampledThread") or {}).get("javaThreadId")
        times_by_thread[thread].append(seconds_of_day(values["startTime"]))
        samples.append(calls)
    # The time a sample stands for: how far apart they really came.
    gaps = []
    for times in times_by_thread.values():
        times.sort()
        gaps += [later - earlier for earlier, later in zip(times, times[1:])]
    interval = 0.01
    if gaps:
        # The average, as samples get skipped on a busy computer. Long gaps are a thread at rest.
        usual = statistics.median(gaps)
        interval = statistics.mean([gap for gap in gaps if gap <= 5 * usual] or [usual])
    if samples:
        interval = min(interval, reader.total / len(samples))
    for calls in samples:
        reader.charge(calls, interval)


def duration_seconds(duration):
    """From a length of time such as PT1M2.5S."""
    match = JFR_DURATION.match(duration)
    if not match:
        return 0.0
    hours, minutes, seconds = (float(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def seconds_of_day(start_time):
    """From a time such as 2026-01-31T15:38:19.000058709-07:00."""
    clock = re.search(r"T(\d\d):(\d\d):(\d\d(?:\.\d+)?)", start_time)
    return int(clock[1]) * 3600 + int(clock[2]) * 60 + float(clock[3])
