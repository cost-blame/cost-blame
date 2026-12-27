class ProfileReader:
    """Collects cost per line from the profiler of another language."""

    unit = "seconds"
    missed_peak = 0

    def __init__(self, paths):
        self.paths = paths
        self.cost_by_line = defaultdict(float)
        self.total = 0.0
        self.source_files = set()  # every file whose code ran, wherever it is
        self.checkout = None  # during --commits: the user's own files, which must not be run
        self.scratch = None  # during --commits: a folder shared by all its runs
        self.startup = None  # what was spent before the program listened for connections
        self.is_server_run = False
        self.waiting_by_line = defaultdict(float)

    def wait(self, calls, seconds):
        """Notes time the program waited, on the innermost line of the repo."""
        for filename, line_number in calls:
            path = self.paths.lookup(filename)
            if path is not None and line_number:
                self.waiting_by_line[(path, line_number)] += seconds
                return

    def charge(self, calls, seconds):
        """Bills the innermost line of the repo. calls: [(filename, line)], innermost first."""
        for filename, line_number in calls:
            path = self.paths.lookup(filename)
            if path is not None:
                if line_number:
                    self.cost_by_line[(path, line_number)] += seconds
                return  # without a line number it stays unassigned, instead of blaming a caller


def run_other_language(language, options, paths, destination, history_path, machine):
    if options.mem:
        fail("--mem only works with Python for now")
    if options.module:
        fail("-m only works with Python")
    version = current_version(paths.root)
    if options.copy_of:
        version["dirty"] = False
    script = script_among(options.target, options.target_arguments)
    script_path = None
    if script is not None:
        if not os.path.isfile(script):
            fail(f"no such script: {script}")
        script_path = paths.lookup(os.path.realpath(script))
    reader = ProfileReader(paths)
    measure = {"node": measure_node, "go": measure_go, "rust": measure_rust,
               "swift": measure_swift, "jvm": measure_jvm}[language]
    reader.checkout = options.copy_of
    reader.scratch = options.scratch
    folder = os.path.realpath(tempfile.mkdtemp(prefix="cost-blame-run-", dir=options.scratch))
    try:
        exit_code = measure(options.target, options.target_arguments, reader, folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    reader.is_server_run = options.stopped_is_done or exit_code in (130, 143)
    if options.stopped_is_done and exit_code in (130, 143):
        exit_code = 0  # --while stopped it
    if options.copy_of:
        if exit_code != 0:
            sys.exit(exit_code)
        refuse_files_from(options.copy_of, reader.source_files)
    if options.hide_script:
        reader.cost_by_line = {
            (path, line): cost for (path, line), cost in reader.cost_by_line.items()
            if path != script_path}
        script_path = None
    reader.total = max(reader.total, sum(reader.cost_by_line.values()))
    # A server that waits for its next request is not slow, so its waiting is left out.
    if not reader.is_server_run:
        reader.waiting = waiting_report(paths.root, reader.waiting_by_line)
    reader.is_rough = language == "go" and reader.total < SHORT_GO_RUN
    save_profile(reader, paths.root, destination, history_path, "cpu", version, script_path,
                 options, machine)
    sys.exit(exit_code)


def run_program(command, environment=None):
    """Runs the user's program as it normally would. Returns (exit code, CPU seconds)."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    try:
        process = subprocess.Popen(command, env=environment)
    except OSError as error:
        fail(f"could not start {command[0]}: {error.strerror}")
    previous_handlers = {}
    for signal_number in (signal.SIGTERM, signal.SIGHUP):
        # Passed on, so that the program ends first and the temporary files get removed.
        if signal.getsignal(signal_number) != signal.SIG_IGN:
            previous_handlers[signal_number] = signal.signal(
                signal_number, lambda number, _frame: process.send_signal(number))
    while True:
        try:
            exit_code = process.wait()
            break
        except KeyboardInterrupt:
            pass  # Ctrl-C reaches the program too. Let it decide how to end.
    for signal_number, handler in previous_handlers.items():
        signal.signal(signal_number, handler)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu_seconds = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
    if exit_code < 0:
        exit_code = 128 - exit_code  # ended by a signal; shells report it this way
    return exit_code, cpu_seconds


def find_program(name, hint):
    program = shutil.which(name)
    if program is None:
        fail(f"{name} is not installed, or not on your PATH. {hint}")
    return program


