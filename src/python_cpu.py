class RepoPaths:
    """Turns a filename from a stack frame into a repo path, or None."""

    def __init__(self, root, skipped_folders=SKIPPED_FOLDERS):
        self.root = root
        self.skipped_folders = skipped_folders
        self.known = {}

    def lookup(self, filename):
        if filename not in self.known:
            self.known[filename] = self._resolve(filename)
        return self.known[filename]

    def _resolve(self, filename):
        if filename.startswith("<"):
            return None
        full_path = os.path.realpath(filename)
        if full_path == os.path.realpath(__file__):
            return None
        if not full_path.startswith(self.root + os.sep):
            return None
        relative_path = os.path.relpath(full_path, self.root)
        if self.skipped_folders & set(relative_path.split(os.sep)):
            return None
        return relative_path

    def nearest_frame(self, frame):
        """The given frame, or its closest caller, that runs code from the repo."""
        while frame is not None and self.lookup(frame.f_code.co_filename) is None:
            frame = frame.f_back
        return frame


def line_of(frame):
    line_number = frame.f_lineno
    # A Jinja template runs as generated Python, whose line numbers are not the template's.
    template = frame.f_globals.get("__jinja_template__")
    if template is not None and line_number:
        line_number = template.get_corresponding_lineno(line_number)
    return (frame.f_code.co_filename, line_number)


def cpu_nanoseconds():
    """CPU time this program has used."""
    if sys.platform == "darwin":
        return time.process_time_ns()
    # While a profiling timer runs, Linux only updates process_time() every few milliseconds.
    used = resource.getrusage(resource.RUSAGE_SELF)
    return int((used.ru_utime + used.ru_stime) * 1e9)


class LineTimer:
    """Times each line of the repo's code for a moment, starting from a running frame.

    Needed because Python only delivers signals at certain points, such as the end of a
    loop. The line a sample lands on is often not the line that used the time.
    """

    def __init__(self, paths, when_finished):
        self.paths = paths
        self.active = False
        self.overhead = 0.0
        self.when_finished = lambda: None
        self.overhead = statistics.median(self._measure_overhead() for _ in range(9))
        self.when_finished = when_finished

    def start(self, frame, wanted_nanoseconds, clock=None):
        """Times from now on.

        With several threads, clock counts the CPU time of this thread alone.
        """
        self.clock = clock or cpu_nanoseconds
        self.active = False
        self.first_line = line_of(frame)
        # Unknown at first: this line is already under way, and switching timing on is slow.
        self.current_line = None
        self.lap_start = None  # timing ends here, so that it covers whole laps of a loop
        self.wanted_nanoseconds = wanted_nanoseconds
        self.was_line_reported = False
        self.seconds_before_timing = 0.0  # CPU time the first line used until it ended
        self.is_loop = False  # becomes true if the first line comes around again
        self.nanoseconds = defaultdict(int)
        self.visits = defaultdict(int)
        self.lines_timed = 0
        self.traced_frames = []
        self.already_counted = 0  # nanoseconds accounted for since cpu_checked
        self.cpu_checked = self.clock()
        self.started = self.paused = self.resumed = time.perf_counter_ns()
        self.active = True
        while frame is not None:
            if self.paths.lookup(frame.f_code.co_filename) is not None:
                frame.f_trace = self._on_line
                self.traced_frames.append(frame)
            frame = frame.f_back
        sys.settrace(self._on_call)

    def _add_time(self, now):
        if self.current_line is None:
            return
        # The time since the last line was timed, spent in this tool. When it is long, another
        # program had the CPU, so most of it was not CPU time.
        tool_time = min(self.resumed - self.paused, LONG_LINE_NANOSECONDS)
        self.already_counted += tool_time
        self.paused = now
        spent = now - self.resumed
        if spent > LONG_LINE_NANOSECONDS:
            # It may have been waiting, for example on a network. Count only CPU time.
            cpu_now = self.clock()
            cpu_spent = cpu_now - self.cpu_checked - self.already_counted
            spent = max(0, min(spent, cpu_spent))
            self.cpu_checked = cpu_now
            self.already_counted = 0
        else:
            self.already_counted += spent
        self.nanoseconds[self.current_line] += spent
        self.visits[self.current_line] += 1
        self.lines_timed += 1

    def _on_call(self, frame, _event, _argument):
        if not self.active:
            # A test or debugger saved this tracer while timing, and put it back later.
            sys.settrace(None)
            return None
        self._add_time(time.perf_counter_ns())
        is_repo_code = self.paths.lookup(frame.f_code.co_filename) is not None
        if is_repo_code and line_of(frame) == self.first_line:
            self.is_loop = True  # a function that is called again and again
        self.resumed = time.perf_counter_ns()
        return self._on_line if is_repo_code else None

    def _on_line(self, frame, event, _argument):
        now = time.perf_counter_ns()
        if not self.active:
            return None
        self._add_time(now)
        if event == "line":
            line = line_of(frame)
            is_first_report = not self.was_line_reported
            self.was_line_reported = True
            if is_first_report and line == self.first_line:
                # Python 3.9 can report the line under way again, with its slow part already done.
                return self._on_line
            if line == self.first_line:
                self.is_loop = True
            if self.lap_start is None:
                self.lap_start = line
                self.started = self.paused = now
                self.already_counted = 0
                cpu_now = self.clock()
                self.seconds_before_timing = (cpu_now - self.cpu_checked) / 1e9
                self.cpu_checked = cpu_now
            elif self.is_loop and line == self.lap_start:
                if now - self.started >= self.wanted_nanoseconds:
                    self.finish()
                    return None
            self.current_line = line
        elif event == "return":
            caller = self.paths.nearest_frame(frame.f_back)
            if caller is not None:
                self.current_line = line_of(caller)
        if self.lines_timed >= MOST_LINES_TIMED:
            self.finish()
            return None
        self.resumed = time.perf_counter_ns()
        return self._on_line

    def finish_early(self):
        if sys.gettrace() == self._on_call:
            self._add_time(time.perf_counter_ns())
        self.finish()

    def finish(self):
        # Leaves it alone if the script has since installed a tracer of its own.
        if sys.gettrace() == self._on_call:
            sys.settrace(None)
        self.active = False
        for frame in self.traced_frames:
            frame.f_trace = None
        self.traced_frames = []
        self.when_finished()

    def seconds_by_line(self):
        seconds = {}
        for line, nanoseconds in self.nanoseconds.items():
            own_nanoseconds = nanoseconds - self.visits[line] * self.overhead
            seconds[line] = max(0.0, own_nanoseconds / 1e9)
        return seconds

    def _measure_overhead(self):
        """Nanoseconds that timing itself adds to every line."""
        code = "def work():\n for _ in range(300):\n  a = 1\n  a = 2\nwork()\n"
        # Named as if it were in the repo, so that its lines get timed.
        program = compile(code, os.path.join(self.paths.root, "timing check"), "exec")
        exec(program, {})
        started = time.perf_counter_ns()
        exec(program, {})
        normal_nanoseconds = time.perf_counter_ns() - started
        self.start(sys._getframe(), LINE_TIMING_NANOSECONDS)
        exec(program, {})
        self.finish()
        timed_nanoseconds = sum(self.nanoseconds.values())
        return max(0.0, (timed_nanoseconds - normal_nanoseconds) / max(1, self.lines_timed))


def library_of(filename):
    """The library or part of Python a file belongs to, such as "starlette" or "json"."""
    parts = filename.replace("\\", "/").split("/")
    for marker in ("site-packages", "dist-packages"):
        if marker in parts:
            name = parts[parts.index(marker) + 1]
            break
    else:
        folders = [number for number, part in enumerate(parts) if re.fullmatch(r"python3\.\d+t?", part)]
        if not folders or folders[-1] + 1 >= len(parts):
            return None
        name = parts[folders[-1] + 1]
    return name[:-len(".py")] if name.endswith(".py") else name


class CpuMeter:
    """Samples the CPU time used. Library time is billed to the repo line that called it."""

    unit = "seconds"
    missed_peak = 0

    def __init__(self, paths):
        self.paths = paths
        self.cost_by_line = defaultdict(float)
        self.total = 0.0
        self.sampled_seconds = 0.0
        # For samples with none of your lines in them: which library was running.
        self.seconds_by_library = defaultdict(float)
        # For each function of yours that a library or framework called: the samples under it.
        self.seconds_by_handler = defaultdict(float)
        self.sampled_total = 0.0
        self.shares_by_first_line = {}  # how loops split their cost, by where a sample landed
        self.line_timer = LineTimer(paths, self._split_between_lines)
        self.threads = ThreadSampler(paths, self)
        self.uses_thread_clock = False
        self.startup = None  # what was spent before the program listened for connections
        self.original_listen = socket.socket.listen

    def _charge_what_start_up_used_last(self):
        """Books the time since the last sample, which would otherwise count as the server's work."""
        if threading.current_thread() is not threading.main_thread():
            return
        if self.line_timer.active:
            self.line_timer.finish_early()
        now = self._main_cpu_seconds()
        elapsed = now - self.last_cpu_time
        self.last_cpu_time = now
        self.total += elapsed
        repo_frame = self.paths.nearest_frame(sys._getframe())
        if repo_frame is not None:
            self._charge(line_of(repo_frame), elapsed)

    def _note_listening(self):
        if self.startup is None:
            self._charge_what_start_up_used_last()
            used = (cpu_nanoseconds() - self.process_time_at_start) / 1e9
            self.startup = (used, dict(self.cost_by_line))
            # What follows is the server's work, so starting up is not part of these.
            self.seconds_by_library.clear()
            self.seconds_by_handler.clear()
            self.sampled_total = 0.0

    def _watch_for_listening(self):
        """Notes the moment a server begins to listen.

        A sample cannot be relied on for this: while the main thread waits, it may not run for half
        a second, and other threads have answered many requests by then.
        """
        original, note = self.original_listen, self._note_listening

        def listen(listener, *arguments):
            original(listener, *arguments)
            if listener.family in (socket.AF_INET, socket.AF_INET6):
                note()

        socket.socket.listen = listen

    def start(self):
        self.process_time_at_start = cpu_nanoseconds()
        self.threads.start()
        self._watch_for_listening()
        self.last_cpu_time = cpu_nanoseconds() / 1e9
        signal.signal(signal.SIGPROF, self._sample)
        signal.setitimer(signal.ITIMER_PROF, SAMPLE_SECONDS, SAMPLE_SECONDS)

    def _sample(self, _signal_number, frame):
        if frame is None or frame.f_code.co_filename == __file__:
            return  # interrupted this tool, so leave it to the next sample
        if self.threads.has_threads and not self.uses_thread_clock:
            # From here on, the other threads are charged for their own CPU time.
            self.uses_thread_clock = True
            self.last_cpu_time = time.thread_time()
            return
        if self.line_timer.active:
            in_repo = self.paths.lookup(frame.f_code.co_filename) is not None
            if not in_repo or sys.gettrace() != self.line_timer._on_call:
                # Timing slows down every call a library makes, so do not stay in one.
                self.line_timer.finish_early()
            return
        if self.startup is None:
            self._note_if_listening()
        # Weight by elapsed CPU time: one long C call delivers only one signal.
        now = self._main_cpu_seconds()
        elapsed = now - self.last_cpu_time
        self.last_cpu_time = now
        self.total += elapsed
        repo_frame = self.paths.nearest_frame(frame)
        self.note_sample(frame, repo_frame, elapsed)
        if repo_frame is None:
            return
        if sys.gettrace() is not None:
            # A debugger or coverage tool is using the only tracer there is.
            self._charge(line_of(repo_frame), elapsed)
            return
        self.sampled_seconds = elapsed
        wanted_nanoseconds = LINE_TIMING_NANOSECONDS
        if elapsed > 2 * SAMPLE_SECONDS:
            # Something slow held up the signal. Look long enough to see it come around.
            wanted_nanoseconds = int(3 * elapsed * 1e9)
        clock = time.thread_time_ns if self.uses_thread_clock else None
        self.line_timer.start(repo_frame, wanted_nanoseconds, clock=clock)

    def note_sample(self, frame, repo_frame, seconds):
        """Notes which library ran, or which of your functions the work was for."""
        self.sampled_total += seconds
        if repo_frame is None:
            library = library_of(frame.f_code.co_filename)
            if library is not None:
                self.seconds_by_library[library] += seconds
            return
        handler = None
        while repo_frame is not None:
            code = repo_frame.f_code
            if code.co_name != "<module>" and self.paths.lookup(code.co_filename) is not None:
                handler = code  # the outermost one wins
            repo_frame = repo_frame.f_back
        if handler is not None:
            # A function's first line is its decorator, which is where a route is written.
            path = self.paths.lookup(handler.co_filename)
            self.seconds_by_handler[(path, handler.co_firstlineno, handler.co_name)] += seconds

    def _note_if_listening(self):
        # For servers that listen without Python's own sockets, such as uvicorn with uvloop.
        before = self._main_cpu_seconds()
        if has_listening_socket():
            self._note_listening()
        self.last_cpu_time += self._main_cpu_seconds() - before  # the look is not the program's

    def _main_cpu_seconds(self):
        return time.thread_time() if self.uses_thread_clock else cpu_nanoseconds() / 1e9

    def _split_between_lines(self):
        timer = self.line_timer
        self.charge_timed(timer, self.sampled_seconds)
        if timer.lap_start is not None:
            self.last_cpu_time = self._main_cpu_seconds()  # leaves out the time spent on timing

    def charge_timed(self, timer, sampled_seconds):
        """Charges what one timing found, and the sample that started it."""
        seconds_by_line = timer.seconds_by_line()
        timed_seconds = sum(seconds_by_line.values())
        sampled_seconds += timer.seconds_before_timing
        self.total += timer.seconds_before_timing
        for line, seconds in seconds_by_line.items():
            self._charge(line, seconds)
        if timer.is_loop and timed_seconds > 0:
            shares = {line: seconds / timed_seconds for line, seconds in seconds_by_line.items()}
            self.shares_by_first_line[timer.first_line] = shares
        # At the end of a loop there is no next lap to time, so use the split seen earlier.
        # Code that runs only once has none, so its cost goes to the line the sample landed on.
        shares = self.shares_by_first_line.get(timer.first_line, {timer.first_line: 1.0})
        for line, share in shares.items():
            self._charge(line, sampled_seconds * share)
        self.total += timed_seconds

    def _charge(self, line, seconds):
        filename, line_number = line
        path = self.paths.lookup(filename)
        if path is not None and line_number:  # Python says line 0 for an empty module
            self.cost_by_line[(path, line_number)] += seconds

    def stop(self):
        signal.setitimer(signal.ITIMER_PROF, 0)
        socket.socket.listen = self.original_listen
        signal.signal(signal.SIGPROF, signal.SIG_IGN)
        if self.line_timer.active:
            self.line_timer.finish_early()
        self.threads.stop()
        if self.threads.has_threads:
            # Threads too short to be seen are in the program's CPU time, but in no sample.
            used = (cpu_nanoseconds() - self.process_time_at_start) / 1e9
            self.total = max(self.total, used - self.threads.watcher_seconds)


