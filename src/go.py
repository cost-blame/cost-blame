# ---- Go ----
#
# Uses Go's own profiler. `go test` can switch it on. A normal program cannot, so main() is
# wrapped in a temporary copy that only the compiler sees (`go build -overlay`).

# Finds code, by also matching the strings and comments that must be left alone.
GO_TOKEN = re.compile(
    r"//[^\n]*|/\*.*?\*/|`[^`]*`|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'"
    r"|(?P<package>\bpackage\s+main\b)"
    r"|(?P<main>^func\s+main\s*\(\s*\))"
    r"|(?P<exit>(?<![\w.])os\.Exit\()"
    r"|(?P<signals>\bsignal\.Notify(?:Context)?\()", re.DOTALL | re.MULTILINE)
GO_IMPORTS = ('; import (costBlameOS "os"; costBlamePprof "runtime/pprof"; costBlameSync "sync"; '
              'costBlameRuntime "runtime"; costBlameTime "time"; costBlameStrings "strings"; '
              'costBlameFmt "fmt"; costBlameUnix "syscall")')
GO_WRAPPER = r"""

var costBlameFinish costBlameSync.Once
var costBlameOutput *costBlameOS.File

var costBlameWaits = map[string]int64{}
var costBlameLock costBlameSync.Mutex

func costBlameCPU() int64 {
	var used costBlameUnix.Rusage
	costBlameUnix.Getrusage(costBlameUnix.RUSAGE_SELF, &used)
	return used.Utime.Nano() + used.Stime.Nano()
}

// Notes where the main goroutine waits while the program hardly uses the CPU.
func costBlameWatch() {
	stacks := make([]byte, 1<<16)
	clock, cpu := costBlameTime.Now(), costBlameCPU()
	for {
		costBlameTime.Sleep(10 * costBlameTime.Millisecond)
		now, used := costBlameTime.Now(), costBlameCPU()
		elapsed, busy := now.Sub(clock).Nanoseconds(), used-cpu
		clock, cpu = now, used
		if busy*5 >= elapsed {
			continue
		}
		text := string(stacks[:costBlameRuntime.Stack(stacks, true)])
		for _, goroutine := range costBlameStrings.Split(text, "\n\n") {
			if costBlameStrings.HasPrefix(goroutine, "goroutine 1 [") {
				costBlameLock.Lock()
				costBlameWaits[goroutine[costBlameStrings.Index(goroutine, "\n")+1:]] += elapsed - busy
				costBlameLock.Unlock()
			}
		}
	}
}

func costBlameSaveWaits(path string) {
	costBlameLock.Lock()
	defer costBlameLock.Unlock()
	output, err := costBlameOS.Create(path)
	if err != nil {
		return
	}
	defer output.Close()
	for stack, waited := range costBlameWaits {
		costBlameFmt.Fprintf(output, "wait %d\n%s\n", waited, stack)
	}
}

func costBlameStop() {
	costBlameFinish.Do(func() {
		costBlameSaveWaits(costBlameOutput.Name() + ".waits")
		costBlamePprof.StopCPUProfile()
		costBlameOutput.Close()
	})
}

func costBlameExit(exit func(int), code int) {
	costBlameStop()
	exit(code)
}

func main() {
	output, err := costBlameOS.Create(costBlameOS.Getenv("COST_BLAME_PROFILE"))
	if err != nil {
		panic(err)
	}
	costBlameOS.Unsetenv("COST_BLAME_PROFILE")
	costBlameOutput = output
	if err := costBlamePprof.StartCPUProfile(output); err != nil {
		panic(err)
	}
	defer costBlameStop()
	go costBlameWatch()
	//watch
	costBlameMain()
}
"""


# For a program that does not handle Ctrl-C itself, such as most servers. It would end on the spot,
# before the profile is written.
GO_SIGNAL_IMPORTS = '; import (costBlameSignal "os/signal"; costBlameSyscall "syscall")'
GO_SIGNAL_WATCH = """signals := make(chan costBlameOS.Signal, 1)
	costBlameSignal.Notify(signals, costBlameOS.Interrupt, costBlameSyscall.SIGTERM)
	go func() {
		received := <-signals
		costBlameStop()
		costBlameOS.Exit(128 + int(received.(costBlameSyscall.Signal)))
	}()"""


def measure_go(target, arguments, reader, folder):
    go = find_program("go", "cost-blame needs it to build Go.")
    if target != "go":
        action = "run"
        if not target.endswith(".go") and not os.path.isabs(target):
            target = os.path.join(".", target)  # go takes a bare name for a standard package
        arguments = [target, *arguments]
    else:
        action = arguments[0] if arguments else ""
        arguments = arguments[1:]
    profile = os.path.join(folder, "cpu.pprof")
    program = os.path.join(folder, "program")
    if action == "test":
        refuse_uneven_benchmarks(arguments)
        # With -trimpath the profile has no full paths, so nothing could be matched to a line.
        kept = [flag for flag in arguments if flag not in ("-trimpath", "--trimpath")]
        command = [go, "test", f"-cpuprofile={profile}", f"-o={program}",
                   "-trimpath=false", *kept]
        exit_code, _cpu_seconds = run_program(command)
        cpu_seconds = 0.0  # also holds the time to compile, so it is of no use here
    elif action == "run":
        flags, package, program_arguments = split_go_run(arguments)
        overlay = wrap_go_main(go, flags, package, folder, reader.checkout)
        build = [go, "build", "-buildvcs=false", f"-overlay={overlay}", f"-o={program}",
                 *flags, "-trimpath=false", *package]
        if subprocess.run(build, stdout=sys.stderr).returncode != 0:
            fail("go could not build it")
        environment = {**os.environ, "COST_BLAME_PROFILE": profile}
        exit_code, cpu_seconds = run_program([program, *program_arguments], environment)
    else:
        fail("for Go, use `go run` or `go test`, such as: git cost-blame go run .")

    if not os.path.isfile(profile) or os.path.getsize(profile) == 0:
        if exit_code != 0:
            print("cost-blame: nothing was measured, because the program ended early",
                  file=sys.stderr)
            # 130 and 143 mean "stopped as asked", so with nothing measured they would mislead.
            sys.exit(1 if exit_code in (130, 143) else exit_code)
        fail("the program ended without finishing its profile. It may have called os.Exit "
             "or log.Fatal outside its main package.")
    with open(profile, "rb") as source:
        samples = read_pprof(source.read(), reader)
    read_go_waits(profile + ".waits", reader)
    # Go leaves out what ran before main(), and on macOS drops samples of busy threads.
    reader.total = max(reader.total, cpu_seconds)
    if samples < FEW_GO_SAMPLES:
        print(f"cost-blame: only {samples} sample(s), because Go takes 100 a second. Give the "
              "program more work for a useful result.", file=sys.stderr)
    return exit_code


def read_go_waits(path, reader):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as source:
        blocks = source.read().split("wait ")[1:]
    for block in blocks:
        nanoseconds, _newline, stack = block.partition("\n")
        calls = [(filename, int(line))
                 for filename, line in re.findall(r"^\t(.+):(\d+)(?: \+0x\w+)?$", stack, re.MULTILINE)]
        reader.wait(calls, int(nanoseconds) / 1e9)


def refuse_uneven_benchmarks(arguments):
    names = [argument.lstrip("-").split("=")[0].replace("test.", "", 1) for argument in arguments]
    if "bench" not in names:
        return
    for index, name in enumerate(names):
        if name == "benchtime":
            _name, _equals, value = arguments[index].partition("=")
            value = value or "".join(arguments[index + 1:index + 2])
            if value.endswith("x"):
                return
    # By default Go repeats each benchmark for one second, so slow and fast code cost the same.
    fail("add -benchtime=1000x (any fixed number), so that every version does the same work")


def split_go_run(arguments):
    """Splits what follows `go run` into (build flags, package or files, program arguments)."""
    index = 0
    while index < len(arguments) and arguments[index].startswith("-"):
        flag = arguments[index].replace("--", "-", 1).split("=")[0]
        if flag in GO_FLAGS_REFUSED:
            fail(f"cost-blame does not work with go run {flag}")
        has_separate_value = flag in GO_FLAGS_WITH_VALUE and "=" not in arguments[index]
        index += 2 if has_separate_value else 1
    end = index
    while end < len(arguments) and arguments[end].endswith(".go"):
        end += 1
    end = max(end, index + 1)
    if index >= len(arguments):
        fail("which Go program? For the current folder: git cost-blame go run .")
    return arguments[:index], arguments[index:end], arguments[end:]


def wrap_go_main(go, flags, package, folder, checkout):
    """Writes changed copies of the main package's files. Returns the overlay file for go."""
    listing = subprocess.run([go, "list", "-json=Dir,Name,GoFiles,CgoFiles", *flags, *package],
                             stdout=subprocess.PIPE, encoding="utf-8")
    if listing.returncode != 0:
        fail("go could not find that program")
    try:
        details = json.loads(listing.stdout)
    except ValueError:
        fail("that matches more than one Go package. Name just one")
    if details.get("Name") != "main":
        fail(f"{package[0]} is not a program: its package is not main")
    if checkout:
        refuse_files_from(checkout, [os.path.join(details["Dir"], "main.go")])
    sources = {}
    for name in [*(details.get("GoFiles") or []), *(details.get("CgoFiles") or [])]:
        with open(os.path.join(details["Dir"], name), encoding="utf-8", newline="") as source:
            sources[name] = source.read()
    handles_signals = any(
        match["signals"] for code in sources.values() for match in GO_TOKEN.finditer(code))
    replacements = {}
    wrapped = False
    for name, code in sources.items():
        original_path = os.path.join(details["Dir"], name)
        changed, has_main = wrap_go_code(code, watch_signals=not handles_signals)
        if changed == code:
            continue
        wrapped = wrapped or has_main
        copy_path = os.path.join(folder, f"{len(replacements)}_{name}")
        with open(copy_path, "w", encoding="utf-8", newline="") as output:
            output.write(changed)
        replacements[original_path] = copy_path
    if not wrapped:
        fail("could not find func main()")
    overlay_path = os.path.join(folder, "overlay.json")
    write_json(overlay_path, {"Replace": replacements})
    return overlay_path


def wrap_go_code(code, watch_signals=False):
    """Keeps every line where it was, so that line numbers stay right."""
    has_main = any(match["main"] for match in GO_TOKEN.finditer(code))

    imports = GO_IMPORTS
    wrapper = GO_WRAPPER.replace("\t//watch\n", "")
    if watch_signals:
        imports += GO_SIGNAL_IMPORTS
        wrapper = GO_WRAPPER.replace("//watch", GO_SIGNAL_WATCH)

    def replace(match):
        if match["package"] and has_main:
            return match[0] + imports
        if match["main"]:
            return "func costBlameMain()"
        if match["exit"]:
            return "costBlameExit(os.Exit, "
        return match[0]
    changed = GO_TOKEN.sub(replace, code)
    return (changed + wrapper if has_main else changed), has_main


def cpu_value_column(sample_types):
    """Which of a profile's numbers is CPU time. Returns (column, seconds per unit)."""
    units = {"nanoseconds": 1e-9, "microseconds": 1e-6, "milliseconds": 1e-3, "seconds": 1.0}
    timed = [(column, name, unit) for column, (name, unit) in enumerate(sample_types)
             if unit in units]
    # A profile from a live service may time waiting too, so CPU time is asked for by name.
    named = [entry for entry in timed if "cpu" in entry[1].lower()]
    if not named and len(timed) == 1 and "wall" not in timed[0][1].lower():
        named = timed
    if not named:
        return None
    column, _name, unit = named[0]
    return column, units[unit]


def read_pprof(data, reader):
    """Reads a CPU profile in the pprof format. Returns how many samples it holds."""
    strings, functions, locations, samples, sample_types = [], {}, {}, [], []
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    for field, value in protobuf_fields(data):
        if field == 1:
            sample_type = dict(protobuf_fields(value))
            sample_types.append((sample_type.get(1, 0), sample_type.get(2, 0)))
        elif field == 2:
            samples.append(value)
        elif field == 4:
            number, lines = 0, []
            for location_field, location_value in protobuf_fields(value):
                if location_field == 1:
                    number = location_value
                elif location_field == 4:
                    line = dict(protobuf_fields(location_value))
                    lines.append((line.get(1, 0), line.get(2, 0)))
            locations[number] = lines
        elif field == 5:
            function = dict(protobuf_fields(value))
            functions[function.get(1, 0)] = function.get(4, 0)
        elif field == 6:
            strings.append(value.decode("utf-8", "replace"))
    column = cpu_value_column([(strings[name], strings[unit]) for name, unit in sample_types])
    if column is None:
        fail("that profile has no CPU time in it. Take a CPU profile, not a memory or wall-time one")
    time_index, seconds_per_unit = column
    count = 0
    for sample in samples:
        location_numbers, values = [], []
        for field, value in protobuf_fields(sample):
            if field in (1, 2):
                numbers = protobuf_numbers(value) if isinstance(value, bytes) else [value]
                (location_numbers if field == 1 else values).extend(numbers)
        calls = []
        for number in location_numbers:
            for function_number, line_number in locations.get(number, []):
                calls.append((strings[functions.get(function_number, 0)], line_number))
        seconds = values[time_index] * seconds_per_unit
        count += values[0]
        reader.total += seconds
        reader.charge(calls, seconds)
    reader.source_files.update(strings[index] for index in functions.values())
    return count


def protobuf_number(data, position):
    number = shift = 0
    while True:
        byte = data[position]
        position += 1
        number |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return number, position


def protobuf_numbers(data):
    numbers = []
    position = 0
    while position < len(data):
        number, position = protobuf_number(data, position)
        numbers.append(number)
    return numbers


def protobuf_fields(data):
    """Yields (field number, value). Values are numbers, or bytes for text and nested parts."""
    position = 0
    while position < len(data):
        key, position = protobuf_number(data, position)
        wire_type = key & 7
        if wire_type == 0:
            value, position = protobuf_number(data, position)
        else:
            length = {1: 8, 5: 4}.get(wire_type)
            if length is None:
                length, position = protobuf_number(data, position)
            value = data[position:position + length]
            position += length
        yield key >> 3, value


