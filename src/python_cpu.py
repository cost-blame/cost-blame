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
    return (frame.f_code.co_filename, frame.f_lineno)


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

    def __init__(self, paths, when_finished, overhead=None, now=None):
        self.paths = paths
        # With several threads, time waiting for another thread must not count, so their lines
        # are timed by the CPU time of the thread alone.
        self.now = now or time.perf_counter_ns
        self.active = False
        self.overhead = overhead or 0.0
        self.when_finished = lambda: None
        if overhead is None:
            self.overhead = statistics.median(self._measure_overhead() for _ in range(9))
        self.when_finished = when_finished

    def start(self, frame, wanted_nanoseconds, cpu_used=None, clock=None):
        """Times from now on. cpu_used is given to start the timing of another thread.

        With several threads, clock counts the CPU time of the thread being timed alone.
        """
        self.clock = clock or cpu_nanoseconds
        self.active = False  # another thread must not report a line before this is all set up
        self.is_own_thread = cpu_used is None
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
        self.cpu_checked = self.clock() if cpu_used is None else cpu_used
        self.started = self.paused = self.resumed = self.now()
        self.active = True
        while frame is not None:
            if self.paths.lookup(frame.f_code.co_filename) is not None:
                frame.f_trace = self._on_line
                self.traced_frames.append(frame)
            frame = frame.f_back
        # Another thread has its tracer already, and it passes calls on to this one.
        if self.is_own_thread:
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
        self._add_time(self.now())
        is_repo_code = self.paths.lookup(frame.f_code.co_filename) is not None
        if is_repo_code and line_of(frame) == self.first_line:
            self.is_loop = True  # a function that is called again and again
        self.resumed = self.now()
        return self._on_line if is_repo_code else None

    def _on_line(self, frame, event, _argument):
        now = self.now()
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
        self.resumed = self.now()
        return self._on_line

    def finish_early(self):
        # Only its own thread can read the clock that the line under way is timed with.
        if self.is_own_thread and sys.gettrace() == self._on_call:
            self._add_time(self.now())
        self.finish()

    def finish(self):
        # Leaves it alone if the script has since installed a tracer of its own.
        if self.is_own_thread and sys.gettrace() == self._on_call:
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
        started = self.now()
        exec(program, {})
        normal_nanoseconds = self.now() - started
        self.start(sys._getframe(), LINE_TIMING_NANOSECONDS)
        exec(program, {})
        self.finish()
        timed_nanoseconds = sum(self.nanoseconds.values())
        return max(0.0, (timed_nanoseconds - normal_nanoseconds) / max(1, self.lines_timed))


class CpuMeter:
    """Samples the CPU time used. Library time is billed to the repo line that called it."""

    unit = "seconds"
    missed_peak = 0

    def __init__(self, paths):
        self.paths = paths
        self.cost_by_line = defaultdict(float)
        self.total = 0.0
        self.sampled_seconds = 0.0
        self.shares_by_first_line = {}  # how loops split their cost, by where a sample landed
        self.line_timer = LineTimer(paths, self._split_between_lines)
        self.threads = ThreadSampler(paths, self)
        self.uses_thread_clock = False

    def start(self):
        self.process_time_at_start = cpu_nanoseconds()
        self.threads.start()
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
        # Weight by elapsed CPU time: one long C call delivers only one signal.
        now = self._main_cpu_seconds()
        elapsed = now - self.last_cpu_time
        self.last_cpu_time = now
        self.total += elapsed
        repo_frame = self.paths.nearest_frame(frame)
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
        # Another thread can move on between the look at it and the start of its timing. Then the
        # line it was seen on is not the one that was timed, so go by what was timed.
        moved_on = not timer.is_own_thread and not timer.is_loop
        if (timer.is_loop or moved_on) and timed_seconds > 0:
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
        signal.signal(signal.SIGPROF, signal.SIG_IGN)
        if self.line_timer.active:
            self.line_timer.finish_early()
        self.threads.stop()
        if self.threads.has_threads:
            used = (cpu_nanoseconds() - self.process_time_at_start) / 1e9
            self.total = max(self.total, used)


